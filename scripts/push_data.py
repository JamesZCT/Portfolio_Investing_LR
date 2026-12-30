"""Commit the refreshed data files on top of the latest branch and push them.

Several workflows write to the same files, and two of them can finish at nearly the same time. The files
are generated, so a merge conflict between two versions means nothing: each changed file is replaced as a
whole, and files that this run did not touch keep whatever the branch holds.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = "web/public/data"
AUTHOR = {
    "user.name": "github-actions[bot]",
    "user.email": "41898282+github-actions[bot]@users.noreply.github.com",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--branch", required=True)
    parser.add_argument("--message", required=True)
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        parser.error("this resets the checkout to the remote branch, so it only runs inside GitHub Actions")

    changed = push_data(PROJECT_ROOT, args.branch, args.message)
    print("Pushed the refreshed data." if changed else "No data changes to push.")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"changed={'true' if changed else 'false'}\n")
    return 0


def push_data(
    repo: Path,
    branch: str,
    message: str,
    *,
    attempts: int = 3,
    wait: Callable[[float], None] = time.sleep,
) -> bool:
    """Push the changed data files. Return False when the branch already holds the same data."""
    _git(repo, "add", "--", DATA_PATH)
    names = [name for name in _git(repo, "diff", "--cached", "--name-only", "-z", "--", DATA_PATH).split("\0") if name]
    contents = {name: (repo / name).read_bytes() for name in names}

    for attempt in range(1, attempts + 1):
        _git(repo, "fetch", "origin", branch)
        _git(repo, "reset", "--hard", "FETCH_HEAD")
        for name, content in contents.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_bytes(content)
        _git(repo, "add", "--", DATA_PATH)
        if not _git(repo, "diff", "--cached", "--name-only"):
            return False
        _git(repo, *[part for key, value in AUTHOR.items() for part in ("-c", f"{key}={value}")], "commit", "-m", message)
        try:
            _git(repo, "push", "origin", f"HEAD:refs/heads/{branch}")
            return True
        except subprocess.CalledProcessError:
            print(f"Push attempt {attempt} failed. The branch may have moved.")
            if attempt < attempts:
                wait(5 * attempt)
    raise RuntimeError(f"Could not push the refreshed data to {branch} after {attempts} attempts.")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, stdout=subprocess.PIPE, text=True).stdout


if __name__ == "__main__":
    raise SystemExit(main())
