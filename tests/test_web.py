import os
import sqlite3
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from mnema.web import create_app


class Workspace(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.dict(os.environ, MNEMA_LLM_URL='', MNEMA_BGE_DIR=''))
        app = create_app(Path(folder.name) / 'test.db')
        self.client = self.enterContext(TestClient(app, base_url='http://localhost'))
        self.pid = self.client.post('/api/projects', json={'name': 'One'}).json()['id']
        self.root = f'/api/projects/{self.pid}'
        self.url = self.root + '/entries'

    def add(self, body, **kwargs):
        data = {'kind': 'decision', 'title': '包管理器', 'body': body, **kwargs}
        created = self.client.post(self.url, json=data)
        self.assertEqual(created.status_code, 201, created.text)
        return created.json()['id']

    def approve(self, key, revision=1, approve=True):
        return self.client.post(f'{self.url}/{key}/review', json={'revision': revision, 'approve': approve})

    def ask(self, q, history=False):
        response = self.client.post(self.root + '/ask', json={'question': q, 'history': history})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()['answer'])
        return [row['body'] for row in response.json()['evidence']]

    def ask_during(self, key, change):
        def chat(system, data):
            response = change()
            self.assertTrue(response.is_success, response.text)
            return '{"quotes":[{"id":%d,"quote":"npm"}]}' % key

        with patch('mnema.llm.configured', return_value=True), patch('mnema.llm._chat', chat):
            return self.client.post(self.root + '/ask', json={'question': 'npm'})

    def test_answer_rejects_replaced_decision(self):
        old = self.add('npm')
        self.assertEqual(self.approve(old).status_code, 200)
        new = self.add('pnpm', replaces=old)
        response = self.ask_during(old, lambda: self.approve(new))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': '回答期间引用的记录已更新，请重新提问。'})

    def test_answer_rejects_changed_or_deleted_note(self):
        key = self.add('npm', kind='note')
        url = f'{self.url}/{key}'
        edit = {'revision': 1, 'title': '安装', 'body': 'npm install'}
        response = self.ask_during(key, lambda: self.client.patch(url, json=edit))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': '回答期间引用的记录已更新，请重新提问。'})
        response = self.ask_during(key, lambda: self.client.delete(url + '?revision=2'))
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {'detail': '回答期间引用的记录已删除，请重新提问。'})

    def test_answer_allows_unrelated_edit(self):
        key = self.add('npm', kind='note')
        other = self.add('预览', kind='note', title='文档')
        edit = {'revision': 1, 'title': '文档', 'body': '发布'}
        response = self.ask_during(key, lambda: self.client.patch(f'{self.url}/{other}', json=edit))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['answer'], f'笔记 [{key}] · npm')

    def test_competing_replacements_only_one_wins(self):
        old = self.add('npm')
        self.assertEqual(self.approve(old).status_code, 200)
        candidates = [self.add(body, replaces=old) for body in ('pnpm', 'yarn')]
        self.assertEqual(self.ask('包管理器'), ['npm'])
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(self.approve, candidates))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        current = next(r.json() for r in responses if r.status_code == 200)
        self.assertEqual(self.ask('包管理器'), [current['body']])
        self.assertEqual(self.ask('npm', True), [current['body'], 'npm'])
        self.assertEqual(self.ask('npm'), [])
        self.assertEqual(self.approve(current['id']).status_code, 409)
        chain = self.client.get(f'{self.url}/{old}/history').json()
        self.assertEqual([item['state'] for item in chain], ['past', 'current'])

    def test_revised_draft_requires_fresh_review_and_preserves_source(self):
        key = self.add('npm', source='讨论')
        url = f'{self.url}/{key}'
        update = {'title': '工具', 'body': 'pnpm', 'revision': 1}
        self.assertEqual(self.client.patch(url, json={**update, 'source': '篡改'}).status_code, 409)
        self.assertEqual(self.client.patch(url, json=update).json()['source'], '讨论')
        self.assertEqual(self.approve(key).status_code, 409)
        self.assertEqual(self.approve(key, 2, False).json()['state'], 'rejected')
        self.assertEqual(self.ask('pnpm', True), [])
        self.assertEqual(self.approve(key, 3).status_code, 409)

    def test_note_update_delete_pagination_and_archive(self):
        key = self.add('npm', kind='note')
        self.add('yarn', kind='note')
        url = f'{self.url}/{key}'
        edit = {'revision': 1, 'title': '新版', 'body': 'pnpm'}
        self.assertEqual(self.client.patch(url, json=edit).status_code, 200)
        self.assertEqual(self.ask('npm'), [])
        self.assertEqual(self.ask('pnpm'), ['pnpm'])
        pages = [self.client.get(self.url, params={'kind': 'note', 'size': 1, 'page': p}).json() for p in [1, 2]]
        self.assertEqual({p['items'][0]['body'] for p in pages}, {'pnpm', 'yarn'})
        self.assertEqual(self.client.get(self.url + '?q=PNPM').json()['total'], 1)
        self.assertEqual(self.client.delete(url + '?revision=1').status_code, 409)
        self.client.patch(self.root, json={'revision': 1, 'archived': True})
        self.assertEqual(self.client.delete(url + '?revision=2').status_code, 409)
        self.assertEqual(self.client.patch(self.root, json={'revision': 2, 'name': 'Two', 'archived': False}).json()['name'], 'Two')
        self.assertEqual(self.client.delete(url + '?revision=2').status_code, 204)
        self.assertEqual(self.ask('pnpm'), [])

    def test_legacy_atlas_is_not_mistaken_for_a_demo(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'old.db'
            with closing(sqlite3.connect(path)) as db:
                db.executescript('''CREATE TABLE projects (id INTEGER PRIMARY KEY, name TEXT UNIQUE,
                    archived INTEGER DEFAULT 0, revision INTEGER DEFAULT 1);
                    INSERT INTO projects VALUES (7,'Atlas',0,3);''')
            with TestClient(create_app(path), base_url='http://localhost') as client:
                demo = client.post('/api/demo').json()
                self.assertEqual(demo['name'], 'Atlas (2)')
            with TestClient(create_app(path), base_url='http://localhost') as client:
                original, sample = client.get('/api/projects').json()
                self.assertEqual((original['id'], original['revision']), (7, 3))
                self.assertIs(original['is_demo'], False)
                self.assertIs(sample['is_demo'], True)

    def test_project_scope_no_write_through_and_no_untrusted_origin(self):
        demo = self.client.post('/api/demo').json()
        other = f"/api/projects/{demo['id']}/entries"
        row = self.client.get(other + '?kind=decision&state=current&q=pnpm').json()['items'][0]
        key = row['id']
        self.assertEqual(self.ask('pnpm', True), [])
        self.assertEqual(self.client.get(f'{self.url}/{key}').status_code, 404)
        proposal = {'kind': 'decision', 'title': row['title'], 'body': 'npm', 'replaces': key}
        self.assertEqual(self.client.post(self.url, json=proposal).status_code, 404)
        self.assertEqual(self.client.post(self.url, json={**proposal, 'state': 'current'}).status_code, 422)
        self.assertEqual(self.client.post('/api/demo', headers={'Origin': 'https://example.org'}).status_code, 403)
        self.assertEqual(self.client.get('/api/projects', headers={'Host': 'example.org'}).status_code, 400)
        self.assertEqual(self.client.post('/api/projects', json={'name': '  '}).status_code, 422)
        self.assertEqual(self.client.get(self.url + '?size=0').status_code, 422)
        self.assertEqual(self.client.get(self.url + '?page=0').status_code, 422)
