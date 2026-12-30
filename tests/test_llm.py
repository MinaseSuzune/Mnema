import json
import unittest

from mnema import llm


class ModelBoundaries(unittest.TestCase):
    def test_preview_requires_exact_string_fields(self):
        valid = {"title": "工具", "body": "使用 pnpm", "reason": ""}
        self.assertEqual(llm._preview(json.dumps(valid)), valid)
        for invalid in (
            {**valid, "body": " \n"}, {**valid, "title": " "},
            {**valid, "reason": None}, {**valid, "state": "current"},
            {**valid, "title": "字" * 121}, {**valid, "body": "字" * 4001},
            {**valid, "reason": "字" * 1001}, {**valid, "body": "\ud800"},
            {"title": "工具", "body": "使用 pnpm"}, [valid],
        ):
            with self.assertRaises(RuntimeError):
                llm._preview(json.dumps(invalid))
        for raw in ('{"title":"a","title":"b","body":"c","reason":""}', '私密原文'):
            with self.assertRaises(RuntimeError) as error:
                llm._preview(raw)
            self.assertNotIn(raw, str(error.exception))

    def test_only_sent_records_can_be_cited(self):
        entry = dict(kind="decision", title="工具", body="正文" * 500, reason="理由" * 100)
        states = ["pending", "rejected", "past"] + ["current"] * 6
        entries = [dict(entry, id=i, state=s) for i, s in enumerate(states, 1)]
        context, sent = llm._context(entries, False)
        self.assertLessEqual(len(context), 2200)
        self.assertEqual(sent, {row['id']: row for row in map(json.loads, context.splitlines())})
        self.assertIn(4, sent)
        self.assertFalse({1, 2, 3, 9}.intersection(sent))
        self.assertEqual(list(llm._context(entries[:3], True)[1]), [3])
        self.assertIn('资料不足', llm.answer('当前工具？', entries[:3], False))

    def test_quote_must_appear_in_the_cited_excerpt(self):
        note = dict(kind='note', state='current', title='工具', reason='统一工作区')
        entries = [dict(note, id=1, body='使用 pnpm。' + '长' * 420 + '未发送'),
                   dict(note, id=2, body='使用 npm。')]
        _, sent = llm._context(entries, False)

        def answer(*quotes):
            return llm._grounded(json.dumps({'quotes': list(quotes)}), sent)

        valid = {'id': 1, 'quote': '使用 pnpm。'}
        self.assertEqual(answer(valid, {'id': 1, 'quote': '统一工作区'}), '笔记 [1] · 使用 pnpm。\n笔记 [1] · 统一工作区')
        for invalid in [None, {}, {'id': 1, 'quote': '未发送'}, {'id': 1, 'quote': '使用 npm。'},
                        {'id': 1, 'quote': ' '}, {'id': 1, 'quote': '使用 yarn。'},
                        *[dict(valid, id=k) for k in (True, '1', 9)]]:
            self.assertIn('资料不足', answer(valid, invalid))
        self.assertIn('资料不足', answer())
