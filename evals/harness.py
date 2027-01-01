import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SKILLS = REPO / 'skills'


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=True).stdout


def digest(*parts):
    return hashlib.sha256('\0'.join(parts).encode()).hexdigest()[:7]


def add_arguments(parser):
    parser.add_argument(
        '--skill', action='append', metavar='REF',
        help='git ref of the skill to test, "worktree" or "none"; repeat to compare '
        '(default: origin/main and worktree)')
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--jobs', type=int, default=6)
    parser.add_argument('--model', default='claude-opus-5-6')
    parser.add_argument('--effort', default='medium')


def skill_text(files):
    references = sorted(path for path in files if '/references/' in path and path.endswith('.md'))
    return '\n\n'.join([next(files[path] for path in files if path.endswith('/SKILL.md')),
                        *(f'<reference path="{path.split("/", 2)[2]}">\n{files[path]}\n</reference>' for path in references)])


def load_skill(name, ref):
    if ref == 'none':
        return 'none', ''
    if ref == 'worktree':
        text = skill_text({str(p.relative_to(REPO)): p.read_text() for p in (SKILLS / name).rglob('*.md')})
        return 'worktree-' + digest(text), text
    commit = git(REPO, 'rev-parse', '--short', ref).strip()
    paths = git(REPO, 'ls-tree', '-r', '--name-only', commit, f'skills/{name}/').splitlines()
    return commit, skill_text({p: git(REPO, 'show', f'{commit}:{p}') for p in paths if p.endswith('.md')})


def load_skills(options, name):
    return dict(load_skill(name, ref) for ref in options.skill or ['origin/main', 'worktree'])


def output_dir(options, skill, name):
    out = REPO / '.evalwork' / skill / name / f'{options.model}-{options.effort}'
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
