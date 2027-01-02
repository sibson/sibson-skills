import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "issue-next" / "scripts"))

import backlog  # noqa: E402

PROCESS_LABELS = sorted(backlog.TRIAGE_LABELS)

MERGEABLE = {True: "MERGEABLE", False: "CONFLICTING", None: "UNKNOWN"}


when = backlog.when

def batch(gathered: dict, maintainer: str, size: int) -> list[dict]:
    picked = sorted((i for i in gathered["issues"] if backlog.untriaged(i, maintainer)),
                    key=lambda i: i["updated_at"])
    return [{"number": i["number"], "title": i["title"], "labels": sorted(backlog.labels(i)),
             "updated": i["updated_at"][:10]} for i in picked[:size]]


def overdue(gathered: dict, maintainer: str, now: datetime, days: int) -> list[dict]:
    cutoff = now - timedelta(days=days)
    out = []
    for i in gathered["issues"]:
        if "tracking" in backlog.labels(i) or not backlog.quiet(i, maintainer, cutoff):
            continue
        c = backlog.newest_comment(i)
        out.append({"number": i["number"], "title": i["title"], "labels": sorted(backlog.labels(i)),
                    "days": (now - when(c["created_at"])).days,
                    "question": c["body"].strip().splitlines()[-1][:200]})
    return out


def failing(checks: list[dict]) -> list[dict]:
    return [{"name": c["name"], "url": c["url"]} for c in checks if c["state"] in backlog.FAILED]


FAILED_TEST = re.compile(r"(?:^|\s)(?:FAIL|ERROR): (test\w*) \(([\w.]+)\)|FAILED ([\w/.]+::[\w:\[\]-]+)")


def failed_tests(log: str) -> list[str]:
    names = []
    for m in FAILED_TEST.finditer(log):
        test, where = m.group(1), m.group(2)
        if not test:
            name = m.group(3)
        elif where.endswith(f".{test}"):
            name = where
        else:
            name = f"{where}.{test}"
        if name not in names:
            names.append(name)
    return names


def job_failures(repo: str, url: str | None) -> list[str]:
    m = re.search(r"/job/(\d+)", url or "")
    if not m:
        return []
    try:
        return failed_tests(backlog.gh("run", "view", "--repo", repo, "--job", m.group(1), "--log-failed"))
    except subprocess.CalledProcessError:
        return []


DRIVE_BY_HOURS = 48
ACTIVITY_DAYS = 7


def author_activity(login: str, now: datetime) -> dict:
    since = (now - timedelta(days=ACTIVITY_DAYS)).date().isoformat()
    try:
        found = json.loads(backlog.gh("api", "search/issues", "-X", "GET", "--paginate", "--slurp",
                                      "-F", "per_page=100",
                                      "-f", f"q=author:{login} type:pr created:>={since}"))
    except subprocess.CalledProcessError:
        return {"days": ACTIVITY_DAYS, "prs": None, "repos": None}
    return {"days": ACTIVITY_DAYS, "prs": found[0]["total_count"],
            "repos": len({p["repository_url"] for page in found for p in page["items"]})}


OPEN_TO_OUTSIDERS = {"help wanted", "good first issue"}


def linked_issues(repo: str, numbers: list[int], known: dict[int, dict]) -> list[dict]:
    out = []
    for number in numbers:
        if number in known:
            out.append(known[number])
            continue
        try:
            issue = backlog.api(f"repos/{repo}/issues/{number}")
        except subprocess.CalledProcessError:
            continue
        if "pull_request" not in issue:
            out.append(backlog.with_comments(repo, issue))
    return out


def follow_up(pr: dict, issues: list[dict], maintainer: str) -> dict:
    own = [i for i in issues if backlog.login(i) == maintainer]
    maintainer_only = [i for i in own if not backlog.labels(i) & OPEN_TO_OUTSIDERS]
    hours = [(when(pr["created_at"]) - when(i["created_at"])).total_seconds() / 3600 for i in issues]
    soonest = round(min(hours), 1) if hours else None
    return {"no_linked_issue": not issues,
            "cited_issues": sorted({int(n) for n in re.findall(r"#(\d{1,9})\b",f"{pr['title']} {pr.get('body') or ''}")}),
            "on_maintainer_issue": [i["number"] for i in own],
            "on_maintainer_only_issue": [i["number"] for i in maintainer_only], "hours_after_issue": soonest,
            "drive_by": bool(maintainer_only) and soonest is not None and soonest <= DRIVE_BY_HOURS,
            "unaccepted_feature": [i["number"] for i in issues
                                   if "enhancement" in backlog.labels(i) and "accepted" not in backlog.labels(i)]}


def closed_issue(i: dict) -> dict:
    return {"number": i["number"], "title": i["title"], "opened": i["created_at"][:10],
            "author": backlog.login(i), "labels": sorted(backlog.labels(i)), "body": (i["body"] or "")[:2500],
            "comments": backlog.last_comments(i, 1500)}


DIFF_LINES = 600
DIFF_LINE_CHARS = 300
DIFF_CHARS = 40000


def cap_diff(text: str) -> dict:
    kept, size, truncated = [], 0, False
    for i, line in enumerate(text.splitlines()):
        if i >= DIFF_LINES or size >= DIFF_CHARS:
            truncated = True
            break
        if len(line) > DIFF_LINE_CHARS:
            line, truncated = line[:DIFF_LINE_CHARS] + " [line cut]", True
        kept.append(line)
        size += len(line) + 1
    return {"diff": "\n".join(kept), "diff_truncated": truncated}


def diff(repo: str, number: int) -> dict:
    try:
        return cap_diff(backlog.gh("api", f"repos/{repo}/pulls/{number}",
                                   "-H", "Accept: application/vnd.github.v3.diff"))
    except subprocess.CalledProcessError:
        return {"diff": None, "diff_truncated": False}


def waiting_prs(gathered: dict, maintainer: str, repo: str, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now(timezone.utc)
    out, activity = [], {}
    known = {i["number"]: i for i in gathered["issues"]}
    for pr in sorted(gathered["pulls"], key=lambda pr: pr["updated_at"]):
        if backlog.sidelined(pr, maintainer) or (pr["user"] or {}).get("type") == "Bot":
            continue
        if backlog.awaits_author(pr, maintainer):
            continue
        awaiting = []
        if pr["check_state"] is None:
            runs = backlog.gh("run", "list", "--repo", repo, "--commit", pr["head"]["sha"],
                              "--status", "action_required", "--json", "name")
            awaiting = [r["name"] for r in json.loads(runs or "[]")]
        path = f"repos/{repo}/pulls/{pr['number']}"
        files = backlog.paged(f"{path}/files?per_page=100")
        issues = linked_issues(repo, pr["closes"], known)
        fails = failing(pr["checks"])
        author = backlog.login(pr)
        if author not in activity:
            activity[author] = author_activity(author, now)
        out.append({
            "number": pr["number"], "title": pr["title"], "author": backlog.login(pr),
            "first_timer": pr["author_association"] in backlog.FIRST_TIMERS,
            "opened": pr["created_at"][:10], "body": (pr["body"] or "")[:2500],
            "closes": [closed_issue(i) for i in issues],
            **follow_up(pr, issues, maintainer),
            "author_activity": activity[author],
            "pushed": pr["pushed"][:10], "mergeable": MERGEABLE[backlog.api(path)["mergeable"]],
            "checks": pr["check_state"] or ("ACTION_REQUIRED" if awaiting else "NONE"),
            "failing": fails, "failed_tests": job_failures(repo, fails[0]["url"]) if fails else [],
            "awaiting_approval": awaiting,
            "files": [f"{f['filename']} +{f['additions']}/-{f['deletions']}" for f in files],
            "touches_tests": any("test" in f["filename"] for f in files),
            **diff(repo, pr["number"]),
        })
    paths = {}
    for pr in out:
        for f in pr["files"]:
            paths.setdefault(f.split(" ")[0], []).append(pr["number"])
    for pr in out:
        pr["shares_files_with"] = sorted({n for f in pr["files"] for n in paths[f.split(" ")[0]]} - {pr["number"]})
    return out


def pr_limit(repo: str) -> dict:
    try:
        cap = json.loads(backlog.gh("api", f"repos/{repo}/interaction-limits/pulls/creation-cap") or "{}")
    except subprocess.CalledProcessError:
        return {"enabled": None}
    return {"enabled": bool(cap.get("enabled")), "max_open_pull_requests": cap.get("max_open_pull_requests"),
            "include_drafts": cap.get("include_drafts")}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="triage_queue.py")
    p.add_argument("--project", type=Path, default=Path(".claude/issue-triage.md"))
    p.add_argument("--size", type=int, default=5)
    args = p.parse_args(argv)
    if not args.project.exists():
        p.error(f"{args.project} not found: run from the repo root")
    project = backlog.read_project(args.project)
    repo, maintainer = project.get("repo"), project.get("maintainer")
    if not repo or not maintainer:
        p.error(f"{args.project} names no repo slug or maintainer login")

    gathered = backlog.gather(repo, maintainer)
    now = datetime.now(timezone.utc)
    present = {lbl["name"] for lbl in backlog.paged(f"repos/{repo}/labels?per_page=100")}
    summary = {
        "repo": repo, "maintainer": maintainer, "session_name": project.get("session_name"),
        "links_from_pr_text": gathered["links_from_pr_text"],
        "batch": batch(gathered, maintainer, args.size),
        "prs_waiting": waiting_prs(gathered, maintainer, repo, now),
        "overdue": overdue(gathered, maintainer, now, project.get("overdue_days", 90)),
        "missing_labels": [lbl for lbl in PROCESS_LABELS if lbl not in present],
        "pr_limit": pr_limit(repo),
    }
    sys.stdout.write(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    backlog.run_cli(main)
