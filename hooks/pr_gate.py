#!/usr/bin/env python3
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

import alternatives
from alternatives import claude, git
from shell_commands import Unparsed, commands

CONFIG = '.claude/pr-gate.json'
DEFAULTS = dict(simplify=True, review=True, alternative_min_lines=10, exempt=[], review_guide=None)
DOCS = ['**/*.md', '**/*.markdown', '**/*.rst', '**/*.txt', '**/*.adoc', '**/*.org', '**/*.lock', '**/*-lock.json',
        '**/*-lock.yaml']
TESTS = ['**/test/**', '**/tests/**', '**/test_*', '**/*_test.*', '**/*.test.*', '**/*.spec.*']
REVIEWER = 'sibson-skills:pr-reviewer'
MOVES_HEAD = ('add', 'am', 'checkout', 'cherry-pick', 'commit', 'merge', 'pull', 'rebase', 'reset', 'revert', 'switch')
PULLS = re.compile(r'(^|/)repos/[^/\s]+/[^/\s]+/pulls/?(\?.*)?$')
MUTATION = re.compile(r'\b(createPullRequest|markPullRequestReadyForReview)\b')
LOOKS_LIKE_PR = re.compile(r'\b(gh|hub)\b.*\b(pr|stack|pull-request)\b|/pulls\b|' + MUTATION.pattern, re.S)
TIME_LIMIT = 45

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

1. Commit your work, then invoke the simplify skill with the Skill tool on this change: git diff %(start)s %(end)s

   Or, where claude -p works, have two cheaper Haiku sessions do it, the second checking the first. Run this from %(cwd)s in the background and do not touch the checkout meanwhile:

    python3 %(gate)s run %(start)s %(end)s

2. Read every edit yourself, with git status and git diff. Undo any that changes behaviour, drops or weakens a test, slows a hot path, breaks a rule in CLAUDE.md or reverses a deliberate choice.
3. Run the project's lint, type checks and tests, and commit what is left as a commit of its own.
4. Write what it changed, what you undid and why to a file outside the repository, then run, from %(cwd)s:

    python3 %(gate)s done SUMMARY %(options)s

Then re-run this, and tell the user in a line or two what it changed and what you undid.'''

REVIEW = '''This pull request changes code that no independent reviewer has passed.%(stale)s

1. Commit your work, then start the %(reviewer)s agent with the Agent tool. Give it the folder %(cwd)s, the range %(range)s, and what the change is required to do. Do not give it your view that the change works.%(guide)s
2. Fix the real problems it finds and commit. If you think a finding is wrong, start it again with your evidence.
3. The plugin records its verdict when it finishes. A later change to code needs a new pass over the new commits.

Then re-run this, and tell the user in a line or two what the review found.'''


class Refusal(Exception):
    pass


class GitFailed(Exception):
    pass


def must(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, timeout=30, env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
    if done.returncode:
        raise GitFailed('git %s failed: %s' % (args[0], done.stderr.decode(errors='replace').strip()))
    return done.stdout


def option(words, *names):
    for i, word in enumerate(words):
        name, eq, value = word.partition('=')
        if name in names:
            return value if eq else ''.join(words[i + 1:i + 2])
        for short in names:
            if len(short) == 2 and word.startswith(short) and len(word) > 2 and not word.startswith('--'):
                return word[2:]
    return None


def request(cwd, base=None, head=None, pushed=False):
    return dict(cwd=cwd, base=base, head=head, pushed=pushed)


def look_up(cwd, repo, number):
    path = 'repos/%s/pulls/%s' % (repo, number)
    done = subprocess.run(['gh', 'api', path], cwd=cwd, capture_output=True, text=True, timeout=20)
    if done.returncode:
        raise Refusal('PR gate: cannot look up pull request %s: %s' % (number, done.stderr.strip()))
    found = json.loads(done.stdout)
    return request(cwd, found['base']['ref'], found['head']['ref'], pushed=True)


def api_fields(cwd, words):
    fields = {}
    for i, word in enumerate(words[:-1]):
        if word in ('-f', '-F', '--field', '--raw-field'):
            name, _, value = words[i + 1].partition('=')
            fields[name] = value
    source = option(words, '--input')
    if source:
        try:
            with open(os.path.join(cwd or '', source)) as f:
                fields.update(json.load(f))
        except (OSError, ValueError):
            raise Refusal('PR gate: cannot read the branches from --input %s. Pass head and base with -f.' % source)
    return fields


def from_api(cwd, words):
    text = ' '.join(words)
    for name in re.findall(r'=@(\S+)', text):
        path = os.path.join(cwd or '', name)
        if os.path.isfile(path):
            with open(path, errors='replace') as f:
                text += f.read()
    if 'graphql' in words and MUTATION.search(text):
        raise Refusal('PR gate: it cannot read the branches from a GraphQL mutation. Use gh pr create, or gh api repos/OWNER/REPO/pulls '
                      'with -f head= and -f base=.')
    if not any(PULLS.search(w) for w in words[2:]):
        return None
    method = option(words, '-X', '--method')
    sends = any(w.split('=')[0] in ('-f', '-F', '--field', '--raw-field', '--input') for w in words)
    if (method or ('POST' if sends else 'GET')).upper() != 'POST':
        return None
    fields = api_fields(cwd, words)
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: name the branches with -f head= and -f base=, so it can check the change.')
    return request(cwd, fields['base'], fields['head'], pushed=True)


def from_gh(cwd, words):
    repo = None
    if words[1:2] and words[1].split('=')[0] in ('-R', '--repo'):
        repo = option(words[1:], '-R', '--repo')
        words = words[:1] + words[2 if '=' in words[1] else 3:]
    if '--help' in words or '-h' in words:
        return None
    if words[1:3] in (['pr', 'create'], ['pr', 'new'], ['stack', 'submit']):
        return request(cwd, option(words, '--base', '-B'), option(words, '--head', '-H'))
    if words[1:3] == ['pr', 'ready'] and '--undo' not in words:
        found = [re.match(r'(?:https://[^/]+/([^/]+/[^/]+)/pull/)?(\d+)$', w) for w in words[3:]]
        found = [f for f in found if f]
        if not found:
            raise Refusal('PR gate: name the pull request by number, gh pr ready NUMBER, so it can look up the branches.')
        return look_up(cwd, found[0][1] or option(words, '-R', '--repo') or repo or '{owner}/{repo}', found[0][2])
    if words[1:2] == ['api']:
        return from_api(cwd, words)
    return None


def from_shell(command, cwd):
    moved = False
    try:
        found = list(commands(command, cwd))
    except Unparsed as error:
        if LOOKS_LIKE_PR.search(command):
            raise Refusal('PR gate: it cannot read this command (%s). Open the pull request in a command of its own.' % error)
        return
    for folder, words in found:
        if words[0] == 'git':
            verb = next((w for i, w in enumerate(words[1:], 1) if not w.startswith('-') and words[i - 1] not in ('-C', '-c')), '')
            moved = moved or verb in MOVES_HEAD
        text = ' '.join(words)
        if words[0] in ('curl', 'wget') and (
                MUTATION.search(text) or any(PULLS.search(w) for w in words) and re.search(r' (-d|-X ?POST|--data|--json|--request[ =]POST|--post)', text)) \
                or words[:2] == ['hub', 'pull-request']:
            raise Refusal('PR gate: it cannot read the branches from this command. Use gh pr create, or gh api repos/OWNER/REPO/pulls '
                          'with -f head= and -f base=.')
        wanted = from_gh(folder, words) if words[0] == 'gh' else None
        if wanted:
            if moved:
                raise Refusal('PR gate: this command changes the branch before it opens the pull request, so what it opens cannot be '
                              'checked yet. Run the git part first, then open the pull request in a call of its own.')
            yield wanted


def from_mcp(tool, fields, cwd):
    repo = '%s/%s' % (fields.get('owner'), fields.get('repo'))
    if re.search(r'__update', tool):
        if fields.get('draft') is not False:
            return
        number = next((fields[k] for k in ('pullNumber', 'pull_number', 'number') if k in fields), None)
        if not number:
            raise Refusal('PR gate: cannot tell which pull request %s marks ready.' % tool)
        yield look_up(cwd, repo, number)
        return
    if not fields.get('head') or not fields.get('base'):
        raise Refusal('PR gate: %s must name the head and base branches, so the change can be checked.' % tool)
    remotes = re.findall(r'\S+\t(\S+) \(fetch\)', must(cwd, 'remote', '-v').decode()) if in_repo(cwd) else []
    names = {re.sub(r'(\.git)?/*$', '', url).split('/')[-1].lower() for url in remotes}
    if str(fields.get('repo')).lower() not in names:
        raise Refusal('PR gate: %s is not a checkout of %s, so the change cannot be checked. cd into its checkout and try again.' % (cwd, repo))
    yield request(cwd, fields['base'], fields['head'], pushed=True)


def in_repo(cwd):
    return bool(cwd and os.path.isdir(cwd) and git(cwd, 'rev-parse', '--absolute-git-dir'))


def resolve(cwd, name):
    return git(cwd, 'rev-parse', '--verify', '--quiet', name + '^{commit}')


def commit(cwd, name):
    return resolve(cwd, 'refs/remotes/origin/' + name) or resolve(cwd, name)


def pushed_tip(cwd, branch):
    remote = git(cwd, 'config', 'branch.%s.remote' % branch) or 'origin'
    line = must(cwd, 'ls-remote', remote, 'refs/heads/' + branch).decode()
    if not line:
        raise Refusal('PR gate: %s is not on %s yet. Push it first.' % (branch, remote))
    tip = resolve(cwd, line.split('\t')[0])
    if not tip:
        raise Refusal('PR gate: %s on %s has commits that are not here. Fetch them first.' % (branch, remote))
    return tip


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


def change(cwd, base=None, head=None, pushed=False):
    if not in_repo(cwd):
        raise Refusal('PR gate: cannot tell which repository this pull request is for. cd to a plain path inside its checkout, in a call of its own.')
    branch = (head or '').split(':')[-1]
    current = git(cwd, 'branch', '--show-current')
    if pushed:
        end = pushed_tip(cwd, branch)
    else:
        end = resolve(cwd, branch or 'HEAD') or commit(cwd, branch)
    base = base or git(cwd, 'config', 'branch.%s.gh-merge-base' % (branch or current))
    base = base or (git(cwd, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD') or 'origin/main').split('/', 1)[1]
    tip = commit(cwd, base)
    start = tip and end and git(cwd, 'merge-base', tip, end)
    if not start:
        raise Refusal('PR gate: cannot compare %s with its base %s here. Fetch it, or name the base with --base.' % (branch or 'HEAD', base))
    config = load_config(cwd, tip, end)
    code = excluded(DOCS + config['exempt'])
    counts = must(cwd, 'diff', '--numstat', start, end, '--', *excluded(DOCS + TESTS + config['exempt'])).decode(errors='replace')
    return dict(cwd=cwd, base=base, tip=tip, start=start, end=end, config=config, code=code, head=head,
                branch=branch or current or end[:12], here=branch in ('', current),
                added=sum(int(n) for n in re.findall(r'^(\d+)\t', counts, re.M)), patch=fingerprint(cwd, start, end, code))


def log_path(cwd):
    folder = must(cwd, 'rev-parse', '--git-common-dir').decode().strip()
    return os.path.join(os.path.realpath(os.path.join(cwd, folder)), 'pr-gate.jsonl')


def entries(cwd, *kinds):
    if not os.path.exists(log_path(cwd)):
        return []
    with open(log_path(cwd)) as f:
        return [e for e in map(json.loads, f) if e['kind'] in kinds]


def log(cwd, kind, **fields):
    with open(log_path(cwd), 'a') as f:
        f.write(json.dumps(dict(kind=kind, time=time.strftime('%Y-%m-%d %H:%M'), **fields)) + '\n')


def covering(c, kind):
    for e in reversed(entries(c['cwd'], kind)[-30:]):
        if (e['start'], e['end']) == (c['start'], c['end']):
            return e
        if resolve(c['cwd'], e['start']) and resolve(c['cwd'], e['end']) and fingerprint(c['cwd'], e['start'], e['end'], c['code']) == c['patch']:
            return e
    return None


def earlier(c, kind):
    for e in reversed(entries(c['cwd'], kind)[-30:]):
        if e['start'] == c['start'] and e.get('verdict', 'pass') == 'pass' and git(
                c['cwd'], 'merge-base', '--is-ancestor', e['end'], c['end']) is not None:
            return e
    return None


def refusal(wanted, model):
    c = change(**wanted)
    config = c['config']
    if c['here'] and must(c['cwd'], 'status', '--porcelain', '--untracked-files=no', '--', *c['code']):
        return 'PR gate: there are uncommitted changes to code, which no check has seen. Commit or undo them, then re-run this.'
    if not c['patch']:
        return None
    minimum = config['alternative_min_lines']
    if minimum and c['added'] >= minimum and not alternatives.latest(c['cwd'], c['branch'], 'choice'):
        return BUILD % dict(added=c['added'], cwd=c['cwd'], script=shlex.quote(alternatives.__file__), start=c['start'][:12],
                            end=c['end'][:12], branch=shlex.quote(c['branch']), model=shlex.quote(model))
    if config['simplify'] and not covering(c, 'simplify'):
        before = earlier(c, 'simplify')
        options = '--base ' + shlex.quote(c['base']) + (' --head ' + shlex.quote(c['head']) if c['head'] else '')
        return SIMPLIFY % dict(
            stale=before and ' The recorded run stopped at %s: go over the new commits only.' % before['end'][:12] or '',
            start=(before or c)['end' if before else 'start'][:12], end=c['end'][:12], cwd=c['cwd'],
            gate=shlex.quote(os.path.abspath(__file__)), options=options)
    review = config['review'] and covering(c, 'review')
    if config['review'] and (not review or review['verdict'] != 'pass'):
        before = earlier(c, 'review')
        stale = ''
        if review:
            stale = ' The last review of it found problems that need fixing.'
        elif before:
            stale = ' The last pass stopped at %s, so only the commits after it need a review.' % before['end'][:12]
        guide = config['review_guide']
        return REVIEW % dict(
            stale=stale, reviewer=REVIEWER, cwd=c['cwd'],
            range='%s..%s' % ((before['end'] if before else c['start'])[:12], c['end'][:12]),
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


def skill_started(event):
    name = event.get('command_name') or (event.get('tool_input') or {}).get('skill') or ''
    if name.split(':')[-1] == 'simplify' and in_repo(event['cwd']):
        log(event['cwd'], 'simplify-started')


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
    before = next((e for e in reversed(entries(cwd, 'review')) if e['verdict'] == 'pass' and e['end'] == start), None)
    log(cwd, 'review', start=before['start'] if before else start, end=end, verdict=verdicts[-1])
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
    log(cwd, 'simplify-started')


def record(summary, *options):
    with open(summary) as f:
        text = f.read()
    if not text.strip():
        sys.exit('%s is empty; say what /simplify changed' % summary)
    try:
        c = change(os.getcwd(), option(options, '--base'), option(options, '--head'))
    except Refusal as error:
        sys.exit(str(error))
    runs = entries(c['cwd'], 'simplify-started', 'simplify')
    if not runs or runs[-1]['kind'] != 'simplify-started':
        sys.exit('/simplify has not run since the last one was recorded. Invoke the simplify skill with the Skill tool first.')
    log(c['cwd'], 'simplify', start=c['start'], end=c['end'], summary=text)
    print('simplify run recorded for %s..%s' % (c['start'][:12], c['end'][:12]))


if __name__ == '__main__':
    if len(sys.argv) == 1:
        hook()
    elif sys.argv[1] == 'run' and len(sys.argv) == 4:
        run(*sys.argv[2:])
    elif sys.argv[1] == 'done' and len(sys.argv) > 2:
        record(*sys.argv[2:])
    else:
        sys.exit('usage: pr_gate.py run START END | done SUMMARY [--base BRANCH] [--head BRANCH]')
