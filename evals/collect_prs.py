import argparse
import json
import subprocess
from collections import Counter
from datetime import date

from harness import HERE, WORK, git

BOT = '🤖 Claude Code:'
QUERY = '''
query($q: String!, $endCursor: String) {
  search(query: $q, type: ISSUE, first: 50, after: $endCursor) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number mergedAt additions deletions baseRefOid headRefOid
      reviewThreads(first: 100) { nodes {
        path line originalLine isOutdated
        comments(first: 1) { nodes { author { login } body diffHunk createdAt originalCommit { oid } } }
      } }
    } }
  }
}
'''


def store(url):
    path = WORK / 'review-replay' / 'git' / url.rsplit('/', 1)[-1]
    if not path.exists():
        path.mkdir(parents=True)
        git(path, 'init', '-q', '--bare')
    return path


def own_threads(nodes, maintainer):
    threads = []
    for node in nodes:
        first = node['comments']['nodes'][0]
        if (first['author'] or {}).get('login') != maintainer or first['body'].lstrip().startswith(BOT):
            continue
        threads.append({
            'path': node['path'], 'line': node['line'] or node['originalLine'], 'outdated': node['isOutdated'],
            'hunk': '\n'.join(first['diffHunk'].splitlines()[-8:]), 'comment': first['body'],
            'commit': (first['originalCommit'] or {}).get('oid'), 'created': first['createdAt']})
    return threads


def pick_commit(threads):
    counts = Counter(t['commit'] for t in threads if t['commit'])
    if not counts:
        return None, [], len(threads)
    first_seen = {c: min(t['created'] for t in threads if t['commit'] == c) for c in counts}
    commit = min(counts, key=lambda c: (-counts[c], first_seen[c]))
    kept = [{k: t[k] for k in ('path', 'line', 'outdated', 'hunk', 'comment')} for t in threads if t['commit'] == commit]
    return commit, kept, len(threads) - len(kept)


def build(nodes, maintainer):
    reviewed, unreviewed = [], []
    for node in sorted(nodes, key=lambda n: n['number']):
        pr = {'number': node['number'], 'merged': node['mergedAt'],
              'changed': node['additions'] + node['deletions'], 'base': node['baseRefOid']}
        threads = own_threads(node['reviewThreads']['nodes'], maintainer)
        if threads:
            commit, kept, dropped = pick_commit(threads)
            reviewed.append({**pr, 'commit': commit, 'dropped': dropped, 'threads': kept})
        else:
            unreviewed.append({**pr, 'commit': node['headRefOid']})
    return reviewed, unreviewed


def trend(reviewed, unreviewed):
    weeks = {}
    for pr in reviewed + unreviewed:
        year, week, _ = date.fromisoformat(pr['merged'][:10]).isocalendar()
        row = weeks.setdefault(f'{year}-W{week:02d}', {'merged': 0, 'reviewed': 0, 'threads': 0, 'changed': 0})
        row['merged'] += 1
        row['changed'] += pr['changed']
        if 'threads' in pr:
            row['reviewed'] += 1
            row['threads'] += len(pr['threads']) + pr['dropped']
    return [{'week': week, **row,
             'threads_per_reviewed': round(row['threads'] / row['reviewed'], 1) if row['reviewed'] else None,
             'changed_per_thread': round(row['changed'] / row['threads']) if row['threads'] else None}
            for week, row in sorted(weeks.items())]


def main():
    parser = argparse.ArgumentParser(
        description="Collect a maintainer's merged pull requests and the review threads they left on them, "
        'write prs/<name>.json and print the weekly trend.')
    parser.add_argument('repo', help='owner/name on GitHub')
    parser.add_argument('--maintainer', help='login whose pull requests and threads count (default: the owner)')
    parser.add_argument('--since', required=True, metavar='YYYY-MM-DD', help='merged on or after this day')
    parser.add_argument('--until', metavar='YYYY-MM-DD', help='merged on or before this day (default: today)')
    options = parser.parse_args()
    maintainer = options.maintainer or options.repo.split('/')[0]
    url = f'https://github.com/{options.repo}'
    search = (f'repo:{options.repo} is:pr is:merged author:{maintainer} '
              f"merged:{options.since}..{options.until or '*'}")
    pages = json.loads(subprocess.run(
        ['gh', 'api', 'graphql', '--paginate', '--slurp', '-f', f'query={QUERY}', '-f', f'q={search}'],
        capture_output=True, text=True, check=True).stdout)
    reviewed, unreviewed = build([n for page in pages for n in page['data']['search']['nodes']], maintainer)
    for pr in reviewed:
        pr['fetchable'] = bool(pr['commit']) and not subprocess.run(
            ['git', '-C', str(store(url)), 'fetch', '-q', url, pr['commit']], capture_output=True).returncode
    path = HERE / 'prs' / f"{options.repo.split('/')[1]}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        'repo': url, 'maintainer': maintainer, 'since': options.since, 'until': options.until,
        'reviewed': reviewed, 'unreviewed': unreviewed}, indent=1, ensure_ascii=False) + '\n')
    gone = [pr for pr in reviewed if not pr['fetchable']]
    print(f"{path.relative_to(HERE)}: {len(reviewed) + len(unreviewed)} merged, {len(reviewed)} reviewed, "
          f"{sum(len(pr['threads']) for pr in reviewed)} threads kept, {sum(pr['dropped'] for pr in reviewed)} "
          f"dropped on other commits, {len(gone)} reviewed commits gone {[pr['number'] for pr in gone]}")
    print('week      merged reviewed threads threads/reviewed changed/thread')
    for row in trend(reviewed, unreviewed):
        print(f"{row['week']} {row['merged']:7} {row['reviewed']:8} {row['threads']:7} "
              f"{row['threads_per_reviewed'] or '-':>16} {row['changed_per_thread'] or '-':>14}")


if __name__ == '__main__':
    main()
