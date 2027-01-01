#!/usr/bin/env python3
import difflib
import functools
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys

import alternatives
from alternatives import append, claude, common_dir, git, load
from pr_routes import Refusal, from_mcp, from_shell, option, request

CONFIG = '.claude/pr-gate.json'
DEFAULTS = dict(simplify=True, review=True, alternative_min_lines=10, exempt=[], review_guide=None)
DOCS = ['**/*.md', '**/*.markdown', '**/*.rst', '**/*.adoc', '**/*.org', '**/*.lock', '**/*-lock.json',
        '**/*-lock.yaml']
TESTS = ['**/test/**', '**/tests/**', '**/test_*', '**/*_test.*', '**/*.test.*', '**/*.spec.*']
REVIEWER = 'sibson-skills:pr-reviewer'
BUILDER = 'sibson-skills:alternative-builder'
RUFF = 'ruff@0.17.8'
ENTRIES = re.compile(r'\s*(?:(?:"[^"]*"|\'[^\']*\'),?\s*)+')
TIME_LIMIT = 45
RECENT = 50

BUILD = '''This pull request adds %(added)d source lines, and no alternative to its design has been built. That comes before /simplify.

1. Commit your work.
2. From %(cwd)s, run this. It makes a separate copy to build in and prints a prompt:

    python3 %(script)s build %(start)s %(end)s %(branch)s %(model)s

   Start the %(builder)s agent with the Agent tool, in the background, on that prompt alone: do not describe your design or defend it. It builds the change again without the main part that yours adds, then compares the two. The plugin records the build when it finishes: git diff %(start)s refs/alternatives/%(branch)s

3. Compare them yourself; the builder tends to prefer its own. Show the user the alternative only if one version has something structural that the other does without: duplicated logic, extra state, or our own version of something a library or this repository already has. Fewer lines is not enough.
4. If it is worth showing, give the core of each side by side as code, the differences in behaviour and your recommendation, then ask which to keep and wait for the answer. If they want the alternative or parts of it, bring that over in a commit of its own. If it is not worth showing, tell the user in one line why you dropped it, with the git diff command that shows it.
5. Record the outcome. original, alternative or mix is what the user chose; dropped means you did not show it; skipped means there is no design to compare, such as generated or moved code, or the build cannot run here, and you tell the user which. Run this from %(cwd)s:

    python3 %(script)s decide %(branch)s %(end)s original|alternative|mix|dropped|skipped 'REASON'

Then re-run this. It will ask for /simplify next.'''

ELSEWHERE = '''PR gate: this would open %(end)s, which still needs checks and is not the commit checked out in %(cwd)s. If you have commits that are not pushed, push them. Otherwise cd to the checkout that has that commit, or check it out, in a call of its own. Then try again.'''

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
2. Fix the real problems among its blocking findings and commit. Do not fix its minor findings: list them for the user, because a change to code after a pass needs the checks again. If you think a blocking finding is wrong, start it again with your evidence.
3. The plugin records its verdict when it finishes. A later change to code needs a new pass over the new commits.

Then re-run this, and tell the user in a line or two what the review found.'''


def must(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, timeout=30, env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
    if done.returncode:
        raise RuntimeError('git %s failed: %s' % (args[0], done.stderr.decode(errors='replace').strip()))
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
    return (':(top)', *(':(top,exclude,glob,icase)' + p for p in patterns))


@functools.lru_cache(maxsize=None)
def fingerprint(cwd, start, end, code):
    diff = must(cwd, 'diff', '--binary', '--no-ext-diff', '--no-textconv', '--no-color', start, end, '--', *code)
    lines = [re.sub(rb'^@@ .*', b'@@', line) for line in diff.split(b'\n') if not line.startswith(b'index ')]
    return hashlib.sha256(b'\n'.join(lines)).hexdigest() if diff else ''


@functools.lru_cache(maxsize=None)
def ruff_fetched():
    try:
        return subprocess.run(['uvx', RUFF, '--version'], capture_output=True, timeout=15).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


@functools.lru_cache(maxsize=None)
def ruff_format(top, path, source):
    if not ruff_fetched():
        return None
    try:
        done = subprocess.run(['uvx', RUFF, 'format', '--stdin-filename', path, '-'], cwd=top, input=source, capture_output=True, timeout=15)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if done.returncode:
        return None
    return done.stdout


def fewer_exclusions(old, new):
    try:
        import tomllib
        texts = [old.decode(), new.decode()]
        configs = [tomllib.loads(text) for text in texts]
    except (ImportError, ValueError):
        return False
    for config in configs:
        config.get('tool', {}).get('ruff', {}).get('format', {}).pop('exclude', None)
    before, after = texts[0].splitlines(True), texts[1].splitlines(True)
    for tag, first, last, _, _ in difflib.SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        if tag == 'delete' and all(ENTRIES.fullmatch(line) for line in before[first:last]):
            continue
        return False
    return configs[0] == configs[1]


def format_only(top, path, old, new):
    if path.endswith(('.py', '.pyi')):
        return ruff_format(top, path, old) == new
    return os.path.basename(path) == 'pyproject.toml' and fewer_exclusions(old, new)


def only_formatting(c):
    top = top_level(c['cwd'])
    fields = must(top, 'diff', '--raw', '--no-renames', '--no-abbrev', '-z', c['start'], c['end'], '--', *c['code']).split(b'\0')[:-1]
    for meta, path in zip(fields[::2], fields[1::2]):
        old_mode, new_mode, old, new, status = meta.decode().lstrip(':').split()
        if status != 'M' or old_mode != new_mode or not old_mode.startswith('100'):
            return False
        if not format_only(top, os.fsdecode(path), *(must(top, 'cat-file', 'blob', blob) for blob in (old, new))):
            return False
    return True


def added_by_hand(c):
    top = top_level(c['cwd'])
    modified = must(top, 'diff', '--name-only', '--no-renames', '--diff-filter=M', '-z', c['start'], c['end']).split(b'\0')
    rows = must(top, 'diff', '--numstat', '--no-renames', '-z', c['start'], c['end'], '--', *excluded(DOCS + TESTS + c['config']['exempt']))
    total = 0
    for row in rows.split(b'\0')[:-1]:
        count, _, name = row.split(b'\t', 2)
        if count == b'-':
            continue
        count, path = int(count), os.fsdecode(name)
        if name in modified and path.endswith(('.py', '.pyi')):
            old, new = (must(top, 'cat-file', 'blob', '%s:%s' % (rev, path)) for rev in (c['start'], c['end']))
            formatted = ruff_format(top, path, old)
            if formatted is not None:
                ops = difflib.SequenceMatcher(None, formatted.splitlines(), new.splitlines(), autojunk=False).get_opcodes()
                count = min(count, sum(last - first for tag, _, _, first, last in ops if tag != 'equal'))
        total += count
    return total


def base_of(cwd, repo, number):
    if not shutil.which('gh'):
        return None
    done = subprocess.run(['gh', 'api', 'repos/%s/pulls/%s' % (repo, number), '--jq', '.base.ref'], cwd=cwd, capture_output=True, text=True,
                          timeout=15)
    if done.returncode:
        raise Refusal('PR gate: cannot look up the base of pull request %s: %s' % (number, done.stderr.strip()))
    return done.stdout.strip()


def change(cwd, base, head, repo, number):
    if not in_repo(cwd):
        raise Refusal('PR gate: cannot tell which repository this pull request is for. cd to a plain path inside its checkout, in a call of its own.')
    remote = remote_for(cwd, repo, exact=number)
    current = git(cwd, 'branch', '--show-current')
    here = resolve(cwd, 'HEAD')
    if number:
        end = remote_tip(cwd, remote, 'refs/pull/%s/head' % number, '%s has no pull request %s.' % (remote, number))
        base = base or base_of(cwd, '/'.join(remotes(cwd).get(remote, [])), number)
    elif head:
        end = pushed_tip(cwd, remote, head)
    else:
        end = here
    branch = (head or '').split(':')[-1] or (current if end == here else '')
    base = base or git(cwd, 'config', 'branch.%s.gh-merge-base' % branch)
    base = base or (git(cwd, 'symbolic-ref', '--short', 'refs/remotes/%s/HEAD' % remote) or remote + '/main').split('/', 1)[1]
    tip = resolve(cwd, 'refs/remotes/%s/%s' % (remote, base)) or resolve(cwd, base)
    start = tip and end and git(cwd, 'merge-base', tip, end)
    if not start:
        raise Refusal('PR gate: cannot compare %s with its base %s here. Fetch both, or name the base branch.' % (branch or 'HEAD', base))
    config = load_config(cwd, tip, end)
    code = excluded(DOCS + config['exempt'])
    counts = must(cwd, 'diff', '--numstat', start, end, '--', *excluded(DOCS + TESTS + config['exempt'])).decode(errors='replace')
    options = ''.join(' --%s %s' % (k, shlex.quote(v)) for k, v in (('base', base), ('repo', repo)) if v)
    return dict(cwd=cwd, tip=tip, start=start, end=end, config=config, code=code, options=options, branch=branch or end[:12],
                added=sum(int(n) for n in re.findall(r'^(\d+)\t', counts, re.M)), patch=fingerprint(cwd, start, end, code))


def records_path(cwd):
    return os.path.join(common_dir(cwd), 'pr-gate.jsonl')


def records(cwd, *kinds):
    return [e for e in reversed(load(records_path(cwd))) if e['kind'] in kinds]


def latest(cwd, kind):
    newest = {}
    for e in records(cwd, kind):
        newest.setdefault((e['start'], e['end']), e['verdict'])
    return newest


def passes(cwd, kind):
    return [span for span, verdict in latest(cwd, kind).items() if verdict == 'pass']


def record(cwd, kind, start, end, verdict, **fields):
    joined = {first for first, last in passes(cwd, kind) if last == start}
    for first in {start, *joined}:
        append(records_path(cwd), kind=kind, start=first, end=end, verdict=verdict, **fields)


def same_change(c, start, end):
    try:
        return fingerprint(c['cwd'], start, end, c['code']) == c['patch']
    except RuntimeError:
        return False


def verdict(c, kind):
    newest = latest(c['cwd'], kind)
    recent = (v for span, v in list(newest.items())[:RECENT] if same_change(c, *span))
    return next(recent, None) or newest.get((c['start'], c['end']))


def earlier(c, kind):
    for start, end in passes(c['cwd'], kind)[:RECENT]:
        if start == c['start'] and end != c['end'] and git(c['cwd'], 'merge-base', '--is-ancestor', end, c['end']) is not None:
            return end
    return None


def uncommitted(c):
    return bool(must(c['cwd'], 'status', '--porcelain', '--untracked-files=no', '--', *c['code']))


def refusal(wanted, model):
    c = change(**wanted)
    if not (wanted['head'] or wanted['number']) and uncommitted(c):
        return 'PR gate: there are uncommitted changes to code, which no check has seen. Commit or undo them, then re-run this.'
    if not c['patch'] or only_formatting(c):
        return None
    reason = needed(c, model)
    if reason and c['end'] != resolve(c['cwd'], 'HEAD'):
        return ELSEWHERE % dict(end=c['end'][:12], cwd=c['cwd'])
    return reason


def needed(c, model):
    config = c['config']
    minimum = config['alternative_min_lines']
    if minimum and c['added'] >= minimum and not alternatives.decided(c['cwd'], c['branch'], c['start'], c['end']):
        added = added_by_hand(c)
        if added >= minimum:
            return BUILD % dict(added=added, cwd=c['cwd'], script=shlex.quote(alternatives.__file__), start=c['start'][:12],
                                end=c['end'][:12], branch=shlex.quote(c['branch']), model=shlex.quote(model), builder=BUILDER)
    if config['simplify'] and verdict(c, 'simplify') != 'pass':
        before = earlier(c, 'simplify')
        return SIMPLIFY % dict(
            stale=' The recorded run stopped at %s: go over the new commits only.' % before[:12] if before else '',
            start=(before or c['start'])[:12], end=c['end'][:12], cwd=c['cwd'],
            gate=shlex.quote(os.path.abspath(__file__)), options=c['options'])
    reviewed = config['review'] and verdict(c, 'review')
    if config['review'] and reviewed != 'pass':
        before = earlier(c, 'review')
        stale = ' The last pass stopped at %s, so only the commits after it need a review.' % before[:12] if before else ''
        if reviewed == 'fail':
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


def top_level(cwd):
    return git(cwd, 'rev-parse', '--show-toplevel')


def note_start(cwd):
    append(records_path(cwd), kind='started', top=top_level(cwd))


def started(cwd):
    top = top_level(cwd)
    return next((e['kind'] == 'started' for e in records(cwd, 'started', 'simplify') if e['top'] == top), False)


def skill_started(event):
    name = event.get('command_name') or (event.get('tool_input') or {}).get('skill') or ''
    if name.split(':')[-1] == 'simplify' and in_repo(event['cwd']):
        note_start(event['cwd'])


def unrecorded(event, what, problem, ending):
    if not event.get('stop_hook_active'):
        return {'decision': 'block', 'reason': 'The PR gate cannot record this %s: %s. Put that right, then give your full report again, '
                'ending with:\n\n%s' % (what, problem, ending)}
    return {'systemMessage': 'PR gate: the %s was not recorded, because %s.' % (what, problem)}


def after_agent(event):
    handler = {REVIEWER: after_review, BUILDER: after_build}.get(event.get('agent_type'))
    return handler(event, re.sub(r'[*`]', '', event.get('last_assistant_message') or '')) if handler else None


def after_build(event, text):
    folders = re.findall(r'^BUILT (/.*?)\s*$', text, re.M)
    advice = re.findall(r'^RECOMMEND: (original|alternative|same)\s*$', text, re.M)
    if folders and advice:
        problem = alternatives.finish(folders[-1], advice[-1])
    else:
        problem = 'it did not end with the BUILT and RECOMMEND lines'
    if problem:
        return unrecorded(event, 'build', problem, 'BUILT /path/to/folder\nRECOMMEND: original, alternative or same')
    return None


def after_review(event, text):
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
        return unrecorded(event, 'review', problem, 'REVIEWED /path/to/checkout START..END\nVERDICT: pass or fail')
    record(cwd, 'review', start, end, verdicts[-1])
    return None


def hook():
    signal.alarm(TIME_LIMIT)
    event = json.load(sys.stdin)
    handlers = {'PreToolUse': before_tool, 'PostToolUse': skill_started, 'UserPromptExpansion': skill_started,
                'SubagentStop': after_agent}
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
    note_start(cwd)


def here(options):
    return request(os.getcwd(), base=option(options, '--base'), repo=option(options, '--repo'))


def done(summary, *options):
    with open(summary) as f:
        text = f.read()
    if not text.strip():
        sys.exit('%s is empty; say what /simplify changed' % summary)
    c = change(**here(options))
    if uncommitted(c):
        sys.exit('Commit or undo the changes to code first, so that the record covers them.')
    if not started(c['cwd']):
        sys.exit('/simplify has not run in %s since the last run was recorded. cd there in a call of its own, then invoke the simplify '
                 'skill with the Skill tool. If the session does not stay in that folder, use the run command instead.' % c['cwd'])
    record(c['cwd'], 'simplify', c['start'], c['end'], 'pass', top=top_level(c['cwd']), summary=text)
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
            sys.exit('usage: pr_gate.py check [OPTIONS] | run START END | done SUMMARY [OPTIONS]\noptions: --base BRANCH --repo OWNER/REPO')
    except Refusal as refused:
        sys.exit(str(refused))
