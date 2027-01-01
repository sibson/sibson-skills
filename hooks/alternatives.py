#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

CHOICES = ('original', 'alternative', 'mix', 'dropped', 'skipped')
DETAILS = 'build.json'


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
    clone = os.path.join(os.path.realpath(tempfile.mkdtemp(prefix='build-')), 'repo')
    os.mkdir(clone)
    must(clone, 'init', '-q', '-b', 'alternative')
    must(clone, 'fetch', '-q', '--no-tags', cwd, start, end + ':refs/heads/original')
    must(clone, 'reset', '-q', '--hard', start)
    with open(os.path.join(clone, '.git', DETAILS), 'w') as f:
        json.dump(dict(cwd=cwd, branch=branch, model=model, start=start, original=end, began=time.time()), f)
    print('The copy is ready. Start the builder with this prompt:\n\nFolder: %s\nStart: %s' % (clone, start))


def finish(clone, recommended):
    details = os.path.join(clone, '.git', DETAILS)
    if not os.path.isfile(details):
        return '%s is not a folder that alternatives.py build made' % clone
    with open(details) as f:
        made = json.load(f)
    if git(clone, 'status', '--porcelain') != '':
        return 'work is uncommitted in %s' % clone
    built = git(clone, 'rev-parse', '--verify', 'refs/heads/alternative')
    ref = '+refs/heads/alternative:refs/alternatives/' + made['branch']
    if not built or git(made['cwd'], 'fetch', '-q', '--no-tags', clone, ref) is None:
        return 'the branch alternative in %s could not be fetched into %s' % (clone, made['cwd'])
    log(made['cwd'], made['branch'], model=made['model'], recommended=recommended, start=made['start'], original=made['original'],
        alternative=built, minutes=round((time.time() - made['began']) / 60, 1))
    shutil.rmtree(os.path.dirname(clone))
    return None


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
    print('%d built, %d skipped, $%.2f at API costs where logged\n' % (len(rows), skipped, sum(r.get('api_cost', 0) for r in rows)))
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
