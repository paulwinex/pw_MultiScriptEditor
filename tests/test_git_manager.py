import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PROJECT_ROOT / "multi_script_editor"
sys.path.insert(0, str(PROJECT_ROOT))

from multi_script_editor.core.git_manager import GitManager  # noqa: E402


class GitManagerTests(unittest.TestCase):
    def test_get_files_status_batches_files_in_same_repository(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            repo_root = Path(temp_dir)
            first = repo_root / "src" / "first.py"
            second = repo_root / "tests" / "second.py"
            first.parent.mkdir()
            second.parent.mkdir()
            first.write_text("first", encoding="utf-8")
            second.write_text("second", encoding="utf-8")

            def run_git(args, cwd=None):
                if args[:4] == ['status', '--porcelain=v1', '-z', '-b']:
                    return (
                        0,
                        "## develop...origin/develop\0 M src/first.py\0?? tests/second.py\0",
                        "",
                    )
                self.fail("Unexpected Git command: %r" % (args,))

            with (
                patch.object(
                    GitManager,
                    "get_repo_root",
                    return_value=str(repo_root),
                ) as get_repo_root,
                patch.object(
                    GitManager,
                    "run_git_cmd",
                    side_effect=run_git,
                ) as run_git_cmd,
            ):
                statuses = GitManager.get_files_status(
                    [str(first), str(second), str(first)]
                )

            get_repo_root.assert_called_once_with(str(first))
            self.assertEqual(run_git_cmd.call_count, 1)
            first_status = statuses[os.path.normcase(str(first))]
            second_status = statuses[os.path.normcase(str(second))]
            self.assertEqual(first_status["branch"], "develop")
            self.assertEqual(first_status["status_code"], "M")
            self.assertEqual(second_status["status_code"], "U")

    def test_get_files_status_keeps_nested_repository_separate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            parent_root = Path(temp_dir) / "parent"
            nested_root = parent_root / "nested"
            parent_root.mkdir()
            nested_root.mkdir()
            (parent_root / ".git").mkdir()
            (nested_root / ".git").write_text(
                "gitdir: ../.git/modules/nested",
                encoding="utf-8",
            )
            parent_file = parent_root / "parent.py"
            nested_file = nested_root / "nested.py"
            parent_file.write_text("", encoding="utf-8")
            nested_file.write_text("", encoding="utf-8")

            def get_repo_root(file_path):
                if os.path.normcase(file_path) == os.path.normcase(
                    str(nested_file)
                ):
                    return str(nested_root)
                return str(parent_root)

            def run_git(args, cwd=None):
                if args[:4] == ['status', '--porcelain=v1', '-z', '-b']:
                    branch = (
                        "nested"
                        if os.path.normcase(cwd)
                        == os.path.normcase(str(nested_root))
                        else "parent"
                    )
                    return 0, f"## {branch}\0", ""
                self.fail("Unexpected Git command: %r" % (args,))

            with (
                patch.object(
                    GitManager,
                    "get_repo_root",
                    side_effect=get_repo_root,
                ) as get_repo_root_mock,
                patch.object(
                    GitManager,
                    "run_git_cmd",
                    side_effect=run_git,
                ),
            ):
                statuses = GitManager.get_files_status(
                    [str(parent_file), str(nested_file)]
                )

            self.assertEqual(get_repo_root_mock.call_count, 2)
            self.assertEqual(
                statuses[os.path.normcase(str(parent_file))]["branch"],
                "parent",
            )
            self.assertEqual(
                statuses[os.path.normcase(str(nested_file))]["branch"],
                "nested",
            )


if __name__ == "__main__":
    unittest.main()
