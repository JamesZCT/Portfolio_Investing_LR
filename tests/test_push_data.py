from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from push_data import push_data  # noqa: E402


def git(repo: Path, *args: str) -> str:
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    return subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True, text=True).stdout


class PushDataTests(unittest.TestCase):
    """Two checkouts of one repository stand in for two workflows that refresh the data at the same time."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote = root / "remote.git"
        git(root, "init", "-q", "--bare", "-b", "main", str(self.remote))
        self.first = self.clone(root / "first")
        for name in ("health.json", "historical_validation.json"):
            self.write(self.first, name, "old\n")
        git(self.first, "add", ".")
        git(self.first, "commit", "-q", "-m", "Start")
        git(self.first, "push", "-q", "origin", "HEAD:main")
        self.second = self.clone(root / "second")

    def clone(self, target: Path) -> Path:
        git(target.parent, "clone", "-q", str(self.remote), str(target))
        git(target, "checkout", "-q", "-B", "main")
        return target

    def write(self, repo: Path, name: str, text: str) -> None:
        path = repo / "web" / "public" / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def published(self, name: str) -> str:
        return git(self.remote, "show", f"main:web/public/data/{name}")

    def test_the_last_run_wins_and_other_files_are_kept(self) -> None:
        self.write(self.first, "health.json", "from the first run\n")
        self.write(self.first, "historical_validation.json", "weekly result\n")
        self.write(self.second, "health.json", "from the second run\n")

        self.assertTrue(push_data(self.first, "main", "First refresh"))
        self.assertTrue(push_data(self.second, "main", "Second refresh"))

        self.assertEqual(self.published("health.json"), "from the second run\n")
        self.assertEqual(self.published("historical_validation.json"), "weekly result\n")
        self.assertEqual(git(self.remote, "log", "--format=%s", "main").split("\n")[:3], ["Second refresh", "First refresh", "Start"])

    def test_new_files_are_added(self) -> None:
        self.write(self.first, "us/signals.json", "[]\n")
        self.assertTrue(push_data(self.first, "main", "Refresh"))
        self.assertEqual(self.published("us/signals.json"), "[]\n")

    def test_unchanged_data_makes_no_commit(self) -> None:
        self.assertFalse(push_data(self.first, "main", "Refresh"))
        self.assertEqual(git(self.remote, "log", "--format=%s", "main").strip(), "Start")

    def test_a_rejected_push_is_tried_again_on_the_new_branch_head(self) -> None:
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text('#!/bin/sh\n[ -e "$GIT_DIR/seen" ] && exit 0\ntouch "$GIT_DIR/seen"\nexit 1\n', encoding="utf-8")
        hook.chmod(0o755)
        waits: list[float] = []
        self.write(self.first, "health.json", "new\n")

        self.assertTrue(push_data(self.first, "main", "Refresh", wait=waits.append))

        self.assertEqual(waits, [5])
        self.assertEqual(self.published("health.json"), "new\n")
        self.assertEqual(git(self.remote, "log", "--format=%s", "main").split("\n")[:2], ["Refresh", "Start"])

    def test_it_gives_up_with_an_error_after_the_last_try(self) -> None:
        hook = self.remote / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.write(self.first, "health.json", "new\n")
        with self.assertRaisesRegex(RuntimeError, "after 2 attempts"):
            push_data(self.first, "main", "Refresh", attempts=2, wait=lambda _seconds: None)


if __name__ == "__main__":
    unittest.main()
