"""SQLite is shared by the web process and local MCP clients."""

import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from . import search

_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    archived INTEGER NOT NULL DEFAULT 0,
    is_demo INTEGER NOT NULL DEFAULT 0,
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id),
    kind TEXT NOT NULL CHECK(kind IN ('note','decision')),
    title TEXT NOT NULL COLLATE NOCASE,
    body TEXT NOT NULL,
    reason TEXT NOT NULL,
    source TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','current','past','rejected')),
    revision INTEGER NOT NULL DEFAULT 1,
    replaces INTEGER,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(project_id, id),
    FOREIGN KEY(project_id, replaces) REFERENCES entries(project_id, id),
    CHECK(kind='decision' OR (state='current' AND replaces IS NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS current_topic ON entries(project_id, title)
    WHERE kind='decision' AND state='current';
CREATE INDEX IF NOT EXISTS list_entries ON entries(project_id, state, kind, id);
CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(
    title, body, reason, tokenize="unicode61 tokenchars '_+#.'");
"""

_PROJECTS = """
SELECT p.*, count(*) FILTER (WHERE e.kind='note') AS notes,
       count(*) FILTER (WHERE e.kind='decision' AND e.state='current') AS current,
       count(*) FILTER (WHERE e.state='pending') AS pending
FROM projects p LEFT JOIN entries e ON e.project_id=p.id
"""
_TOUCH = "revision=revision+1, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')"


class Missing(LookupError):
    pass


class Conflict(ValueError):
    pass


def database_path() -> Path:
    return Path(os.getenv('MNEMA_DB') or Path.home() / '.mnema' / 'workspace.sqlite3').expanduser().resolve()


def initialize(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript('BEGIN IMMEDIATE;\n' + _SCHEMA)
        if not any(row[1] == 'is_demo' for row in db.execute('PRAGMA table_info(projects)')):
            db.execute('ALTER TABLE projects ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0')


@contextmanager
def session(path: Path, *, write=False):
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        # Reserve the writer before checking revisions, including across processes.
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield Store(db)


class Store:
    def __init__(self, db):
        self.db = db

    def projects(self, pid=None):
        where = '' if pid is None else ' WHERE p.id=?'
        rows = self.db.execute(_PROJECTS + where + ' GROUP BY p.id ORDER BY p.archived, p.id',
                               () if pid is None else (pid,))
        return [dict(row, archived=bool(row['archived']), is_demo=bool(row['is_demo'])) for row in rows]

    def project(self, pid):
        rows = self.projects(pid)
        if not rows:
            raise Missing('项目不存在。')
        return rows[0]

    def require(self, pid, *, writable=False):
        row = self.db.execute('SELECT archived FROM projects WHERE id=?', (pid,)).fetchone()
        if row is None:
            raise Missing('项目不存在。')
        if writable and row['archived']:
            raise Conflict('项目已归档，恢复后才能修改。')

    def create_project(self, name, *, is_demo=False):
        try:
            pid = self.db.execute('INSERT INTO projects(name,is_demo) VALUES (?,?)', (name, is_demo)).lastrowid
        except sqlite3.IntegrityError as exc:
            raise Conflict('项目名已存在。') from exc
        return self.project(pid)

    def update_project(self, pid, revision, name=None, archived=None):
        self.require(pid)
        try:
            changed = self.db.execute('''UPDATE projects SET name=coalesce(?,name),
                archived=coalesce(?,archived), revision=revision+1 WHERE id=? AND revision=?''',
                                      (name, archived, pid, revision))
        except sqlite3.IntegrityError as exc:
            raise Conflict('项目名已存在。') from exc
        if not changed.rowcount:
            raise Conflict('项目已被修改，请刷新。')
        return self.project(pid)

    def get(self, pid, key):
        row = self.db.execute('SELECT * FROM entries WHERE project_id=? AND id=?', (pid, key)).fetchone()
        if row is None:
            raise Missing('当前项目中没有这条记录。')
        return dict(row)

    def entries(self, pid, *, kind=None, state=None, q='', page=1, size=15):
        self.require(pid)
        clauses = ['project_id=?']
        args = [pid]
        for field, value in [('kind', kind), ('state', state)]:
            if value:
                clauses.append(field + '=?')
                args.append(value)
        if q:
            clauses.append("(instr(lower(title),lower(?)) OR instr(lower(body),lower(?)) OR instr(lower(reason),lower(?)))")
            args.extend([q] * 3)
        where = ' FROM entries WHERE ' + ' AND '.join(clauses)
        total = self.db.execute('SELECT count(*)' + where, args).fetchone()[0]
        rows = self.db.execute('SELECT *' + where + ' ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?',
                               [*args, size, (page - 1) * size])
        return {'items': [dict(r) for r in rows], 'total': total}

    def _index(self, pid, key):
        row = self.get(pid, key)
        self.db.execute('INSERT OR REPLACE INTO docs(rowid,title,body,reason) VALUES (?,?,?,?)',
                        (key, *search.index_fields(row)))
        return row

    def add(self, pid, *, kind, title, body, reason='', source='', replaces=None):
        self.require(pid, writable=True)
        if replaces is not None:
            previous = self.get(pid, replaces)
            if kind != 'decision' or previous['kind'] != 'decision' or previous['state'] != 'current':
                raise Conflict('只能替代当前有效的决策。')
            if title != previous['title']:
                raise Conflict('替代时不能修改原主题。')
        state = 'current' if kind == 'note' else 'pending'
        key = self.db.execute('''INSERT INTO entries(project_id,kind,title,body,reason,source,state,replaces)
            VALUES (?,?,?,?,?,?,?,?)''', (pid, kind, title, body, reason, source, state, replaces)).lastrowid
        return self._index(pid, key) if kind == 'note' else self.get(pid, key)

    def _editable(self, pid, key, revision):
        self.require(pid, writable=True)
        row = self.get(pid, key)
        if row['revision'] != revision or (row['kind'] == 'decision' and row['state'] != 'pending'):
            raise Conflict('记录已修改或审核，请刷新后核对。')
        return row

    def edit(self, pid, key, *, revision, title, body, reason=None, source=None):
        row = self._editable(pid, key, revision)
        if row['replaces'] and title != row['title']:
            raise Conflict('替代时不能修改原主题。')
        if row['kind'] == 'decision' and source is not None and source != row['source']:
            raise Conflict('提议的原文不能修改。')
        self.db.execute(f'''UPDATE entries SET title=?, body=?, reason=coalesce(?,reason),
            source=coalesce(?,source), {_TOUCH} WHERE id=?''', (title, body, reason, source, key))
        return self._index(pid, key) if row['kind'] == 'note' else self.get(pid, key)

    def delete_note(self, pid, key, revision):
        if self._editable(pid, key, revision)['kind'] != 'note':
            raise Conflict('决策只能审核或替代，不能删除。')
        self.db.execute('DELETE FROM docs WHERE rowid=?', (key,))
        self.db.execute('DELETE FROM entries WHERE id=?', (key,))

    def review(self, pid, key, *, revision, approve):
        row = self._editable(pid, key, revision)
        if row['kind'] != 'decision':
            raise Conflict('笔记无需审核。')
        if approve and row['replaces'] is not None:
            old = self.db.execute(f'''UPDATE entries SET state='past', {_TOUCH}
                WHERE project_id=? AND id=? AND state='current' ''', (pid, row['replaces']))
            if not old.rowcount:
                raise Conflict('原决策已有新版本，请核对后重新提议。')
        try:
            self.db.execute(f'UPDATE entries SET state=?, {_TOUCH} WHERE id=?',
                            ('current' if approve else 'rejected', key))
        except sqlite3.IntegrityError as exc:
            raise Conflict('该主题已有有效决策，请从现行版本发起替代。') from exc
        return self._index(pid, key) if approve else self.get(pid, key)

    def history(self, pid, key):
        row = self.get(pid, key)
        if row['kind'] != 'decision' or row['state'] not in ('current', 'past'):
            raise Conflict('只有已生效的决策才有版本历史。')
        return [dict(r) for r in self.db.execute('''SELECT * FROM entries WHERE project_id=?
            AND title=? AND kind='decision' AND state IN ('current','past') ORDER BY id''',
                                                 (pid, row['title']))]

    def search(self, pid, question, history=False):
        self.require(pid)
        keys = search.rank(self.db, pid, question, history)
        matches = {}
        for key in keys:
            if key in matches:
                continue
            row = self.get(pid, key)
            if history and row['kind'] == 'decision':
                versions = self.history(pid, key)
                # Lead with the live decision even when only an obsolete value matched.
                for item in (versions[-1], row, *versions[-2:-1]):
                    matches[item['id']] = item
            else:
                matches[key] = row
        return list(matches.values())[:6]
