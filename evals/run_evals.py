import argparse
import json
import sys

from harness import SKILL, add_arguments, ask, grade, list_of, load_skills, output_dir, run_all

GRADES = {'type': 'object', 'required': ['results'], 'properties': {'results': list_of({
    'expectation': {'type': 'string'}, 'passed': {'type': 'boolean'}, 'evidence': {'type': 'string'}})}}


def main():
    parser = argparse.ArgumentParser(description='Score versions of the skill on evals.json.')
    add_arguments(parser)
    parser.add_argument('--case', type=int, action='append', help='run only this case id; repeatable')
    options = parser.parse_args()
    skills = load_skills(options)
    out = output_dir(options, SKILL.name, 'evals')
    cases = [c for c in json.loads((SKILL / 'evals' / 'evals.json').read_text())['evals']
             if not options.case or c['id'] in options.case]

    def work(job):
        name, _, case = job
        fixture = '\n\n'.join((SKILL / path).read_text() for path in case['files'])
        system = 'You have no tools. Write the whole answer as text.'
        if skills[name]:
            system += ' Apply this skill to the task you are given. Do not run its scripts.\n\n' + skills[name]
        answer = ask(options, f"{case['prompt']}\n\n<fixture>\n{fixture}\n</fixture>", out,
                     '--tools', '', '--system-prompt', system)['result']
        expectations = '\n'.join(f'{i}. {e}' for i, e in enumerate(case['expectations'], 1))
        graded = grade(
            options,
            'Grade an answer against a list of expectations. Judge each one strictly on what the answer says, '
            'quote the words that decide it, and return one result per expectation in the order given.\n\n'
            f"<fixture>\n{fixture}\n</fixture>\n\n<answer>\n{answer}\n</answer>\n\n"
            f"<expected>\n{case['expected_output']}\n</expected>\n\n<expectations>\n{expectations}\n</expectations>",
            out, GRADES, {'results': len(case['expectations'])})
        return {'answer': answer, **graded}

    jobs = [(name, number, case) for name in skills for number in range(1, options.rounds + 1) for case in cases]
    records = run_all(options, jobs, work, lambda job: out / f"{job[0]}-{job[1]}-case{job[2]['id']:02d}.json")
    for name in skills:
        for number in range(1, options.rounds + 1):
            passed = total = missing = 0
            for (job_name, job_number, case), record in zip(jobs, records):
                if (job_name, job_number) != (name, number):
                    continue
                if record is None:
                    missing += 1
                    continue
                failed = [r['expectation'] for r in record['results'] if not r['passed']]
                total += len(record['results'])
                passed += len(record['results']) - len(failed)
                for expectation in failed:
                    print(f"  {name} round {number} case {case['id']}: {expectation[:120]}")
            print(f'{name} round {number}: {passed}/{total}' + (f', {missing} cases errored' if missing else ''))
    sys.exit(None in records)


if __name__ == '__main__':
    main()
