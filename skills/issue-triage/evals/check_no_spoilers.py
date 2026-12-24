#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path

USAGE = 'usage: check_no_spoilers.py <project file> <evals dir>'
NUMBER = re.compile(r'(?<![A-Za-z0-9.:#-])#?(\d+)\b(?![.:]\d)')


def case_numbers(evals_dir):
    fixtures = evals_dir.glob('fixtures/issue-*.json')
    numbers = {int(n) for p in fixtures for n in re.findall(r'\d+', p.stem)}
    for case in json.loads((evals_dir / 'evals.json').read_text())['evals']:
        text = ' '.join([case.get('expected_output', ''), *case.get('assertions', [])])
        numbers.update(int(n) for n in re.findall(r'#(\d+)', text))
    return numbers


def spoilers(project_file, evals_dir):
    numbers = case_numbers(evals_dir)
    hits = []
    for line_no, line in enumerate(project_file.read_text().splitlines(), 1):
        for m in NUMBER.finditer(line):
            if int(m.group(1)) in numbers:
                hits.append((line_no, m.group(0)))
    return hits


def main(argv):
    if len(argv) != 2:
        print(USAGE)
        return 2
    project_file = Path(argv[0])
    hits = spoilers(project_file, Path(argv[1]))
    for line_no, number in hits:
        print(f'{project_file}:{line_no}: names eval case issue {number}')
    if hits:
        print(
            'Every with_skill run reads the project file, so naming an eval case '
            'there hands that run its answer.'
        )
    return 1 if hits else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
