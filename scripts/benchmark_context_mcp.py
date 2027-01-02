"""Measure exact source evidence from code.context and an opt-in Auggie MCP.

Input TSV columns: id, project, sha, query, anchors (space-separated path:line).
Each project is a clean Git root under CHECKOUTS/<project>/repo. Logs contain
source code. Keep OUTPUT private. No remote calls unless --auggie is specified.
"""

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import threading
import time

import tiktoken


CAP = 4096
GROUPS = {'target': 'targets', 'definition': 'related_definitions', 'test': 'relevant_tests'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_rows(path):
    with path.open(encoding='utf-8', newline='') as stream:
        return list(csv.DictReader(stream, delimiter='\t'))


def write_rows(path, rows):
    with path.open('x', encoding='utf-8', newline='') as stream:
        out = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter='\t', lineterminator='\n')
        out.writeheader()
        out.writerows(rows)


def verify_project(root, sha):
    git = ['git', '-C', root]
    head = subprocess.check_output([*git, 'rev-parse', 'HEAD'], text=True).strip()
    top = subprocess.check_output([*git, 'rev-parse', '--show-toplevel'], text=True).strip()
    require(head == sha and Path(top).resolve() == root, f'Wrong checkout at {root}')
    # A local MCP indexer can see ignored and untracked files too.
    status = subprocess.check_output([*git, 'status', '--porcelain', '--ignored',
                                      '--untracked-files=all', '--ignore-submodules=none'])
    require(not status, f'Uncommitted or ignored files in {root}')


@lru_cache(maxsize=64)
def source_lines(project, path):
    file = (project / path).resolve()
    require(file.is_relative_to(project), 'Excerpt path escapes the fixture')
    # Match Rust str::lines(). Unicode separators inside string literals
    # (e.g. U+0085) and standalone carriage returns are source characters.
    text = file.read_bytes().decode('utf-8').replace('\r\n', '\n')
    return text.removesuffix('\n').split('\n') if text else []


def check_excerpt(project, item, n):
    source = source_lines(project, item['path'])
    start, end = item['start'], item['end']
    lines = item['snippet'].replace('\r\n', '\n').split('\n')
    if lines[-1] == '' and len(lines) == end - start + 2:
        lines.pop()
    require(1 <= start <= end <= len(source) and len(lines) == end - start + 1,
            f'Case {n} returned invalid source coordinates')
    for i, line in enumerate(lines, start):
        require(line == source[i-1] or line == '[redacted]',
                f"Case {n} returned mismatched source at {item['path']}:{i}")
    return lines


def anchors(case, root):
    refs = {}
    for ref in case['anchors'].split():
        path, n = ref.rsplit(':', 1)
        n = int(n)
        require(not Path(path).is_absolute() and '..' not in Path(path).parts
                and (root / path).resolve().is_relative_to(root), 'Invalid source path')
        path = Path(path).as_posix()
        source = source_lines(root, path)
        require(0 < n <= len(source) and source[n-1].strip(), f'Invalid anchor {ref}')
        require((path, n) not in refs, f'Duplicate anchor {ref}')
        refs[path, n] = source[n-1].strip()
    require(refs, 'No anchors')
    return refs


def plan(cases, replay):
    """Keep the first call and every follow-up in order, sharing identical queries across routes."""
    questions = {c['id']: c['query'] for c in cases}
    require(len(questions) == len(cases) > 0 and all(questions) and all(questions.values()), 'Invalid cases')
    routes = {(key, 'direct'): [query] for key, query in questions.items()}
    for row in replay:
        key, route = row['id'], row['arm']
        require(key in questions and route and route != 'direct' and row['query'], 'Invalid replay row')
        queries = routes.setdefault((key, route), [])
        require(int(row['call']) == len(queries) + 1, 'Missing or unordered replay call')
        require(queries or row['query'] == questions[key], 'First call must be verbatim')
        queries.append(row['query'])
    for route in {r for _, r in routes}:
        require(all((k, route) in routes for k in questions), f'Incomplete route {route}')
    return routes


def mask(refs, found):
    return ''.join('1' if ref in found else '0' for ref in refs)


def aug_ranges(text):
    """Keep the original order, including repeated files and non-contiguous ranges."""
    parts = []
    path, part = None, None
    for line in text.split('\n'):
        if line.startswith('Path: '):
            path, part = line[6:].strip(), None
        elif path and (m := re.match(r'^\s*(\d+)\t(.*)$', line)):
            n = int(m[1])
            if part is None or n != part['start'] + len(part['lines']):
                part = dict(path=path, start=n, lines=[])
                parts.append(part)
            part['lines'].append(m[2])
        else:
            part = None
    return parts


def numbered_context(text):
    """Reconstruct a code.context page and reject missing or misnumbered source lines."""
    header, _, body = text.partition('\n')
    page = json.loads(header)
    page.update({k: [] for k in GROUPS.values()})
    path = None
    rows = iter(body.removesuffix('\n').split('\n') if body else [])
    for line in rows:
        if line.startswith('Path: '):
            path = json.loads(line[6:])
            continue
        m = re.fullmatch(r'\[(target|definition|test) #(\d+) (\d+)-(\d+)\](.*)', line)
        require(m and path, 'Missing path or invalid excerpt header')
        start, end = int(m[3]), int(m[4])
        require(0 < start <= end, 'Invalid excerpt range')
        name, rest = '', m[5].strip()
        if rest.startswith('"'):
            name, pos = json.JSONDecoder().raw_decode(rest)
            rest = rest[pos:].strip()
        require(not rest or rest.startswith('omitted_ranges='), 'Unexpected header value')
        gaps = json.loads(rest.removeprefix('omitted_ranges=')) if rest else []
        lines = []
        for n in range(start, end + 1):
            num, tab, content = next(rows, '').partition('\t')
            require(tab and num == str(n), 'Invalid numbered source coordinate')
            lines.append(content)
        page[GROUPS[m[1]]].append(dict(path=path, rank=int(m[2]), name=name, start=start,
                                       end=end, omitted_ranges=gaps, snippet='\n'.join(lines)))
    return page


def source_rows(parts):
    return [(p['path'], n, s) for p in parts for n, s in enumerate(p['lines'], p['start'])]


def matches(parts, refs):
    return ({p['path'] for p in parts},
            {(p, n) for p, n, s in source_rows(parts)
             if s != '[redacted]' and refs.get((p, n)) == s.strip()})


def score_aug(text, refs):
    """Only count numbered, complete source lines under their own Path header."""
    return matches(aug_ranges(text), refs)


def memora_ranges(ctx, root, key, source_bytes=None):
    budget = 8192 if source_bytes is None else source_bytes
    require(type(budget) is int and 1024 <= budget <= 24576, f'{key} invalid source budget')
    require(not any(ctx[k] for k in ('literal_only', 'semantic', 'offline', 'stale')),
            f'{key} did not use the current lexical index')
    parts = [e for group in GROUPS.values() for e in ctx[group]]
    require(len({e['path'] for e in ctx['targets']}) <= 4, f'{key} exceeds file budget')
    require(sum(len(e['snippet'].encode()) for e in parts) <= budget, f'{key} exceeds byte budget')
    for item in parts:
        require((root / item['path']).resolve().is_relative_to(root), 'Excerpt outside checkout')
        item['lines'] = check_excerpt(root, item, key)
    return parts


def score_memora(text, refs, root, key):
    return matches(memora_ranges(json.loads(text), root, key), refs)


def integrity(rows, root):
    """Detect partial lines in the original response, before any comparison cap."""
    mismatch = partial_last = redacted = 0
    checked = {}
    for i, (path, n, line) in enumerate(rows):
        if line == '[redacted]':
            redacted += 1
            continue
        if path not in checked:
            resolved = (root / path).resolve()
            if (Path(path).is_absolute() or '..' in Path(path).parts
                    or not resolved.is_relative_to(root) or not resolved.is_file()):
                checked[path] = []
            else:
                checked[path] = source_lines(root, path)
        source = checked[path]
        if not 1 <= n <= len(source):
            mismatch += 1
        elif line.strip() != source[n-1].strip():
            mismatch += 1
            if i == len(rows) - 1 and source[n-1].startswith(line):
                partial_last = 1
    return dict(mismatch=mismatch, partial_last=partial_last, redacted=redacted)


def structure(parts, root, encoder):
    rows = source_rows(parts)
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()
    source = '\n'.join(line for _, _, line in rows)
    return dict(files=len({p['path'] for p in parts}), ranges=len(parts),
                source_tokens=len(encoder.encode_ordinary(source)), **integrity(rows, root),
                short_ranges=sum(len(p['lines']) <= 3 for p in parts),
                named=sum(bool(p.get('name')) for p in parts),
                gaps=sum(len(p.get('omitted_ranges', [])) for p in parts),
                lines=len(rows), unique_lines=len({(p, n) for p, n, _ in rows}), source_sha256=digest)


def score(arm, text, refs, root, key, encoder, source_bytes=None):
    tokens = encoder.encode_ordinary(text)
    if arm in ('memora', 'memora-numbered'):
        if source_bytes is None:
            require(len(tokens) <= CAP, f'{key} exceeds token budget')
        ctx = json.loads(text) if arm == 'memora' else numbered_context(text)
        parts = memora_ranges(ctx, root, key, source_bytes)
        paths, full = matches(parts, refs)
        capped, prefix = full, text
    else:
        parts = aug_ranges(text)
        paths, full = matches(parts, refs)
        require(paths, f'{key} has no parseable Auggie paths')
        prefix = text
        if len(tokens) > CAP:
            # Never score the partial final line or charge it as visible evidence.
            prefix = encoder.decode(tokens[:CAP]).rpartition('\n')[0]
        capped = score_aug(prefix, refs)[1]
    return dict(paths=mask(refs, [r for r in refs if r[0] in paths]), full=mask(refs, full),
                capped=mask(refs, capped), tokens=len(tokens), capped_tokens=len(encoder.encode_ordinary(prefix)),
                sha256=hashlib.sha256(text.encode()).hexdigest(), **structure(parts, root, encoder))


@contextmanager
def server(command, root, env, err, tool, timeout, numbered=False):
    """One sequential stdio session per project, with bounded calls and teardown."""
    replies = Queue()
    with err.open('x', encoding='utf-8') as log, subprocess.Popen(
            command, cwd=root, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=log, text=True, encoding='utf-8') as proc:
        def read():
            try:
                for line in proc.stdout:
                    replies.put(line)
            finally:
                replies.put(None)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()

        def rpc(key, method, **params):
            request = dict(jsonrpc='2.0', method=method, params=params)
            if key is not None:
                request['id'] = key
            start = time.monotonic()
            print(json.dumps(request), file=proc.stdin, flush=True)
            while key is not None:
                try:
                    line = replies.get(timeout=max(0, timeout - (time.monotonic() - start)))
                except Empty:
                    raise TimeoutError(f'{tool} timed out at {key}') from None
                require(line, f'{tool} exited at {key}')
                reply = json.loads(line)
                if 'id' not in reply:
                    continue
                require(reply['id'] == key and 'result' in reply and not reply['result'].get('isError'),
                        f'{tool} RPC failed at {key}')
                return reply['result'], round((time.monotonic() - start) * 1000, 2)

        def retrieve(key, query):
            args = (dict(query=query) if tool == 'code.context'
                    else dict(information_request=query, directory_path=str(root)))
            if numbered:
                args['format'] = 'numbered'
            result, ms = rpc(key, 'tools/call', name=tool, arguments=args)
            blocks = result['content']
            require(len(blocks) == 1 and blocks[0]['type'] == 'text',
                    f'Unexpected {tool} content structure at {key}')
            text = blocks[0]['text']
            require(text, f'Empty {tool} result at {key}')
            return dict(query=query, text=text, ms=ms, structured='structuredContent' in result)

        try:
            rpc(1, 'initialize', protocolVersion='2025-06-18', capabilities={},
                clientInfo={'name': 'memora-comparison', 'version': '1'})
            rpc(None, 'notifications/initialized')
            tools, _ = rpc(2, 'tools/list')
            require(any(t['name'] == tool for t in tools['tools']), f'Missing tool {tool}')
            yield retrieve
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            reader.join(timeout=2)


def union(masks):
    return ''.join(max(bits) for bits in zip(*masks, strict=True))


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row['engine'], row['route'], row['id']].append(row)
    totals = defaultdict(lambda: dict(cases=0, anchors=0, calls=0, paths=0, full=0, capped=0,
                                     full_complete=0, capped_complete=0, tokens=0, capped_tokens=0))
    for (engine, route, _), calls in groups.items():
        group = totals[engine, route]
        group['cases'] += 1
        group['anchors'] += len(calls[0]['full'])
        group['calls'] += len(calls)
        for k in ('paths', 'full', 'capped'):
            bits = union([c[k] for c in calls])
            group[k] += bits.count('1')
            if k != 'paths':
                group[k + '_complete'] += int('0' not in bits)
        for k in ('tokens', 'capped_tokens'):
            group[k] += sum(c[k] for c in calls)
        for k in ('files', 'ranges', 'short_ranges', 'named', 'gaps', 'lines', 'unique_lines',
                  'source_tokens', 'partial_last', 'mismatch', 'redacted'):
            if k in calls[0]:
                group[k] = group.get(k, 0) + sum(c[k] for c in calls)
    return [dict(engine=e, route=r, **s) for (e, r), s in totals.items()]


def load_reference(folder, manifest):
    recorded = json.loads((folder / 'manifest.json').read_text())
    require(recorded['mode'] == 'live' and recorded['input'] == manifest['input'],
            'Expected a completed live run with identical inputs')
    calls = folder / 'calls.jsonl'
    require(sha256(calls) == recorded['calls_sha256'], 'Reference responses changed')
    with calls.open() as stream:
        return {(r['id'], r['query']): r for r in map(json.loads, stream) if r['engine'] == 'auggie'}


def run(args):
    require(args.timeout > 0, 'Timeout must be positive')
    cases = read_rows(args.cases)
    routes = plan(cases, read_rows(args.replay) if args.replay else [])
    projects = defaultdict(list)
    for case in cases:
        name = case['project']
        require(re.fullmatch(r'[\w.-]+', name) and name not in ('.', '..'), 'Invalid project')
        projects[name].append(case)
    roots, refs = {}, {}
    for name, subset in projects.items():
        root = (args.checkouts / name / 'repo').resolve()
        require(root.is_relative_to(args.checkouts.resolve()), 'Checkout escapes root')
        require(not args.output.resolve().is_relative_to(root), 'Output inside fixture')
        roots[name] = root
        verify_project(root, subset[0]['sha'])
        for c in subset:
            require(c['sha'] == subset[0]['sha'], f'Mixed revisions for {name}')
            refs[c['id']] = anchors(c, root)
    engines = ['memora']
    if args.compare_formats:
        engines.append('memora-numbered')
    if args.auggie or args.reference:
        engines.append('auggie')
    manifest = dict(started=datetime.now(timezone.utc).isoformat(), binary_sha256=sha256(args.binary),
                    engines=engines,
                    input=dict(cases=sha256(args.cases), replay=sha256(args.replay) if args.replay else None),
                    revisions={k: v[0]['sha'] for k, v in projects.items()},
                    mode='live' if args.auggie else 'frozen' if args.reference else 'local',
                    tokenizer='cl100k_base', cap=CAP, tiktoken=tiktoken.__version__)
    frozen = load_reference(args.reference, manifest) if args.reference else {}
    if args.reference:
        manifest['reference_sha256'] = sha256(args.reference / 'calls.jsonl')
    if args.auggie:
        manifest['auggie'] = subprocess.check_output([args.auggie.resolve(), '--version'], text=True, timeout=20).strip()
    output = args.output.resolve()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    env = {k: v for k, v in os.environ.items() if not k.startswith('MEMORA_')}
    encoder = tiktoken.get_encoding('cl100k_base')
    rows = []
    with (output / 'calls.jsonl').open('x', encoding='utf-8') as log:
        for name, subset in projects.items():
            root = roots[name]
            index = (args.checkouts if args.reuse_index else output).resolve() / name
            index.mkdir(exist_ok=True)
            db = index / 'index.db'
            for item in (db, index / 'home'):
                require(not any(item.resolve().is_relative_to(r) for r in roots.values()),
                        'Index or home inside checkout')
            base = [args.binary.resolve(), '--project', root, '--home', index / 'home', '--db', db]
            if args.reuse_index:
                require(db.is_file(), f'Missing index at {db}')
            else:
                subprocess.run([*base, 'code-index'], env=env, stdout=subprocess.DEVNULL, check=True, timeout=600)
            for engine in engines:
                cache = {}
                if engine == 'auggie' and args.reference:
                    cache = frozen
                else:
                    local = engine != 'auggie'
                    cmd = ([*base, 'mcp', '--code-only'] if local else
                           [args.auggie.resolve(), '--mcp', '--mcp-auto-workspace'])
                    err = output / f'{name}.{engine}.err'
                    tool = 'code.context' if local else 'codebase-retrieval'
                    verify_project(root, subset[0]['sha'])
                    with server(cmd, root, dict(env, MEMORA_CONTEXT_TRACE='1') if local else env,
                                err, tool, args.timeout, numbered=engine == 'memora-numbered') as retrieve:
                        if not local:
                            retrieve('warmup', subset[0]['query'])
                            end = time.monotonic() + args.timeout
                            while f'Workspace indexing complete: {root}' not in err.read_text(errors='replace'):
                                if time.monotonic() >= end:
                                    raise TimeoutError(f'No completed Auggie index for {name}')
                                time.sleep(.25)
                        for c in subset:
                            key = c['id']
                            for (qid, _), queries in routes.items():
                                if qid != key:
                                    continue
                                for query in queries:
                                    if (key, query) not in cache:
                                        record = retrieve(len(cache) + 3, query)
                                        cache[key, query] = dict(engine=engine, id=key, **record)
                                        print(json.dumps(cache[key, query], ensure_ascii=False), file=log, flush=True)
                    verify_project(root, subset[0]['sha'])
                for c in subset:
                    key = c['id']
                    for (qid, route), queries in routes.items():
                        if qid != key:
                            continue
                        seen = set()
                        for i, query in enumerate(queries, 1):
                            record = cache[key, query]
                            info = score(engine, record['text'], refs[key], root, key, encoder)
                            hit = {j for j, bit in enumerate(info['full']) if bit == '1'}
                            rows.append(dict(engine=engine, id=key, project=name, route=route, call=i,
                                             new=len(hit - seen), ms=record['ms'], **info))
                            seen.update(hit)
    manifest['calls_sha256'] = sha256(output / 'calls.jsonl')
    write_rows(output / 'scores.tsv', rows)
    summary = summarize(rows)
    write_rows(output / 'summary.tsv', summary)
    # Only a fully scored run can become a frozen reference.
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print((output / 'summary.tsv').read_text(), end='')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('binary', 'cases', 'checkouts', 'output'):
        parser.add_argument(field, type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--auggie', type=Path, help='opt in to cloud indexing and live calls using this executable')
    group.add_argument('--reference', type=Path, help='reuse a completed live output without calling Auggie')
    parser.add_argument('--compare-formats', action='store_true',
                        help='also call code.context with format=numbered and record ordered source fingerprints')
    parser.add_argument('--reuse-index', action='store_true', help='use CHECKOUTS/<project>/index.db and home')
    parser.add_argument('--replay', type=Path, help='TSV of frozen agent paths (id, arm, call, query)')
    parser.add_argument('--timeout', type=int, default=240)
    run(parser.parse_args())


if __name__ == '__main__':
    main()
