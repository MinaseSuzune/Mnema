import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mnema import search
from mnema.store import initialize, session


class SearchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = Path(folder.name) / 'test.db'
        initialize(db)
        self.enterContext(patch.dict(os.environ, MNEMA_BGE_DIR=''))
        self.store = self.enterContext(session(db, write=True))
        self.pid = self.store.create_project('Atlas')['id']

    def add(self, title, body='内容', reason=''):
        return self.store.add(self.pid, kind='note', title=title, body=body, reason=reason)

    def find(self, query):
        return self.store.search(self.pid, query)

    def test_chinese_overlap_and_reason(self):
        self.add('文件管理')
        exact = self.add('包管理器', reason='统一工作区依赖')
        self.assertEqual(self.find('选择哪个包管理器？')[0], exact)
        self.assertEqual(self.find('工作区'), [exact])
        self.assertEqual(self.find('包'), [exact])

    def test_literal_code_and_fts_syntax(self):
        target = self.add('C++', 'run_task npm')
        self.add('C#', 'run pnpm')
        for query in ('C++', 'RUN_TASK', '"npm"* :() - ^ { }'):
            with self.subTest(query=query):
                self.assertEqual(self.find(query), [target])
        self.assertEqual(self.find('"" * () - : {} …'), [])
        self.assertEqual(self.find('未记录'), [])

    def test_numbers_and_ordered_phrase(self):
        target = self.add('node install 20')
        self.add('install node 120')
        self.assertEqual(self.find('20'), [target])
        self.assertEqual(self.find('"node install"')[0], target)
        version = self.add('Python 3.11')
        self.add('Python 3.12')
        self.assertEqual(self.find('3.11'), [version])

    def test_consensus_ranks_first(self):
        self.assertEqual(search._fuse([1, 2], [3, 2], 3), [2, 3, 1])

    def test_dense_scan_reuses_only_unchanged_documents(self):
        class Vector(str):
            def __matmul__(self, other):
                return float(self in other)

        encoded = []

        def encode(text):
            encoded.append(text)
            return Vector(text)

        nearest = search._semantic_ranker(encode)
        rows = [dict(id=i, project_id=1, title=f'doc{i}', body='npm', reason='') for i in range(513)]
        self.assertEqual(nearest(rows, 'doc512'), [512])
        encoded.clear()
        rows[0]['body'] = 'yarn'
        self.assertEqual(nearest(rows, 'yarn'), [0])
        self.assertEqual(encoded, ['yarn', 'doc0\nyarn\n'])
        self.assertEqual(nearest(rows[1:], 'yarn'), [])
        self.assertEqual(nearest([dict(rows[0], project_id=2, body='npm')], 'yarn'), [])

    def test_configured_model_failure_does_not_silently_fall_back(self):
        self.add('npm')
        with patch.dict(os.environ, MNEMA_BGE_DIR='missing/private/path'):
            with self.assertRaises(RuntimeError) as error:
                self.find('npm')
            self.assertNotIn('private', str(error.exception))
