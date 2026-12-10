#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Cyberhunks: fail the build when our commits could break clients or a rollback.

Compares this branch with the upstream release it's built on (the newest fluxer-release@ tag below HEAD), looking
only at what our own commits changed:

1. The REST API. Upstream generates fluxer_api/src/api/openapi/openapi.json from the code. Run
   `pnpm openapi:generate` first, then this compares the fresh file with the one in the upstream release, using
   oasdiff. Removing or renaming an endpoint or field, changing a type, or adding a required parameter breaks older
   clients, such as the official Fluxer app.
2. The database layout in tools/dev/cassandra_target_schema.json. Removing a table, column, type or field, or changing
   a column's type or a primary key, breaks a rollback to the release before.
3. Parts with no description to compare (the gateway, the Postgres store, the protobuf messages). Any commit of ours
   that touches them needs a `Compat-reviewed: <why it's safe>` line in its message.

A breaking change found in 1 or 2 is allowed only when one of our commits carries a `Compat-break: <why, and what
happens to older clients>` line. See CYBERHUNKS.md.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

OPENAPI = 'fluxer_api/src/api/openapi/openapi.json'
CASSANDRA = 'tools/dev/cassandra_target_schema.json'
GUARDED = (
    'fluxer_gateway/',
    'packages/schema/proto/',
    'fluxer_api/pkgs/kv_client/src/PostgresKVSchema.ts',
    'fluxer_api/src/api/capture/cdc/CdcSchema.ts',
    'fluxer_svc/src/postgres.rs',
)
REVIEWED = 'Compat-reviewed:'
BREAK = 'Compat-break:'


def git(*args: str) -> str:
    return subprocess.run(['git', *args], check=True, capture_output=True, text=True).stdout


def base_tag() -> str:
    return git('describe', '--tags', '--abbrev=0', '--match', 'fluxer-release@*', 'HEAD').strip()


def trailer_lines(commit: str, key: str) -> list[str]:
    body = git('log', '-1', '--format=%B', commit)
    return [line.strip() for line in body.splitlines() if line.strip().startswith(key)]


def check_guarded(base: str, commits: list[str]) -> list[str]:
    problems = []
    for c in commits:
        touched = [p for p in git('diff-tree', '--no-commit-id', '--name-only', '-r', c).splitlines()
                   if p.startswith(GUARDED)]
        if touched and not trailer_lines(c, REVIEWED):
            subject = git('log', '-1', '--format=%h %s', c).strip()
            problems.append(f'{subject}\n    touches {", ".join(touched[:5])}{" ..." if len(touched) > 5 else ""}\n'
                            f'    but has no "{REVIEWED} <why older clients keep working>" line.')
    return problems


def check_api(base: str, generated: str) -> list[str]:
    old = git('show', f'{base}:{OPENAPI}')
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        f.write(old)
        old_path = f.name
    try:
        r = subprocess.run(['oasdiff', 'breaking', old_path, generated, '--fail-on', 'ERR', '--format', 'text'],
                           capture_output=True, text=True)
    finally:
        os.unlink(old_path)
    if r.returncode == 0:
        if r.stdout.strip():
            print('API: no breaking changes. Warnings, for information:\n' + r.stdout)
        return []
    return [f'API: breaking changes compared with {base}:\n{r.stdout.strip() or r.stderr.strip()}']


def _by_name(items: list[dict]) -> dict[str, dict]:
    return {i['name']: i for i in items}


def _columns(items: list[dict]) -> dict[str, str]:
    return {c['name']: c.get('type', '') for c in items}


def check_db(base: str) -> list[str]:
    old = json.loads(git('show', f'{base}:{CASSANDRA}'))
    new = json.loads(open(CASSANDRA, encoding='utf-8').read())
    problems = []
    old_t, new_t = _by_name(old.get('tables', [])), _by_name(new.get('tables', []))
    for name, t in old_t.items():
        if name not in new_t:
            problems.append(f'table {name} removed')
            continue
        n = new_t[name]
        if t.get('primary_key') != n.get('primary_key'):
            problems.append(f'table {name}: primary key changed from {t.get("primary_key")} to {n.get("primary_key")}')
        oc, nc = _columns(t.get('columns', [])), _columns(n.get('columns', []))
        for col, typ in oc.items():
            if col not in nc:
                problems.append(f'table {name}: column {col} removed')
            elif nc[col] != typ:
                problems.append(f'table {name}: column {col} changed from {typ} to {nc[col]}')
    old_u, new_u = _by_name(old.get('user_types', [])), _by_name(new.get('user_types', []))
    for name, u in old_u.items():
        if name not in new_u:
            problems.append(f'type {name} removed')
            continue
        of, nf = _columns(u.get('fields', [])), _columns(new_u[name].get('fields', []))
        for field, typ in of.items():
            if field not in nf:
                problems.append(f'type {name}: field {field} removed')
            elif nf[field] != typ:
                problems.append(f'type {name}: field {field} changed from {typ} to {nf[field]}')
    old_i = {json.dumps(i, sort_keys=True) for i in old.get('indexes', [])}
    new_i = {json.dumps(i, sort_keys=True) for i in new.get('indexes', [])}
    for i in sorted(old_i - new_i):
        problems.append(f'index removed: {i}')
    if problems:
        return [f'Database: breaking changes compared with {base}:\n' + '\n'.join(f'  - {p}' for p in problems)]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--generated', default=OPENAPI, help='the freshly generated openapi.json (default: %(default)s)')
    ap.add_argument('--skip-api', action='store_true', help='leave out the API comparison (no generated file)')
    args = ap.parse_args()

    base = base_tag()
    commits = git('rev-list', '--reverse', f'{base}..HEAD').split()
    print(f'Checking {len(commits)} Cyberhunks commit(s) on top of {base}.')

    guarded = check_guarded(base, commits)
    breaking = ([] if args.skip_api else check_api(base, args.generated)) + check_db(base)
    approvals = [line for c in commits for line in trailer_lines(c, BREAK)]

    for p in breaking:
        print('\n' + p)
    if breaking and approvals:
        print('\nAllowed by:\n' + '\n'.join(f'  {a}' for a in approvals))
    for p in guarded:
        print('\n' + p)

    failed = bool(guarded) or (bool(breaking) and not approvals)
    if failed:
        if breaking and not approvals:
            print(f'\nOlder clients, or a rollback, would break. Make the change additive (new endpoints, optional '
                  f'fields, new columns), or, if it really must break, add a "{BREAK} <why, and what happens to '
                  f'older clients>" line to the commit.')
        print('\nCompatibility check FAILED.')
        return 1
    print('\nCompatibility check passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
