"""Pull one Batam district from Sikumbang, the public housing register run by BP Tapera.

    python tools/pull_sikumbang.py                 # Sekupang, writes data/sikumbang_sekupang.json
    python tools/pull_sikumbang.py 217111 sagulung # another district
    python tools/refresh_all.py                    # every district in data/site.json

Only facts a buyer can already read on sikumbang.tapera.go.id are kept: project, developer,
house types, prices, unit counts and the sales office.

The per-unit feed of the register also carries buyers' ID numbers. This script reads that feed
only to count units per status and to find the date of the last recorded sale. No per-unit record
and no personal data is written to disk. Keep it that way.
"""

from __future__ import annotations

import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = "https://sikumbang.tapera.go.id"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
}
PAGE_SIZE = 18
PAUSE_SECONDS = 0.7
# The register drops connections now and then. Wait this long before each further try.
RETRY_WAITS_SECONDS = (3, 10, 30)
WIB = timezone(timedelta(hours=7))

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


class NotData(Exception):
    """The register answered, but not with JSON."""


def get_json(path: str):
    request = urllib.request.Request(BASE + path, headers=HEADERS)
    for wait in (*RETRY_WAITS_SECONDS, None):
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                body = response.read().decode("utf-8", errors="replace")
                try:
                    return json.loads(body)
                except json.JSONDecodeError:
                    # Seen from GitHub's servers on 10 Dec 2026: a web page comes back instead of data.
                    kind = response.headers.get("Content-Type", "no content type")
                    start = " ".join(body[:80].split())
                    raise NotData(f"HTTP {response.status}, {kind}, starts with {start!r}") from None
        except urllib.error.HTTPError as error:
            # "Not found" and "forbidden" will not get better by asking again.
            if wait is None or (error.code < 500 and error.code != 429):
                raise
        except (urllib.error.URLError, http.client.HTTPException, OSError, NotData):
            if wait is None:
                raise
        time.sleep(wait)


def clean(value) -> str:
    return " ".join(str(value or "").split())


def list_locations(district_code: str) -> list[dict]:
    locations = []
    page = 1
    while True:
        result = get_json(
            f"/ajax/lokasi/search?sort=terbaru&kodeWilayah={district_code}&page={page}&limit={PAGE_SIZE}"
        )
        rows = result.get("data", [])
        locations.extend(rows)
        if len(rows) < PAGE_SIZE:
            return locations
        page += 1
        time.sleep(PAUSE_SECONDS)


def count_units(location_id: str) -> dict:
    """Counts per status and the last recorded sale. Nothing per unit leaves this function."""
    payload = get_json(f"/lokasi-perumahan/{location_id}/json")
    units = payload.get("bangunan") or []
    counts = Counter(clean(unit.get("status")) for unit in units)
    sale_dates = sorted(unit["tanggalTerjual"] for unit in units if unit.get("tanggalTerjual"))
    sales_by_year = Counter(date[:4] for date in sale_dates)
    return {
        "units_on_siteplan": len(units),
        "status_counts": dict(sorted(counts.items())),
        "last_sale_date": sale_dates[-1] if sale_dates else None,
        "sales_by_year": dict(sorted(sales_by_year.items())),
    }


def tidy_location(row: dict) -> dict:
    area = row.get("wilayah") or {}
    developer = row.get("pengembang") or {}
    latitude, _, longitude = clean(row.get("koordinatPerumahan")).partition(",")

    house_types = []
    for house_type in row.get("tipeRumah") or []:
        if house_type.get("hide"):
            continue
        house_types.append(
            {
                "name": clean(house_type.get("nama")),
                "kind": clean(house_type.get("status")),
                "price": house_type.get("harga"),
                "building_m2": house_type.get("luasBangunan"),
                "land_m2": house_type.get("luasTanah"),
                "bedrooms": house_type.get("kamarTidur"),
                "bathrooms": house_type.get("kamarMandi"),
                "floors": house_type.get("jumlahLantai"),
                "roof": clean(house_type.get("spesifikasiAtap")),
                "wall": clean(house_type.get("spesifikasiDinding")),
                "floor": clean(house_type.get("spesifikasiLantai")),
                "foundation": clean(house_type.get("spesifikasiPondasi")),
                "updated": clean(house_type.get("updatedAt"))[:10],
            }
        )

    offices = []
    for office in row.get("kantorPemasaran") or []:
        if office.get("hide"):
            continue
        offices.append(
            {
                "address": clean(office.get("alamat")),
                "number": clean(office.get("nomor")),
                "phone": clean(office.get("noTelp")),
                "whatsapp": clean(office.get("noWhatsapp")),
                "email": clean(office.get("email")),
                "website": clean(office.get("website")),
                "updated": clean(office.get("updatedAt"))[:10],
            }
        )

    return {
        "id": row["idLokasi"],
        "register_name": clean(row.get("namaPerumahan")),
        "kind": clean(row.get("jenisPerumahan")),
        "district": clean(area.get("kecamatan")),
        "village": clean(area.get("kelurahan")),
        "developer": clean(developer.get("nama")),
        "association": clean(developer.get("asosiasi")),
        "latitude": latitude.strip() or None,
        "longitude": longitude.strip() or None,
        "listed_subsidised_left": row.get("jumlahUnit"),
        "listed_commercial_left": row.get("jumlahUnitKomersil"),
        "house_types": house_types,
        "offices": offices,
        "source_url": f"{BASE}/lokasi-perumahan/{row['idLokasi']}",
    }


def pull(district_code: str, district_slug: str) -> Path:
    """Pull one district and save it. The file is replaced only after the whole pull worked."""
    projects = []
    for row in list_locations(district_code):
        project = tidy_location(row)
        project["units"] = count_units(project["id"])
        projects.append(project)
        print(f"  {project['id']}  {project['register_name']}", flush=True)
        time.sleep(PAUSE_SECONDS)

    snapshot = {
        "source": "Sikumbang, BP Tapera (https://sikumbang.tapera.go.id/)",
        "district_code": district_code,
        "pulled_at": datetime.now(WIB).isoformat(timespec="minutes"),
        "projects": projects,
    }
    target = DATA_DIR / f"sikumbang_{district_slug}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(f"{len(projects)} projects -> {target}", flush=True)
    return target


def main() -> None:
    district_code = sys.argv[1] if len(sys.argv) > 1 else "217103"
    district_slug = sys.argv[2] if len(sys.argv) > 2 else "sekupang"
    pull(district_code, district_slug)


if __name__ == "__main__":
    main()
