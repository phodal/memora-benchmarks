"""Source-grounded scoring and failure controls for the paired MCP benchmark."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from check_context_sessions import Unpaired, attempt, audit, excerpts, messages
from benchmark_context_mcp import (anchors, check_excerpt, load_reference, numbered_context, plan, score, score_aug,
                                   score_memora, server, sha256, summarize, verify_project)


class CharacterEncoding:
    @staticmethod
    def encode_ordinary(text):
        return list(text)

    @staticmethod
    def decode(tokens):
        return ''.join(tokens)


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / 'a.py').write_text('one\n  two\n\nthree\n')
        self.refs = anchors(dict(anchors='a.py:1 a.py:2'), self.root)

    def test_source_coordinates_use_rust_lines_and_check_each_unmasked_row(self):
        (self.root / 'lines.py').write_bytes('x\u0085y\r\n  z\rinside\n'.encode())
        item = dict(path='lines.py', start=1, end=2, snippet='x\u0085y\n  z\rinside\n')
        self.assertEqual(check_excerpt(self.root, item, 'k'), ['x\u0085y', '  z\rinside'])
        self.assertEqual(check_excerpt(self.root, dict(item, snippet='[redacted]\n  z\rinside'), 'k')[0],
                         '[redacted]')
        for invalid in [dict(item, end=3), dict(item, snippet='x\u0085y\nwrong')]:
            with self.assertRaises(ValueError):
                check_excerpt(self.root, invalid, 'k')

    def test_anchor_aliases_use_one_coordinate(self):
        (self.root / 'dir').mkdir()
        (self.root / 'dir/a.py').write_text('one\n')
        self.assertEqual(anchors(dict(anchors='./dir//a.py:1'), self.root), {('dir/a.py', 1): 'one'})
        with self.assertRaisesRegex(ValueError, 'Duplicate anchor'):
            anchors(dict(anchors='dir/a.py:1 ./dir//a.py:1'), self.root)

    def test_explicit_session_budget_is_checked_per_request(self):
        source = 'x' * 3000
        (self.root / 'long.py').write_text('\n'.join([source] * 3))
        part = dict(path='long.py', start=1, end=3, snippet='\n'.join([source] * 3))
        page = json.dumps(dict(literal_only=False, semantic=False, offline=False, stale=[],
                               targets=[part], related_definitions=[], relevant_tests=[]))
        with self.assertRaisesRegex(ValueError, 'token budget'):
            score('memora', page, self.refs, self.root, 'k', CharacterEncoding)
        args = dict(query='question', source_bytes=24576)
        request = [1, 'in', dict(id=1, method='tools/call', params=dict(name='code.context', arguments=args))]
        reply = [2, 'out', dict(id=1, result=dict(content=[dict(type='text', text=page)]))]
        events = [dict(type='assistant', message=dict(content=[dict(type='tool_use', id='a',
                   name='mcp__engine__code_context', input=args)])),
                  dict(type='user', message=dict(content=[dict(type='tool_result', tool_use_id='a', content=page)])),
                  dict(type='result', result='done')]
        case = dict(id='sample', query='question', anchors='long.py:3')
        for budget, error in [(24576, None), (8192, 'byte budget'), (None, 'byte budget'),
                              (99999, 'invalid source budget')]:
            args['source_bytes'] = budget
            for name, rows in [('wire', [request, reply]), ('events', events)]:
                (self.root / f'{name}.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
            if error:
                with self.assertRaisesRegex(ValueError, error):
                    audit(self.root, case, self.root, 'ctx', CharacterEncoding)
            else:
                result, rows = audit(self.root, case, self.root, 'ctx', CharacterEncoding)
                self.assertEqual((result['first'], rows[0]['source_bytes']), ('1', 24576))

    def test_only_verified_numbered_lines_count(self):
        text = 'Path: a.py\n  1\tone\n 1\tone\n2\twrong\nPath: b.py\n2\ttwo\n'
        self.assertEqual(score_aug(text, self.refs), ({'a.py', 'b.py'}, {('a.py', 1)}))
        with patch('benchmark_context_mcp.CAP', len('Path: a.py\n1\tone\n2\ttwo')):
            result = score('auggie', 'Path: a.py\n1\tone\n2\ttwo   \n', self.refs,
                           self.root, 'k', CharacterEncoding)
            self.assertEqual((result['paths'], result['capped'], result['full']), ('11', '10', '11'))
        with self.assertRaisesRegex(ValueError, 'no parseable'):
            score('auggie', 'Index unavailable', self.refs, self.root, 'k', CharacterEncoding)

    def test_invalid_anchors_are_rejected(self):
        for ref in ('a.py:0', 'a.py:3', 'a.py:5', 'a.py:1 a.py:1', '../a.py:1', ''):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                anchors(dict(anchors=ref), self.root)

    def test_numbered_and_json_preserve_the_same_ordered_source(self):
        flags = dict(literal_only=False, semantic=False, offline=False, stale=[], truncated=True)
        item = dict(path='a.py', start=1, end=3, rank=1, name='render', snippet='one\n  two\n',
                    omitted_ranges=[[4, 4]])
        original = dict(flags, targets=[item], related_definitions=[], relevant_tests=[])
        text = (json.dumps(flags) + '\nPath: "a.py"\n[target #1 1-3] "render" omitted_ranges=[[4,4]]\n'
                '1\tone\n2\t  two\n3\t\n')
        self.assertEqual(numbered_context(text), original)
        a = score('memora', json.dumps(original), self.refs, self.root, 'k', CharacterEncoding)
        b = score('memora-numbered', text, self.refs, self.root, 'k', CharacterEncoding)
        self.assertEqual(a['source_sha256'], b['source_sha256'])
        self.assertEqual((b['full'], b['lines'], b['short_ranges'], b['gaps']), ('11', 3, 1, 1))
        for bad in (text.replace('2\t', '5\t'), text.replace('3\t\n', ''), text.replace('Path: ', '')):
            with self.assertRaises(ValueError):
                numbered_context(bad)

    def test_repeated_and_discontinuous_source_does_not_inflate_unique_lines(self):
        text = 'Path: a.py\n1\tone\n2\t  two\n...\n4\tthree\nPath: a.py\n1\tone\n'
        result = score('auggie', text, self.refs, self.root, 'k', CharacterEncoding)
        self.assertEqual((result['files'], result['ranges'], result['lines'], result['unique_lines']),
                         (1, 3, 4, 3))

    def test_session_format_uses_header_keys_even_without_source(self):
        flags = dict(literal_only=False, semantic=False, offline=False, stale=[], truncated=False)
        header = json.dumps(dict(flags, note='no targets'))
        for text in (header, header + '\n'):
            self.assertEqual(excerpts(text, 'ctx', self.root, 'k'), ('memora-numbered', []))
        text = header + '\nPath: "a.py"\n[target #1 1-1]\n1\tone\n'
        self.assertEqual(excerpts(text, 'ctx', self.root, 'k')[1][0]['lines'], ['one'])
        page = dict(flags, targets=[], related_definitions=[], relevant_tests=[])
        for indent in (None, 2):
            self.assertEqual(excerpts(json.dumps(page, indent=indent), 'ctx', self.root, 'k'), ('memora', []))
        for bad in ({}, dict(flags, related_definitions=[], relevant_tests=[])):
            with self.assertRaisesRegex(ValueError, 'Incomplete'):
                excerpts(json.dumps(bad), 'ctx', self.root, 'k')

    def test_original_partial_line_is_distinct_from_caps_and_other_mismatches(self):
        row = score('auggie', 'Path: a.py\n1\tone\n2\t  tw', self.refs, self.root, 'k', CharacterEncoding)
        self.assertEqual((row['full'], row['mismatch'], row['partial_last']), ('10', 1, 1))
        row = score('auggie', 'Path: a.py\n1\ton\n2\t  two', self.refs, self.root, 'k', CharacterEncoding)
        self.assertEqual((row['full'], row['mismatch'], row['partial_last']), ('01', 1, 0))
        row = score('auggie', 'Path: ../a.py\n1\tone', self.refs, self.root, 'k', CharacterEncoding)
        self.assertEqual((row['full'], row['mismatch'], row['partial_last']), ('00', 1, 0))

    def test_failed_or_stalled_tools_are_not_empty_successes(self):
        for i, (body, error) in enumerate([
            ('import time; time.sleep(1)', TimeoutError),
            ('print(\'{"id":1,"result":{"isError":true}}\')', ValueError),
            ('pass', ValueError),
        ]):
            with self.subTest(body=body), self.assertRaises(error):
                with server([sys.executable, '-c', 'input()\n' + body], self.root, {},
                            self.root / f'err{i}', 'code.context', .25):
                    self.fail('failed initialization yielded a session')

    def test_stale_redacted_and_duplicate_excerpts(self):
        part = dict(path='a.py', start=1, end=2, snippet='one\n[redacted]')
        page = dict(targets=[part], related_definitions=[], relevant_tests=[part],
                    literal_only=False, semantic=False, offline=False, stale=[])
        self.assertEqual(score_memora(json.dumps(page), self.refs, self.root, 'k'),
                         ({'a.py'}, {('a.py', 1)}))
        with self.assertRaisesRegex(ValueError, 'current lexical'):
            score_memora(json.dumps(dict(page, stale=['a.py'])), self.refs, self.root, 'k')
        with self.assertRaisesRegex(ValueError, 'byte budget'):
            score_memora(json.dumps(dict(page, targets=[part] * 1000)), self.refs, self.root, 'k')

    def test_replays_require_complete_ordered_verbatim_paths(self):
        c = dict(id='case', query='original')
        first = dict(**c, call='1', arm='other')
        followup = dict(first, call='2', query='followup')
        self.assertEqual(plan([c], [first, followup])['case', 'other'], ['original', 'followup'])
        for rows in ([followup], [first, first], [dict(first, query='changed')], [dict(first, arm='direct')]):
            with self.assertRaises(ValueError):
                plan([c], rows)
        with self.assertRaisesRegex(ValueError, 'Incomplete route'):
            plan([c, dict(c, id='extra')], [first])

    def test_full_and_capped_union_are_per_case_and_route(self):
        row = dict(id='a', engine='x', route='f', full='10', capped='10', paths='11', tokens=9, capped_tokens=5)
        totals = summarize([row, dict(row, full='11'), dict(row, id='b', full='01', capped='01')])[0]
        self.assertEqual((totals['cases'], totals['anchors'], totals['calls']), (2, 4, 3))
        self.assertEqual((totals['full'], totals['capped'], totals['tokens']), (3, 2, 27))
        self.assertEqual((totals['full_complete'], totals['capped_complete']), (1, 0))

    def test_references_bind_both_inputs_and_wire_responses(self):
        wire = self.root / 'calls.jsonl'
        wire.write_text(json.dumps(dict(engine='auggie', query='q', id='k')) + '\n')
        info = dict(mode='live', input={'cases': 'c', 'replay': 'q'}, calls_sha256=sha256(wire))
        (self.root / 'manifest.json').write_text(json.dumps(info))
        self.assertIn(('k', 'q'), load_reference(self.root, info))
        with self.assertRaisesRegex(ValueError, 'identical inputs'):
            load_reference(self.root, dict(input={'cases': 'other'}))
        wire.write_text('')
        with self.assertRaisesRegex(ValueError, 'changed'):
            load_reference(self.root, info)

    def test_session_matches_parallel_responses_and_rejects_omissions_and_changes(self):
        def request(i, q):
            return [i, 'in', dict(id=i, method='tools/call', params=dict(name='code.context', arguments=dict(query=q)))]

        def response(i, text):
            return [i+10, 'out', dict(id=i, result=dict(content=[dict(type='text', text=text)]))]

        def save(name, rows):
            (self.root / name).write_text(''.join(json.dumps(r) + '\n' for r in rows))

        def events(texts):
            calls = [dict(type='tool_use', id=q, name='mcp__engine__code_context', input=dict(query=q))
                     for q in ['start', 'more']]
            return [dict(type='assistant', message=dict(content=calls)),
                    dict(type='user', message=dict(content=[
                        dict(type='tool_result', tool_use_id=q, content=t)
                        for q, t in zip(['more', 'start'], texts)])),
                    dict(type='result', result='answer')]

        save('wire.jsonl', [request(1, 'start'), request(2, 'more'), response(2, 'second'), response(1, 'first')])
        save('events.jsonl', events(['second', 'first']))
        calls, errors, answer = messages(self.root, 'start', 'ctx')
        self.assertEqual(([r['text'] for r in calls], errors, answer), (['first', 'second'], 0, 'answer'))
        self.assertEqual([r['prior_pending'] for r in calls], [False, True])
        with self.assertRaisesRegex(ValueError, 'First query'):
            messages(self.root, 'changed', 'ctx')
        save('events.jsonl', events(['first', 'second']))
        with self.assertRaisesRegex(ValueError, 'Agent-visible'):
            messages(self.root, 'changed', 'ctx')
        save('events.jsonl', events(['second', 'first']))
        for trace, issue in [
            ([request(1, 'start'), request(1, 'more')], 'duplicate request'),
            ([request(1, 'start'), response(1, 'first'), response(1, 'first')], 'Bad response'),
            ([request(1, 'start')], 'Incomplete wire'),
        ]:
            save('wire.jsonl', trace)
            with self.assertRaisesRegex(ValueError, issue):
                messages(self.root, 'start', 'ctx')
        save('wire.jsonl', [request(1, 'start'), request(2, 'more'), response(2, 'second'), response(1, 'first')])
        for bad in [['first'], ['first', 'first'], ['second', 'preview'], ['first', 'second']]:
            save('events.jsonl', events(bad))
            with self.assertRaisesRegex(ValueError, 'Agent-visible'):
                messages(self.root, 'start', 'ctx')
        for key in ('more', 'unknown', None):
            stream = events(['second', 'first'])
            stream[1]['message']['content'][1]['tool_use_id'] = key
            save('events.jsonl', stream)
            with self.assertRaisesRegex(ValueError, 'agent result ID'):
                messages(self.root, 'start', 'ctx')
        stream = events(['blocked', 'first'])
        stream[1]['message']['content'][0]['is_error'] = True
        save('events.jsonl', stream)
        save('wire.jsonl', [request(1, 'start'), request(2, 'more'), response(1, 'first'),
                            [12, 'out', dict(id=2, result=dict(isError=True))]])
        calls, errors, _ = messages(self.root, 'start', 'ctx')
        self.assertEqual(([r['text'] for r in calls], errors), (['first'], 1))
        stream = events(['second', 'blocked'])
        stream[1]['message']['content'][1]['is_error'] = True
        save('events.jsonl', stream)
        save('wire.jsonl', [request(1, 'start'), request(2, 'more'),
                            [11, 'out', dict(id=1, result=dict(isError=True))], response(2, 'second')])
        with self.assertRaisesRegex(Unpaired, 'No successful verbatim first call'):
            messages(self.root, 'start', 'ctx')

    def test_refusal_is_unpaired_only_when_both_traces_have_no_calls(self):
        (self.root / 'wire.jsonl').write_text('')
        events = self.root / 'events.jsonl'
        result = json.dumps(dict(type='result', result='declined'))
        events.write_text(result)
        with self.assertRaisesRegex(Unpaired, 'no_tool_calls'):
            messages(self.root, 'start', 'ctx')
        call = dict(type='tool_use', id='a', name='mcp__engine__code_context', input=dict(query='start'))
        events.write_text(json.dumps(dict(type='assistant', message=dict(content=[call]))) + '\n' + result)
        with self.assertRaisesRegex(ValueError, 'Incomplete wire') as error:
            messages(self.root, 'start', 'ctx')
        self.assertNotIsInstance(error.exception, Unpaired)

    def test_only_interrupted_last_events_are_unfinished(self):
        events = self.root / 'events.jsonl'
        start = '{"type":"system"}\n'
        partial = '{"type":"res'
        for tail in ('', partial, '{"type":'):
            events.write_text(start + tail)
            with self.assertRaisesRegex(Unpaired, 'unfinished'):
                attempt(self.root, {}, self.root, 'ctx', CharacterEncoding)
        for bad in ('\n', partial + '\n', partial + '\n' + start, 'broken', '{"type":"result"}\n' + partial):
            events.write_text(start + bad)
            with self.assertRaises(json.JSONDecodeError):
                attempt(self.root, {}, self.root, 'ctx', CharacterEncoding)

    def test_followups_count_only_new_evidence_until_complete(self):
        from check_context_sessions import audit
        for name in ('events.jsonl', 'wire.jsonl'):
            (self.root / name).write_text('')
        calls = [dict(query=q, ms=1, structured=False, prior_pending=i == 1,
                      text='Path: a.py\n' + line + '\n')
                 for i, (q, line) in enumerate([('start', '1\tone'), ('again', '1\tone'),
                                                ('more', '2\t  two'), ('extra', '4\tthree')])]
        case = dict(id='sample', query='start', anchors='a.py:1 a.py:2')
        with patch('check_context_sessions.messages', return_value=(calls, 0, 'done')):
            summary, rows = audit(self.root, case, self.root, 'aug', CharacterEncoding)
        self.assertEqual([r['missing_before'] for r in rows], [2, 1, 1, 0])
        self.assertEqual([r['new'] for r in rows], [1, 0, 1, 0])
        self.assertEqual((summary['open_followups'], summary['adding_followups'],
                          summary['overlapping_followups']), (2, 1, 1))
        self.assertEqual((summary['first'], summary['union']), ('10', '11'))

    def test_claim_checks_separate_answer_quotes_and_source_delivery(self):
        from check_context_sessions import run
        from benchmark_context_mcp import read_rows, write_rows
        checkout = self.root / 'demo' / 'repo'
        checkout.mkdir(parents=True)
        (checkout / 'a.py').write_bytes((self.root / 'a.py').read_bytes())
        (checkout / 'b.py').write_text('call\n')
        cases = self.root / 'cases.tsv'
        write_rows(cases, [dict(id='case', query='start', project='demo', sha='rev', anchors='a.py:1')])
        folder = self.root / 'logs'
        for side in ('ctx', 'aug'):
            (folder / f'case-{side}').mkdir(parents=True)
            for name in ('events.jsonl', 'wire.jsonl'):
                (folder / f'case-{side}' / name).write_text('')
        answer = 'First line\n\n这里是原答中的引文。\n'
        digest = hashlib.sha256(answer.encode()).hexdigest()
        private = self.root / 'review.jsonl'
        item = dict(answer_sha256=digest, quotes=[dict(line=3, text='原答中的引文')])
        groups = [dict(id='case', group='both', anchors='a.py:1 a.py:2', ctx=item, aug=item),
                  dict(id='case', group='across', anchors='a.py:2 b.py:1'),
                  dict(id='case', group='absent', anchors='a.py:4')]
        page = dict(literal_only=False, semantic=False, offline=False, stale=[], truncated=True,
                    targets=[dict(path='a.py', start=1, end=2, snippet='one\n  two')],
                    related_definitions=[], relevant_tests=[])
        other = dict(page, targets=[dict(path='b.py', start=1, end=1, snippet='call')])

        def recorded(path, query, arm):
            texts = ([json.dumps(page), json.dumps(other)] if arm == 'ctx' else
                     ['Path: a.py\n1\tone\n...\n2\t  two\n4\tth', 'Path: b.py\n1\tcall\n'])
            calls = [dict(query=q, text=t, ms=1, structured=False, prior_pending=False)
                     for t, q in zip(texts, ['start', 'more'])]
            return calls, 0, answer

        def review(specs, directory):
            private.write_text(''.join(json.dumps(g) + '\n' for g in specs))
            run(cases, self.root, folder, self.root / directory, claims=private)

        with patch('check_context_sessions.verify_project'), \
                patch('check_context_sessions.tiktoken.get_encoding', return_value=CharacterEncoding), \
                patch('check_context_sessions.messages', side_effect=recorded):
            review(groups, 'checked')
            result = self.root / 'checked'
            rows = {(r['arm'], r['group']): r for r in read_rows(result / 'claim-evidence.tsv')}
            self.assertEqual(len(rows), 6)
            self.assertEqual(rows['ctx', 'both']['same_range'], '1')
            self.assertEqual(rows['aug', 'both']['same_range'], '0')
            for side in ('ctx', 'aug'):
                self.assertEqual(rows[side, 'both']['verified_quotes'], '1')
                self.assertEqual(rows[side, 'both']['same_call'], '1')
                self.assertEqual(rows[side, 'across']['first_by_anchor'], '1,2')
                self.assertEqual(rows[side, 'across']['first_complete'], '2')
                self.assertEqual(rows[side, 'across']['same_call'], '0')
                self.assertEqual(rows[side, 'absent']['files'], '1')
                self.assertEqual(rows[side, 'absent']['first_complete'], '0')
            self.assertEqual([r['union'] for r in read_rows(result / 'sessions.tsv')], ['1', '1'])
            for path in result.iterdir():
                self.assertNotIn('引文', path.read_text())
            for spec, error in [(dict(item, answer_sha256='0' * 64), 'different answer'),
                                (dict(item, quotes=[dict(line=1, text='引文')]), 'not on answer line'),
                                (dict(item, quotes=[dict(line=4, text='引文')]), 'not on answer line'),
                                (dict(item, quotes=[dict(line=True, text='First')]), 'Invalid answer excerpt'),
                                (dict(item, quotes=[dict(line=1, text=' ')]), 'Invalid answer excerpt')]:
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    review([dict(groups[0], ctx=spec)], 'invalid')
            for specs, error in [([], 'Empty claims'), ([groups[0]] * 2, 'Duplicate claim'),
                                 ([dict(groups[0], id='other')], 'Invalid claim'),
                                 ([dict(groups[0], anchors='../a.py:1')], 'Invalid source path')]:
                with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                    review(specs, 'invalid')
            self.assertFalse((self.root / 'invalid').exists())

    def test_incomplete_trials_are_explicit_and_never_enter_paired_scores(self):
        from check_context_sessions import run
        from benchmark_context_mcp import read_rows, write_rows
        runs = self.root / 'logs'
        runs.mkdir()
        cases = self.root / 'input.tsv'
        rows = [dict(id=k, query='original', project='demo', sha='rev', anchors='a.py:1')
                for k in ['first', 'second', 'third']]
        write_rows(cases, rows)
        for k in ('first-ctx', 'first-aug', 'second-ctx', 'second-aug', 'third-ctx'):
            folder = runs / k
            folder.mkdir()
            (folder / 'events.jsonl').write_text(json.dumps(dict(type='result', is_error=k == 'second-aug')))
            (folder / 'wire.jsonl').write_text('')

        def checked(folder, case, root, arm, encoder):
            from check_context_sessions import Unpaired
            if folder.name == 'third-ctx':
                raise Unpaired('First query changed')
            row = dict(id=case['id'], arm=arm)
            return row, [dict(row, call=1, query=case['query'])]

        out = self.root / 'scores'
        with patch('check_context_sessions.verify_project'), patch('check_context_sessions.anchors'), \
                patch('check_context_sessions.tiktoken.get_encoding', return_value=CharacterEncoding), \
                patch('check_context_sessions.audit', side_effect=checked) as check:
            run(cases, self.root, runs, out, allow_unpaired=True)
            self.assertEqual([x['id'] for x in read_rows(out / 'sessions.tsv')], ['first', 'first'])
            self.assertEqual([x['id'] for x in read_rows(out / 'unpaired-calls.tsv')], ['second'])
            self.assertFalse((out / 'paired-cases.tsv').exists())
            for path in out.iterdir():
                self.assertNotIn('original', path.read_text())
            self.assertEqual([x['status'] for x in read_rows(out / 'attempts.tsv')],
                             ['valid', 'valid', 'valid', 'agent_error', 'First query changed', 'missing_events'])
            self.assertFalse((out / 'replay.tsv').exists())
            for name in ('calls.tsv', 'unpaired-calls.tsv'):
                self.assertNotIn('query', read_rows(out / name)[0])
            export = self.root / 'export'
            run(cases, self.root, runs, export, allow_unpaired=True, export_replay=True)
            self.assertEqual(read_rows(export / 'paired-cases.tsv'), rows[:1])
            routes = plan(read_rows(export / 'paired-cases.tsv'), read_rows(export / 'replay.tsv'))
            self.assertEqual(routes, {('first', arm): ['original'] for arm in ('direct', 'ctx', 'aug')})
            private = self.root / 'claims.jsonl'
            private.write_text(json.dumps(dict(id='second', group='unpaired', anchors='a.py:1')))
            excluded = self.root / 'excluded'
            with patch('check_context_sessions.check_claims') as review:
                run(cases, self.root, runs, excluded, allow_unpaired=True, claims=private)
                review.assert_not_called()
                self.assertFalse((excluded / 'claim-evidence.tsv').exists())
                self.assertFalse((excluded / 'paired-cases.tsv').exists())
            check.side_effect = ValueError('crossed responses')
            with self.assertRaisesRegex(ValueError, 'crossed responses'):
                run(cases, self.root, runs, self.root / 'invalid', allow_unpaired=True)
            check.side_effect = checked
            with self.assertRaisesRegex(ValueError, 'First query changed'):
                run(cases, self.root, runs, self.root / 'strict')
            empty = self.root / 'empty'
            with self.assertRaisesRegex(ValueError, 'No valid pairs'):
                run(cases, self.root, self.root / 'absent', empty, allow_unpaired=True)
            self.assertEqual(len(read_rows(empty / 'attempts.tsv')), 6)
            self.assertFalse((empty / 'sessions.tsv').exists())

    def test_unpaired_mode_rejects_empty_queries_and_indirect_trace_paths(self):
        from check_context_sessions import run
        from benchmark_context_mcp import write_rows
        row = dict(id='case', query='original', project='demo', sha='rev', anchors='a.py:1')
        logs = self.root / 'logs'
        folder = logs / 'case-ctx'
        folder.mkdir(parents=True)
        (folder / 'wire.jsonl').symlink_to(self.root / 'a.py')
        out = self.root / 'scores'
        with patch('check_context_sessions.verify_project'), patch('check_context_sessions.anchors'), \
                patch('check_context_sessions.tiktoken.get_encoding', return_value=CharacterEncoding):
            for i, (bad, issue) in enumerate([
                    (dict(row, query=' '), 'Invalid session case'),
                    (dict(row, id='../case'), 'Invalid session case'),
                    (dict(row, project='.'), 'Invalid project'),
                    (row, 'Trace escapes')]):
                cases = self.root / f'cases{i}.tsv'
                write_rows(cases, [bad])
                with self.assertRaisesRegex(ValueError, issue):
                    run(cases, self.root, logs, out, allow_unpaired=True)
                self.assertFalse(out.exists())

    def test_ignored_files_and_wrong_revision_block_indexing(self):
        def git(*args):
            return subprocess.check_output(['git', '-C', self.root, *args], text=True).strip()
        git('init', '-q')
        (self.root / '.gitignore').write_text('ignored\n')
        git('add', '.')
        git('-c', 'user.name=test', '-c', 'user.email=test@example.com', '-c', 'commit.gpgsign=false',
            'commit', '-qm', 'fixture')
        sha = git('rev-parse', 'HEAD')
        verify_project(self.root, sha)
        with self.assertRaisesRegex(ValueError, 'Wrong checkout'):
            verify_project(self.root, 'wrong')
        (self.root / 'ignored').write_text('local')
        with self.assertRaisesRegex(ValueError, 'ignored files'):
            verify_project(self.root, sha)


if __name__ == '__main__':
    unittest.main()
