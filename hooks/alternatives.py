#!/usr/bin/env python3
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

LIMITS = ("Run the project's lint, type checks and tests, including tests that need a server that is already running. Do not start or stop servers "
          'or containers: other sessions share them. Do not push.')
CHOICES = ('original', 'alternative', 'mix', 'dropped', 'skipped')
BUILD = '''The branch `original` holds a finished change: `git diff %s original`. It works and its tests pass. Build a second implementation of the same behaviour on the current branch, which starts where that change started, so that someone can choose between two real designs.

1. Work out what the change does for its users from its tests, docs and commit messages.
2. List the parts it adds: state, timers, flags, wrappers, helpers, code paths, or a second copy of something. Pick the one that most of the others exist to support, or that repeats what this repository, an installed dependency or the standard library already does. Your version must do without that part, not rename or move it.
3. Build it. Read the source of what already exists before deciding that it does not fit. When something almost fits, change the existing code so that it does, instead of adding a second mechanism beside it. Then go through the rest of your list the same way: aim for the fewest new parts overall.
4. Bring over the tests that check behaviour. Rewrite a test only if it depends on how the first version is built. %s Commit your work on this branch.

If the behaviour really needs that part, try the next one on your list. If every version without one of them is more complicated, commit nothing and say what you tried: that is a useful answer.

End with a comparison for someone who will decide in two minutes and has seen neither:
- the part you did without, and what does its job now
- the core of each version as code, at most 25 lines each
- the new parts each one adds
- source lines added and removed by each, without tests
- every difference in behaviour, and anything one of them is missing or gets wrong
- which one you would ship, and why. Judge the structure, not a few lines saved, and allow for preferring your own work.

The last line is `RECOMMEND: original`, `RECOMMEND: alternative` or `RECOMMEND: same`.'''


def git(cwd, *args):
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, errors='replace')
    return done.stdout.strip() if done.returncode == 0 else None


def must(cwd, *args):
    out = git(cwd, *args)
    if out is None:
        sys.exit('git %s failed in %s' % (' '.join(args), cwd))
    return out


def claude(cwd, model, prompt, *options):
    if not shutil.which('claude'):
        sys.exit('There is no claude command here to run the %s session with' % model)
    done = subprocess.run(['claude', '-p', prompt, '--model', model, '--permission-mode', 'auto',
                           '--output-format', 'json', *options],
                          cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          env=dict(os.environ, PR_STATE_SKIP='1'))
    try:
        result = json.loads(done.stdout)
    except ValueError:
        sys.exit('The %s session failed: %s' % (model, done.stderr or done.stdout))
    if result['is_error']:
        sys.exit('The %s session failed: %s' % (model, result.get('result') or result.get('subtype')))
    return result


def config_dir():
    return os.environ.get('CLAUDE_CONFIG_DIR') or os.path.expanduser('~/.claude')


def log_path():
    return os.path.join(config_dir(), 'alternatives.jsonl')


def load(path):
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f]


def append(path, **fields):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a') as f:
        f.write(json.dumps(dict(time=time.strftime('%Y-%m-%d %H:%M'), **fields)) + '\n')


def entries():
    return load(log_path())


def common_dir(cwd):
    return os.path.realpath(os.path.join(cwd, must(cwd, 'rev-parse', '--git-common-dir')))


def key(cwd, branch):
    return dict(repo=common_dir(cwd), branch=branch)


def log(cwd, branch, **fields):
    append(log_path(), **key(cwd, branch), **fields)


def latest(cwd, branch, field):
    wanted = key(cwd, branch).items()
    found = [e for e in entries() if wanted <= e.items() and field in e]
    return found[-1] if found else None


def decided(cwd, branch, start, end):
    repo = common_dir(cwd)
    written = dict(line.split() for line in must(cwd, 'log', '--format=%H %at', '%s..%s' % (start, end)).splitlines())
    made = [e for e in entries() if 'choice' in e and e['repo'] == repo]
    if any(e.get('commit') in written for e in made):
        return True
    # Rebasing and amending keep the author date, so a range with only newer commits is other work under the same branch name.
    dates = [git(cwd, 'show', '-s', '--format=%at', e.get('commit', '')) for e in made if e['branch'] == branch]
    return any(not at or min(written.values()) <= at for at in dates)


def build(start, end, branch, model):
    cwd = os.getcwd()
    start, end = (must(cwd, 'rev-parse', '--verify', name + '^{commit}') for name in (start, end))
    began, clone = time.time(), os.path.join(tempfile.mkdtemp(prefix='build-'), 'repo')
    os.mkdir(clone)
    must(clone, 'init', '-q', '-b', 'alternative')
    must(clone, 'fetch', '-q', '--no-tags', cwd, start, end + ':refs/heads/original')
    must(clone, 'reset', '-q', '--hard', start)
    done = claude(clone, model, BUILD % (start[:12], LIMITS))
    if git(clone, 'status', '--porcelain'):
        sys.exit('Work was left uncommitted in %s:\n\n%s' % (clone, done['result']))
    built = must(clone, 'rev-parse', 'alternative')
    ref = 'refs/alternatives/' + branch
    must(cwd, 'fetch', '-q', '--no-tags', clone, '+refs/heads/alternative:' + ref)
    shutil.rmtree(os.path.dirname(clone))
    named = re.findall(r'RECOMMEND: (original|alternative|same)', done['result'])
    log(cwd, branch, model=model, recommended=named[-1] if named else 'unclear', start=start, original=end,
        alternative=built, minutes=round((time.time() - began) / 60, 1), api_cost=round(done.get('total_cost_usd') or 0, 2))
    where = 'Nothing was built.' if built == start else 'The other build is %s: git diff %s %s' % (ref, start[:12], ref)
    print('%s\n\n%s' % (done['result'], where))


def decide(branch, commit, choice, reason):
    if choice not in CHOICES or not reason.strip():
        sys.exit('choice is one of %s, with a reason' % ', '.join(CHOICES))
    cwd = os.getcwd()
    sha = must(cwd, 'rev-parse', '--verify', commit + '^{commit}')
    if choice != 'skipped' and not latest(cwd, branch, 'recommended'):
        sys.exit('No alternative was built for %s; run build first, or decide skipped' % branch)
    log(cwd, branch, choice=choice, reason=reason, commit=sha)


def stats():
    builds, skipped = {}, 0
    for e in entries():
        name = (e['repo'], e['branch'])
        if 'recommended' in e:
            builds[name] = dict(e)
        elif name in builds:
            builds[name].update(choice=e['choice'], reason=e['reason'])
        else:
            skipped += 1
    rows = list(builds.values())
    print('%d built, %d skipped, $%.2f at API costs\n' % (len(rows), skipped, sum(r['api_cost'] for r in rows)))
    print('%-22s' % 'builder recommended' + ''.join('%13s' % c for c in CHOICES[:4]) + '%13s' % 'undecided')
    for said in ('alternative', 'original', 'same', 'unclear'):
        picks = [r.get('choice', 'undecided') for r in rows if r['recommended'] == said]
        print('%-22s' % said + ''.join('%13d' % picks.count(c) for c in (*CHOICES[:4], 'undecided')))
    for r in rows:
        if r.get('choice') == 'dropped':
            print('\nnot shown: %s %s\n  %s\n  git diff %s %s' % (
                r['repo'], r['branch'], r['reason'], r['start'][:12], r['alternative'][:12]))


if __name__ == '__main__':
    commands = {'build': (build, 4), 'decide': (decide, 4), 'stats': (stats, 0)}
    command, count = commands.get(''.join(sys.argv[1:2]), (None, 0))
    if not command or len(sys.argv) != 2 + count:
        sys.exit('usage: alternatives.py build START END BRANCH MODEL | decide BRANCH COMMIT %s REASON | stats' % '|'.join(CHOICES))
    command(*sys.argv[2:])
