"""Set the two switches in data/site.json. Standard library only.

    python tools/set_public.py --whatsapp 081234567890                 # number in, site open to search engines
    python tools/set_public.py --whatsapp 081234567890 --indexable no  # number in, still hidden from search
    python tools/set_public.py --off                                   # number out, hidden again

Run `python build.py` afterwards. With a number set, every project page gets a "Klaim lewat WhatsApp"
button that opens a chat with the project name already typed, and the developer page gets the same.
The site may only be open to search engines while a number is set: a public page needs a way to ask
for a correction. `tools/check_site.py` enforces that.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

SETTINGS = Path(__file__).resolve().parent.parent / "data" / "site.json"
# Indonesian mobile numbers: 08..., 628... or +628..., 10 to 15 digits in all.
MOBILE_NUMBER = re.compile(r"^(?:\+?62|0)8\d{7,11}$")


def clean_number(raw: str) -> str:
    number = re.sub(r"[\s().-]", "", raw)
    if not MOBILE_NUMBER.match(number):
        raise SystemExit("Not an Indonesian mobile number. Write it like 081234567890 or +6281234567890.")
    return number


def set_switches(number: str, indexable: bool) -> None:
    # Only the two lines are rewritten, so the rest of the file keeps its layout and line endings.
    with SETTINGS.open(encoding="utf-8", newline="") as handle:
        text = handle.read()
    text, number_lines = re.subn(r'("contact_whatsapp":\s*)"[^"]*"', rf'\g<1>"{number}"', text)
    text, index_lines = re.subn(r'("indexable":\s*)(?:true|false)', rf"\g<1>{'true' if indexable else 'false'}", text)
    if number_lines != 1 or index_lines != 1:
        raise SystemExit("data/site.json does not have exactly one contact_whatsapp line and one indexable line.")
    with SETTINGS.open("w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def main() -> int:
    parser = argparse.ArgumentParser(description="Set the contact number and the search-engine switch.")
    parser.add_argument("--whatsapp", help="the WhatsApp number developers should write to")
    parser.add_argument("--indexable", choices=("yes", "no"), default="yes", help="let search engines list the site")
    parser.add_argument("--off", action="store_true", help="remove the number and hide the site from search engines")
    arguments = parser.parse_args()

    if arguments.off == bool(arguments.whatsapp):
        parser.error("give either --whatsapp <number> or --off")
    if arguments.off:
        set_switches("", False)
        print("contact number removed | hidden from search engines")
        return 0
    number = clean_number(arguments.whatsapp)
    set_switches(number, arguments.indexable == "yes")
    print(f"contact number set, ends in {number[-3:]} | open to search engines: {arguments.indexable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
