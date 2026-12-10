"""Proves the path a paying developer walks, on a throw-away copy of the site. Standard library only.

    python tools/test_paid_path.py

Nothing in the real data/ or docs/ is touched. In the copy it sets a made-up contact number, adds one
checked page with a salesperson, applies one correction of each kind, builds, and looks at the pages:
claim button, checked mark, WhatsApp buttons, QR link, removed page, sitemap. Then it switches the
number off again and checks that the site is hidden. The weekly refresh runs this before it publishes.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote, urlparse

ROOT = Path(__file__).resolve().parent.parent
# Made-up numbers: valid in form, not anybody's.
CONTACT, MARKETING, SALES = "081200000000", "081100000000", "081300000000"


def run(copy: Path, *arguments: str) -> None:
    result = subprocess.run([sys.executable, *arguments], cwd=copy, capture_output=True, encoding="utf-8")
    if result.returncode != 0:
        raise SystemExit(f"{' '.join(arguments)} failed:\n{result.stdout}\n{result.stderr}")


def page_of(copy: Path, row: dict) -> tuple[str, str, str]:
    district, slug = urlparse(row["url"]).path.strip("/").split("/")[-2:]
    return district, slug, (copy / "docs" / district / slug / "index.html").read_text(encoding="utf-8")


def main() -> int:
    failures: list[str] = []

    def expect(condition: bool, what: str) -> None:
        if not condition:
            failures.append(what)

    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "site"
        copy.mkdir()
        for name in ("data", "src", "tools"):
            shutil.copytree(ROOT / name, copy / name)
        shutil.copyfile(ROOT / "build.py", copy / "build.py")

        run(copy, "tools/set_public.py", "--off")
        run(copy, "build.py")
        rows = [
            row
            for row in json.loads((copy / "data" / "built_projects.json").read_text(encoding="utf-8"))
            if row["source_kind"] == "register"
        ]
        snapshot_ids = {}
        for path in (copy / "data").glob("sikumbang_*.json"):
            for project in json.loads(path.read_text(encoding="utf-8"))["projects"]:
                snapshot_ids[project["source_url"].rsplit("/", 1)[-1]] = project["id"]
        checked_row, plain_row, removed_row, quiet_row, noted_row = rows[:5]
        district, slug, before = page_of(copy, checked_row)
        expect("Klaim halaman ini" in before and "wa.me" not in before, "without a number, pages must not link to WhatsApp")

        def register_id(row: dict) -> str:
            _district, _slug, text = page_of(copy, row)
            return next(identity for identity in snapshot_ids.values() if f">{identity}<" in text)

        example = json.loads((copy / "data" / "checked_page_example.json").read_text(encoding="utf-8"))
        example.update(
            district=district,
            slug=slug,
            marketing_whatsapp=MARKETING,
            sales=[{"code": "Andi", "name": "Andi", "whatsapp": SALES}],
            promo="Gratis biaya akad sampai akhir bulan",
        )
        (copy / "data" / "checked_pages.json").write_text(json.dumps({"pages": [example]}), encoding="utf-8")
        removed_id, quiet_id, noted_id = register_id(removed_row), register_id(quiet_row), register_id(noted_row)
        (copy / "data" / "corrections.json").write_text(
            json.dumps(
                {
                    "hide_projects": [removed_id],
                    "hide_office_contacts": [quiet_id],
                    "notes": {noted_id: {"date": "2026-12-10", "text": "Harga di register sudah tidak berlaku."}},
                }
            ),
            encoding="utf-8",
        )
        qr_file = copy / "src" / "qr" / f"{district}-{slug}.svg"
        qr_file.parent.mkdir(exist_ok=True)
        qr_file.write_text('<svg xmlns="http://www.w3.org/2000/svg"/>', encoding="utf-8")

        run(copy, "tools/set_public.py", "--whatsapp", CONTACT)
        run(copy, "build.py")
        run(copy, "tools/check_site.py")

        _d, _s, checked = page_of(copy, checked_row)
        expect("Sudah dicek developer" in checked, "checked page carries the mark")
        expect(f"wa.me/62{MARKETING[1:]}?text=" in checked, "checked page links to the marketing WhatsApp")
        expect(quote("Tipe 30/60") in checked and "Rp173.000.000" in checked, "the typed message names type and price")
        expect("&quot;andi&quot;" in checked and f"62{SALES[1:]}" in checked, "the salesperson is on the page for ?s=andi")
        expect(f"assets/qr/{district}-{slug}.svg" in checked, "checked page offers its QR code")
        expect((copy / "docs" / "assets" / "qr" / f"{district}-{slug}.svg").exists(), "QR file is published")
        expect("Gratis biaya akad" in checked, "promo is shown")
        expect("Klaim lewat WhatsApp" not in checked, "a checked page no longer asks to be claimed")
        expect('rel="canonical"' in checked and "noindex" not in checked, "a public page has its address and no noindex")

        plain_district, plain_slug, plain = page_of(copy, plain_row)
        claim = f"wa.me/62{CONTACT[1:]}?text="
        expect(claim in plain and "Klaim lewat WhatsApp" in plain, "an unchecked page has the WhatsApp claim button")
        claim_href = plain.split(claim, 1)[1].split('"', 1)[0] if claim in plain else ""
        expect(
            quote(f"{plain_district}/{plain_slug}/") in claim_href,
            "the claim message carries the page address",
        )
        expect(not (copy / "docs" / page_of_path(removed_row)).exists(), "a removed project has no page")
        _d, _s, quiet = page_of(copy, quiet_row)
        expect("tel:" not in quiet, "a project with hidden contacts shows no phone number")
        _d, _s, noted = page_of(copy, noted_row)
        expect("Catatan developer, 10 Des 2026" in noted, "the developer's note is shown with its date")

        home = (copy / "docs" / "index.html").read_text(encoding="utf-8")
        expect('<div class="label">Dicek developer</div><div class="value">1</div>' in home, "home page counts one checked page")
        area = (copy / "docs" / district / "index.html").read_text(encoding="utf-8")
        expect('data-filter="dicek"' in area and "1 halaman sudah dicek developer" in area, "district page shows the checked filter")
        sitemap = (copy / "docs" / "sitemap.xml").read_text(encoding="utf-8")
        expect(f"{district}/{slug}/" in sitemap and page_of_path(removed_row) not in sitemap, "sitemap lists live pages only")
        expect("noindex" in (copy / "docs" / "contoh" / "index.html").read_text(encoding="utf-8"), "the example page is never listed")
        developer = (copy / "docs" / "developer" / "index.html").read_text(encoding="utf-8")
        expect(claim in developer, "the developer page has the WhatsApp button")

        run(copy, "tools/set_public.py", "--off")
        run(copy, "build.py")
        run(copy, "tools/check_site.py")
        _d, _s, hidden_again = page_of(copy, plain_row)
        expect("noindex" in hidden_again and claim not in hidden_again, "switching off hides the site and the number")
        expect(not (copy / "docs" / "sitemap.xml").exists(), "no sitemap while hidden")

    for failure in failures:
        print(f"FAIL  {failure}")
    print("test_paid_path: all passed" if not failures else f"test_paid_path: {len(failures)} problem(s)")
    return 1 if failures else 0


def page_of_path(row: dict) -> str:
    return "/".join(urlparse(row["url"]).path.strip("/").split("/")[-2:]) + "/"


if __name__ == "__main__":
    sys.exit(main())
