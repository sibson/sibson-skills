import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HOOKS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(HOOKS, 'pr_gate.py')
ENV = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
           GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com', PYTHONDONTWRITEBYTECODE='1')
CODE = ''.join('x%d = %d\n' % (i, i) for i in range(10))
OPEN = 'gh pr create --title t --body-file b'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_format_only import AFTER, BEFORE  # noqa: E402


class Base(unittest.TestCase):
    decided = ('feature', 'top')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.top, 'repo')
        self.log = os.path.join(self.top, 'config', 'alternatives.jsonl')
        self.bin = os.path.join(self.top, 'bin')
        os.mkdir(self.bin)
        self.env = dict(ENV, CLAUDE_CONFIG_DIR=os.path.join(self.top, 'config'), PATH=self.bin + os.pathsep + ENV['PATH'])
        os.mkdir(self.repo)
        self.bare('o')
        self.executable('gh', 'print("main")')
        self.git('init', '-q', '-b', 'main')
        self.git('remote', 'add', 'origin', os.path.join(self.top, 'o', 'project.git'))
        self.commit({'app.py': 'start = 1\n'})
        self.push('main')
        self.git('remote', 'set-head', 'origin', 'main')
        self.git('checkout', '-q', '-b', 'feature')
        for branch in self.decided:
            self.decide(branch, commit='')

    def bare(self, owner):
        path = os.path.join(self.top, owner, 'project.git')
        subprocess.run(['git', 'init', '-q', '--bare', path], check=True, env=ENV)
        return path

    def decide(self, branch, commit=None):
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        with open(self.log, 'a') as f:
            f.write(json.dumps({'repo': os.path.join(self.repo, '.git'), 'branch': branch, 'choice': 'skipped',
                                'commit': self.git('rev-parse', 'HEAD').strip() if commit is None else commit}) + '\n')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, env=ENV, check=True, capture_output=True, text=True).stdout

    def push(self, branch):
        self.git('push', '-q', 'origin', branch)

    def commit(self, files):
        for name, text in files.items():
            path = os.path.join(self.repo, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w') as f:
                f.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'change')

    def executable(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, 'w') as f:
            f.write('#!%s\nimport json, sys\n%s\n' % (sys.executable, body))
        os.chmod(path, 0o755)

    def configure(self, text):
        self.git('checkout', '-q', 'main')
        self.commit({'.claude/pr-gate.json': text if isinstance(text, str) else json.dumps(text)})
        self.push('main')
        self.git('checkout', '-q', 'feature')
        self.git('rebase', '-q', 'main')

    def send(self, name, **fields):
        event = json.dumps(dict({'hook_event_name': name, 'cwd': self.repo}, **fields))
        done = subprocess.run(['/bin/sh', os.path.join(HOOKS, 'pr-gate.sh')], input=event, env=self.env, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return json.loads(done.stdout) if done.stdout else None

    def tool(self, name, tool_input, **fields):
        answer = self.send('PreToolUse', tool_name=name, tool_input=tool_input, **fields)
        if answer is None:
            return None
        self.assertEqual(answer['hookSpecificOutput']['permissionDecision'], 'deny')
        return answer['hookSpecificOutput']['permissionDecisionReason']

    def reason(self, command=OPEN, **fields):
        return self.tool('Bash', {'command': command}, **fields)

    def simplify(self, *args, summary='Nothing to change.\n', skill='simplify', folder=None, **fields):
        if skill:
            self.send('PostToolUse', tool_name='Skill', tool_input={'skill': skill}, **fields)
        path = os.path.join(self.top, 'summary.md')
        with open(path, 'w') as f:
            f.write(summary)
        return subprocess.run([sys.executable, GATE, 'done', path, *args], cwd=folder or self.repo, env=self.env, capture_output=True, text=True)

    def review(self, start='main', end='HEAD', verdict='pass', message=None, agent='sibson-skills:pr-reviewer', **fields):
        start, end = (self.git('rev-parse', name).strip() for name in (start, end))
        if message is None:
            message = 'No problems.\n\nREVIEWED %s %s..%s\nVERDICT: %s' % (self.repo, start[:12], end, verdict)
        return self.send('SubagentStop', agent_type=agent, last_assistant_message=message, **fields)

    def both(self, end='HEAD', cwd=None):
        self.assertEqual(self.simplify(folder=cwd, cwd=cwd or self.repo).returncode, 0)
        self.assertIsNone(self.review(end=end))


class TestOrder(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})

    def test_simplify_then_review_then_open(self):
        self.assertIn('/simplify has not been over', self.reason())
        self.simplify()
        self.assertIn('no independent reviewer', self.reason())
        self.review()
        self.assertIsNone(self.reason())

    def test_a_review_alone_is_not_enough(self):
        self.review()
        self.assertIn('/simplify', self.reason())

    def test_a_code_change_needs_both_again_over_the_new_commits(self):
        self.both()
        reviewed = self.git('rev-parse', '--short=12', 'HEAD').strip()
        self.commit({'new.py': CODE + 'late = 1\n'})
        end = self.git('rev-parse', '--short=12', 'HEAD').strip()
        self.assertIn('git diff %s %s' % (reviewed, end), self.reason())
        self.simplify()
        self.assertIn('the range %s..%s' % (reviewed, end), self.reason())
        self.review(start=reviewed)
        self.assertIsNone(self.reason())

    def test_a_review_of_part_of_the_change_is_not_enough(self):
        first = self.git('rev-parse', 'HEAD').strip()
        self.commit({'more.py': CODE})
        self.simplify()
        self.review(start=first)
        self.assertIn('no independent reviewer', self.reason())

    def test_docs_and_a_rebase_keep_both(self):
        self.both()
        self.commit({'README.md': CODE})
        self.git('checkout', '-q', 'main')
        self.commit({'other.py': CODE})
        self.push('main')
        self.git('checkout', '-q', 'feature')
        self.git('rebase', '-q', 'main')
        self.assertIsNone(self.reason())

    def test_a_changed_binary_file_needs_both_again(self):
        self.commit({'data.bin': 'a\0b'})
        self.both()
        self.commit({'data.bin': 'a\0c'})
        self.assertIsNotNone(self.reason())

    def test_another_worktree_of_the_repository_sees_the_record(self):
        self.both()
        self.git('checkout', '-q', 'main')
        other = os.path.join(self.top, 'other')
        self.git('worktree', 'add', '-q', other, 'feature')
        self.assertIsNone(self.reason(cwd=other))


class TestFormatOnly(Base):
    def setUp(self):
        super().setUp()
        self.git('checkout', '-q', 'main')
        self.commit({'load.py': BEFORE})
        self.push('main')
        self.git('checkout', '-q', 'feature')
        self.git('rebase', '-q', 'main')

    def test_a_reformatted_file_needs_nothing(self):
        self.commit({'load.py': AFTER})
        self.assertIsNone(self.reason())

    def test_a_code_change_in_it_is_gated(self):
        self.commit({'load.py': AFTER.replace('retries=3', 'retries=4')})
        self.assertIn('/simplify', self.reason())

    def test_a_comment_change_in_it_is_gated(self):
        self.commit({'load.py': AFTER.replace('slow mount', 'slow disk')})
        self.assertIn('/simplify', self.reason())

    def test_a_new_file_is_gated(self):
        self.commit({'more.py': AFTER})
        self.assertIn('/simplify', self.reason())

    def test_reformatted_lines_do_not_count_towards_an_alternative(self):
        os.remove(self.log)
        self.commit({'load.py': AFTER})
        self.commit({'load.py': AFTER.replace('retries=3', 'retries=4')})
        self.assertIn('/simplify has not', self.reason())

    def test_code_beside_reformatted_lines_still_counts(self):
        os.remove(self.log)
        self.commit({'load.py': AFTER + CODE})
        self.assertIn('adds 10 source lines', self.reason())

    def test_a_ruff_that_cannot_be_fetched_is_tried_once(self):
        calls = os.path.join(self.top, 'calls')
        self.executable('uvx', 'open(%r, "a").write("x")\nsys.exit(1)' % calls)
        os.remove(self.log)
        self.commit({'load.py': AFTER, 'app.py': CODE})
        self.assertIn('no alternative', self.reason())
        with open(calls) as f:
            self.assertEqual(f.read(), 'x')

    def test_a_moved_submodule_is_gated(self):
        os.mkdir(os.path.join(self.repo, 'sub'))
        first, second = (self.git('rev-parse', name).strip() for name in ('main~1', 'main'))
        self.git('update-index', '--add', '--cacheinfo', '160000,%s,sub' % first)
        self.git('commit', '-q', '-m', 'add')
        self.git('push', '-q', 'origin', 'HEAD:main')
        self.git('update-index', '--cacheinfo', '160000,%s,sub' % second)
        self.git('commit', '-q', '-m', 'move')
        self.assertIn('/simplify', self.reason())

    def test_a_mode_change_is_gated(self):
        os.chmod(os.path.join(self.repo, 'load.py'), 0o755)
        self.commit({})
        self.assertIn('/simplify', self.reason())


class TestReview(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})
        self.simplify()

    def test_a_failed_review_blocks_until_one_passes(self):
        self.review(verdict='fail')
        self.assertIn('found problems', self.reason())
        self.review()
        self.assertIsNone(self.reason())

    def test_a_failed_review_still_counts_after_a_docs_commit(self):
        self.review()
        self.review(verdict='fail')
        self.commit({'README.md': CODE})
        self.assertIn('found problems', self.reason())

    def test_a_pass_that_a_later_failure_replaced_is_not_built_on(self):
        self.review()
        self.review(verdict='fail')
        failed = self.git('rev-parse', 'HEAD').strip()
        self.commit({'new.py': CODE + 'fixed = 1\n'})
        self.simplify()
        self.review(start=failed)
        self.assertIn('the range %s..' % self.git('rev-parse', '--short=12', 'main').strip(), self.reason())

    def test_other_agents_do_not_count(self):
        self.review(agent='general-purpose')
        self.assertIsNotNone(self.reason())

    def test_a_report_without_a_verdict_is_sent_back_once_then_reported(self):
        self.assertEqual(self.review(message='Looks good.')['decision'], 'block')
        self.assertIn('not recorded', self.review(message='Looks good.', stop_hook_active=True)['systemMessage'])
        self.assertIsNotNone(self.reason())

    def test_a_range_that_does_not_exist_is_sent_back(self):
        message = 'REVIEWED %s %s..%s\nVERDICT: pass' % (self.repo, 'a' * 40, 'b' * 40)
        self.assertEqual(self.review(message=message)['decision'], 'block')

    def test_bold_and_code_marks_around_the_verdict_are_read(self):
        message = '`REVIEWED %s %s..%s`\n**VERDICT: pass**' % (
            self.repo, self.git('rev-parse', 'main').strip(), self.git('rev-parse', 'HEAD').strip())
        self.review(message=message)
        self.assertIsNone(self.reason())


class TestSimplify(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})

    def test_a_summary_without_a_run_is_refused(self):
        self.assertIn('has not run', self.simplify(skill=None).stderr)
        self.assertIn('has not run', self.simplify(skill='code-review').stderr)

    def test_a_run_the_user_typed_counts(self):
        self.send('UserPromptExpansion', command_name='simplify')
        self.assertEqual(self.simplify(skill=None).returncode, 0)

    def test_one_run_is_recorded_once(self):
        self.assertEqual(self.simplify().returncode, 0)
        self.assertNotEqual(self.simplify(skill=None).returncode, 0)

    def test_edits_must_be_committed_before_the_run_is_recorded(self):
        with open(os.path.join(self.repo, 'new.py'), 'a') as f:
            f.write('tidier = 1\n')
        self.assertIn('Commit', self.simplify().stderr)

    def test_an_empty_summary_is_refused(self):
        self.assertNotEqual(self.simplify(summary=' \n').returncode, 0)

    def test_a_stacked_branch(self):
        self.push('feature')
        self.git('checkout', '-q', '-b', 'top')
        self.commit({'top.py': CODE})
        self.simplify('--base', 'feature')
        self.review(start='feature')
        self.assertIsNone(self.reason('gh pr create -B feature --fill'))

    def test_a_stacked_branch_whose_parent_has_passed(self):
        self.both()
        self.push('feature')
        self.git('checkout', '-q', '-b', 'top')
        self.commit({'top.py': CODE})
        self.push('top')
        self.simplify('--base', 'feature')
        self.review(start='feature')
        self.assertIsNone(self.reason('gh pr create -B feature --fill'))
        self.assertIsNone(self.reason('gh pr create --fill'))

    def test_a_run_outside_the_checkout_says_where_to_run_it(self):
        self.assertIn('cd there', self.simplify(cwd=self.top).stderr)

    def test_a_run_counts_only_for_its_own_worktree(self):
        other = os.path.join(self.top, 'other')
        self.git('worktree', 'add', '-q', '-b', 'top', other, 'main')
        self.assertIn('has not run', self.simplify(cwd=other).stderr)
        self.assertEqual(self.simplify().returncode, 0)

    def test_check_says_what_is_left_without_opening_anything(self):
        def check():
            return subprocess.run([sys.executable, GATE, 'check'], cwd=self.repo, env=self.env, capture_output=True, text=True).stdout
        self.assertIn('/simplify has not been over', check())
        self.both()
        self.assertIn('Nothing is left', check())


class TestExempt(Base):
    def test_docs_and_lock_files(self):
        self.commit({'docs/a.md': CODE, 'uv.lock': CODE})
        self.assertIsNone(self.reason())

    def test_text_files_that_builds_read_are_code(self):
        self.commit({'requirements.txt': 'requests\n'})
        self.assertIsNotNone(self.reason())

    def test_only_the_lines_a_stacked_branch_adds(self):
        self.commit({'new.py': CODE})
        self.git('checkout', '-q', '-b', 'top')
        self.commit({'top.md': 'one\n'})
        self.assertIsNone(self.reason('gh pr create --base=feature --fill'))


class TestShellRoutes(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})
        self.push('feature')

    def test_commands_that_open_a_pull_request(self):
        for command in (
                'gh pr create --fill', 'git push -u origin feature && gh pr create --fill', 'git push\ngh pr new --fill',
                'X=`gh pr create --fill`', 'X=$(gh pr create --fill)', 'PR_LONG=1 gh -R o/project pr create --fill',
                'gh pr -R o/project create', 'gh stack submit', 'gh pr create --title "" --base main', 'gh pr create 2>&1 | tail -1',
                'gh pr create --body "$(cat <<\'EOF\'\nit\'s "fine"\nEOF\n)"', 'gh \\\n pr create',
                'gh api repos/o/project/pulls -f title=t -f head=feature -f base=main',
                'gh api -X POST /repos/{owner}/{repo}/pulls -f head=o:feature -f base=main',
                'gh api "repos/$REPO/pulls" -f head=feature -f base=main'):
            with self.subTest(command):
                self.assertIn('/simplify has not been over', self.reason(command) or '')

    def test_commands_it_cannot_check_are_refused(self):
        for command in ('URL="$(gh pr create --fill)"', "gh pr create --title 'it", 'gh pr create --head "$(git branch --show-current)"',
                        'gh api repos/o/r/pulls -f title=t', 'gh api repos/o/r/pulls --input body.json', 'gh pr ready',
                        'gh api -X POST repos/o/project/pulls/$N/ccr/ready_for_review',
                        'gh pr create -R o/elsewhere', 'gh api repos/o/project/pulls -f head=stranger:feature -f base=main'):
            with self.subTest(command):
                self.assertIn('PR gate:', self.reason(command) or '')

    def test_commands_that_open_no_pull_request(self):
        for command in ('gh pr view 5', 'gh pr create --help', 'gh pr create -h',
                        'git commit -m "refuse gh pr create without simplifying"',
                        "git commit -m 'refuse `gh pr create`'", "echo it's unbalanced", 'gh api repos/o/r/pulls',
                        'gh api repos/o/r/pulls/5/comments -f body=hi', 'gh api -X GET repos/o/r/pulls -f state=open',
                        'gh pr ready 5 --undo', 'cat <<EOF\ngh pr create\nEOF', 'gh pr list && gh issue create', 'rg "gh pr create" .',
                        'git commit -m "$(cat <<\'EOF\'\nRefuse\ngh pr create\nEOF\n)"'):
            with self.subTest(command):
                self.assertIsNone(self.reason(command))

    def test_a_repository_reached_with_cd(self):
        self.assertIn('/simplify', self.reason('(cd repo && gh pr create --fill)', cwd=self.top))
        self.assertIn('/simplify', self.reason('(cd /) && gh pr create --fill'))

    def test_a_folder_it_cannot_place_is_refused(self):
        for command in ('cd "$DIR" && gh pr create', 'cd nowhere && gh pr create'):
            with self.subTest(command):
                self.assertIn('which repository', self.reason(command))

    def test_a_branch_named_with_head(self):
        self.git('checkout', '-q', 'main')
        self.assertIn('needs checks', self.reason('gh pr create --head o:feature --fill'))

    def test_a_base_it_cannot_find(self):
        self.assertIn('nowhere', self.reason('gh pr create --base nowhere --fill'))

    def test_code_that_is_not_committed(self):
        self.both()
        with open(os.path.join(self.repo, 'new.py'), 'a') as f:
            f.write('late = 1\n')
        self.assertIn('uncommitted', self.reason())

    def test_a_commit_in_the_same_command(self):
        self.both()
        with open(os.path.join(self.repo, 'untracked.py'), 'w') as f:
            f.write(CODE)
        self.assertIn('before it opens', self.reason('git add -A && git commit -m x && gh pr create --fill'))
        self.assertIsNone(self.reason('git push && gh pr create --fill'))

    def test_a_draft_marked_ready(self):
        self.decide('feature')
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head')
        ready = ('gh pr ready 5 -R o/project', 'gh pr -R o/project ready 5', 'gh pr ready https://github.com/o/project/pull/5',
                 'gh pr ready 5 2>&1 | tail -3', 'gh pr ready 5 > /dev/null',
                 'gh api -X POST repos/o/project/pulls/5/ccr/ready_for_review')
        for command in ready:
            self.assertIn('/simplify', self.reason(command))
        self.both()
        for command in ready:
            self.assertIsNone(self.reason(command))
        self.assertIn('no pull request 6', self.reason('gh pr ready 6'))
        self.git('checkout', '-q', 'main')
        self.assertIsNone(self.reason('gh pr ready 5'))

    def test_a_pushed_commit_that_is_not_checked_out(self):
        self.decide('feature')
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head')
        self.git('checkout', '-q', 'main')
        for command in ('gh pr ready 5', 'gh pr create --head feature'):
            self.assertIn('cd to the checkout', self.reason(command))
        other = os.path.join(self.top, 'other')
        self.git('worktree', 'add', '-q', other, 'feature')
        self.assertIn('/simplify', self.reason('gh pr ready 5', cwd=other))
        self.both(end='feature', cwd=other)
        for command in ('gh pr ready 5', 'gh pr create --head feature'):
            self.assertIsNone(self.reason(command))

    def test_the_base_set_for_the_named_branch_is_used(self):
        self.git('push', '-q', 'origin', 'feature:remote-name', 'feature:release')
        self.git('fetch', '-q')
        self.git('config', 'branch.feature.gh-merge-base', 'release')
        self.decide('remote-name')
        self.assertIsNone(self.reason('gh pr create'))
        self.assertIn('/simplify', self.reason('gh pr create --head remote-name'))

    def test_a_branch_pushed_under_another_name(self):
        self.git('push', '-q', 'origin', 'feature:remote-name')
        self.decide('remote-name')
        for command in ('gh pr create --head remote-name', 'gh pr create --head o:remote-name'):
            self.assertIn('/simplify', self.reason(command))
        self.git('checkout', '-q', '--detach')
        self.assertIn('/simplify', self.reason('gh pr create --head feature'))
        self.both()
        self.assertIsNone(self.reason('gh pr create --head remote-name'))

    def test_the_base_of_a_draft_is_looked_up(self):
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head', 'feature:main', 'main:release')
        self.git('fetch', '-q')
        self.executable('gh', 'print("release" if sys.argv[1:3] == ["api", "repos/o/project/pulls/5"] else sys.exit(1))')
        self.assertIn('/simplify', self.reason('gh pr ready 5'))
        self.executable('gh', 'sys.exit("HTTP 404")')
        self.assertIn('HTTP 404', self.reason('gh pr ready 5'))

    def test_a_number_needs_the_very_repository(self):
        self.git('push', '-q', 'origin', 'main:refs/pull/5/head')
        self.assertIn('not a checkout of upstream/project', self.reason('gh pr ready https://github.com/upstream/project/pull/5'))

    def test_a_head_that_is_named_is_checked_as_pushed(self):
        self.commit({'new.py': CODE + 'fixed = 1\n'})
        self.both()
        self.assertIsNone(self.reason())
        self.assertIn('not pushed, push them', self.reason('gh pr create --head feature --fill'))
        self.push('feature')
        self.assertIsNone(self.reason('gh pr create --head feature --fill'))

    def test_a_push_in_the_same_command_as_a_route_that_uses_the_pushed_branch(self):
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head')
        self.both()
        for command in ('gh pr ready 5', 'gh api repos/o/project/pulls -f head=feature -f base=main', 'gh pr create --head feature'):
            self.assertIsNone(self.reason(command))
            self.assertIn('before it opens', self.reason('git push && ' + command))

    def test_a_branch_on_a_fork(self):
        self.git('remote', 'add', 'fork', self.bare('me'))
        self.git('push', '-q', 'fork', 'feature')
        self.git('push', '-q', 'origin', ':feature')
        self.assertIn('/simplify', self.reason('gh pr create --head me:feature --fill'))


class TestMcp(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})

    def open(self, tool='mcp__github__create_pull_request', **fields):
        return self.tool(tool, dict({'owner': 'o', 'repo': 'project', 'title': 't', 'head': 'feature', 'base': 'main'}, **fields))

    def test_it_needs_both_passes(self):
        self.push('feature')
        for tool in ('mcp__github__create_pull_request', 'mcp__plugin_github_github__create_pull_request'):
            self.assertIn('/simplify', self.open(tool))
        self.both()
        self.assertIsNone(self.open())

    def test_what_is_pushed_is_what_is_checked(self):
        self.both()
        self.assertIn('Push it first', self.open())
        self.push('feature')
        self.commit({'new.py': CODE + 'late = 1\n'})
        self.push('feature')
        self.assertIn('/simplify', self.open())
        self.git('reset', '-q', '--hard', 'HEAD~1')
        self.assertIn('not pushed, push them', self.open())

    def test_a_docs_change(self):
        self.git('reset', '-q', '--hard', 'main')
        self.commit({'a.md': CODE})
        self.push('feature')
        self.assertIsNone(self.open())

    def test_another_repository(self):
        self.push('feature')
        self.assertIn('not a checkout of o/elsewhere', self.open(repo='elsewhere'))

    def test_updating_a_pull_request_only_matters_when_it_becomes_ready(self):
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head')
        update = 'mcp__github__update_pull_request'
        self.assertIsNone(self.tool(update, {'owner': 'o', 'repo': 'project', 'pullNumber': 5, 'title': 'x'}))
        self.assertIn('/simplify', self.tool(update, {'owner': 'o', 'repo': 'project', 'pullNumber': 5, 'draft': False}))

    def test_the_matcher_covers_every_server_and_nothing_else(self):
        with open(os.path.join(HOOKS, 'hooks.json')) as f:
            matcher, = [e['matcher'] for e in json.load(f)['hooks']['PreToolUse'] if 'mcp' in e['matcher']]
        for tool in ('mcp__github__create_pull_request', 'mcp__a_b__create_pull_request', 'mcp__x__createPullRequest',
                     'mcp__github__update_pull_request'):
            self.assertTrue(re.search(matcher, tool), tool)
        for tool in ('mcp__github__create_pull_request_review', 'mcp__github__list_pull_requests', 'mcp__github__merge_pull_request',
                     'Bash'):
            self.assertFalse(re.search(matcher, tool), tool)


class TestConfig(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})

    def test_passes_can_be_turned_off(self):
        self.configure({'simplify': False})
        self.assertIn('no independent reviewer', self.reason())
        self.configure({'simplify': False, 'review': False})
        self.assertIsNone(self.reason())

    def test_more_paths_can_be_exempt(self):
        self.configure({'exempt': ['new.*']})
        self.assertIsNone(self.reason())

    def test_a_review_guide_is_read_from_the_base(self):
        self.configure({'simplify': False, 'review_guide': 'docs/review.md'})
        self.assertIn('git show %s:docs/review.md' % self.git('rev-parse', '--short=12', 'main').strip(), self.reason())

    def test_a_branch_cannot_loosen_its_own_gate(self):
        self.commit({'.claude/pr-gate.json': json.dumps({'simplify': False, 'review': False})})
        self.assertIn('/simplify', self.reason())

    def test_a_bad_file_on_the_branch_is_refused(self):
        for text, why in (('{', 'not valid JSON'), ('[]', 'JSON object'), ('{"reveiw": false}', 'unknown setting, reveiw'),
                          ('{"review": "no"}', 'bad value for review'), ('{"alternative_min_lines": 0}', 'bad value')):
            with self.subTest(text):
                self.commit({'.claude/pr-gate.json': text})
                self.assertIn(why, self.reason())

    def test_a_branch_that_repairs_a_bad_file_gets_the_defaults(self):
        self.configure('{')
        self.assertIn('not valid JSON', self.reason())
        self.commit({'.claude/pr-gate.json': '{"review": false}'})
        self.assertIn('/simplify', self.reason())


class TestAlternative(Base):
    decided = ()

    def test_the_alternative_comes_first(self):
        self.commit({'new.py': CODE})
        start, end = (self.git('rev-parse', '--short=12', b).strip() for b in ('main', 'feature'))
        self.assertIn('alternatives.py build %s %s feature opus' % (start, end), self.reason())
        self.assertIn("feature 'claude-opus-4-6[1m]'", self.reason(model='claude-opus-4-6[1m]'))
        self.decide('feature')
        self.assertIn('/simplify has not been over', self.reason())

    def test_it_is_decided_once_for_a_branch(self):
        self.commit({'new.py': CODE})
        self.decide('feature')
        self.simplify()
        self.commit({'more.py': CODE})
        self.assertNotIn('alternatives.py', self.reason())

    def reuse_the_branch_after(self, *merge):
        self.commit({'new.py': CODE})
        self.decide('feature')
        self.commit({'new.py': CODE.replace('x', 'simplified')})
        self.assertNotIn('alternatives.py', self.reason())
        self.git('checkout', '-q', 'main')
        self.git('merge', '-q', *merge, 'feature')
        self.git('commit', '-q', '--allow-empty', '-m', 'squashed')
        self.push('main')
        self.git('checkout', '-q', '-B', 'feature', 'main')
        self.commit({'again.py': CODE})
        self.git('commit', '-q', '--amend', '--no-edit', '--date', '2099-01-01T00:00:00Z')
        self.assertIn('alternatives.py build', self.reason())

    def test_a_branch_name_used_again_after_a_merge_needs_its_own(self):
        self.reuse_the_branch_after('--no-ff', '-m', 'merge')

    def test_a_branch_name_used_again_after_a_squash_needs_its_own(self):
        self.reuse_the_branch_after('--squash')

    def test_a_decision_survives_rewriting_the_branch(self):
        self.commit({'new.py': CODE})
        self.decide('feature')
        self.git('checkout', '-q', 'main')
        self.commit({'base.py': CODE})
        self.push('main')
        self.git('checkout', '-q', 'feature')
        self.git('rebase', '-q', 'main')
        self.git('commit', '-q', '--amend', '-m', 'reworded')
        self.assertNotIn('alternatives.py', self.reason())

    def test_a_decision_follows_the_commit(self):
        self.commit({'new.py': CODE})
        decide = re.search(r'python3 (\S+ decide \S+ \S+) ', self.reason())[1].split()
        self.git('checkout', '-q', '-b', 'second', 'main')
        self.commit({'second.py': CODE})
        self.assertEqual(subprocess.run([sys.executable, *decide, 'skipped', 'test'], cwd=self.repo, env=self.env).returncode, 0)
        self.assertIn('alternatives.py build', self.reason())
        self.git('checkout', '-q', 'feature')
        self.both()
        self.git('push', '-q', 'origin', 'feature:refs/pull/5/head')
        self.git('tag', 'feature')
        self.assertIsNone(self.reason())
        self.git('branch', '-m', 'better-name')
        self.assertIsNone(self.reason())
        self.git('commit', '-q', '--allow-empty', '-m', 'not pushed')
        self.assertIsNone(self.reason('gh pr ready 5'))
        self.git('checkout', '-q', 'main')
        self.git('branch', '-q', '-D', 'better-name')
        self.assertIsNone(self.reason('gh pr ready 5'))
        self.git('checkout', '-q', '-b', 'unrelated')
        self.commit({'other.py': CODE})
        self.assertIn('alternatives.py build', self.reason())

    def test_small_changes_tests_and_deletions_do_not_need_one(self):
        for files in ({'new.py': 'one = 1\n' * 9}, {'tests/unit/data.py': CODE, 'test_a.py': CODE}, {'app.py': ''}):
            with self.subTest(files):
                self.git('reset', '-q', '--hard', 'main')
                self.commit(files)
                self.assertIn('/simplify has not been over', self.reason())

    def test_a_repository_can_opt_out(self):
        self.commit({'new.py': CODE})
        self.configure({'alternative_min_lines': None})
        self.assertIn('/simplify has not been over', self.reason())


class TestCrash(Base):
    def shell(self, event, hooks=HOOKS, **env):
        return subprocess.run(['/bin/sh', os.path.join(hooks, 'pr-gate.sh')], input=event if isinstance(event, str) else json.dumps(event),
                              env=dict(self.env, **env), capture_output=True, text=True)

    def event(self, command):
        return {'hook_event_name': 'PreToolUse', 'tool_name': 'Bash', 'cwd': self.repo, 'tool_input': {'command': command}}

    def broken(self):
        hooks = os.path.join(self.top, 'hooks')
        shutil.copytree(HOOKS, hooks)
        with open(os.path.join(hooks, 'alternatives.py'), 'w') as f:
            f.write('raise RuntimeError("it \\"broke\\"")\n')
        return hooks

    def test_a_working_gate_passes_its_answer_through(self):
        self.commit({'new.py': CODE})
        done = self.shell(self.event(OPEN))
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)['hookSpecificOutput']['permissionDecision'], 'deny')
        self.assertEqual(self.shell(self.event('ls')).stdout, '')

    def test_a_crash_blocks_a_pull_request_and_says_why(self):
        hooks = self.broken()
        mcp = dict(self.event(''), tool_name='mcp__github__create_pull_request')
        for event in (self.event(OPEN), self.event('ls\ngh -R o/r pr create'), self.event('gh api repos/o/r/pulls -f a=b'), mcp):
            done = self.shell(event, hooks)
            self.assertEqual(done.returncode, 2)
            self.assertIn('RuntimeError: it broke', done.stderr)

    def test_a_crash_on_anything_else_lets_it_run(self):
        hooks = self.broken()
        for event in (self.event('ls -l'), self.event('echo "walk through the stack trace"'), self.event('git commit -m "Weigh the pr cost"'),
                      self.event('gh pr view 5')):
            done = self.shell(event, hooks)
            self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_a_crash_while_recording_warns(self):
        done = self.shell({'hook_event_name': 'SubagentStop', 'last_assistant_message': 'gh pr create'}, self.broken())
        self.assertEqual(done.returncode, 0)
        self.assertIn('RuntimeError: it broke', json.loads(done.stdout)['systemMessage'])

    def test_a_missing_python_blocks_a_pull_request(self):
        for name in ('cat', 'dirname', 'tail', 'tr', 'grep'):
            os.symlink(shutil.which(name), os.path.join(self.bin, name))
        done = self.shell(self.event(OPEN), PATH=self.bin)
        self.assertEqual(done.returncode, 2)
        self.assertIn('python3', done.stderr)

    def test_an_event_it_cannot_read_is_reported(self):
        done = self.shell('not json')
        self.assertEqual(done.returncode, 0)
        self.assertIn('JSONDecodeError', json.loads(done.stdout)['systemMessage'])


class TestRun(Base):
    def setUp(self):
        super().setUp()
        self.commit({'new.py': CODE})
        self.calls = os.path.join(self.top, 'calls')
        self.claude('''open('new.py', 'a').write('late = 1\\n')
print(json.dumps({'is_error': False, 'result': 'Reused a helper.'}))''')

    def claude(self, body):
        self.executable('claude', 'open(%r, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n%s' % (self.calls, body))

    def run_passes(self, start='main', end='feature'):
        return subprocess.run([sys.executable, GATE, 'run', start, end], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_two_haiku_passes_edit_the_checkout_and_count_as_a_run(self):
        done = self.run_passes()
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        with open(self.calls) as f:
            calls = [json.loads(line) for line in f]
        self.assertEqual(len(calls), 2)
        for call in calls:
            self.assertTrue(call[1].startswith('/simplify '))
            self.assertEqual(call[call.index('--model') + 1], 'haiku')
        self.assertIn('git diff feature', calls[1][1])
        self.assertEqual(self.git('diff', '--numstat').split(), ['2', '0', 'new.py'])
        self.git('commit', '-qam', 'simplify')
        self.assertEqual(self.simplify(skill=None).returncode, 0)

    def test_a_failed_pass_stops_the_run_and_does_not_count(self):
        self.claude("print(json.dumps({'is_error': True, 'result': 'Not signed in.'}))")
        self.assertIn('Not signed in.', self.run_passes().stderr)
        with open(self.calls) as f:
            self.assertEqual(len(f.readlines()), 1)
        self.assertNotEqual(self.simplify(skill=None).returncode, 0)

    def test_uncommitted_work_is_refused(self):
        with open(os.path.join(self.repo, 'mine.py'), 'w') as f:
            f.write('mine = 1\n')
        self.assertIn('Commit', self.run_passes().stderr)

    def test_a_branch_that_is_not_checked_out_is_refused(self):
        self.git('checkout', '-q', 'main')
        self.assertIn('Check out', self.run_passes().stderr)


if __name__ == '__main__':
    unittest.main()
