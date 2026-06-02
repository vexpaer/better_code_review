import tempfile
import unittest
from pathlib import Path

from better_code_review.git_review import prepare_repository


class GitReviewTest(unittest.TestCase):
    def test_baseline_accept_and_discard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "app.py"
            source.write_text("print('hello')\n", encoding="utf-8")

            repo = prepare_repository(root)
            self.assertEqual(repo.list_changes(), [])

            source.write_text("print('hello')\nprint('world')\n", encoding="utf-8")
            created = root / "new.txt"
            created.write_text("new file\n", encoding="utf-8")

            changes = {change.path: change for change in repo.list_changes()}
            self.assertEqual(changes["app.py"].state, "pending")
            self.assertEqual(changes["new.txt"].kind, "untracked")

            review = repo.get_file_review("app.py")
            row_types = [row["type"] for row in review["rows"]]
            self.assertIn("insert", row_types)

            repo.accept_file("app.py")
            changes = {change.path: change for change in repo.list_changes()}
            self.assertEqual(changes["app.py"].state, "accepted")

            repo.discard_file("new.txt")
            self.assertFalse(created.exists())

            repo.discard_file("app.py")
            self.assertEqual(source.read_text(encoding="utf-8"), "print('hello')\n")
            self.assertEqual(repo.list_changes(), [])


if __name__ == "__main__":
    unittest.main()
