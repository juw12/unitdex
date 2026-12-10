"""Weekly refresh from a computer: pull the register, build, check, and publish only if every check passes.

    python tools/refresh_and_publish.py              # pull, build, check, commit, push
    python tools/refresh_and_publish.py --no-pull    # the same without asking the register
    python tools/refresh_and_publish.py --no-push    # stop before the commit

The register does not answer GitHub's servers with data (seen 10 Dec 2026), so the pull runs on a
computer with a normal Indonesian connection. See "Refresh" in the README for the scheduled task.
A failed check publishes nothing and leaves the exit code 1.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(arguments: list[str], must_pass: bool = True) -> int:
    print("$ " + " ".join(arguments), flush=True)
    result = subprocess.run(
        arguments, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
    )
    print(result.stdout.rstrip(), flush=True)
    if must_pass and result.returncode != 0:
        print(f"STOPPED: exit code {result.returncode}. Nothing was published.", flush=True)
        sys.exit(1)
    return result.returncode


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-pull", action="store_true", help="do not ask the register, only build and check")
    parser.add_argument("--no-push", action="store_true", help="build and check, but do not commit or push")
    parser.add_argument("--max-age", default="14", help="oldest snapshot, in days, that may still be published")
    parser.add_argument("--git", default=shutil.which("git") or "git", help="path to git when it is not on PATH")
    options = parser.parse_args()
    python, git = sys.executable, options.git

    print(f"start {datetime.now().astimezone().isoformat(timespec='seconds')}", flush=True)
    run([git, "pull", "--ff-only"])
    if not options.no_pull:
        run([python, "tools/refresh_all.py"])
    run([python, "build.py"])
    run([python, "tools/check_site.py", "--against", "HEAD", "--max-age", options.max_age])
    run([python, "tools/test_paid_path.py"])
    if options.no_push:
        print("Checks passed. Not committed (--no-push).", flush=True)
        return
    run([git, "add", "data", "docs"])
    if run([git, "diff", "--cached", "--quiet"], must_pass=False) == 0:
        print("Nothing changed.", flush=True)
        return
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    run([git, "commit", "-m", f"Refresh register data, {today}"])
    run([git, "push"])
    print("Published.", flush=True)


if __name__ == "__main__":
    main()
