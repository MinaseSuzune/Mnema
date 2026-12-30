"""Rank only the project and versions selected by the caller."""

import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path


_WORD = re.compile(r"[\u3400-\u9fff]+|[a-z0-9_]+(?:\.\d+)+|[a-z0-9_]+(?:\+\+|#)?", re.I)
_FIELDS = ('title', 'body', 'reason')


def dense_enabled() -> bool:
    return bool(os.getenv('MNEMA_BGE_DIR', '').strip())


def _tokens(text, singles):
    for word in _WORD.findall(text.lower()):
        if '\u3400' <= word[0] <= '\u9fff':
            for i in range(len(word) - 1):
                yield word[i:i + 2]
            yield from (char for char in word if char in singles)
        elif word.strip('_'):
            yield word


def index_fields(entry):
    # Include single characters for short queries without breaking bigram phrases.
    for field in _FIELDS:
        text = entry[field]
        singles = re.findall(r'[\u3400-\u9fff]', text)
        yield ' '.join([*_tokens(text, ()), *singles])


def _lexical(db, pid, terms, history):
    clauses = [f'"{term}"' for term in dict.fromkeys(terms)]
    if len(terms) > 1:
        clauses.append('"' + ' '.join(terms) + '"')
    return [row[0] for row in db.execute('''
        SELECT e.id FROM docs JOIN entries e ON docs.rowid=e.id
        WHERE docs MATCH ? AND e.project_id=? AND (e.state='current' OR (? AND e.state='past'))
        ORDER BY bm25(docs, 4, 1, 1), e.id DESC LIMIT 60''', (' OR '.join(clauses), pid, history))]


@lru_cache(maxsize=1)
def _encoder(directory):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer, Truncation

    path = Path(directory)
    tokenizer = Tokenizer.from_file(str(path / 'tokenizer.json'))
    tokenizer.truncation = Truncation(max_length=512)
    tokenizer = tokenizer.compile()
    session = ort.InferenceSession(str(path / 'model.onnx'), providers=['CPUExecutionProvider'])
    names = [item.name for item in session.get_inputs()]
    output = session.get_outputs()[0].name

    def encode(text):
        tokens = tokenizer.encode(text)
        values = {'input_ids': tokens.ids, 'attention_mask': tokens.attention_mask,
                  'token_type_ids': tokens.type_ids}
        inputs = {name: np.asarray([values[name]], dtype=np.int64) for name in names}
        hidden = session.run([output], inputs)[0]
        cls = hidden[0, 0] if hidden.ndim == 3 else hidden[0]
        return cls / np.linalg.norm(cls)

    return _semantic_ranker(encode)


def _semantic_ranker(encode):
    # Keep the last corpus, not an LRU shared with questions: a sequential scan
    # just over an LRU's capacity evicts every vector before it can be reused.
    snapshot = {}

    def nearest(entries, query):
        nonlocal snapshot
        previous, current = snapshot, {}
        question = encode(query)
        scores = {}
        for entry in entries:
            key = (entry['project_id'], entry['title'], entry['body'], entry['reason'])
            vector = previous.get(key)
            if vector is None:
                vector = encode('\n'.join(key[1:]))
            current[key] = vector
            similarity = float(question @ vector)
            # RRF forgets absolute scores; reject weak matches before assigning ranks.
            if similarity >= 0.55:
                scores[entry['id']] = similarity
        # Publish only a complete snapshot. Concurrent searches keep their own rows.
        snapshot = current
        return sorted(scores, key=scores.get, reverse=True)[:60]

    return nearest


def _semantic(entries, query):
    try:
        nearest = _encoder(os.environ['MNEMA_BGE_DIR'].strip())
        return nearest(entries, query)
    except Exception:
        raise RuntimeError('本地 BGE 检索失败，请检查模型目录和依赖。') from None


def _fuse(lexical, semantic, limit):
    scores = Counter()
    # Counter preserves insertion order: break exact RRF ties by semantic rank.
    for ranking in (semantic, lexical):
        for position, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + position)
    return [key for key, _ in scores.most_common(limit)]


def _rankings(db, pid, query, history):
    singles = {w for w in _WORD.findall(query) if len(w) == 1 and '\u3400' <= w <= '\u9fff'}
    terms = list(_tokens(query, singles))
    if not terms:
        return [], []
    lexical = _lexical(db, pid, terms, history)
    if not dense_enabled():
        return lexical, []
    rows = db.execute('''SELECT id,project_id,title,body,reason FROM entries WHERE project_id=?
                         AND (state='current' OR (? AND state='past')) ORDER BY id DESC''', (pid, history)).fetchall()
    return lexical, _semantic(rows, query.strip()) if rows else []


def rank(db, pid, query, history=False, limit=6):
    lexical, semantic = _rankings(db, pid, query, history)
    return _fuse(lexical, semantic, limit) if semantic else lexical[:limit]
