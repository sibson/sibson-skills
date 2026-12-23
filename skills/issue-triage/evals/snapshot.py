#!/usr/bin/env python3
"""Freeze a GitHub issue, open-issue list or open-PR list into an eval fixture.

Usage:
    <fetch issue JSON>  | python snapshot.py --number 307 --as-of 2026-01-21
    <fetch issue list>  | python snapshot.py --list --as-of 2026-07-27
    <fetch PR list>     | python snapshot.py --prs --as-of 2026-07-27
    python snapshot.py --pr 659 --beside 658 660 --as-of 2026-12-15T03:00:00Z

Claude fetches the input with the GitHub MCP tools, which a script cannot
call, and pipes it in. For one issue that is the `get` response, or a JSON
object {"issue": <get>, "comments": [<get_comments>]}.

The fixture is written under fixtures/ relative to the working directory, so
run this from the project's evals folder.

An issue fixture drops state, close reason and labels, so a closed issue
cannot announce its own verdict; put the expected outcome in the case's
graders, which the agent cannot read. Pick an --as-of date before the
skill's first triage comment on the issue, or the fixture hands the agent a
previous run's answer.
"""

import argparse
import functools
import json
import pathlib
import sys
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / 'scripts'))

import triage_queue  # noqa: E402

backlog = triage_queue.backlog

VERDICT_FIELDS = ('state', 'state_reason', 'closed_at', 'closed_by', 'labels')

KEEP_ISSUE = ('number', 'title', 'body', 'user', 'created_at', 'comments')
# The idempotency check reads who wrote the newest comment.
KEEP_COMMENT = ('user', 'created_at', 'body')


# A backlog fixture keeps the labels and updated_at an issue fixture drops,
# because the batch selects the least-recently-updated issues carrying no
# triage label.
KEEP_LISTED = ('number', 'title', 'user', 'created_at', 'updated_at', 'labels', 'comments')

# A PR fixture keeps state and draft, because whether a PR is open and ready
# for review is what the open-PR check judges.
KEEP_PR = ('number', 'title', 'body', 'user', 'state', 'draft', 'created_at', 'updated_at')


def prune(obj, keep):
    return {k: obj[k] for k in keep if k in obj}


def build_list(raw, as_of):
    issues = raw.get('issues', raw) if isinstance(raw, dict) else raw
    return {
        '_comment': (
            f'Eval fixture: open-issue backlog frozen as of {as_of or "now"}. '
            'Treat as the authoritative issue list in place of the live API.'
        ),
        'as_of': as_of,
        'issue_count': len(issues),
        'issues': [prune(i, KEEP_LISTED) for i in issues],
    }


def open_at(pr, as_of):
    if not as_of or 'closed_at' not in pr:
        return True
    return pr.get('created_at', '') <= as_of and not (pr['closed_at'] and pr['closed_at'] <= as_of)


def build_prs(raw, as_of):
    prs = raw.get('pull_requests', raw) if isinstance(raw, dict) else raw
    prs = [{**p, 'state': 'open'} if 'closed_at' in p else p for p in prs if open_at(p, as_of)]
    return {
        '_comment': (
            f'Eval fixture: open pull requests frozen as of {as_of or "now"}. '
            'Treat as the authoritative list of open PRs in place of the live '
            'API when checking whether a fix is already proposed.'
        ),
        'as_of': as_of,
        'pr_count': len(prs),
        'pull_requests': [prune(p, KEEP_PR) for p in prs],
    }


HERE = pathlib.Path(__file__).resolve().parent

QUEUE_FIELDS = {
    'number', 'title', 'author', 'first_timer', 'opened', 'body', 'closes', 'no_linked_issue', 'cited_issues',
    'on_maintainer_issue', 'on_maintainer_only_issue', 'hours_after_issue', 'drive_by', 'unaccepted_feature',
    'author_activity', 'pushed', 'mergeable', 'checks', 'failing', 'failed_tests', 'awaiting_approval', 'files',
    'touches_tests', 'diff', 'diff_truncated', 'shares_files_with',
}


def head_at(pr, as_of):
    pushes = sorted((e for e in pr['timelineItems']['nodes'] if e and e['createdAt'] > as_of),
                    key=lambda e: e['createdAt'])
    if pushes:
        return pushes[0]['beforeCommit']['oid']
    commits = [c['commit'] for c in pr['commits']['nodes'] if c['commit']['committedDate'] <= as_of]
    return commits[-1]['oid'] if commits else pr['headRefOid']


def rollup_at(rollup, as_of):
    if not rollup:
        return None
    times = [c.get(k) or '' for c in rollup['contexts']['nodes'] for k in ('startedAt', 'completedAt', 'createdAt')]
    return None if any(t > as_of for t in times) else rollup


def awaiting_at(runs, as_of):
    return [r['name'] for r in runs if r['createdAt'] <= as_of
            and (r.get('conclusion') == 'action_required' or (r.get('startedAt') or '') > as_of)]


def association_at(association, merges, as_of):
    if merges and min(merges) > as_of:
        return 'FIRST_TIME_CONTRIBUTOR'
    return association


def issue_at(issue, as_of):
    edits = sorted((e for e in issue['userContentEdits']['nodes'] if e['editedAt'] <= as_of and e['diff'] is not None),
                   key=lambda e: e['editedAt'])
    labels = set()
    for e in sorted((e for e in issue['timelineItems']['nodes'] if e['createdAt'] <= as_of),
                    key=lambda e: e['createdAt']):
        (labels.add if e['__typename'] == 'LabeledEvent' else labels.discard)(e['label']['name'])
    comments = [c for c in issue['comments']['nodes'] if c['createdAt'] <= as_of]
    return {
        'number': issue['number'], 'title': issue['title'], 'createdAt': issue['createdAt'],
        'author': issue['author'], 'body': edits[-1]['diff'] if edits else issue['body'],
        'labels': {'nodes': [{'name': n} for n in sorted(labels)]}, 'comments': {'nodes': comments[-3:]},
    }


def pr_at(pr, as_of, head, commit, files, merges):
    live = head == pr['headRefOid'] and pr['state'] == 'OPEN'
    return {
        'number': pr['number'], 'title': pr['title'], 'isDraft': pr['isDraft'], 'body': pr['body'],
        'mergeable': pr['mergeable'] if live else 'UNKNOWN', 'headRefOid': head,
        'authorAssociation': association_at(pr['authorAssociation'], merges, as_of),
        'author': pr['author'], 'createdAt': pr['createdAt'],
        'closingIssuesReferences': {'nodes': [issue_at(i, as_of) for i in pr['closingIssuesReferences']['nodes']]},
        'files': {'nodes': [{'path': f['filename'], 'additions': f['additions'], 'deletions': f['deletions']}
                            for f in files]},
        'commits': {'nodes': [{'commit': {'committedDate': commit['committedDate'],
                                          'statusCheckRollup': rollup_at(commit['statusCheckRollup'], as_of)}}]},
        'comments': {'nodes': [c for c in pr['comments']['nodes'] if c['createdAt'] <= as_of]},
        'reviews': {'nodes': [r for r in pr['reviews']['nodes'] if (r['submittedAt'] or '') <= as_of]},
    }


def graphql(query, repo, **variables):
    owner, name = repo.split('/', 1)
    args = ['api', 'graphql', '-F', f'query=@{HERE / query}', '-f', f'owner={owner}', '-f', f'name={name}']
    for key, value in variables.items():
        args += ['-F' if isinstance(value, int) else '-f', f'{key}={value}']
    return json.loads(backlog.gh(*args))['data']['repository']


@functools.lru_cache(maxsize=None)
def merge_dates(repo, login):
    merged = json.loads(backlog.gh('search', 'prs', '--repo', repo, '--author', login, '--merged',
                                   '--limit', '100', '--json', 'closedAt'))
    return tuple(m['closedAt'] for m in merged)


@functools.lru_cache(maxsize=None)
def activity_at(login, as_of):
    since = (triage_queue.when(as_of) - timedelta(days=triage_queue.ACTIVITY_DAYS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    found = json.loads(backlog.gh('search', 'prs', '--author', login, '--created', f'{since}..{as_of}',
                                  '--limit', '300', '--json', 'repository'))
    return {'days': triage_queue.ACTIVITY_DAYS, 'prs': len(found),
            'repos': len({p['repository']['nameWithOwner'] for p in found})}


def fetch_pr(repo, number, as_of):
    pr = graphql('pr_at.graphql', repo, number=number)['pullRequest']
    head = head_at(pr, as_of)
    commit = graphql('commit_at.graphql', repo, oid=head)['object']
    compare = f'repos/{repo}/compare/{pr["baseRefName"]}...{head}'
    files = json.loads(backlog.gh('api', compare))['files']
    login = pr['author']['login']
    runs = json.loads(backlog.gh('run', 'list', '--repo', repo, '--commit', head,
                                 '--json', 'name,conclusion,createdAt,startedAt'))
    node = pr_at(pr, as_of, head, commit, files, merge_dates(repo, login))
    frozen = {
        'author_activity': activity_at(login, as_of),
        **triage_queue.cap_diff(backlog.gh('api', '-H', 'Accept: application/vnd.github.diff', compare)),
    }
    if node['commits']['nodes'][0]['commit']['statusCheckRollup'] is None:
        awaiting = awaiting_at(runs, as_of)
        frozen.update(awaiting_approval=awaiting, checks='ACTION_REQUIRED' if awaiting else 'NONE')
    return node, frozen


def build_queue(project, number, beside, as_of):
    repo, maintainer = project['repo'], project['maintainer']
    fetched = {n: fetch_pr(repo, n, as_of) for n in [number, *beside]}
    waiting = triage_queue.waiting_prs({'pullRequests': {'nodes': [node for node, _ in fetched.values()]}},
                                       maintainer, repo, triage_queue.when(as_of))
    return {
        '_comment': (
            f'Eval fixture: the output of triage_queue.py frozen as of {as_of}, holding PR #{number} alone. '
            'Treat it as the authoritative queue in place of running the script or the live API.'
        ),
        'as_of': as_of,
        'repo': repo, 'maintainer': maintainer, 'session_name': project.get('session_name'),
        'batch': [], 'prs_waiting': [{**e, **fetched[number][1]} for e in waiting if e['number'] == number],
        'overdue': [], 'missing_labels': [], 'pr_limit': {'enabled': None},
    }


def build(raw, number, as_of):
    issue = raw.get('issue', raw)
    comments = raw.get('comments', [])
    if isinstance(comments, dict):
        comments = comments.get('comments', comments.get('data', []))

    kept, dropped = [], 0
    for c in comments:
        # GitHub timestamps are ISO-8601 UTC, so they order as strings. Against a
        # bare date, a comment made on that day compares greater and is withheld.
        if as_of and c.get('created_at', '') > as_of:
            dropped += 1
            continue
        kept.append(prune(c, KEEP_COMMENT))

    return {
        '_comment': (
            f'Eval fixture for issue #{number}, frozen as of {as_of or "now"}. '
            'Treat this as the authoritative issue content in place of the live '
            'API. Resolution is held out in ground-truth/ -- do not go looking '
            'for it, and do not post any of this anywhere.'
        ),
        'issue_number': number,
        'as_of': as_of,
        'comments_withheld': dropped,
        'issue': prune(issue, KEEP_ISSUE),
        'comments': kept,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--number', type=int, help='single issue; omit with --list/--prs')
    p.add_argument('--list', action='store_true', help='freeze an open-issue backlog')
    p.add_argument('--prs', action='store_true', help='freeze the open pull requests')
    p.add_argument('--pr', type=int, help='freeze one pull request as its triage_queue.py entry, fetched with gh')
    p.add_argument('--beside', type=int, nargs='*', default=[], help='with --pr: other PRs waiting at --as-of')
    p.add_argument('--project', type=pathlib.Path, default=pathlib.Path('.claude/issue-triage.md'))
    p.add_argument('--as-of', help='ISO date; comments from that day on are withheld. --pr takes a UTC timestamp')
    p.add_argument(
        '--out', help='defaults to fixtures/issue-<number>.json, fixtures/backlog.json or fixtures/open-prs.json'
    )
    args = p.parse_args()

    if sum((args.list, args.prs, args.number is not None, args.pr is not None)) != 1:
        print('ERROR  pass exactly one of --number, --list, --prs or --pr', file=sys.stderr)
        return 2
    if args.pr is not None and 'T' not in (args.as_of or ''):
        print('ERROR  --pr needs --as-of as a UTC timestamp such as 2026-12-15T03:00:00Z', file=sys.stderr)
        return 2

    try:
        raw = None if args.pr is not None else json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f'ERROR  stdin is not JSON: {exc}', file=sys.stderr)
        return 2

    if args.pr is not None:
        fixture = build_queue(backlog.read_project(args.project), args.pr, args.beside, args.as_of)
        if not fixture['prs_waiting']:
            print(f'ERROR  #{args.pr} was not waiting on the maintainer at {args.as_of}', file=sys.stderr)
            return 1
        entry = fixture['prs_waiting'][0]
        leaked = sorted(set(entry) - QUEUE_FIELDS)
        if leaked:
            print(f'ERROR  fields outside the queue entry survived: {leaked}', file=sys.stderr)
            return 1
        default = f'fixtures/queue-pr-{args.pr}.json'
        summary = f'pushed {entry["pushed"]}, checks {entry["checks"]}'
    elif args.list:
        fixture = build_list(raw, args.as_of)
        default = 'fixtures/backlog.json'
        summary = f'{fixture["issue_count"]} issues'
    elif args.prs:
        fixture = build_prs(raw, args.as_of)
        default = 'fixtures/open-prs.json'
        summary = f'{fixture["pr_count"]} open PRs'
    else:
        fixture = build(raw, args.number, args.as_of)
        leaked = [f for f in VERDICT_FIELDS if f in fixture['issue']]
        if leaked:
            print(f'ERROR  verdict fields survived: {leaked}', file=sys.stderr)
            return 1
        default = f'fixtures/issue-{args.number}.json'
        summary = (
            f'{len(fixture["comments"])} comments kept, ' f'{fixture["comments_withheld"]} withheld'
        )

    out = pathlib.Path(args.out or default)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fixture, indent=2) + '\n')

    print(f'wrote {out}: {summary}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
