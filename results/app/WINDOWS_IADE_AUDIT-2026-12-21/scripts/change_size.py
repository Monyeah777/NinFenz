#!/usr/bin/env python3
"""R-01 change-size measurement: reproducible per-commit git numstat.

Definition of changed_lines (locked here so numbers are recomputable):
  changed_lines = additions + deletions over all files in the commit diff, taken
  from `git show --numstat --no-renames --diff-merges=first-parent`.
  Renames are counted as delete + add; binary entries are counted as files but
  contribute 0 lines because numstat reports '-' for them.

Default window: the newest --count commits on first-parent history from HEAD
(HEAD included). --limit defaults to 400 (the blueprint's ideal diff size).

Usage:
  python change_size.py [--count 10] [--limit 400] [--json] [--enforce]

Exit code: 0 for a report; with --enforce, 1 if any measured commit exceeds --limit.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def git(*args):
    p = subprocess.run(['git', *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, encoding='utf-8', errors='replace')
    if p.returncode != 0:
        raise RuntimeError('git ' + ' '.join(args) + ' failed: ' + p.stderr.strip())
    return p.stdout


def measure(sha):
    meta = git('show', '-s', '--format=%H%x1f%ad%x1f%an%x1f%s', '--date=short', sha).rstrip('\n').split('\x1f')
    full, date, author, subject = (meta + [''] * 4)[:4]
    numstat = git('show', '--numstat', '--format=', '--no-renames', '--diff-merges=first-parent', sha)
    added = deleted = binary = files = 0
    per_file = []
    for line in numstat.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        if len(parts) < 3:
            continue
        a, d, path = parts[0], parts[1], '\t'.join(parts[2:])
        files += 1
        if a == '-' or d == '-':
            binary += 1
            per_file.append({'path': path, 'added': 0, 'deleted': 0, 'binary': True})
            continue
        ai, di = int(a), int(d)
        added += ai
        deleted += di
        per_file.append({'path': path, 'added': ai, 'deleted': di, 'binary': False})
    per_file.sort(key=lambda f: f['added'] + f['deleted'], reverse=True)
    return {
        'sha': full, 'short': full[:9], 'date': date, 'author': author, 'subject': subject,
        'files': files, 'binary_files': binary, 'added': added, 'deleted': deleted,
        'changed_lines': added + deleted, 'top_files': per_file[:3],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description='R-01 commit change-size measurement (git numstat).')
    ap.add_argument('--count', type=int, default=10, help='number of first-parent commits from HEAD')
    ap.add_argument('--limit', type=int, default=400, help='ideal change-size limit in lines')
    ap.add_argument('--json', action='store_true', help='print JSON instead of a text table')
    ap.add_argument('--enforce', action='store_true', help='exit 1 if any commit exceeds --limit')
    args = ap.parse_args(argv)
    if args.count < 1:
        ap.error('--count must be >= 1')
    head = git('rev-parse', 'HEAD').strip()
    shas = git('rev-list', '--first-parent', '--max-count', str(args.count), 'HEAD').split()
    commits = [measure(s) for s in shas]
    for c in commits:
        c['exceeds_limit'] = c['changed_lines'] > args.limit
    sizes = [c['changed_lines'] for c in commits]
    result = {
        'schema': 'nf-r01-change-size/1',
        'head': head,
        'window': {'first_parent_from': 'HEAD', 'requested_count': args.count, 'measured_commits': len(commits)},
        'definition': 'additions + deletions from git show --numstat --no-renames --diff-merges=first-parent; binary lines = 0',
        'limit_lines': args.limit,
        'summary': {
            'commits': len(commits),
            'within_limit': sum(1 for c in commits if not c['exceeds_limit']),
            'exceeds_limit': sum(1 for c in commits if c['exceeds_limit']),
            'min': min(sizes) if sizes else None,
            'median': statistics.median(sizes) if sizes else None,
            'max': max(sizes) if sizes else None,
            'total_changed_lines': sum(sizes),
        },
        'commits': commits,
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print('R-01 change size vs ideal <= %d lines  (HEAD %s, last %d first-parent commits)' % (args.limit, head[:9], len(commits)))
        print('%-10s %-10s %5s %8s %8s %8s  %s' % ('commit', 'date', 'files', 'added', 'deleted', 'changed', 'verdict'))
        for c in commits:
            print('%-10s %-10s %5d %8d %8d %8d  %s' % (c['short'], c['date'], c['files'], c['added'], c['deleted'], c['changed_lines'], 'OVER' if c['exceeds_limit'] else 'within'))
        s = result['summary']
        print('summary: %d commits, %d within, %d over; min=%s median=%s max=%s total=%d' % (
            s['commits'], s['within_limit'], s['exceeds_limit'], s['min'], s['median'], s['max'], s['total_changed_lines']))
    if args.enforce and result['summary']['exceeds_limit'] > 0:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
