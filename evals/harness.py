import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
SKILL = REPO / 'skills' / 'writing-code-comments'
WORK = REPO / '.evalwork'
VERDICTS = ('full', 'partial', 'missed')


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=True).stdout


def add_arguments(parser, skill=True):
    if skill:
        parser.add_argument(
            '--skill', action='append', metavar='REF',
            help='git ref of the skill to test, "worktree" or "none"; repeat to compare '
            '(default: origin/main and worktree)')
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--jobs', type=int, default=6)
    parser.add_argument('--model', default='claude-opus-5-6')
    parser.add_argument('--effort', default='medium')


def load_skill(ref):
    path = SKILL / 'SKILL.md'
    if ref == 'none':
        return 'none', ''
    if ref == 'worktree':
        return 'worktree-' + git(REPO, 'hash-object', str(path))[:7], path.read_text()
    commit = git(REPO, 'rev-parse', '--short', ref).strip()
    return commit, git(REPO, 'show', f'{commit}:{path.relative_to(REPO)}')


def load_skills(options):
    return dict(load_skill(ref) for ref in options.skill or ['origin/main', 'worktree'])


def output_dir(options, *parts):
    out = WORK.joinpath(*parts, f'{options.model}-{options.effort}')
    out.mkdir(parents=True, exist_ok=True)
    return out


def ask(options, prompt, cwd, *extra):
    done = subprocess.run(
        ['claude', '-p', '--safe-mode', '--no-session-persistence', '--output-format', 'json',
         '--model', options.model, '--effort', options.effort, *extra],
        input=prompt, capture_output=True, text=True, cwd=cwd, timeout=2400)
    if done.returncode:
        raise RuntimeError((done.stdout + done.stderr)[-800:])
    reply = json.loads(done.stdout)
    if reply.get('is_error'):
        raise RuntimeError(str(reply)[:800])
    return reply


def grade(options, prompt, cwd, schema, counts):
    for _ in range(3):
        reply = ask(options, prompt, cwd, '--tools', '', '--json-schema', json.dumps(schema))
        answer = reply['structured_output']
        if all(len(answer[key]) == count for key, count in counts.items()):
            return answer
    raise RuntimeError(f'grader never returned {counts}')


def list_of(properties):
    return {'type': 'array', 'items': {
        'type': 'object', 'properties': properties, 'required': list(properties)}}


def run_all(options, jobs, work, target):
    def attempt(job):
        path = target(job)
        if path.exists():
            return json.loads(path.read_text())
        try:
            record = work(job)
        except Exception as error:
            print('ERROR', path.stem, repr(error)[:800], flush=True)
            return None
        path.write_text(json.dumps(record, indent=1, ensure_ascii=False))
        return record

    with ThreadPoolExecutor(options.jobs) as pool:
        return list(pool.map(attempt, jobs))
