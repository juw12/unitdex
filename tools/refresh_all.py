"""Pull every district named in data/site.json from the register, one after another.

    python tools/refresh_all.py

A district whose pull fails keeps its last saved snapshot, and its pages keep showing the older
date. The exit code is 0 when at least one district was refreshed. `tools/check_site.py --max-age`
is what stops a publish when a snapshot has grown too old.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pull_sikumbang import DATA_DIR, pull  # noqa: E402


def main() -> int:
    settings = json.loads((DATA_DIR / "site.json").read_text(encoding="utf-8"))
    refreshed, failed = [], []
    for district in settings["districts"]:
        print(f"== {district['name']} ({district['code']})", flush=True)
        try:
            pull(district["code"], district["slug"])
            refreshed.append(district["slug"])
        except Exception as error:  # one district must not stop the others
            print(f"   FAILED: {type(error).__name__}: {error}", flush=True)
            failed.append(district["slug"])
    print(f"refreshed: {', '.join(refreshed) or 'none'} | failed, old snapshot kept: {', '.join(failed) or 'none'}")
    return 0 if refreshed else 1


if __name__ == "__main__":
    sys.exit(main())
