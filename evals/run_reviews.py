import argparse
import json
import sys

from harness import SKILLS, add_arguments, ask, digest, git, grade, list_of, load_skills, output_dir, run_all

SKILL = 'writing-code-comments'
VERDICTS = ('full', 'partial', 'missed')


def checkout(review, tree):
    if (tree / '.git').exists():
        git(tree, 'checkout', '-q', '-f', 'FETCH_HEAD')
        return
    tree.mkdir(parents=True)
    git(tree, 'init', '-q')
    git(tree, 'fetch', '-q', '--depth', '1', review['repo'], review['commit'])
    git(tree, '-c', 'advice.detachedHead=false', 'checkout', '-q', 'FETCH_HEAD')


def main():
    parser = argparse.ArgumentParser(
        description="Sweep docs with each version of the skill and score the edits against a maintainer's own review.")
    add_arguments(parser)
    parser.add_argument('--review', action='append', help='a file in reviews/, without .json (default: all)')
    options = parser.parse_args()
    skills = load_skills(options, SKILL)
    out = output_dir(options, SKILL, 'reviews')
    reviews = {p.stem: json.loads(p.read_text()) for p in sorted((SKILLS / SKILL / 'evals' / 'reviews').glob('*.json'))
               if not options.review or p.stem in options.review}

    def stem(job):
        project, name, number = job
        return f'{project}-{name}-{number}-{digest(json.dumps(reviews[project]))}'

    def work(job):
        project, name, _ = job
        review = reviews[project]
        files, comments = review['files'], review['comments']
        facts = review.get('kept_facts', [])
        tree = out / f'tree-{stem(job)}'
        checkout(review, tree)
        extra = ['--tools', 'Read,Edit,Grep,Glob', '--permission-mode', 'acceptEdits']
        if skills[name]:
            extra += ['--append-system-prompt', 'Apply this skill to the task you are given. Its hook script is '
                      'not installed here.\n\n' + skills[name]]
        report = ask(
            options,
            f"Sweep {', '.join(f'`{f}`' for f in files)} in this repository as a reader who did not write them. "
            'Decide what to cut, keep, move and rewrite, and make the edits directly in those files. Check any '
            'claim you change against the code. If a problem is best fixed outside these files, do not fix it; '
            'list it in your report. You have no shell. Final message: each change as one line (file, what, '
            'why), then what you considered cutting and kept, then problems best fixed elsewhere.',
            tree, *extra)['result']
        diff = git(tree, 'diff', '--', *files)
        listed = '\n'.join(f"{i}. {c['file']}, on “{c['quote']}”: {c['note']}" for i, c in enumerate(comments, 1))
        originals = '\n\n'.join(f'<{f}>\n' + git(tree, 'show', f'HEAD:{f}') + f'\n</{f}>' for f in files)
        properties = {'results': list_of({
            'number': {'type': 'integer'}, 'verdict': {'type': 'string', 'enum': list(VERDICTS)},
            'evidence': {'type': 'string'}})}
        counts = {'results': len(comments)}
        question = ''
        if facts:
            properties['facts'] = list_of({'fact': {'type': 'string'}, 'present': {'type': 'boolean'}})
            counts['facts'] = len(facts)
            question = ('\n\nThen, for each fact below, in order, say whether the docs still state it after the '
                        'edit, in any wording:\n' + '\n'.join(f'- {f}' for f in facts))
        graded = grade(
            options,
            'A maintainer reviewed some docs and left numbered comments. Separately, an editor who never saw the '
            'comments edited the same docs and wrote a report. For each comment, judge whether the editor '
            'independently reached the same result. full: the edit or a proposal in the report does what the '
            'comment asks. partial: the passage is changed or flagged in that direction, but what the maintainer '
            'objected to is partly still there. missed: the passage still has the problem and the report does '
            'not raise it, including when the passage was only shortened or reworded. Quote what decides it. '
            f'Return one result per comment, in order.{question}\n\n{originals}\n\n<comments>\n{listed}\n'
            f'</comments>\n\n<edit>\n{diff}\n</edit>\n\n<report>\n{report}\n</report>',
            out, {'type': 'object', 'properties': properties, 'required': list(properties)}, counts)
        return {'report': report, 'diff': diff, **graded}

    jobs = [(p, name, n) for p in reviews for name in skills for n in range(1, options.rounds + 1)]
    records = run_all(options, jobs, work, lambda job: out / f'{stem(job)}.json')
    for (project, name, number), record in zip(jobs, records):
        if record is None:
            continue
        tally = ', '.join(f"{v} {sum(r['verdict'] == v for r in record['results'])}" for v in VERDICTS)
        lost = [f['fact'] for f in record.get('facts', []) if not f['present']]
        print(f'{project} {name} round {number}: {tally}' + (f'; LOST {lost}' if lost else ''))
    for project, review in reviews.items():
        for i, comment in enumerate(review['comments']):
            marks = ' '.join(f"{job[1]}/{job[2]}:{record['results'][i]['verdict']}"
                             for job, record in zip(jobs, records) if job[0] == project and record)
            print(f"  {project} {i + 1} {comment['note'][:50]} | {marks}")
    sys.exit(None in records)


if __name__ == '__main__':
    main()
