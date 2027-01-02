import json
import re
import subprocess

import store

BLOCKED = "GraphQL is not available"
FAILED = {"failure", "timed_out", "cancelled", "startup_failure", "action_required", "error"}
CLOSING = re.compile(r"(?<![\w-])(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\b:?\s+([\w.-]+/[\w.-]+)?#(\d{1,9})\b",
                     re.I)


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def graphql_or_rest(query, rest):
    try:
        return query()
    except subprocess.CalledProcessError as e:
        if BLOCKED not in (e.stderr or ""):
            raise
        return rest()


def get(path: str) -> dict:
    return json.loads(gh("api", path))


def slurp(path: str) -> list:
    return json.loads(gh("api", path, "--paginate", "--slurp"))


def paged(path: str, key: str | None = None) -> list:
    return [item for page in slurp(path) for item in (page[key] if key else page)]


def closing_numbers(text: str | None, repo: str) -> list[int]:
    found = [int(n) for other, n in CLOSING.findall(text or "") if other.lower() in ("", repo.lower())]
    return list(dict.fromkeys(found))[:5]


def author(item: dict) -> dict | None:
    user = item.get("user")
    return user and {"login": user["login"].removesuffix("[bot]"), "__typename": user["type"]}


def labels(item: dict) -> dict:
    return {"nodes": [{"name": lbl["name"]} for lbl in item["labels"]]}


def comment(item: dict) -> dict:
    return {"id": item["node_id"], "body": item["body"] or "", "author": author(item),
            "createdAt": item["created_at"]}


def common(item: dict) -> dict:
    return {"number": item["number"], "title": item["title"], "body": item["body"], "author": author(item),
            "createdAt": item["created_at"], "updatedAt": item["updated_at"],
            "lastEditedAt": store.fingerprint(item["title"], item["body"]),
            "milestone": item["milestone"] and {"title": item["milestone"]["title"]}, "labels": labels(item)}


def comments(repo: str, number: int, last: int) -> dict:
    return {"nodes": [comment(c) for c in paged(f"repos/{repo}/issues/{number}/comments?per_page=100")[-last:]]}


def check_contexts(repo: str, sha: str) -> list[dict]:
    runs = paged(f"repos/{repo}/commits/{sha}/check-runs?per_page=100", "check_runs")
    statuses = paged(f"repos/{repo}/commits/{sha}/status?per_page=100", "statuses")
    return ([{"__typename": "CheckRun", "name": r["name"], "detailsUrl": r["details_url"],
              "conclusion": (r["conclusion"] or "").upper() if r["status"] == "completed" else None}
             for r in runs]
            + [{"__typename": "StatusContext", "context": s["context"], "state": s["state"].upper(),
                "targetUrl": s["target_url"]} for s in statuses])


def rollup(contexts: list[dict]) -> dict | None:
    if not contexts:
        return None
    states = {(c.get("conclusion") or c.get("state") or "pending").lower() for c in contexts}
    state = "FAILURE" if states & FAILED else "PENDING" if "pending" in states else "SUCCESS"
    return {"state": state, "contexts": {"nodes": contexts}}


def pull(repo: str, item: dict) -> dict:
    number, sha = item["number"], item["head"]["sha"]
    pushed = get(f"repos/{repo}/commits/{sha}")["commit"]["committer"]["date"]
    reviews = paged(f"repos/{repo}/pulls/{number}/reviews?per_page=100")
    base = item["base"]
    closes = closing_numbers(item["body"], repo) if base["ref"] == base["repo"]["default_branch"] else []
    return common(item) | {
        "isDraft": item["draft"], "headRefOid": sha, "authorAssociation": item["author_association"],
        "commits": {"nodes": [{"commit": {"committedDate": pushed,
                                          "statusCheckRollup": rollup(check_contexts(repo, sha))}}]},
        "comments": comments(repo, number, 20),
        "reviews": {"nodes": [{"id": r["node_id"], "author": author(r), "submittedAt": r.get("submitted_at")}
                              for r in reviews[-20:]]},
        "closingIssuesReferences": {"nodes": [{"number": n} for n in closes]}}


def open_pulls(repo: str, order: str = "created") -> list[dict]:
    listed = json.loads(gh("api", f"repos/{repo}/pulls?state=open&per_page=100&sort={order}&direction=asc"))
    return [pull(repo, item) for item in listed]


def gather(repo: str) -> list[dict]:
    pulls = open_pulls(repo)
    closed_by: dict[int, list[dict]] = {}
    for pr in pulls:
        for ref in pr["closingIssuesReferences"]["nodes"]:
            closed_by.setdefault(ref["number"], []).append({"number": pr["number"], "state": "OPEN"})
    issues = [common(i) | {"comments": comments(repo, i["number"], 1) if i["comments"] else {"nodes": []},
                           "closedByPullRequestsReferences": {"nodes": closed_by.get(i["number"], [])}}
              for i in paged(f"repos/{repo}/issues?state=open&per_page=100&sort=created&direction=asc")
              if "pull_request" not in i]
    return [{"linksFromText": True,
             "data": {"repository": {"issues": {"nodes": issues}, "pullRequests": {"nodes": pulls}}}}]


def linked_issues(repo: str, numbers: list[int]) -> list[dict]:
    out = []
    for number in numbers:
        try:
            item = get(f"repos/{repo}/issues/{number}")
        except subprocess.CalledProcessError:
            continue
        if "pull_request" not in item:
            out.append(common(item) | {"comments": comments(repo, number, 3)})
    return out


def pr_details(repo: str) -> dict:
    pulls = open_pulls(repo, "updated")
    for pr in pulls:
        path = f"repos/{repo}/pulls/{pr['number']}"
        mergeable = get(path)["mergeable"]
        pr["mergeable"] = {True: "MERGEABLE", False: "CONFLICTING", None: "UNKNOWN"}[mergeable]
        pr["files"] = {"nodes": [{"path": f["filename"], "additions": f["additions"], "deletions": f["deletions"]}
                                 for f in paged(f"{path}/files?per_page=100")]}
        closes = [ref["number"] for ref in pr["closingIssuesReferences"]["nodes"]]
        pr["closingIssuesReferences"] = {"nodes": linked_issues(repo, closes)}
    return {"linksFromText": True, "pullRequests": {"nodes": pulls},
            "labels": {"nodes": [{"name": n["name"]} for n in paged(f"repos/{repo}/labels?per_page=100")]}}
