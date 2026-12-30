import sys
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mnema.store import initialize, session


@asynccontextmanager
async def connect(db, pid):
    params = StdioServerParameters(command=sys.executable,
                                   args=['-m', 'mnema.mcp', '--project', str(pid)],
                                   env={'MNEMA_DB': str(db), 'PYTHONUTF8': '1'})
    async with stdio_client(params) as pipes, ClientSession(*pipes) as client:
        await client.initialize()
        yield client


class Handoff(unittest.IsolatedAsyncioTestCase):
    async def test_review_then_restart(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = Path(folder.name) / 'handoff.db'
        initialize(db)
        with session(db, write=True) as store:
            pid = store.create_project('Atlas')['id']
            other = store.create_project('Other')['id']
            record = store.add(pid, kind='decision', title='包管理器', body='npm', source='内部原文')
            key = record['id']
            store.review(pid, key, revision=1, approve=True)
            store.add(other, kind='note', title='包管理器', body='yarn')
        async with connect(db, pid) as first:
            result = await first.call_tool('propose_decision', {'title': '包管理器', 'body': 'pnpm',
                                          'reason': '统一工作区依赖', 'replaces': key})
            self.assertFalse(result.isError, result.content)
            pending = result.structuredContent['id']
            result = await first.call_tool('search_knowledge', {'query': '包管理器'})
            self.assertEqual([r['body'] for r in result.structuredContent['matches']], ['npm'])
            self.assertNotIn('内部原文', str(result.content))
        with session(db, write=True) as store:
            store.review(pid, pending, revision=1, approve=True)
        async with connect(db, pid) as second:
            result = await second.call_tool('search_knowledge', {'query': '包管理器'})
            self.assertEqual([r['body'] for r in result.structuredContent['matches']], ['pnpm'])
            result = await second.call_tool('get_decision_history', {'entry_id': pending})
            versions = result.structuredContent['versions']
            self.assertEqual([r['body'] for r in versions], ['npm', 'pnpm'])
            self.assertEqual(versions[-1]['reason'], '统一工作区依赖')
            self.assertNotIn('内部原文', str(result.content))
