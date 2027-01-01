import json
import os
import re
import subprocess
import sys
import unittest

from test_pr_gate import CODE, ENV, HOOKS, Base

SCRIPT = os.path.join(HOOKS, 'alternatives.py')


class Alternatives(Base):
    decided = ()

    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})

    def alternatives(self, *args):
        env = dict(self.env, TMPDIR=self.top)
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=self.repo, env=env, capture_output=True, text=True)

    def prepare(self):
        done = self.alternatives('build', 'main', 'feature', 'feature', 'claude-fable-5-2')
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return re.search(r'^Folder: (.+)$', done.stdout, re.M)[1]

    def write(self, clone, commit=True):
        with open(os.path.join(clone, 'other.py'), 'w') as f:
            f.write('other = 1\n')
        if commit:
            subprocess.run('git add -A && git commit -q -m build', shell=True, cwd=clone, env=ENV, check=True)

    def finish(self, clone, recommend='alternative', message=None, **fields):
        message = message or 'Compared.\n\nBUILT %s\nRECOMMEND: %s' % (clone, recommend)
        return self.send('SubagentStop', agent_type='sibson-skills:alternative-builder', last_assistant_message=message, **fields)

    def build(self):
        clone = self.prepare()
        self.write(clone)
        self.assertIsNone(self.finish(clone))

    def entries(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line) for line in f]


class TestBuild(Alternatives):
    def test_the_builder_starts_from_the_base_with_the_original_beside_it(self):
        clone = self.prepare()
        self.assertEqual(sorted(os.listdir(clone)), ['.git', 'app.py'])
        refs = subprocess.run(['git', 'for-each-ref', '--format=%(refname) %(objectname)'], cwd=clone, capture_output=True, text=True).stdout
        self.assertIn('refs/heads/original ' + self.git('rev-parse', 'feature').strip(), refs)
        self.assertEqual(self.entries(), [])

    def test_the_build_and_its_recommendation_are_kept(self):
        self.build()
        self.assertEqual(self.git('diff', '--name-only', 'main', 'refs/alternatives/feature').split(), ['other.py'])
        entry, = self.entries()
        self.assertEqual((entry['recommended'], entry['branch'], entry['model']), ('alternative', 'feature', 'claude-fable-5-2'))
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual([name for name in os.listdir(self.top) if name.startswith('build-')], [])

    def test_a_builder_that_finds_nothing_better_is_logged(self):
        self.assertIsNone(self.finish(self.prepare(), 'original'))
        entry, = self.entries()
        self.assertEqual((entry['recommended'], entry['alternative']), ('original', entry['start']))

    def test_uncommitted_work_is_sent_back_and_kept(self):
        clone = self.prepare()
        self.write(clone, commit=False)
        self.assertIn('uncommitted', self.finish(clone)['reason'])
        self.assertIn('uncommitted', self.finish(clone, stop_hook_active=True)['systemMessage'])
        self.assertEqual(self.entries(), [])
        self.assertTrue(os.path.exists(os.path.join(clone, 'other.py')))

    def test_a_report_without_its_last_lines_is_sent_back(self):
        clone = self.prepare()
        self.assertIn('BUILT and RECOMMEND', self.finish(clone, message='RECOMMEND: original')['reason'])
        self.assertEqual(self.entries(), [])

    def test_a_folder_that_build_did_not_make_is_left_alone(self):
        self.assertIn('is not a folder', self.finish(self.repo)['reason'])
        self.assertTrue(os.path.exists(os.path.join(self.repo, 'app.py')))
        self.assertEqual(self.entries(), [])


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
        self.assertIn('1 built, 1 skipped, $0.00', done.stdout)
        self.assertRegex(done.stdout, r'alternative +0 +0 +0 +1 +0\n')
        self.assertIn('only shorter', done.stdout)


if __name__ == '__main__':
    unittest.main()
