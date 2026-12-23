import unittest

import collect_prs
import replay_prs


def node(commit, body='rename this', login='sibson', created='2026-12-10T10:00:00Z', line=7):
    return {'path': 'a.py', 'line': line, 'originalLine': 5, 'isOutdated': line is None, 'comments': {'nodes': [{
        'author': {'login': login} if login else None, 'body': body, 'createdAt': created,
        'diffHunk': '\n'.join(f'+line {n}' for n in range(20)),
        'originalCommit': {'oid': commit} if commit else None}]}}


def pull(number, merged, threads=(), changed=100):
    return {'number': number, 'mergedAt': merged, 'additions': changed, 'deletions': 0, 'baseRefOid': 'base',
            'headRefOid': f'head{number}', 'reviewThreads': {'nodes': list(threads)}}


class OwnThreadsTest(unittest.TestCase):
    def test_keeps_only_the_maintainers_own_words(self):
        threads = collect_prs.own_threads([
            node('c1'), node('c1', login='someone'), node('c1', login=None),
            node('c1', body=' 🤖 Claude Code: fixed in abc')], 'sibson')
        self.assertEqual([t['comment'] for t in threads], ['rename this'])

    def test_outdated_thread_falls_back_to_its_original_line_and_keeps_the_hunk_tail(self):
        thread, = collect_prs.own_threads([node('c1', line=None)], 'sibson')
        self.assertEqual((thread['line'], thread['outdated']), (5, True))
        self.assertEqual(thread['hunk'].splitlines(), [f'+line {n}' for n in range(12, 20)])


class PickCommitTest(unittest.TestCase):
    def threads(self, *nodes):
        return collect_prs.own_threads(nodes, 'sibson')

    def test_takes_the_commit_with_most_threads_and_counts_the_rest(self):
        commit, kept, dropped = collect_prs.pick_commit(self.threads(node('c1'), node('c2'), node('c2'), node(None)))
        self.assertEqual((commit, len(kept), dropped), ('c2', 2, 2))
        self.assertEqual(set(kept[0]), {'path', 'line', 'outdated', 'hunk', 'comment'})

    def test_a_tie_goes_to_the_commit_reviewed_first(self):
        commit, _, _ = collect_prs.pick_commit(self.threads(
            node('late', created='2026-12-11T00:00:00Z'), node('early', created='2026-12-10T00:00:00Z')))
        self.assertEqual(commit, 'early')

    def test_no_commit_left_on_github_keeps_nothing(self):
        self.assertEqual(collect_prs.pick_commit(self.threads(node(None))), (None, [], 1))


class BuildTest(unittest.TestCase):
    def test_a_pull_request_with_no_maintainer_thread_is_unreviewed(self):
        reviewed, unreviewed = collect_prs.build([
            pull(2, '2026-12-10T00:00:00Z', [node('c1', login='someone')]),
            pull(1, '2026-12-10T00:00:00Z', [node('c1'), node('c0')])], 'sibson')
        self.assertEqual([(pr['number'], pr['commit'], pr['dropped']) for pr in reviewed], [(1, 'c1', 1)])
        self.assertEqual(unreviewed, [
            {'number': 2, 'merged': '2026-12-10T00:00:00Z', 'changed': 100, 'base': 'base', 'commit': 'head2'}])


class TrendTest(unittest.TestCase):
    def test_counts_by_iso_week_with_dropped_threads_included(self):
        reviewed, unreviewed = collect_prs.build([
            pull(1, '2026-12-13T23:00:00Z', [node('c1'), node('c1'), node('c0')], changed=300),
            pull(2, '2026-12-14T01:00:00Z'),
            pull(3, '2026-12-12T00:00:00Z', changed=60)], 'sibson')
        self.assertEqual(collect_prs.trend(reviewed, unreviewed), [
            {'week': '2026-W50', 'merged': 2, 'reviewed': 1, 'threads': 3, 'changed': 360,
             'threads_per_reviewed': 3.0, 'changed_per_thread': 120},
            {'week': '2026-W51', 'merged': 1, 'reviewed': 0, 'threads': 0, 'changed': 100,
             'threads_per_reviewed': None, 'changed_per_thread': None}])


class TallyTest(unittest.TestCase):
    def test_sums_verdicts_and_noise_per_variant(self):
        def graded(*verdicts, unmatched):
            return {'results': [{'verdict': v} for v in verdicts], 'unmatched': unmatched, 'findings': 9}

        table = replay_prs.tally([
            ('none', graded('full', 'missed', unmatched=4)), ('none', graded('partial', unmatched=1)),
            ('none', {'findings': 6}), ('checklist', graded('full', unmatched=0))])
        self.assertEqual(table['none'], {'threads': 3, 'full': 1, 'partial': 1, 'unmatched': 5, 'reviewed': 2,
                                         'findings': 6, 'unreviewed': 1})
        self.assertEqual((table['checklist']['full'], table['checklist']['unreviewed']), (1, 0))


if __name__ == '__main__':
    unittest.main()
