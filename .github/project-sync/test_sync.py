import unittest

from sync import SyncError, option_ids, plan, pr_status, repo_included

OPTIONS = [
    {"id": "n", "name": "Prochaine priorité"},
    {"id": "p", "name": "En cours"},
    {"id": "r", "name": "À valider par Adama"},
    {"id": "d", "name": "Fait"},
]
IDS = {"progress": "p", "review": "r"}


class Rules(unittest.TestCase):
    def test_pr_status(self):
        self.assertEqual(pr_status(True, None), "progress")
        self.assertEqual(pr_status(False, "CHANGES_REQUESTED"), "progress")
        self.assertEqual(pr_status(False, "REVIEW_REQUIRED"), "review")
        self.assertEqual(pr_status(False, "APPROVED"), "review")
        self.assertEqual(pr_status(False, None), "review")

    def test_option_ids_accepts_either_review_name(self):
        self.assertEqual(option_ids(OPTIONS), IDS)
        renamed = [dict(o, name="En revue") if o["id"] == "r" else o for o in OPTIONS]
        self.assertEqual(option_ids(renamed), IDS)

    def test_option_ids_missing(self):
        with self.assertRaises(SyncError):
            option_ids([o for o in OPTIONS if o["id"] != "p"])

    def test_repo_included(self):
        self.assertTrue(repo_included("liquid-os", False))
        self.assertFalse(repo_included("liquid-os", True))
        self.assertFalse(repo_included("liquid-artifacts-private", False))


class Plan(unittest.TestCase):
    def test_new_pr_added_with_status(self):
        repos = [{"name": "a", "prs": [{"id": "PR1", "isDraft": False, "reviewDecision": None}], "issues": []}]
        self.assertEqual(plan({}, repos, IDS), (["PR1"], [("PR1", "r")]))

    def test_pr_status_corrected_only_when_wrong(self):
        repos = [{"name": "a", "prs": [
            {"id": "PR1", "isDraft": True, "reviewDecision": None},
            {"id": "PR2", "isDraft": False, "reviewDecision": "REVIEW_REQUIRED"},
        ], "issues": []}]
        board = {"PR1": ("i1", "r"), "PR2": ("i2", "r")}
        self.assertEqual(plan(board, repos, IDS), ([], [("PR1", "p")]))

    def test_pr_moved_by_board_workflow_back_to_review(self):
        repos = [{"name": "a", "prs": [{"id": "PR1", "isDraft": False, "reviewDecision": None}], "issues": []}]
        self.assertEqual(plan({"PR1": ("i1", "n")}, repos, IDS), ([], [("PR1", "r")]))

    def test_issue_added_but_status_left_alone(self):
        repos = [{"name": "a", "prs": [], "issues": ["I1", "I2"]}]
        self.assertEqual(plan({"I1": ("i1", "p")}, repos, IDS), (["I2"], []))


if __name__ == "__main__":
    unittest.main()
