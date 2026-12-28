# Copyright 2024 BeardedGiant
# https://github.com/bearded-giant/gitlab-tools
# Licensed under Apache License 2.0

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .github_api import is_github_key

_REF = re.compile(r'[\w.-]+[#!]\d+')


def mr_ref(m):
    path = m.get('project_path') or ''
    return f"{path.rsplit('/', 1)[-1]}{'#' if is_github_key(path) else '!'}{m.get('iid')}"


def is_stale(m, days, now=None):
    if not m.get('created_at'):
        return False
    opened = datetime.fromisoformat(str(m['created_at']).replace('Z', '+00:00'))
    return ((now or datetime.now(timezone.utc)) - opened).total_seconds() >= days * 86400


def hold_reasons(m):
    detail = m.get('detailed_merge_status')
    if m.get('threads_resolvable') is not None:
        threads = m['threads_resolvable'] - (m.get('threads_resolved') or 0)
    else:
        # the gitlab list endpoint says that threads are open, not how many
        threads = 0 if m.get('blocking_discussions_resolved', True) else None
    changes = {'REQUESTED_CHANGES', 'CHANGES_REQUESTED'} & set((m.get('review_states') or {}).values())
    return [why for hit, why in (
        (m.get('draft'), 'draft'),
        (m.get('has_conflicts'), 'conflicts'),
        (m.get('head_pipeline_status') == 'failed' or detail == 'ci_must_pass', 'red checks'),
        (threads is None or threads > 0, 'open threads' if threads is None else f"{threads} thread{'s' * (threads > 1)}"),
        (changes or detail == 'requested_changes', 'changes requested'),
        (not changes and ((m.get('approvals_left') or 0) > 0 or detail == 'not_approved'), 'needs approval'),
    ) if hit]


def live_watches(folder):
    found = {}
    if not folder:
        return found
    for path in Path(folder).expanduser().glob('watch-*.json'):
        try:
            rec = json.loads(path.read_text(encoding='utf-8'))
            found[int(rec['pid'])] = rec
        except (OSError, ValueError, KeyError, TypeError):
            continue
    if not found:
        return {}
    out = subprocess.run(['ps', '-o', 'pid=,command=', '-p', ','.join(map(str, found))],
                         capture_output=True, text=True, timeout=5)
    live = {}
    for line in out.stdout.splitlines():
        pid, _, command = line.strip().partition(' ')
        rec = found.get(int(pid))
        # a killed watch leaves its file behind and its pid can belong to another program by now
        if rec and '--wait' in command:
            for ref in _REF.findall(str(rec.get('ref') or '')):
                live[ref] = rec
    return live


def start(settings, m):
    command = settings.get('command') or []
    if not command:
        raise RuntimeError('set watch.command in config.json')
    if not os.environ.get('TMUX'):
        raise RuntimeError('forgehand is not running inside tmux')
    fields = {'{url}': m.get('web_url') or '', '{branch}': m.get('source_branch') or '', '{ref}': mr_ref(m)}
    argv = []
    for part in command:
        argv.append(re.sub(r'\{(?:url|branch|ref)\}', lambda hit: fields[hit[0]], part))
    argv[0] = shutil.which(argv[0]) or argv[0]
    cwd = os.path.expanduser(settings.get('cwd') or '~')
    # several arguments after the options: tmux runs them directly, no shell reads the branch name
    out = subprocess.run(['tmux', 'new-window', '-d', '-n', mr_ref(m), '-c', cwd, '--', *argv],
                         capture_output=True, text=True, timeout=10)
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or f'tmux exited {out.returncode}')
