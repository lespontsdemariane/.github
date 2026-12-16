"""Keep the organization's project board in step with its pull requests and issues.

Run by .github/workflows/project-sync.yml every 5 minutes, with a short-lived
token of the GitHub App liquid-project-sync (organization projects: write;
issues, pull requests, metadata: read).

What it does, on every non-archived repository of the organization:
- adds every open pull request to the board, and every open issue except in
  the repositories of ISSUES_EXCLUDED (liquid-os copies its whole backlog
  as issues);
- sets the status of every open pull request it sees: a draft or a pull
  request with changes requested is "in progress", any other is "in review".
Issues keep the status people give them; the board's own workflows set the
status of a new item and move closed or merged items to the done column.

The run is silent: this repository is public and its logs are readable by
anyone, so the script never prints a title, a repository name or a count.
On failure it prints a generic message and exits 1. DRY_RUN=1 changes
nothing; with VERBOSE=1 (local use only) it prints what it would change.
"""

import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com/graphql"
REPOS_EXCLUDED_PREFIXES = ("liquid-artifacts-",)
ISSUES_EXCLUDED = {"liquid-os"}
STATUS_IN_PROGRESS = ("En cours",)
STATUS_IN_REVIEW = ("En revue", "À valider par Adama")


class SyncError(Exception):
    """A failure reported without any detail of the organization's content."""


def pr_status(is_draft, review_decision):
    """The board status a pull request should have: "progress" or "review"."""
    if is_draft or review_decision == "CHANGES_REQUESTED":
        return "progress"
    return "review"


def option_ids(options):
    """Map "progress" and "review" to the option ids of the Status field."""
    by_name = {o["name"]: o["id"] for o in options}
    found = {}
    for key, names in (("progress", STATUS_IN_PROGRESS), ("review", STATUS_IN_REVIEW)):
        for name in names:
            if name in by_name:
                found[key] = by_name[name]
                break
        else:
            raise SyncError("status option missing")
    return found


def repo_included(name, is_archived):
    return not is_archived and not name.startswith(REPOS_EXCLUDED_PREFIXES)


def plan(board_items, repos, ids):
    """What to add and which statuses to set.

    board_items: {content_id: (item_id, option_id or None)}
    repos: [{"name", "prs": [{"id", "isDraft", "reviewDecision"}], "issues": [id]}]
    Returns (to_add: [content_id], to_set: [(content_id, option_id)]).
    """
    to_add, to_set = [], []
    for repo in repos:
        for pr in repo["prs"]:
            want = ids[pr_status(pr["isDraft"], pr["reviewDecision"])]
            current = board_items.get(pr["id"])
            if current is None:
                to_add.append(pr["id"])
                to_set.append((pr["id"], want))
            elif current[1] != want:
                to_set.append((pr["id"], want))
        for issue_id in repo["issues"]:
            if issue_id not in board_items:
                to_add.append(issue_id)
    return to_add, to_set


class Client:
    def __init__(self, token):
        self.token = token

    def query(self, text, variables=None):
        body = json.dumps({"query": text, "variables": variables or {}}).encode()
        req = urllib.request.Request(
            API,
            data=body,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "User-Agent": "project-sync",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise SyncError("API call failed") from exc
        if data.get("errors"):
            raise SyncError("API returned an error")
        return data["data"]


BOARD = """
query($org: String!, $number: Int!, $after: String) {
  organization(login: $org) {
    projectV2(number: $number) {
      id
      field(name: "Status") {
        ... on ProjectV2SingleSelectField { id options { id name } }
      }
      items(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { optionId }
          }
          content { ... on PullRequest { id } ... on Issue { id } }
        }
      }
    }
  }
}
"""

REPOS = """
query($org: String!, $after: String) {
  organization(login: $org) {
    repositories(first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { name isArchived }
    }
  }
}
"""

OPEN_WORK = """
query($org: String!, $name: String!, $withIssues: Boolean!) {
  repository(owner: $org, name: $name) {
    pullRequests(states: OPEN, first: 100) {
      pageInfo { hasNextPage }
      nodes { id isDraft reviewDecision }
    }
    issues(states: OPEN, first: 100) @include(if: $withIssues) {
      pageInfo { hasNextPage }
      nodes { id }
    }
  }
}
"""

ADD = """
mutation($project: ID!, $content: ID!) {
  addProjectV2ItemById(input: {projectId: $project, contentId: $content}) { item { id } }
}
"""

SET = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}
"""


def read_board(client, org, number):
    items, after, project = {}, None, None
    while True:
        data = client.query(BOARD, {"org": org, "number": number, "after": after})
        project = data["organization"]["projectV2"]
        if project is None or project["field"] is None:
            raise SyncError("project or status field not found")
        for node in project["items"]["nodes"]:
            content = node["content"] or {}
            if content.get("id"):
                value = node["fieldValueByName"] or {}
                items[content["id"]] = (node["id"], value.get("optionId"))
        page = project["items"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        after = page["endCursor"]
    return project["id"], project["field"], items


def read_repos(client, org):
    repos, after = [], None
    while True:
        data = client.query(REPOS, {"org": org, "after": after})
        conn = data["organization"]["repositories"]
        for node in conn["nodes"]:
            if not repo_included(node["name"], node["isArchived"]):
                continue
            with_issues = node["name"] not in ISSUES_EXCLUDED
            work = client.query(
                OPEN_WORK, {"org": org, "name": node["name"], "withIssues": with_issues}
            )["repository"]
            # More than 100 open of a kind would be cut silently: fail instead.
            for conn_name in ("pullRequests", "issues"):
                if (work.get(conn_name) or {}).get("pageInfo", {}).get("hasNextPage"):
                    raise SyncError("too many open items in one repository")
            repos.append({
                "name": node["name"],
                "prs": work["pullRequests"]["nodes"],
                "issues": [i["id"] for i in (work.get("issues") or {}).get("nodes", [])],
            })
        if not conn["pageInfo"]["hasNextPage"]:
            break
        after = conn["pageInfo"]["endCursor"]
    return repos


def main():
    token = os.environ.get("GH_TOKEN", "")
    org = os.environ.get("ORG", "")
    number = os.environ.get("PROJECT_NUMBER", "")
    dry_run = os.environ.get("DRY_RUN") == "1"
    verbose = os.environ.get("VERBOSE") == "1"
    if not token or not org or not number.isdigit():
        raise SyncError("missing configuration")

    client = Client(token)
    project_id, field, board_items = read_board(client, org, int(number))
    ids = option_ids(field["options"])
    to_add, to_set = plan(board_items, read_repos(client, org), ids)
    if verbose:
        print(f"add {len(to_add)}, set {len(to_set)}")
    if dry_run:
        return

    for content_id in to_add:
        item = client.query(ADD, {"project": project_id, "content": content_id})
        board_items[content_id] = (item["addProjectV2ItemById"]["item"]["id"], None)
    for content_id, option in to_set:
        client.query(SET, {
            "project": project_id,
            "item": board_items[content_id][0],
            "field": field["id"],
            "option": option,
        })


if __name__ == "__main__":
    try:
        main()
    except SyncError as exc:
        print(f"project-sync: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception:  # never print a traceback: it may hold API content
        print("project-sync: unexpected failure", file=sys.stderr)
        sys.exit(1)
