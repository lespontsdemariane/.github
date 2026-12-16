"""Keep the organization's project board in step with its pull requests and issues.

Run by .github/workflows/project-sync.yml every 5 minutes, with a short-lived
token of the GitHub App liquid-project-sync (organization projects: write;
issues, pull requests, metadata: read).

What it does, on every non-archived repository of the organization:
- adds every open pull request to the board, and every open issue except in
  the repositories of ISSUES_EXCLUDED (liquid-os copies its whole backlog
  as issues);
- Status, for every open pull request: a draft or a pull request with
  changes requested is "in progress", any other is "in review". Issues keep
  the status people give them; the board's own workflows set the status of a
  new item and move closed or merged items to the done column;
- Nature, for every open item: "PR" for a pull request, "Décision" for an
  issue labelled type:decision, "Tâche" for any other issue;
- Priorité, for every open item labelled priority:P0, P1 or P2: that
  priority. Without such a label the field keeps what people set.
Nature and Priorité are skipped if the board has no such field.

The run is silent: this repository is public and its logs are readable by
anyone, so the script never prints a title, a repository name or a count.
On failure it prints a generic message and exits 1. DRY_RUN=1 changes
nothing; with VERBOSE=1 (local use only) it prints two counts.
"""

import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com/graphql"
REPOS_EXCLUDED_PREFIXES = ("liquid-artifacts-",)
ISSUES_EXCLUDED = {"liquid-os"}
STATUS = "Status"
NATURE = "Nature"
PRIORITY = "Priorité"
STATUS_NAMES = {"progress": ("En cours",), "review": ("À valider", "En revue", "À valider par Adama")}
NATURE_NAMES = {"pr": ("PR",), "decision": ("Décision",), "task": ("Tâche",)}
PRIORITY_NAMES = {"P0": ("P0",), "P1": ("P1",), "P2": ("P2",)}
DECISION_LABEL = "type:decision"
PRIORITY_LABEL_PREFIX = "priority:"


class SyncError(Exception):
    """A failure reported without any detail of the organization's content."""


def pr_status(is_draft, review_decision):
    """The board status a pull request should have: "progress" or "review"."""
    if is_draft or review_decision == "CHANGES_REQUESTED":
        return "progress"
    return "review"


def nature(is_pr, labels):
    if is_pr:
        return "pr"
    return "decision" if DECISION_LABEL in labels else "task"


def priority(labels):
    """"P0", "P1" or "P2" from a priority: label, the highest if several; else None."""
    found = sorted(
        label[len(PRIORITY_LABEL_PREFIX):]
        for label in labels
        if label.startswith(PRIORITY_LABEL_PREFIX)
        and label[len(PRIORITY_LABEL_PREFIX):] in PRIORITY_NAMES
    )
    return found[0] if found else None


def option_ids(options, wanted, required):
    """Map each key of wanted to the id of the first option bearing one of its names."""
    by_name = {o["name"]: o["id"] for o in options}
    found = {}
    for key, names in wanted.items():
        for name in names:
            if name in by_name:
                found[key] = by_name[name]
                break
        else:
            if required:
                raise SyncError("field option missing")
    return found


def repo_included(name, is_archived):
    return not is_archived and not name.startswith(REPOS_EXCLUDED_PREFIXES)


def plan(board_items, repos, ids):
    """What to add and which field values to set.

    board_items: {content_id: {"item": item_id, STATUS: option_id, ...}}
    repos: [{"prs": [{"id", "isDraft", "reviewDecision", "labels"}],
             "issues": [{"id", "labels"}]}]
    ids: {STATUS: {...}, NATURE: {...} or None, PRIORITY: {...} or None}
    Returns (to_add: [content_id], to_set: [(content_id, field, option_id)]).
    """
    to_add, to_set = [], []

    def want(content_id, field, option):
        if option is None:
            return
        current = board_items.get(content_id, {})
        if current.get(field) != option:
            to_set.append((content_id, field, option))

    for repo in repos:
        work = [(pr, True) for pr in repo["prs"]] + [(i, False) for i in repo["issues"]]
        for content, is_pr in work:
            cid = content["id"]
            if cid not in board_items:
                to_add.append(cid)
            if is_pr:
                want(cid, STATUS, ids[STATUS][pr_status(content["isDraft"], content["reviewDecision"])])
            if ids.get(NATURE):
                want(cid, NATURE, ids[NATURE].get(nature(is_pr, content["labels"])))
            if ids.get(PRIORITY):
                level = priority(content["labels"])
                want(cid, PRIORITY, ids[PRIORITY].get(level) if level else None)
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
      fields(first: 50) {
        nodes { ... on ProjectV2SingleSelectField { id name options { id name } } }
      }
      items(first: 100, after: $after) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id
          fieldValues(first: 20) {
            nodes {
              ... on ProjectV2ItemFieldSingleSelectValue {
                optionId
                field { ... on ProjectV2SingleSelectField { name } }
              }
            }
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
      nodes { id isDraft reviewDecision labels(first: 20) { nodes { name } } }
    }
    issues(states: OPEN, first: 100) @include(if: $withIssues) {
      pageInfo { hasNextPage }
      nodes { id labels(first: 20) { nodes { name } } }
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
        if project is None:
            raise SyncError("project not found")
        for node in project["items"]["nodes"]:
            content = node["content"] or {}
            if not content.get("id"):
                continue
            entry = {"item": node["id"]}
            for value in node["fieldValues"]["nodes"]:
                if value and value.get("field"):
                    entry[value["field"]["name"]] = value["optionId"]
            items[content["id"]] = entry
        page = project["items"]["pageInfo"]
        if not page["hasNextPage"]:
            break
        after = page["endCursor"]
    fields = {f["name"]: f for f in project["fields"]["nodes"] if f and f.get("name")}
    if STATUS not in fields:
        raise SyncError("status field not found")
    return project["id"], fields, items


def labels_of(node):
    return [label["name"] for label in node["labels"]["nodes"]]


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
                "prs": [dict(pr, labels=labels_of(pr)) for pr in work["pullRequests"]["nodes"]],
                "issues": [
                    {"id": i["id"], "labels": labels_of(i)}
                    for i in (work.get("issues") or {}).get("nodes", [])
                ],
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
    project_id, fields, board_items = read_board(client, org, int(number))
    ids = {STATUS: option_ids(fields[STATUS]["options"], STATUS_NAMES, required=True)}
    for name, wanted in ((NATURE, NATURE_NAMES), (PRIORITY, PRIORITY_NAMES)):
        ids[name] = option_ids(fields[name]["options"], wanted, required=False) if name in fields else None
    to_add, to_set = plan(board_items, read_repos(client, org), ids)
    if verbose:
        print(f"add {len(to_add)}, set {len(to_set)}")
    if dry_run:
        return

    for content_id in to_add:
        item = client.query(ADD, {"project": project_id, "content": content_id})
        board_items[content_id] = {"item": item["addProjectV2ItemById"]["item"]["id"]}
    for content_id, field, option in to_set:
        client.query(SET, {
            "project": project_id,
            "item": board_items[content_id]["item"],
            "field": fields[field]["id"],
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
