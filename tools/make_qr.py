"""Make the QR code of one page, for a developer's banner or brochure.

    pip install segno
    python tools/make_qr.py sekupang/renggali-sakura     # writes src/qr/sekupang-renggali-sakura.svg

Run `python build.py` afterwards: a checked page whose QR file exists shows a download link for it.
The build itself needs no extra package; the SVG is saved in the repo.

A salesperson's own link is the page address with ?s=<code> behind it, where <code> is the one
written for that person under "sales" in data/checked_pages.json. Add it as a second argument to
get that person's QR code:

    python tools/make_qr.py sekupang/renggali-sakura andi
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    if len(sys.argv) not in (2, 3) or not re.fullmatch(r"[a-z0-9-]+(/[a-z0-9-]+)?", sys.argv[1].strip("/")):
        print(__doc__)
        return 2
    try:
        import segno
    except ImportError:
        print("This tool needs the segno package: pip install segno")
        return 2

    page_path = sys.argv[1].strip("/")
    sales_code = sys.argv[2].lower() if len(sys.argv) == 3 else ""
    if sales_code and not re.fullmatch(r"[a-z0-9-]+", sales_code):
        print("A sales code has only small letters, digits and dashes.")
        return 2
    if not (ROOT / "docs" / page_path / "index.html").exists():
        print(f"No built page at docs/{page_path}/. Run python build.py and check the address.")
        return 1

    site_url = json.loads((ROOT / "data" / "site.json").read_text(encoding="utf-8"))["site_url"]
    address = f"{site_url}{page_path}/" + (f"?s={sales_code}" if sales_code else "")
    name = page_path.replace("/", "-") + (f"--{sales_code}" if sales_code else "") + ".svg"
    target = ROOT / "src" / "qr" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    # Error correction "m" survives a creased banner; a border of 4 is what phone cameras expect.
    segno.make(address, error="m").save(str(target), scale=10, border=4, xmldecl=False, svgns=True, nl=False)
    print(f"{address} -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
