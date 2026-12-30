"""Compare retrieval paths on one frozen corpus, never the user's workspace."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from mnema import llm, search
from mnema.store import initialize, session


def load_cases():
    data = json.loads(Path(__file__).with_name('cases.json').read_text(encoding='utf-8'))
    records, questions = data['records'], data['queries']
    keys = {row['key'] for row in records}
    if len(keys) != len(records) or len({q['q'] for q in questions}) != len(questions):
        raise ValueError('Duplicate record key or question')
    counts = Counter()
    for case in questions:
        category = case['type']
        if not (case['expected'] is None if category == 'absent' else case['expected'] in keys):
            raise ValueError(f"Invalid target: {case['q']}")
        counts[category] += 1
        case['split'] = 'holdout' if counts[category] % 3 == 0 else 'dev'
    return records, questions


def measure(store, records, questions, misses, check_absent):
    pid = store.create_project('拾光剧场')['id']
    keys = {}
    for record in records:
        fields = {k: record[k] for k in ('title', 'body', 'reason')}
        row = store.add(pid, kind='note', **fields)
        keys[row['id']] = record['key']

    results = defaultdict(Counter)
    for case in questions:
        lex, dense = search._rankings(store.db, pid, case['q'], False)
        rankings = {'BM25': lex[:6]}
        if search.dense_enabled():
            rankings['BGE'] = dense[:6]
            rankings['RRF'] = search._fuse(lex, dense, 6)
        if check_absent and case['expected'] is None:
            evidence = store.search(pid, case['q'])
            print('absent', case['q'], '=>', llm.answer(case['q'], evidence, False))
        for method, ranking in rankings.items():
            candidates = [keys[k] for k in ranking]
            expected = case['expected']
            if expected is None:
                stats = results[case['split'], method]
                stats['absent'] += 1
                stats['nonempty'] += bool(candidates)
                continue
            position = candidates.index(expected) + 1 if expected in candidates else 0
            for group in (case['split'], case['type'], 'all'):
                stats = results[group, method]
                stats['n'] += 1
                stats['first'] += position == 1
                stats['top3'] += 0 < position <= 3
                stats['rr'] += 1 / position if position else 0
            if misses and position != 1:
                print(case['split'], method, case['q'], '=>', expected, 'got', candidates)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--misses', action='store_true', help='print each top-1 miss and the returned keys')
    parser.add_argument('--split', choices=['dev', 'holdout', 'all'], default='all')
    parser.add_argument('--check-absent', action='store_true',
                        help='send synthetic unanswerable questions and evidence to the configured LLM')
    args = parser.parse_args()
    if args.check_absent and not llm.configured():
        parser.error('--check-absent needs MNEMA_LLM_URL and MNEMA_LLM_MODEL')
    records, questions = load_cases()
    if args.split != 'all':
        questions = [case for case in questions if case['split'] == args.split]
    print(f'{len(records)} records, {len(questions)} questions, split={args.split}')
    with TemporaryDirectory() as directory:
        path = Path(directory) / 'benchmark.sqlite3'
        initialize(path)
        with session(path, write=True) as store:
            results = measure(store, records, questions, args.misses, args.check_absent)
    print('group        method hit@1   hit@3   MRR@6  absent with candidates')
    for (group, method), stats in sorted(results.items()):
        n = stats['n']
        if not (0 <= stats['first'] <= stats['top3'] <= n and n > 0):
            raise ValueError('Invalid hit counts')
        absent = f"{stats['nonempty']}/{stats['absent']}" if stats['absent'] else '-'
        print(f"{group:12} {method:6} {stats['first']:2}/{n:<4} {stats['top3']:2}/{n:<4} "
              f"{stats['rr'] / n:.3f}  {absent}")


if __name__ == '__main__':
    main()
