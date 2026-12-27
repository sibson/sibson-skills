#!/usr/bin/env python3
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time

import alternatives
from alternatives import claude, git
from pr_routes import Refusal, from_mcp, from_shell, option, request

CONFIG = '.claude/pr-gate.json'
DEFAULTS = dict(simplify=True, review=True, alternative_min_lines=10, exempt=[], review_guide=None)
DOCS = ['**/*.md', '**/*.markdown', '**/*.rst', '**/*.adoc', '**/*.org', '**/*.lock', '**/*-lock.json',
        '**/*-lock.yaml']
TESTS = ['**/test/**', '**/tests/**', '**/test_*', '**/*_test.*', '**/*.test.*', '**/*.spec.*']
REVIEWER = 'sibson-skills:pr-reviewer'
TIME_LIMIT = 45
DAY = 24 * 60 * 60

BUILD = '''This pull request adds %(added)d source lines, and no alternative to its design has been built. That comes before /simplify.

1. Commit your work.
2. From %(cwd)s, run this in the background, because it can take 15 minutes. In a separate copy, a session on your own model builds the change again without the main part that yours adds, then compares the two:

    python3 %(script)s build %(start)s %(end)s %(branch)s %(model)s

3. Compare them yourself; the builder tends to prefer its own. Show the user the alternative only if one version has something structural that the other does without: duplicated logic, extra state, or our own version of something a library or this repository already has. Fewer lines is not enough.
4. If it is worth showing, give the core of each side by side as code, the differences in behaviour and your recommendation, then ask which to keep and wait for the answer. If they want the alternative or parts of it, bring that over in a commit of its own. If it is not worth showing, tell the user in one line why you dropped it, with the git diff command that shows it.
5. Record the outcome. original, alternative or mix is what the user chose; dropped means you did not show it; skipped means there is no design to compare, such as generated or moved code, or the build cannot run here, and you tell the user which:

    python3 %(script)s decide %(branch)s original|alternative|mix|dropped|skipped 'REASON'

Then re-run this. It will ask for /simplify next.'''

SIMPLIFY = '''This pull request changes code that /simplify has not been over.%(stale)s

1. Commit your work. From %(cwd)s (if you are elsewhere, cd there first in a call of its own), invoke the simplify skill with the Skill tool on this change: git diff %(start)s %(end)s

   Or, where claude -p works, have two cheaper Haiku sessions do it, the second checking the first. Run this from %(cwd)s in the background and do not touch the checkout meanwhile:

    python3 %(gate)s run %(start)s %(end)s

2. Read every edit yourself, with git status and git diff. Undo any that changes behaviour, drops or weakens a test, slows a hot path, breaks a rule in CLAUDE.md or reverses a deliberate choice.
3. Run the project's lint, type checks and tests, and commit what is left as a commit of its own.
4. Write what it changed, what you undid and why to a file outside the repository, then run, from %(cwd)s:

    python3 %(gate)s done SUMMARY%(options)s

Then re-run this, and tell the user in a line or two what it changed and what you undid.'''

REVIEW = '''This pull request changes code that no independent reviewer has passed.%(stale)s

1. Commit your work, then start the %(reviewer)s agent with the Agent tool. Give it the folder %(cwd)s, the range %(range)s, and what the change is required to do. Do not give it your view that the change works.%(guide)s
2. Fix the real problems it finds and commit. If you think a finding is wrong, start it again with your evidence.
3. The plugin records its verdict when it finishes. A later change to code needs a new pass over the new commits.

Then re-run this, and tell the user in a line or two what the review found.'''


class GitFailed(Exception):
    pass


def must(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, timeout=30, env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
    if done.returncode:
        raise GitFailed('git %s failed: %s' % (args[0], done.stderr.decode(errors='replace').strip()))
    return done.stdout


def in_repo(cwd):
    return bool(cwd and os.path.isdir(cwd) and git(cwd, 'rev-parse', '--absolute-git-dir'))


def resolve(cwd, name):
    return git(cwd, 'rev-parse', '--verify', '--quiet', name + '^{commit}')


def remotes(cwd):
    found = re.findall(r'^(\S+)\t(\S+) \(fetch\)', must(cwd, 'remote', '-v').decode(), re.M)
    return {name: re.sub(r'(\.git)?/*$', '', url).lower().replace(':', '/').split('/')[-2:] for name, url in found}


def remote_for(cwd, repo, exact):
    found = remotes(cwd)
    if not repo:
        return 'upstream' if 'upstream' in found else 'origin'
    wanted = repo.lower().split('/')
    for size in (2,) if exact else (2, 1):
        for name, remote in found.items():
            if remote[-size:] == wanted[-size:]:
                return name
    raise Refusal('PR gate: %s is not a checkout of %s, so the change cannot be checked. cd into its checkout, in a call of its own, '
                  'and try again.' % (cwd, repo))


def remote_tip(cwd, remote, ref, missing):
    line = must(cwd, 'ls-remote', remote, ref).decode()
    if not line:
        raise Refusal('PR gate: %s' % missing)
    tip = resolve(cwd, line.split('\t')[0])
    if not tip:
        raise Refusal('PR gate: %s on %s has commits that are not here. Fetch them first: git fetch %s %s' % (ref, remote, remote, ref))
    return tip


def pushed_tip(cwd, remote, head):
    owner, _, branch = head.rpartition(':')
    if owner:
        remote = next((name for name, r in remotes(cwd).items() if r[0] == owner.lower()), None)
        if not remote:
            raise Refusal('PR gate: no git remote here belongs to %s, so %s cannot be checked. Add one and fetch it.' % (owner, head))
    return remote_tip(cwd, remote, 'refs/heads/' + branch, '%s is not on %s yet. Push it first.' % (branch, remote))


def parse_config(text, where):
    try:
        given = json.loads(text)
    except ValueError as error:
        raise Refusal('PR gate: %s %s is not valid JSON: %s' % (CONFIG, where, error))
    checks = dict(
        simplify=lambda v: isinstance(v, bool), review=lambda v: isinstance(v, bool),
        alternative_min_lines=lambda v: v is None or type(v) is int and v > 0,
        exempt=lambda v: isinstance(v, list) and all(isinstance(p, str) and p for p in v),
        review_guide=lambda v: v is None or isinstance(v, str) and v)
    if not isinstance(given, dict):
        raise Refusal('PR gate: %s %s must hold a JSON object.' % (CONFIG, where))
    for key, value in given.items():
        if key not in checks:
            raise Refusal('PR gate: %s %s has an unknown setting, %s. It knows %s.' % (CONFIG, where, key, ', '.join(checks)))
        if not checks[key](value):
            raise Refusal('PR gate: %s %s has a bad value for %s: %s' % (CONFIG, where, key, json.dumps(value)))
    return dict(DEFAULTS, **given)


def config_at(cwd, ref, where):
    if not must(cwd, 'ls-tree', '--full-tree', ref, CONFIG):
        return dict(DEFAULTS)
    return parse_config(must(cwd, 'show', '%s:%s' % (ref, CONFIG)).decode(errors='replace'), where)


def load_config(cwd, base, end):
    config_at(cwd, end, 'on this branch')
    try:
        return config_at(cwd, base, 'on the base branch')
    except Refusal:
        return dict(DEFAULTS)


def excluded(patterns):
    return [':(top)'] + [':(top,exclude,glob,icase)' + p for p in patterns]


def fingerprint(cwd, start, end, code):
    diff = must(cwd, 'diff', '--binary', '--no-ext-diff', '--no-textconv', '--no-color', start, end, '--', *code)
    lines = [re.sub(rb'^@@ .*', b'@@', line) for line in diff.split(b'\n') if not line.startswith(b'index ')]
    return hashlib.sha256(b'\n'.join(lines)).hexdigest() if diff else ''


def base_of(cwd, repo, number):
    if not shutil.which('gh'):
        return None
    done = subprocess.run(['gh', 'api', 'repos/%s/pulls/%s' % (repo, number), '--jq', '.base.ref'], cwd=cwd, capture_output=True, text=True,
                          timeout=15)
    if done.returncode:
        raise Refusal('PR gate: cannot look up the base of pull request %s: %s' % (number, done.stderr.strip()))
    return done.stdout.strip()


def change(cwd, base, head, repo, number, pushed):
    if not in_repo(cwd):
        raise Refusal('PR gate: cannot tell which repository this pull request is for. cd to a plain path inside its checkout, in a call of its own.')
    remote = remote_for(cwd, repo, exact=number)
    current = git(cwd, 'branch', '--show-current')
    branch = (head or '').split(':')[-1] or current
    if number:
        end = remote_tip(cwd, remote, 'refs/pull/%s/head' % number, '%s has no pull request %s.' % (remote, number))
        named = must(cwd, 'for-each-ref', '--points-at', end, '--format=%(refname:short)', 'refs/heads').decode().split()
        branch = current if current in named else ''.join(named[:1])
        base = base or base_of(cwd, '/'.join(remotes(cwd).get(remote, [])), number)
    elif pushed:
        end = pushed_tip(cwd, remote, head or current)
    else:
        end = resolve(cwd, branch if head else 'HEAD')
    base = base or git(cwd, 'config', 'branch.%s.gh-merge-base' % branch)
    base = base or (git(cwd, 'symbolic-ref', '--short', 'refs/remotes/%s/HEAD' % remote) or remote + '/main').split('/', 1)[1]
    tip = resolve(cwd, 'refs/remotes/%s/%s' % (remote, base)) or resolve(cwd, base)
    start = tip and end and git(cwd, 'merge-base', tip, end)
    if not start:
        raise Refusal('PR gate: cannot compare %s with its base %s here. Fetch both, or name the base branch.' % (branch or 'HEAD', base))
    config = load_config(cwd, tip, end)
    code = excluded(DOCS + config['exempt'])
    counts = must(cwd, 'diff', '--numstat', start, end, '--', *excluded(DOCS + TESTS + config['exempt'])).decode(errors='replace')
    options = ''.join(' --%s %s' % (k, shlex.quote(v)) for k, v in (('base', base), ('head', head), ('repo', repo)) if v)
    return dict(cwd=cwd, tip=tip, start=start, end=end, config=config, code=code, options=options, branch=branch or end[:12],
                added=sum(int(n) for n in re.findall(r'^(\d+)\t', counts, re.M)), patch=fingerprint(cwd, start, end, code))


def load(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f]


def append(path, **fields):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a') as f:
        f.write(json.dumps(fields) + '\n')


def records_path(cwd):
    folder = must(cwd, 'rev-parse', '--git-common-dir').decode().strip()
    return os.path.join(os.path.realpath(os.path.join(cwd, folder)), 'pr-gate.jsonl')


def record(cwd, kind, **fields):
    append(records_path(cwd), kind=kind, time=time.strftime('%Y-%m-%d %H:%M'), **fields)


def same_change(c, start, end):
    if (start, end) == (c['start'], c['end']):
        return True
    known = resolve(c['cwd'], start) and resolve(c['cwd'], end)
    return bool(known) and fingerprint(c['cwd'], start, end, c['code']) == c['patch']


def passes(c, kind):
    latest = {}
    for i, e in enumerate(load(records_path(c['cwd']))):
        if e['kind'] == kind:
            latest[e['start'], e['end']] = i, e.get('verdict', 'pass')
    single = {span: i for span, (i, verdict) in latest.items() if verdict == 'pass'}
    joined, queue = dict(single), list(single)
    for start, middle in queue:
        for (after, end), i in single.items():
            if after == middle and (start, end) not in joined:
                joined[start, end] = max(joined[start, middle], i)
                queue.append((start, end))
    failed = max((i for span, (i, verdict) in latest.items() if verdict != 'pass' and (span[1] == c['end'] or same_change(c, *span))), default=-1)
    return sorted(joined.items(), key=lambda found: -found[1]), failed


def covered(c, kind):
    found, failed = passes(c, kind)
    for (start, end), i in found[:40]:
        if i > failed and same_change(c, start, end):
            return True
    return False


def earlier(c, kind):
    for (start, end), _ in passes(c, kind)[0]:
        if start == c['start'] and end != c['end'] and git(c['cwd'], 'merge-base', '--is-ancestor', end, c['end']) is not None:
            return end
    return None


def refusal(wanted, model):
    c = change(**wanted)
    config = c['config']
    if not wanted['pushed'] and not wanted['head'] and must(c['cwd'], 'status', '--porcelain', '--untracked-files=no', '--', *c['code']):
        return 'PR gate: there are uncommitted changes to code, which no check has seen. Commit or undo them, then re-run this.'
    if not c['patch']:
        return None
    minimum = config['alternative_min_lines']
    if minimum and c['added'] >= minimum and not alternatives.latest(c['cwd'], c['branch'], 'choice'):
        return BUILD % dict(added=c['added'], cwd=c['cwd'], script=shlex.quote(alternatives.__file__), start=c['start'][:12],
                            end=c['end'][:12], branch=shlex.quote(c['branch']), model=shlex.quote(model))
    if config['simplify'] and not covered(c, 'simplify'):
        before = earlier(c, 'simplify')
        return SIMPLIFY % dict(
            stale=' The recorded run stopped at %s: go over the new commits only.' % before[:12] if before else '',
            start=(before or c['start'])[:12], end=c['end'][:12], cwd=c['cwd'],
            gate=shlex.quote(os.path.abspath(__file__)), options=c['options'])
    if config['review'] and not covered(c, 'review'):
        before = earlier(c, 'review')
        stale = ' The last pass stopped at %s, so only the commits after it need a review.' % before[:12] if before else ''
        if passes(c, 'review')[1] >= 0:
            stale = ' The last review of it found problems that need fixing.'
        guide = config['review_guide']
        return REVIEW % dict(
            stale=stale, reviewer=REVIEWER, cwd=c['cwd'], range='%s..%s' % ((before or c['start'])[:12], c['end'][:12]),
            guide=" Tell it to follow this repository's guide too: git show %s:%s" % (c['tip'][:12], guide) if guide else '')
    return None


def before_tool(event):
    fields, cwd = event.get('tool_input') or {}, event.get('cwd') or os.getcwd()
    if event['tool_name'] == 'Bash':
        found = from_shell(fields.get('command') or '', cwd)
    else:
        found = from_mcp(event['tool_name'], fields, cwd)
    try:
        for wanted in found:
            reason = refusal(wanted, event.get('model') or 'opus')
            if reason:
                raise Refusal(reason)
    except Refusal as refused:
        return {'hookSpecificOutput': {
            'hookEventName': 'PreToolUse', 'permissionDecision': 'deny', 'permissionDecisionReason': str(refused)}}


def runs_path():
    return os.path.join(alternatives.config_dir(), 'pr-gate-runs.jsonl')


def note_run(cwd):
    append(runs_path(), id=time.time_ns(), cwd=os.path.realpath(cwd))


def top_level(cwd):
    return in_repo(cwd) and os.path.realpath(git(cwd, 'rev-parse', '--show-toplevel') or cwd)


def unrecorded_run(cwd):
    top = top_level(cwd)
    used = {e.get('run') for e in load(records_path(cwd))}
    for run in reversed(load(runs_path())):
        fresh = run['id'] not in used and time.time_ns() - run['id'] < DAY * 10 ** 9
        if fresh and (top_level(run['cwd']) or top.startswith(run['cwd'].rstrip('/') + '/') and top) == top:
            return run['id']
    return None


def skill_started(event):
    name = event.get('command_name') or (event.get('tool_input') or {}).get('skill') or ''
    if name.split(':')[-1] == 'simplify':
        note_run(event['cwd'])


def after_review(event):
    if event.get('agent_type') != REVIEWER:
        return None
    text = re.sub(r'[*`]', '', event.get('last_assistant_message') or '')
    ranges = re.findall(r'^REVIEWED (/.*) ([0-9a-f]{7,40})\.\.([0-9a-f]{7,40})\s*$', text, re.M)
    verdicts = re.findall(r'^VERDICT: (pass|fail)\s*$', text, re.M)
    problem = None
    if not ranges or not verdicts:
        problem = 'it did not end with the REVIEWED and VERDICT lines'
    else:
        cwd, start, end = ranges[-1]
        start, end = in_repo(cwd) and resolve(cwd, start), in_repo(cwd) and resolve(cwd, end)
        if not start or not end:
            problem = '%s does not have the commits it names' % cwd
    if problem:
        if not event.get('stop_hook_active'):
            return {'decision': 'block', 'reason': 'The PR gate cannot record this review: %s. Give your full report again, ending with:\n\n'
                    'REVIEWED /path/to/checkout START..END\nVERDICT: pass or fail' % problem}
        return {'systemMessage': 'PR gate: the review was not recorded, because %s.' % problem}
    record(cwd, 'review', start=start, end=end, verdict=verdicts[-1])
    return None


def hook():
    signal.alarm(TIME_LIMIT)
    event = json.load(sys.stdin)
    handlers = {'PreToolUse': before_tool, 'PostToolUse': skill_started, 'UserPromptExpansion': skill_started,
                'SubagentStop': after_review}
    answer = handlers[event['hook_event_name']](event)
    if answer:
        print(json.dumps(answer))


def run(start, end):
    cwd = os.getcwd()
    limits = ("Run the project's lint, type checks and unit tests. Skip functional tests and anything else that needs a server: they run "
              'after your edits are reviewed. Do not start or stop servers or containers: other sessions share them. Do not push. '
              'Leave your edits uncommitted.')
    if git(cwd, 'rev-parse', 'HEAD') != resolve(cwd, end):
        sys.exit('Check out %s first: the edits are made in this checkout' % end)
    if git(cwd, 'status', '--porcelain') != '':
        sys.exit('Commit or move your uncommitted and untracked files first, so that every edit left is from this run')
    first = claude(cwd, 'haiku', '/simplify the change: git diff %s %s. %s' % (start, end, limits), '--no-session-persistence')
    print('First pass:\n\n%s\n' % first['result'], flush=True)
    second = claude(
        cwd, 'haiku', '/simplify the change: git diff %s. An earlier cleanup pass left its edits uncommitted: git diff %s, and any '
        'untracked files. Check each of those edits against the code it replaced, and fix or undo any that is wrong or '
        'worse. Then clean up what it missed. %s Keep going until the tests pass and you have nothing left to fix.' % (
            start, end, limits), '--no-session-persistence')
    print('Second pass:\n\n%s' % second['result'])
    note_run(cwd)


def here(options):
    return request(os.getcwd(), *(option(options, name) for name in ('--base', '--head', '--repo')))


def done(summary, *options):
    with open(summary) as f:
        text = f.read()
    if not text.strip():
        sys.exit('%s is empty; say what /simplify changed' % summary)
    c = change(**here(options))
    run = unrecorded_run(c['cwd'])
    if not run:
        sys.exit('/simplify has not run in %s since the last run was recorded. cd there in a call of its own, then invoke the simplify '
                 'skill with the Skill tool.' % c['cwd'])
    record(c['cwd'], 'simplify', start=c['start'], end=c['end'], run=run, summary=text)
    print('simplify run recorded for %s..%s' % (c['start'][:12], c['end'][:12]))


def check(*options):
    print(refusal(here(options), 'opus') or 'Nothing is left to do before opening the pull request.')


if __name__ == '__main__':
    try:
        if len(sys.argv) == 1:
            hook()
        elif sys.argv[1] == 'check':
            check(*sys.argv[2:])
        elif sys.argv[1] == 'run' and len(sys.argv) == 4:
            run(*sys.argv[2:])
        elif sys.argv[1] == 'done' and len(sys.argv) > 2:
            done(*sys.argv[2:])
        else:
            sys.exit('usage: pr_gate.py check [OPTIONS] | run START END | done SUMMARY [OPTIONS]\noptions: --base BRANCH --head BRANCH --repo OWNER/REPO')
    except Refusal as refused:
        sys.exit(str(refused))
