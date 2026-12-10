"""Checks that must pass before the site is published. Standard library only.

    python tools/check_site.py                 # data/ and docs/ as they are now
    python tools/check_site.py --against HEAD  # also compare each district with its last committed pull
    python tools/check_site.py --max-age 7     # fail when a pull is older than 7 days

Run it after `python build.py`. The weekly refresh publishes only when this exits 0.

What it guards:
  1. No personal data. The register's per-unit feed carries buyers' ID numbers; none may reach
     data/ or docs/ (no per-unit rows, no 16-digit ID numbers).
  2. No collapsed pull. If the register answers with far fewer projects than last time, the pull
     is treated as broken, not as news.
  3. The built pages agree with the snapshots: page count, home-page totals, working links.
  4. The two switches in data/site.json: a site without a contact number stays hidden from
     search engines, and a hidden site has "noindex" on every page.
  5. What developers told us is still honoured after a fresh pull: a page they asked to remove
     is not built, and every checked page in data/checked_pages.json carries its mark.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT))

from build import UNSOLD_COMMERCIAL, UNSOLD_SUBSIDISED, whole  # noqa: E402

# An Indonesian ID number (NIK) is 16 digits. Coordinates also have long digit runs, but those
# follow a decimal point, so a run only counts when no digit or point stands in front of it.
ID_NUMBER = re.compile(r"(?<![\d.])\d{16}(?!\d)")
# Keys of the register's per-unit feed. None of them belongs in a saved snapshot.
PER_UNIT_KEYS = ('"bangunan"', '"nik"', '"noKtp"', '"namaPembeli"', '"pembeli"', '"tanggalTerjual"')
SMALLEST_SHARE_OF_LAST_PULL = 0.7


class LinkCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.robots = ""

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "meta" and attributes.get("name") == "robots":
            self.robots = attributes.get("content") or ""
        for name in ("href", "src"):
            if attributes.get(name):
                self.links.append(attributes[name])


def committed_text(reference: str, relative_path: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{reference}:{relative_path}"],
        capture_output=True,
        encoding="utf-8",
    )
    return result.stdout if result.returncode == 0 else None


def check_personal_data(problems: list[str]) -> int:
    scanned = 0
    files = list(DATA.glob("*.json")) + list(DATA.glob("*.csv")) + list(DOCS.rglob("*.html"))
    for path in files:
        text = path.read_text(encoding="utf-8")
        scanned += 1
        relative = path.relative_to(ROOT).as_posix()
        if ID_NUMBER.search(text):
            problems.append(f"{relative}: a 16-digit number that could be an ID number")
        for key in PER_UNIT_KEYS:
            if key in text:
                problems.append(f"{relative}: per-unit field {key} from the register feed")
    return scanned


def load_snapshots(settings: dict) -> dict[str, dict]:
    snapshots = {}
    for district in settings["districts"]:
        path = DATA / f"sikumbang_{district['slug']}.json"
        if path.exists():
            snapshots[district["slug"]] = json.loads(path.read_text(encoding="utf-8"))
    return snapshots


def check_snapshots(snapshots: dict[str, dict], against: str | None, max_age: int | None, problems: list[str]) -> None:
    if not snapshots:
        problems.append("no register snapshot in data/")
    for slug, snapshot in snapshots.items():
        count = len(snapshot["projects"])
        if count == 0:
            problems.append(f"{slug}: the pull has no projects")
        if max_age is not None:
            age = (date.today() - date.fromisoformat(snapshot["pulled_at"][:10])).days
            if age > max_age:
                problems.append(f"{slug}: pulled {age} days ago, limit is {max_age}")
        if against:
            earlier = committed_text(against, f"data/sikumbang_{slug}.json")
            if earlier is None:
                continue
            earlier_count = len(json.loads(earlier)["projects"])
            if count < earlier_count * SMALLEST_SHARE_OF_LAST_PULL:
                problems.append(
                    f"{slug}: {count} projects now, {earlier_count} at {against}. "
                    "A drop this large is treated as a broken pull."
                )


def load_optional(name: str) -> dict:
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check_developer_wishes(snapshots: dict[str, dict], hidden: set[str], problems: list[str]) -> int:
    """Removed pages stay removed, and checked pages are really built as checked."""
    for snapshot in snapshots.values():
        for project in snapshot["projects"]:
            if project["id"] in hidden and any(
                f'>{project["id"]}<' in page.read_text(encoding="utf-8") for page in DOCS.rglob("index.html")
            ):
                problems.append(f"register ID {project['id']} is in hide_projects but still has a page")
    checked_pages = load_optional("checked_pages.json").get("pages", [])
    for page in checked_pages:
        built = DOCS / page["district"] / page["slug"] / "index.html"
        if not built.exists():
            problems.append(f"checked page {page['district']}/{page['slug']} was not built")
        elif "Sudah dicek developer" not in built.read_text(encoding="utf-8"):
            problems.append(f"docs/{page['district']}/{page['slug']}/ does not carry the checked mark")
    return len(checked_pages)


def check_pages(settings: dict, snapshots: dict[str, dict], problems: list[str]) -> dict:
    developer_pages = json.loads((DATA / "developer_pages.json").read_text(encoding="utf-8"))
    hidden = set(load_optional("corrections.json").get("hide_projects", []))
    checked_pages = check_developer_wishes(snapshots, hidden, problems)
    built_districts = set(snapshots)
    register_projects = sum(
        1 for snapshot in snapshots.values() for project in snapshot["projects"] if project["id"] not in hidden
    )
    developer_projects = sum(
        1 for project in developer_pages["projects"] if project.get("district", "sekupang") in built_districts
    )

    project_pages = 0
    for slug in built_districts:
        project_pages += sum(1 for folder in (DOCS / slug).iterdir() if (folder / "index.html").exists())
    expected_pages = register_projects + developer_projects
    if project_pages != expected_pages:
        problems.append(f"{project_pages} project pages built, {expected_pages} projects in the data")

    unsold = 0
    for snapshot in snapshots.values():
        for project in snapshot["projects"]:
            if project["id"] in hidden:
                continue
            counts = project["units"]["status_counts"]
            unsold += sum(counts.get(status, 0) for status in UNSOLD_SUBSIDISED + UNSOLD_COMMERCIAL)
    home = (DOCS / "index.html").read_text(encoding="utf-8")
    if f">{whole(unsold)}<" not in home:
        problems.append(f"home page does not show {whole(unsold)} unsold units, the sum of the snapshots")
    if f"Lihat {expected_pages} proyek" not in home:
        problems.append(f"home page does not say {expected_pages} projects")

    indexable = bool(settings["indexable"])
    has_contact = bool(settings["contact_whatsapp"].strip())
    if indexable and not has_contact:
        problems.append("indexable is true but contact_whatsapp is empty: a public page needs a way to ask for a correction")
    if indexable != (DOCS / "sitemap.xml").exists():
        problems.append("sitemap.xml must exist exactly when indexable is true")

    html_files = sorted(DOCS.rglob("*.html"))
    broken_links = 0
    for path in html_files:
        collector = LinkCollector()
        collector.feed(path.read_text(encoding="utf-8"))
        relative = path.relative_to(DOCS).as_posix()
        hidden = "noindex" in collector.robots
        always_hidden = relative == "404.html" or relative.startswith("contoh/")
        if not indexable and not hidden:
            problems.append(f"docs/{relative}: no noindex line while the site is hidden")
        if indexable and hidden and not always_hidden:
            problems.append(f"docs/{relative}: noindex line while the site is public")
        if relative == "404.html":
            continue  # its links are absolute on purpose
        for link in collector.links:
            if re.match(r"^(https?:|mailto:|tel:|#|data:)", link):
                continue
            target = (path.parent / link.split("#")[0].split("?")[0]).resolve()
            if target.is_dir():
                target = target / "index.html"
            if not target.exists():
                broken_links += 1
                problems.append(f"docs/{relative}: link to {link} leads nowhere")
    if not (DOCS / "assets" / "og.png").exists():
        problems.append("docs/assets/og.png is missing: links shared in WhatsApp would have no picture")
    return {
        "html_files": len(html_files),
        "checked_pages": checked_pages,
        "project_pages": project_pages,
        "unsold": unsold,
        "broken_links": broken_links,
        "indexable": indexable,
        "contact": has_contact,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--against", help="git reference to compare project counts with, e.g. HEAD")
    parser.add_argument("--max-age", type=int, help="oldest allowed pull, in days")
    arguments = parser.parse_args()

    settings = json.loads((DATA / "site.json").read_text(encoding="utf-8"))
    problems: list[str] = []
    scanned = check_personal_data(problems)
    snapshots = load_snapshots(settings)
    check_snapshots(snapshots, arguments.against, arguments.max_age, problems)
    facts = check_pages(settings, snapshots, problems)

    print(
        f"{scanned} files scanned for personal data | {len(snapshots)} districts | "
        f"{facts['project_pages']} project pages, {facts['checked_pages']} checked by a developer | "
        f"{whole(facts['unsold'])} unsold units | "
        f"{facts['html_files']} HTML files | indexable: {facts['indexable']} | contact: {facts['contact']}"
    )
    for problem in problems:
        print(f"FAIL  {problem}")
    print("check_site: all passed" if not problems else f"check_site: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
