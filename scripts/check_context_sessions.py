"""Audit recorded MCP wire traffic against the Agent CLI tool results and pinned source.

Read-only and offline. See docs/context-mcp-benchmark.md for the trace contract.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

import tiktoken

from benchmark_context_mcp import (GROUPS, anchors, aug_ranges, matches, memora_ranges, numbered_context,
                                   plan, read_rows, require, score, sha256, source_rows, union,
                                   verify_project, write_rows)


class Unpaired(ValueError):
    """An incomplete experiment, distinct from a corrupt or inconsistent trace."""


def trace_rows(path):
    with path.open(encoding='utf-8') as stream:
        yield from map(json.loads, stream)


def messages(folder, query, arm):
    """Join each trace by its own call IDs, then compare (query, outcome) pairs."""
    tool, arg = ('code.context', 'query') if arm == 'ctx' else ('codebase-retrieval', 'information_request')
    requests, replies, budgets = {}, {}, {}
    for stamp, direction, msg in trace_rows(folder / 'wire.jsonl'):
        key = msg.get('id')
        if direction == 'in' and msg.get('method') == 'tools/call':
            params = msg['params']
            require(key is not None and key not in requests and params['name'] == tool,
                    'Unexpected tool or duplicate request id')
            question = params['arguments'][arg]
            require(isinstance(question, str) and question.strip(), 'Empty tool query')
            requests[key] = stamp, question
            if arm == 'ctx':
                budgets[key] = params['arguments'].get('source_bytes')
        elif direction == 'out' and key in requests:
            require(key not in replies and stamp >= requests[key][0], 'Bad response id or time')
            replies[key] = stamp, msg
    require(requests.keys() == replies.keys(), 'Incomplete wire trace')
    agent, visible, last = {}, {}, None
    for event in trace_rows(folder / 'events.jsonl'):
        last = event
        if event['type'] not in ('user', 'assistant'):
            continue
        for block in event['message']['content']:
            if block['type'] == 'tool_use':
                require(block['name'].endswith('__' + tool.replace('.', '_')), 'Unexpected agent tool')
                key = block.get('id')
                require(key and key not in agent, 'Missing or duplicate agent tool ID')
                agent[key] = block['input'][arg]
            elif block['type'] == 'tool_result':
                key = block.get('tool_use_id')
                require(key in agent and key not in visible, 'Unknown or duplicate agent result ID')
                visible[key] = None if block.get('is_error') else block['content']
    require(last and last['type'] == 'result' and not last.get('is_error'), 'Agent did not finish')
    if not requests and not agent:
        raise Unpaired('no_tool_calls')
    require(requests, 'Incomplete wire trace')
    first = next(iter(requests.values()))[1]
    require(agent and next(iter(agent.values())) == first and
            Counter(agent.values()) == Counter(q for _, q in requests.values()),
            'Agent and MCP requests disagree')
    actual, expected = [], []
    last_success_end = None
    for key, (stamp, question) in requests.items():
        end, msg = replies[key]
        if 'error' in msg or msg['result'].get('isError'):
            expected.append((question, None))
            continue
        result = msg['result']
        blocks = result['content']
        require(len(blocks) == 1 and blocks[0]['type'] == 'text', 'Unexpected response shape')
        expected.append((question, blocks[0]['text']))
        # Submission order is stable even if replies arrive out of order.
        pending = last_success_end is not None and stamp < last_success_end
        last_success_end = end if last_success_end is None else max(last_success_end, end)
        actual.append(dict(query=question, source_bytes=budgets.get(key), prior_pending=pending,
                           ms=round((end - stamp) / 1e6, 2),
                           text=blocks[0]['text'], structured='structuredContent' in result))
    require(Counter((agent[k], text) for k, text in visible.items()) == Counter(expected),
            'Agent-visible query/result pairs differ from MCP')
    # A changed question is an experimental exclusion only if the tool and
    # client still agree. Never let it hide a corrupted or crossed response.
    if first != query:
        raise Unpaired('First query changed')
    if not actual or actual[0]['query'] != query:
        raise Unpaired('No successful verbatim first call')
    require(isinstance(last.get('result'), str) and last['result'].strip(), 'Missing final answer')
    return actual, len(requests) - len(actual), last['result']


def excerpts(text, arm, root, key, source_bytes=None):
    if arm == 'aug':
        return 'auggie', aug_ranges(text)
    try:
        header = json.loads(text.partition('\n')[0])
    except json.JSONDecodeError:  # Pretty-printed JSON can span several lines.
        header = json.loads(text)
    require(isinstance(header, dict), 'Invalid context header')
    numbered = not any(k in header for k in GROUPS.values())
    if numbered:
        require({'literal_only', 'semantic', 'offline', 'stale', 'truncated'} <= header.keys(),
                'Incomplete numbered context header')
    else:
        require(all(k in header for k in GROUPS.values()), 'Incomplete JSON context')
    ctx = numbered_context(text) if numbered else json.loads(text)
    return 'memora-numbered' if numbered else 'memora', memora_ranges(ctx, root, key, source_bytes)


def audit(folder, case, root, arm, encoder):
    refs = anchors(case, root)
    calls, errors, answer = messages(folder, case['query'], arm)
    seen, found, rows = set(), set(), []
    for i, call in enumerate(calls, 1):
        text = call['text']
        budget = call.get('source_bytes')
        engine, parts = excerpts(text, arm, root, case['id'], budget)
        info = score(engine, text, refs, root, case['id'], encoder, budget)
        coords = {(path, n) for path, n, _ in source_rows(parts)}
        hits = {j for j, b in enumerate(info['full']) if b == '1'}
        rows.append(dict(id=case['id'], arm=arm, engine=engine, call=i, ms=call['ms'],
                         source_bytes=budget,
                         query=call['query'], prior_pending=call['prior_pending'],
                         missing_before=len(refs) - len(found),
                         structured=call['structured'], new=len(hits - found),
                         repeat_lines=len(coords & seen), **info))
        seen.update(coords)
        found.update(hits)
    # Only count follow-ups while the submitted sequence still lacks evidence.
    open_calls = [r for r in rows[1:] if r['missing_before']]
    summary = dict(id=case['id'], arm=arm, calls=len(calls), errors=errors,
                   open_followups=len(open_calls), adding_followups=sum(r['new'] > 0 for r in open_calls),
                   overlapping_followups=sum(r['prior_pending'] for r in open_calls),
                   first=rows[0]['full'], union=union([r['full'] for r in rows]),
                   lines=sum(r['lines'] for r in rows), unique_lines=len(seen),
                   tokens=sum(r['tokens'] for r in rows), answer_tokens=len(encoder.encode_ordinary(answer)),
                   wire_sha256=sha256(folder / 'wire.jsonl'), events_sha256=sha256(folder / 'events.jsonl'),
                   answer_sha256=hashlib.sha256(answer.encode()).hexdigest())
    return summary, rows


def attempt(folder, case, root, arm, encoder):
    events = folder / 'events.jsonl'
    if not events.is_file():
        raise Unpaired('missing_events')
    # Some clients fail before opening an MCP connection. Inspect the terminal
    # event without copying error text (which can include private input).
    last = None
    with events.open(encoding='utf-8') as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except json.JSONDecodeError as error:
                # A writer can be interrupted mid-record. A terminated bad row
                # or any corruption after a result is still a trace error.
                incomplete = error.pos == len(line) or error.msg.startswith('Unterminated string')
                if incomplete and not line.endswith('\n') and not (last and last.get('type') == 'result'):
                    raise Unpaired('unfinished') from None
                raise
            require(not last or last.get('type') != 'result', 'Event after terminal result')
            last = event
    if not last or last.get('type') != 'result':
        raise Unpaired('unfinished')
    if last.get('is_error'):
        raise Unpaired('agent_error')
    if not (folder / 'wire.jsonl').is_file():
        raise Unpaired('missing_wire')
    return audit(folder, case, root, arm, encoder)


def read_claims(path, inputs):
    """Group source checks independently of the benchmark's original anchors."""
    by_case = defaultdict(dict)
    ids = {c['id'] for c in inputs}
    for spec in trace_rows(path):
        require(isinstance(spec, dict) and {'id', 'group', 'anchors'} <= spec.keys()
                and isinstance(spec['anchors'], str), 'Invalid claim record')
        key, group = spec['id'], spec['group']
        require(isinstance(key, str) and key in ids and isinstance(group, str) and re.fullmatch(r'[\w.-]+', group),
                'Invalid claim case or group')
        require(group not in by_case[key], 'Duplicate claim group')
        require(spec.keys() <= {'id', 'group', 'anchors', 'ctx', 'aug'}, 'Unexpected claim field')
        for arm in ('ctx', 'aug'):
            if arm in spec:
                item = spec[arm]
                require(isinstance(item, dict) and item.keys() == {'answer_sha256', 'quotes'} and
                        isinstance(item['answer_sha256'], str) and
                        re.fullmatch('[0-9a-f]{64}', item['answer_sha256']) and
                        isinstance(item['quotes'], list) and item['quotes'], 'Invalid answer reference')
                for quote in item['quotes']:
                    require(isinstance(quote, dict) and quote.keys() == {'line', 'text'} and
                            type(quote['line']) is int and
                            quote['line'] > 0 and isinstance(quote['text'], str) and quote['text'].strip(),
                            'Invalid answer excerpt')
        by_case[key][group] = spec
    require(by_case, 'Empty claims')
    return by_case


def check_claims(folder, case, root, summary, groups):
    """Verify excerpt provenance, not the truth or completeness of an answer."""
    arm = summary['arm']
    calls, _, answer = messages(folder, case['query'], arm)
    digest = hashlib.sha256(answer.encode()).hexdigest()
    require(digest == summary['answer_sha256'] and sha256(folder / 'wire.jsonl') == summary['wire_sha256']
            and sha256(folder / 'events.jsonl') == summary['events_sha256'], 'Session changed during review')
    lines = answer.splitlines()
    pages = [excerpts(c['text'], arm, root, case['id'], c.get('source_bytes'))[1] for c in calls]
    for group, (spec, refs) in groups.items():
        review = spec.get(arm)
        if review:
            require(review['answer_sha256'] == digest, 'Claim refers to a different answer')
            for quote in review['quotes']:
                n = quote['line']
                require(n <= len(lines) and quote['text'] in lines[n - 1], 'Claim excerpt not on answer line')
        first, paths = {}, set()
        one_call = one_range = 0
        for i, parts in enumerate(pages, 1):
            files, hits = matches(parts, refs)
            paths.update(files)
            for ref in hits:
                first.setdefault(ref, i)
            if len(hits) == len(refs):
                one_call = one_call or i
                if not one_range and any(len(matches([p], refs)[1]) == len(refs) for p in parts):
                    one_range = i
        yield dict(id=case['id'], group=group, arm=arm,
                   files=''.join(str(int(p in paths)) for p, _ in refs),
                   first_by_anchor=','.join(str(first.get(r, 0)) for r in refs),
                   first_complete=max(first.values()) if len(first) == len(refs) else 0,
                   same_call=one_call, same_range=one_range,
                   verified_quotes=len(review['quotes']) if review else 0, answer_sha256=digest)


def run(cases, checkouts, sessions, output, allow_unpaired=False, export_replay=False, claims=None):
    encoder = tiktoken.get_encoding('cl100k_base')
    visited, summaries, detail = set(), [], []
    attempts, single_calls, paired = [], [], []
    inputs = read_rows(cases)
    require(inputs and len({c['id'] for c in inputs}) == len(inputs), 'Empty or duplicate cases')
    for c in inputs:
        require(c['id'] and Path(c['id']).name == c['id'] and c['query'].strip(), 'Invalid session case')
        require(re.fullmatch(r'[\w.-]+', c['project']) and c['project'] not in ('.', '..'), 'Invalid project')
    specs = read_claims(claims, inputs) if claims else {}
    reviewed = []
    for case in inputs:
        root = (checkouts / case['project'] / 'repo').resolve()
        require(root.is_relative_to(checkouts.resolve()), 'Checkout escapes root')
        require(not output.resolve().is_relative_to(root), 'Output inside checkout')
        if (root, case['sha']) not in visited:
            verify_project(root, case['sha'])
            visited.add((root, case['sha']))
        # Invalid source anchors must fail even if both agents were unavailable.
        anchors(case, root)
        groups = {k: (v, anchors(v, root)) for k, v in specs.get(case['id'], {}).items()}
        completed = []
        for arm in ('ctx', 'aug'):
            folder = (sessions / f"{case['id']}-{arm}").resolve()
            require(folder.parent == sessions.resolve() and folder.name == f"{case['id']}-{arm}",
                    'Unexpected session directory')
            for name in ('wire.jsonl', 'events.jsonl'):
                require((folder / name).resolve().parent == folder, 'Trace escapes session directory')
            if not allow_unpaired:
                completed.append(audit(folder, case, root, arm, encoder))
                continue
            try:
                result = attempt(folder, case, root, arm, encoder)
            except Unpaired as error:
                status, calls = str(error), 0
            else:
                completed.append(result)
                status, calls = 'valid', len(result[1])
            row = dict(id=case['id'], arm=arm, status=status, audited_calls=calls)
            for name in ('wire', 'events'):
                path = folder / (name + '.jsonl')
                row[name + '_sha256'] = sha256(path) if path.is_file() else ''
            attempts.append(row)
        if len(completed) == 2:
            paired.append(case)
            for summary, rows in completed:
                summaries.append(summary)
                detail.extend(rows)
                if groups:
                    folder = sessions / f"{case['id']}-{summary['arm']}"
                    reviewed.extend(check_claims(folder, case, root, summary, groups))
        elif completed:
            single_calls.extend(completed[0][1])
    # Raw queries can contain private source. Publish them only by explicit
    # request and only for pairs verified on both sides.
    replay = []
    if export_replay and paired:
        replay = [{k: row[k] for k in ('id', 'arm', 'call', 'query')} for row in detail]
        plan(paired, replay)
    for rows in (detail, single_calls):
        for row in rows:
            row.pop('query', None)
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    if allow_unpaired:
        write_rows(output / 'attempts.tsv', attempts)
        if single_calls:
            write_rows(output / 'unpaired-calls.tsv', single_calls)
        print(f'{len(paired)}/{len(inputs)} complete pairs, {len(single_calls)} unpaired responses')
        require(paired, 'No valid pairs. See attempts.tsv')
        if export_replay:
            write_rows(output / 'paired-cases.tsv', paired)
    if replay:
        write_rows(output / 'replay.tsv', replay)
    if reviewed:
        write_rows(output / 'claim-evidence.tsv', reviewed)
    if claims:
        print(f'{len(reviewed) // 2}/{sum(map(len, specs.values()))} paired evidence groups, '
              f'{sum(r["verified_quotes"] for r in reviewed)} verified answer excerpts')
    write_rows(output / 'calls.tsv', detail)
    write_rows(output / 'sessions.tsv', summaries)
    print(f'{len(summaries)} sessions, {len(detail)} matching text responses')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('cases', 'checkouts', 'sessions', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--allow-unpaired', action='store_true',
                        help='Report incomplete or changed-first-query attempts separately from valid pairs')
    parser.add_argument('--export-replay', action='store_true',
                        help='Write private queries to replay.tsv and, with --allow-unpaired, paired-cases.tsv')
    parser.add_argument('--claims', type=Path,
                        help='Verify separate evidence groups and optional answer excerpts from private JSONL')
    run(**vars(parser.parse_args()))
