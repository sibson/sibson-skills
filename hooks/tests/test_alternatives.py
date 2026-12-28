import json
import os
import subprocess
import sys
import unittest

from test_pr_gate import CODE, HOOKS, Base

SCRIPT = os.path.join(HOOKS, 'alternatives.py')
BUILDER = '''
import json, os, subprocess, sys
git = lambda *a: subprocess.run(['git', *a], check=True, capture_output=True, text=True).stdout
commits = %r
with open(%r, 'a') as f:
    f.write(json.dumps({'args': sys.argv[1:], 'refs': git('for-each-ref', '--format=%%(refname)'),
                        'files': sorted(os.listdir('.')), 'skip': os.environ.get('PR_STATE_SKIP')}) + '\\n')
if commits:
    open('other.py', 'w').write('other = 1\\n')
    git('add', '-A')
    git('commit', '-q', '-m', 'build')
print(json.dumps({'is_error': False, 'session_id': 'abc', 'total_cost_usd': 1.25,
                  'result': 'RECOMMEND: ' + ('alternative' if commits else 'original')}))
'''


class Alternatives(Base):
    decided = ()

    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})
        self.calls = os.path.join(self.top, 'calls')
        self.builder(commits=True)

    def builder(self, commits):
        self.executable('claude', BUILDER % (commits, self.calls))

    def alternatives(self, *args):
        env = dict(self.env, TMPDIR=self.top)
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=self.repo, env=env, capture_output=True, text=True)

    def build(self):
        return self.alternatives('build', 'main', 'feature', 'feature', 'claude-fable-5-2')

    def entries(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f]


class TestBuild(Alternatives):
    def test_the_builder_starts_from_the_base_with_the_original_beside_it(self):
        done = self.build()
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        with open(self.calls) as f:
            call = json.loads(f.read())
        self.assertEqual(call['files'], ['.git', 'app.py'])
        self.assertEqual(call['skip'], '1')
        self.assertIn('refs/heads/original', call['refs'])
        self.assertIn('git diff %s original' % self.git('rev-parse', '--short=12', 'main').strip(), call['args'][1])

    def test_the_build_and_its_recommendation_are_kept(self):
        done = self.build()
        self.assertIn('RECOMMEND: alternative', done.stdout)
        self.assertEqual(self.git('diff', '--name-only', 'main', 'refs/alternatives/feature').split(), ['other.py'])
        entry, = self.entries()
        self.assertEqual((entry['recommended'], entry['api_cost'], entry['branch'], entry['model']),
                         ('alternative', 1.25, 'feature', 'claude-fable-5-2'))
        with open(self.calls) as f:
            self.assertEqual([call['args'][3] for call in map(json.loads, f)], ['claude-fable-5-2'])
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual([name for name in os.listdir(self.top) if name.startswith('build-')], [])

    def test_a_builder_that_finds_nothing_better_is_logged(self):
        self.builder(commits=False)
        done = self.build()
        self.assertEqual(done.returncode, 0)
        self.assertIn('Nothing was built.', done.stdout)
        entry, = self.entries()
        self.assertEqual((entry['recommended'], entry['alternative']), ('original', entry['start']))


class TestDecide(Alternatives):
    def decide(self, branch, *args):
        return self.alternatives('decide', branch, branch, *args)

    def test_a_choice_needs_a_build_and_a_reason(self):
        self.assertNotEqual(self.decide('feature', 'original', 'clearer').returncode, 0)
        self.build()
        self.assertNotEqual(self.decide('feature', 'original', ' ').returncode, 0)
        self.assertEqual(self.decide('feature', 'original', 'clearer').returncode, 0)

    def test_stats_set_the_recommendation_against_the_choice(self):
        self.build()
        self.decide('feature', 'dropped', 'only shorter')
        self.git('branch', 'chore')
        self.decide('chore', 'skipped', 'generated code')
        done = self.alternatives('stats')
        self.assertIn('1 built, 1 skipped, $1.25', done.stdout)
        self.assertRegex(done.stdout, r'alternative +0 +0 +0 +1 +0\n')
        self.assertIn('only shorter', done.stdout)


if __name__ == '__main__':
    unittest.main()
