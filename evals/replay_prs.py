import argparse
import hashlib
import json
import random
import re
import sys

from collect_prs import store
from harness import HERE, VERDICTS, add_arguments, ask, git, grade, list_of, output_dir, run_all

GIT = ('Bash(git diff *)', 'Bash(git log *)', 'Bash(git show *)', 'Bash(git status *)')
FORMAT = ('This is a review only: change no file. End your reply with every finding in one numbered list, one line '
          'each, in the form `file:line — problem`, and number nothing else. With no findings, end with '
          '`No findings.`\n\n')
GRADES = {'type': 'object', 'required': ['results', 'unmatched'], 'properties': {
    'results': list_of({'number': {'type': 'integer'}, 'verdict': {'type': 'string', 'enum': list(VERDICTS)},
                        'evidence': {'type': 'string'}}),
    'unmatched': {'type': 'integer'}}}


def tally(pairs):
    table = {}
    for variant, record in pairs:
        row = table.setdefault(variant, dict.fromkeys(
            ('threads', 'full', 'partial', 'unmatched', 'reviewed', 'findings', 'unreviewed'), 0))
        if 'results' in record:
            row['reviewed'] += 1
            row['threads'] += len(record['results'])
            row['unmatched'] += record['unmatched']
            for verdict in ('full', 'partial'):
                row[verdict] += sum(r['verdict'] == verdict for r in record['results'])
        else:
            row['unreviewed'] += 1
            row['findings'] += record['findings']
    return table


def main():
    parser = argparse.ArgumentParser(
        description="Replay each reviewer over pull requests as the maintainer reviewed them and score its "
        "findings against the maintainer's threads.")
    add_arguments(parser, skill=False)
    parser.add_argument('--repo', action='append', help='a file in prs/, without .json (default: all)')
    parser.add_argument('--variant', action='append', help='a reviewer in reviewers.json; repeatable (default: all)')
    parser.add_argument('--pr', type=int, action='append', help='replay only this reviewed pull request; repeatable')
    parser.add_argument('--noise', type=int, default=0, metavar='N',
                        help='also review N pull requests per repo that drew no thread, and count the findings')
    options = parser.parse_args()
    table = json.loads((HERE / 'reviewers.json').read_text())
    variants = {}
    for name in options.variant or table:
        text = (HERE / table[name]['instructions']).read_text() if 'instructions' in table[name] else ''
        digest = hashlib.sha1((json.dumps(table[name], sort_keys=True) + text).encode()).hexdigest()[:7]
        variants[name] = {**table[name], 'text': text, 'key': f'{name}-{digest}'}
    out = output_dir(options, 'review-replay')
    prs = {}
    for path in sorted((HERE / 'prs').glob('*.json')):
        if options.repo and path.stem not in options.repo:
            continue
        fixture = json.loads(path.read_text())
        chosen = [pr for pr in fixture['reviewed'] if pr['fetchable'] and (not options.pr or pr['number'] in options.pr)]
        chosen += random.Random(0).sample(fixture['unreviewed'], min(options.noise, len(fixture['unreviewed'])))
        for pr in chosen:
            tree = out.parent / 'trees' / f"{path.stem}-{pr['number']}"
            if not tree.exists():
                repo = store(fixture['repo'])
                git(repo, 'fetch', '-q', fixture['repo'], pr['base'], pr['commit'])
                git(repo, 'worktree', 'add', '-q', '--detach', str(tree), pr['commit'])
                git(tree, 'reset', '-q', '--soft', git(repo, 'merge-base', pr['base'], pr['commit']).strip())
            prs[path.stem, pr['number']] = {**pr, 'tree': tree}

    def work(job):
        project, number, name, _ = job
        pr, variant = prs[project, number], variants[name]
        prompt = variant.get('prompt') or (
            'Review this diff. It is staged in this checkout, where the rest of the code is there to read.\n\n'
            '<diff>\n' + git(pr['tree'], 'diff', '--cached') + '</diff>')
        reply = ask(options, prompt, pr['tree'], '--tools', 'Read,Grep,Glob,Bash', '--allowedTools', *GIT,
                    '--append-system-prompt', FORMAT + variant['text'])
        record = {'report': reply['result'], 'cost': reply.get('total_cost_usd'),
                  'findings': len(re.findall(r'^\s*\d+\.\s', reply['result'], re.M))}
        if 'threads' not in pr:
            return record
        threads = '\n'.join(
            f"<thread number=\"{i}\" at=\"{t['path']}:{t['line']}\">\n{t['hunk']}\n<comment>{t['comment']}</comment>\n"
            '</thread>' for i, t in enumerate(pr['threads'], 1))
        return {**record, **grade(
            options,
            'A maintainer reviewed a pull request and left numbered review threads, each shown with the end of the '
            'diff hunk it sits on. Separately, a reviewer who never saw the threads reviewed the same diff and '
            'reported findings. For each thread, judge whether a finding independently raises the same point. '
            'full: a finding names the problem the maintainer names, so acting on it would have answered the '
            'thread. partial: a finding flags the same code in that direction, but not what the maintainer '
            'objected to. missed: no finding raises it, including when a finding is on the same line about '
            'something else. Quote the finding that decides it. Return one result per thread, in order. Then '
            'count as unmatched the findings that are full or partial for no thread.\n\n'
            f"<threads>\n{threads}\n</threads>\n\n<findings>\n{reply['result']}\n</findings>",
            out, GRADES, {'results': len(pr['threads'])})}

    jobs = [(*pr, name, n) for pr in prs for name in variants for n in range(1, options.rounds + 1)]
    records = run_all(options, jobs, work, lambda job: out / f'{job[0]}-{job[1]}-{variants[job[2]]["key"]}-{job[3]}.json')
    done = [(job, record) for job, record in zip(jobs, records) if record]
    for name, row in tally([(job[2], record) for job, record in done]).items():
        print(f"{name}: recall {row['full']}/{row['threads']} full, {row['full'] + row['partial']}/{row['threads']} "
              f"full+partial; {row['unmatched'] / (row['reviewed'] or 1):.1f} unmatched findings per reviewed PR "
              f"({row['reviewed']} runs); {row['findings'] / (row['unreviewed'] or 1):.1f} findings per unreviewed PR "
              f"({row['unreviewed']} runs)")
    for (project, number), pr in prs.items():
        mine = [(job, record) for job, record in done if job[:2] == (project, number)]
        for i, thread in enumerate(pr.get('threads', [])):
            marks = ' '.join(f"{job[2]}/{job[3]}:{record['results'][i]['verdict']}" for job, record in mine)
            print(f"  {project} #{number} {thread['path']}:{thread['line']} "
                  f"{' '.join(thread['comment'].split())[:50]} | {marks}")
        if 'threads' not in pr:
            marks = ' '.join(f"{job[2]}/{job[3]}:{record['findings']}" for job, record in mine)
            print(f'  {project} #{number} no thread, findings | {marks}')
    sys.exit(None in records)


if __name__ == '__main__':
    main()
