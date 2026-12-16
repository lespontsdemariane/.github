import unittest

from sync import (
    NATURE, NATURE_NAMES, PRIORITY, PRIORITY_NAMES, STATUS, STATUS_NAMES,
    SyncError, nature, option_ids, plan, pr_status, priority, repo_included,
)

STATUS_OPTIONS = [
    {"id": "n", "name": "Prochaine priorité"},
    {"id": "p", "name": "En cours"},
    {"id": "r", "name": "À valider par Adama"},
    {"id": "d", "name": "Fait"},
]
IDS = {
    STATUS: {"progress": "p", "review": "r"},
    NATURE: {"pr": "PR", "decision": "DE", "task": "TA"},
    PRIORITY: {"P0": "P0", "P1": "P1", "P2": "P2"},
}


def pr(cid, draft=False, decision=None, labels=()):
    return {"id": cid, "isDraft": draft, "reviewDecision": decision, "labels": list(labels)}


def issue(cid, labels=()):
    return {"id": cid, "labels": list(labels)}


class Rules(unittest.TestCase):
    def test_pr_status(self):
        self.assertEqual(pr_status(True, None), "progress")
        self.assertEqual(pr_status(False, "CHANGES_REQUESTED"), "progress")
        self.assertEqual(pr_status(False, "REVIEW_REQUIRED"), "review")
        self.assertEqual(pr_status(False, "APPROVED"), "review")
        self.assertEqual(pr_status(False, None), "review")

    def test_nature(self):
        self.assertEqual(nature(True, ["type:decision"]), "pr")
        self.assertEqual(nature(False, ["type:decision"]), "decision")
        self.assertEqual(nature(False, ["type:chore"]), "task")

    def test_priority_highest_label_wins(self):
        self.assertEqual(priority(["priority:P2", "priority:P0"]), "P0")
        self.assertEqual(priority(["priority:P1"]), "P1")
        self.assertIsNone(priority(["priority:P9", "type:bug"]))

    def test_status_options_accept_either_review_name(self):
        self.assertEqual(option_ids(STATUS_OPTIONS, STATUS_NAMES, True), IDS[STATUS])
        renamed = [dict(o, name="En revue") if o["id"] == "r" else o for o in STATUS_OPTIONS]
        self.assertEqual(option_ids(renamed, STATUS_NAMES, True), IDS[STATUS])

    def test_required_option_missing(self):
        with self.assertRaises(SyncError):
            option_ids([o for o in STATUS_OPTIONS if o["id"] != "p"], STATUS_NAMES, True)

    def test_optional_option_missing_is_skipped(self):
        self.assertEqual(option_ids([{"id": "x", "name": "PR"}], NATURE_NAMES, False), {"pr": "x"})
        self.assertEqual(option_ids([], PRIORITY_NAMES, False), {})

    def test_repo_included(self):
        self.assertTrue(repo_included("liquid-os", False))
        self.assertFalse(repo_included("liquid-os", True))
        self.assertFalse(repo_included("liquid-artifacts-private", False))


class Plan(unittest.TestCase):
    def test_new_pr_added_with_status_nature_priority(self):
        repos = [{"prs": [pr("PR1", labels=["priority:P1"])], "issues": []}]
        self.assertEqual(plan({}, repos, IDS), (
            ["PR1"], [("PR1", STATUS, "r"), ("PR1", NATURE, "PR"), ("PR1", PRIORITY, "P1")]))

    def test_only_wrong_values_are_set(self):
        repos = [{"prs": [pr("PR1", draft=True), pr("PR2", decision="REVIEW_REQUIRED")], "issues": []}]
        board = {
            "PR1": {"item": "i1", STATUS: "r", NATURE: "PR"},
            "PR2": {"item": "i2", STATUS: "r", NATURE: "PR"},
        }
        self.assertEqual(plan(board, repos, IDS), ([], [("PR1", STATUS, "p")]))

    def test_issue_status_left_alone_nature_and_priority_set(self):
        repos = [{"prs": [], "issues": [issue("I1", ["type:decision", "priority:P0"]), issue("I2")]}]
        board = {"I1": {"item": "i1", STATUS: "p"}}
        self.assertEqual(plan(board, repos, IDS), (
            ["I2"], [("I1", NATURE, "DE"), ("I1", PRIORITY, "P0"), ("I2", NATURE, "TA")]))

    def test_priority_without_label_keeps_manual_value(self):
        repos = [{"prs": [], "issues": [issue("I1")]}]
        board = {"I1": {"item": "i1", NATURE: "TA", PRIORITY: "P2"}}
        self.assertEqual(plan(board, repos, IDS), ([], []))

    def test_board_without_optional_fields(self):
        repos = [{"prs": [pr("PR1")], "issues": [issue("I1", ["priority:P0"])]}]
        ids = {STATUS: IDS[STATUS], NATURE: None, PRIORITY: None}
        self.assertEqual(plan({}, repos, ids), (["PR1", "I1"], [("PR1", STATUS, "r")]))


if __name__ == "__main__":
    unittest.main()
