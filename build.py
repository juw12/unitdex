"""Build the Unitdex static site into docs/.

    python build.py

Reads data/*.json and data/*.csv, writes plain HTML. No dependencies outside the standard library.
Two switches live in data/site.json (set both with tools/set_public.py):
  "indexable": false         -> every page asks search engines not to list it
  "contact_whatsapp": ""     -> the number shown to developers; empty means no number is shown

Two optional files hold what developers tell us:
  data/checked_pages.json    -> price lists a developer sent and approved (the paid product)
  data/corrections.json      -> pages or contacts a developer asked to remove, and notes to show
"""

from __future__ import annotations

import csv
import html
import json
import re
import shutil
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
SRC = ROOT / "src"
OUT = ROOT / "docs"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
KEEP_UPPER = {"GIA", "SP", "II", "III", "IV", "PT", "CV", "BTN"}
FONT_LINK = (
    "https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@400;600;700"
    "&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap"
)

# Status words used by the register, with the label the register itself shows next to them.
UNIT_STATUS = [
    ("subsidi", "Subsidi", "Kavling (belum dibangun)", True),
    ("pembangunan", "Subsidi", "Dalam pembangunan", True),
    ("ready", "Subsidi", "Ready stock", True),
    ("dibooking", "Subsidi", "Proses bank", False),
    ("terjual", "Subsidi", "Terjual", False),
    ("komersil", "Komersil", "Kavling (belum dibangun)", True),
    ("komersil-pembangunan", "Komersil", "Dalam pembangunan", True),
    ("komersil-tersedia", "Komersil", "Ready stock", True),
    ("komersil-dibooking", "Komersil", "Dipesan", False),
    ("komersil-terjual", "Komersil", "Terjual", False),
]
UNSOLD_SUBSIDISED = ("subsidi", "pembangunan", "ready")
UNSOLD_COMMERCIAL = ("komersil", "komersil-pembangunan", "komersil-tersedia")

GAPS = [
    "Harga hari ini untuk setiap tipe",
    "Sisa unit hari ini, per blok",
    "Booking fee dan cara bayar uang muka",
    "Biaya di luar harga: AJB, BPHTB, biaya bank, balik nama",
    "Tahun berakhirnya UWT (sewa lahan BP Batam)",
    "Jadwal serah terima kunci",
    "Promo yang sedang berjalan",
]


# ---------------------------------------------------------------- small helpers


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def type_label(name: str) -> str:
    """House type name without a trailing '(subsidi)' / '(komersil)' note, for the calculator list."""
    return re.sub(r"\s*\((subsidi|komersil|komersial)\)\s*$", "", name, flags=re.I).strip()


def whole(value) -> str:
    """Whole number with Indonesian thousands separator (1.460)."""
    return f"{int(value):,}".replace(",", ".")


def rupiah(amount) -> str:
    if amount is None:
        return "tidak tertulis"
    return "Rp" + f"{whole(int(round(amount)))}".replace(",", ".")


def date_id(iso_date: str | None) -> str:
    if not iso_date:
        return "tidak ada"
    year, month, day = (int(part) for part in iso_date[:10].split("-"))
    return f"{day} {MONTHS[month - 1]} {year}"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def title_words(text: str) -> str:
    words = []
    for word in text.split():
        bare = word.strip(".,()")
        if bare.upper() in KEEP_UPPER:
            words.append(word.upper())
        elif any(char.isdigit() for char in word):
            words.append(word)
        else:
            words.append(word.capitalize())
    return " ".join(words)


def tidy_project_name(register_name: str) -> str:
    name = re.sub(r"^(KOMPLEK\.?\s+)?(PERUMAHAN\s+)?", "", register_name.strip(), flags=re.I)
    return title_words(name)


def tidy_developer(name: str) -> str:
    name = re.sub(r"^PT\.?\s*", "PT ", name.strip(), flags=re.I)
    return title_words(name).replace("Pt.", "PT").replace(", Pt", ", PT")


def tidy_phone(phone: str) -> str:
    return re.sub(r"\s*-\s*", "-", phone.strip())


def phone_digits(phone: str) -> str:
    digits = re.sub(r"[^0-9+]", "", phone)
    if digits.startswith("0"):
        digits = "+62" + digits[1:]
    return digits


def monthly_payment(loan: float, yearly_rate_percent: float, years: int) -> float:
    """Equal monthly payments at a fixed rate."""
    months = years * 12
    monthly_rate = yearly_rate_percent / 100 / 12
    if monthly_rate == 0:
        return loan / months
    return loan * monthly_rate / (1 - (1 + monthly_rate) ** -months)


# ---------------------------------------------------------------- data


def load_json(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def load_optional_json(name: str, default):
    path = DATA / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def load_checked_pages() -> dict[tuple[str, str], dict]:
    """Price lists that a developer sent and approved, by (district slug, project slug)."""
    pages = {}
    for page in load_optional_json("checked_pages.json", {}).get("pages", []):
        check_checked_page(page, "data/checked_pages.json")
        pages[(page["district"], page["slug"])] = page
    return pages


def check_checked_page(page: dict, where: str) -> None:
    """Stop the build with a plain message when a checked page misses something it cannot do without."""
    missing = [key for key in ("district", "slug", "price_list_on", "units_updated_on", "types") if not page.get(key)]
    for house_type in page.get("types") or []:
        missing += [f"types.{key}" for key in ("name", "kind", "price", "units_left") if house_type.get(key) is None]
    for person in page.get("sales") or []:
        missing += [f"sales.{key}" for key in ("code", "name", "whatsapp") if not person.get(key)]
    if missing:
        raise SystemExit(f"{where}, {page.get('district')}/{page.get('slug')}: missing {', '.join(missing)}")


def load_register_projects(snapshot: dict, today: date, corrections: dict | None = None) -> list[dict]:
    corrections = corrections or {}
    hidden_projects = set(corrections.get("hide_projects", []))
    hidden_contacts = set(corrections.get("hide_office_contacts", []))
    notes = corrections.get("notes", {})
    projects = []
    used_slugs: set[str] = set()
    for row in snapshot["projects"]:
        name = tidy_project_name(row["register_name"])
        slug = slugify(name)
        if slug in used_slugs:
            slug = f"{slug}-{slugify(tidy_developer(row['developer']).replace('PT ', ''))}"
        used_slugs.add(slug)
        if row["id"] in hidden_projects:
            continue  # the developer asked for the page to be removed; the slug stays taken so other addresses do not move
        if row["id"] in hidden_contacts:
            row = {**row, "offices": []}

        counts = row["units"]["status_counts"]
        subsidised_prices = [t["price"] for t in row["house_types"] if t["kind"] == "subsidi" and t["price"]]
        commercial_prices = [t["price"] for t in row["house_types"] if t["kind"] != "subsidi" and t["price"]]
        last_sale = row["units"]["last_sale_date"]
        days_since_sale = (today - date.fromisoformat(last_sale)).days if last_sale else None

        projects.append(
            {
                **row,
                "source_kind": "register",
                "slug": slug,
                "name": name,
                "developer_name": tidy_developer(row["developer"]),
                "unsold_subsidised": sum(counts.get(status, 0) for status in UNSOLD_SUBSIDISED),
                "unsold_commercial": sum(counts.get(status, 0) for status in UNSOLD_COMMERCIAL),
                "sold_total": counts.get("terjual", 0) + counts.get("komersil-terjual", 0),
                "subsidised_prices": subsidised_prices,
                "commercial_prices": commercial_prices,
                "last_sale": last_sale,
                "days_since_sale": days_since_sale,
                "sales_this_year": row["units"]["sales_by_year"].get(str(today.year), 0),
                "developer_note": notes.get(row["id"]),
            }
        )
    # Most recent recorded sale first: the projects that are selling now lead the page.
    projects.sort(key=lambda p: (p["last_sale"] or "", p["unsold_subsidised"] + p["unsold_commercial"]), reverse=True)
    return projects


def load_city_list(district_slug: str) -> dict[str, list[dict]]:
    """Estate names from the city's own list, by village. Empty when no list was saved for the district."""
    by_village: dict[str, list[dict]] = {}
    path = DATA / f"city_list_{district_slug}.csv"
    if not path.exists():
        return by_village
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            by_village.setdefault(row["kelurahan"].title(), []).append(row)
    return by_village


# ---------------------------------------------------------------- page shell


class Site:
    def __init__(self) -> None:
        self.settings = load_json("site.json")
        self.developer_pages = load_json("developer_pages.json")
        self.counts = load_json("register_counts_batam.json")
        self.corrections = load_optional_json("corrections.json", {})
        self.checked = load_checked_pages()
        self.checked_built: set[tuple[str, str]] = set()
        self.written: list[str] = []

        # One area per district that has a saved register snapshot (data/sikumbang_<slug>.json).
        self.areas: list[dict] = []
        for district in self.settings["districts"]:
            snapshot_path = DATA / f"sikumbang_{district['slug']}.json"
            if not snapshot_path.exists():
                continue
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
            pulled = snapshot["pulled_at"][:10]
            self.areas.append(
                {
                    "slug": district["slug"],
                    "name": district["name"],
                    "snapshot": snapshot,
                    "pulled": pulled,
                    "projects": load_register_projects(snapshot, date.fromisoformat(pulled), self.corrections),
                    "developer_projects": [
                        project
                        for project in self.developer_pages["projects"]
                        if project.get("district", "sekupang") == district["slug"]
                    ],
                    "city_list": load_city_list(district["slug"]),
                }
            )
        self.today = max(date.fromisoformat(area["pulled"]) for area in self.areas)
        self.use_area(self.areas[0])

    def use_area(self, area: dict) -> None:
        """Point the page builders at one district."""
        self.area = area
        self.snapshot = area["snapshot"]
        self.pulled = area["pulled"]
        self.projects = area["projects"]
        self.developer_projects = area["developer_projects"]
        self.city_list = area["city_list"]

    # -- shell

    def layout(self, *, title: str, description: str, body: str, depth: int, never_index: bool = False) -> str:
        root = "../" * depth or "./"
        robots = ""
        if never_index or not self.settings["indexable"]:
            robots = '<meta name="robots" content="noindex, nofollow">\n'
        name = self.settings["name"]
        return f"""<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{esc(name)}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:image" content="{esc(self.settings["site_url"])}assets/og.png">
{robots}<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONT_LINK}">
<link rel="stylesheet" href="{root}assets/theme.css">
<link rel="stylesheet" href="{root}assets/site.css">
<link rel="icon" href="{root}assets/icon.svg" type="image/svg+xml">
</head>
<body>
<header class="masthead">
  <div class="wrap">
    <a class="brand" href="{root}">Unit<span>dex</span></a>
    <nav aria-label="Menu utama">
      <a href="{root}#kecamatan">Kecamatan</a>
      <a href="{root}cara-cek/">Cara kami mengecek</a>
      <a href="{root}developer/">Untuk developer</a>
    </nav>
  </div>
</header>
<main class="wrap">
{body}
</main>
<footer>
  <div class="wrap">
    <p><strong>{esc(name)}</strong>. {esc(self.settings["tagline_en"])}</p>
    <p>{esc(name)} bukan agen dan bukan developer. Tidak menerima komisi penjualan, tidak memegang booking fee
    atau uang pembeli, dan tidak menyimpan data pembeli. Angka di situs ini berasal dari sumber yang disebut di
    setiap halaman, dengan tanggal pengambilannya. Selalu cek ulang ke developer sebelum membayar apa pun.</p>
    <p><a href="{root}cara-cek/">Sumber data dan cara kami mengecek</a> ·
    <a href="{root}developer/">Koreksi atau klaim halaman proyek</a></p>
  </div>
</footer>
<script src="{root}assets/app.js" defer></script>
</body>
</html>
"""

    def write(self, relative_path: str, content: str) -> None:
        # The page's own address: for link previews always, as the canonical address only when the page may be listed.
        page_url = self.settings["site_url"] + relative_path.removesuffix("index.html")
        head = f'<meta property="og:url" content="{esc(page_url)}">\n'
        if self.settings["indexable"] and 'name="robots"' not in content:
            head += f'<link rel="canonical" href="{esc(page_url)}">\n'
        content = content.replace("</head>", head + "</head>", 1)
        target = OUT / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        self.written.append(relative_path)

    def whatsapp_link(self, message: str) -> str:
        """Opens a WhatsApp chat with Unitdex, message already typed. Empty while no contact number is set."""
        number = self.settings["contact_whatsapp"].strip()
        if not number:
            return ""
        return f"https://wa.me/{phone_digits(number).lstrip('+')}?text={quote(message)}"

    def contact_line(self) -> str:
        link = self.whatsapp_link(
            "Halo Unitdex, saya dari developer / marketing proyek di Batam. Saya mau kirim price list untuk halaman proyek kami: "
        )
        if not link:
            return "<p>Balas pesan WhatsApp yang Anda terima dari kami, dan lampirkan price list terbaru.</p>"
        return (
            f'<p><a class="button" href="{esc(link)}" rel="nofollow noopener">Kirim price list lewat WhatsApp</a></p>\n'
            f'<p class="small">WhatsApp {esc(self.settings["name"])}: {esc(self.settings["contact_whatsapp"].strip())}. '
            "Koreksi dan permintaan hapus data lewat nomor yang sama, gratis.</p>"
        )

    # -- shared blocks

    def claim_block(self, root: str, project_name: str, page_path: str) -> str:
        setup = rupiah(self.settings["setup_fee"])
        monthly = rupiah(self.settings["monthly_fee"])
        link = self.whatsapp_link(
            f"Halo Unitdex, saya dari marketing {project_name}. Saya mau klaim halaman ini dan kirim price list terbaru: "
            f"{self.settings['site_url']}{page_path}"
        )
        if link:
            buttons = (
                f'<a class="button" href="{esc(link)}" rel="nofollow noopener">Klaim lewat WhatsApp</a>\n'
                f'  <a class="button ghost" href="{root}developer/">Biaya dan caranya</a>'
            )
        else:
            buttons = f'<a class="button" href="{root}developer/">Klaim halaman ini</a>'
        return f"""<section class="claim">
  <h3>Anda developer atau marketing {esc(project_name)}?</h3>
  <p>Halaman ini dibuat dari data publik dan belum Anda cek. Kirim price list terbaru, kami ubah menjadi halaman
  yang sudah dicek: harga per tipe, sisa unit, rincian biaya, tabel cicilan, dan tombol WhatsApp langsung ke
  marketing Anda. {self.settings["free_first"]} developer pertama gratis. Setelah itu {setup} sekali dan
  {monthly} per bulan. Koreksi dan penghapusan data selalu gratis.</p>
  {buttons}
  <a class="button ghost" href="{root}contoh/">Lihat contoh halaman yang sudah dicek</a>
</section>"""

    def checked_blocks(self, page: dict, project_name: str, root: str, page_path: str, demo: bool = False) -> str:
        """What the developer sent and approved: price list, units left, costs, and the WhatsApp buttons.

        The example page (contoh/) is drawn by this same function, so it always shows what a developer really gets.
        """
        mark = ' <span class="small">(contoh)</span>' if demo else ""
        figure_note = "contoh" if demo else "menurut developer"
        types = page["types"]
        number = phone_digits(page.get("marketing_whatsapp") or "").lstrip("+")

        def ask(message: str, label: str, css_class: str) -> str:
            href = f"https://wa.me/{number}?text={quote(message)}"
            return f'<a class="{css_class}" data-wa href="{esc(href)}" rel="nofollow noopener">{esc(label)}</a>'

        with_blocks = any(house_type.get("blocks") for house_type in types)
        rows = []
        for house_type in types:
            cells = (
                f"<td>{esc(house_type['name'])}</td><td>{esc(house_type['kind'])}</td><td>{esc(house_type.get('rooms', ''))}</td>"
                f'<td class="num">{rupiah(house_type["price"])}</td><td class="num">{whole(house_type["units_left"])}</td>'
            )
            if with_blocks:
                cells += f"<td>{esc(house_type.get('blocks', ''))}</td>"
            if number:
                message = (
                    f"Halo, saya lihat {house_type['name']} {project_name} di Unitdex, harga {rupiah(house_type['price'])}. "
                    "Apakah masih ada unit?"
                )
                cells += f"<td>{ask(message, 'Tanya', 'ask')}</td>"
            rows.append(f"<tr>{cells}</tr>")
        head = '<th>Tipe</th><th>Jenis</th><th>Kamar</th><th class="num">Harga</th><th class="num">Sisa unit</th>'
        head += "<th>Blok</th>" if with_blocks else ""
        head += "<th>WhatsApp</th>" if number else ""

        if page.get("sold_out"):
            status = (
                "<strong>Sudah dicek developer: habis terjual.</strong> Menurut developer semua unit sudah terjual. "
                f"Kabar terakhir {date_id(page['units_updated_on'])}."
            )
        else:
            status = (
                "<strong>Sudah dicek developer.</strong> Price list dikirim marketing proyek pada "
                f"{date_id(page['price_list_on'])}. Sisa unit diperbarui {date_id(page['units_updated_on'])}."
            )
        if demo:
            status += ' <span class="small">(contoh tulisan)</span>'

        figures = [
            ("Harga mulai", rupiah(min(house_type["price"] for house_type in types))),
            ("Sisa unit", whole(sum(house_type["units_left"] for house_type in types))),
        ]
        if page.get("uwt_ends"):
            figures.append(("UWT berakhir", esc(page["uwt_ends"])))
        if page.get("handover"):
            figures.append(("Serah terima", esc(page["handover"])))
        figures_html = "".join(
            f'<div class="figure"><div class="label">{label}</div><div class="value">{value}</div>'
            f'<div class="note">{figure_note}</div></div>'
            for label, value in figures
        )

        costs_html = ""
        if page.get("costs"):
            cost_rows = "".join(
                f"<tr><td>{esc(cost['label'])}</td><td class=\"num\">{rupiah(cost['amount'])}</td><td>{esc(cost.get('note', ''))}</td></tr>"
                for cost in page["costs"]
            )
            costs_html = f"""<h2>Rincian biaya{mark}</h2>
<div class="table-scroll"><table>
<thead><tr><th>Biaya</th><th class="num">Jumlah</th><th>Keterangan</th></tr></thead>
<tbody>{cost_rows}</tbody>
</table></div>"""
        promo_html = f"<p><strong>Promo:</strong> {esc(page['promo'])}</p>" if page.get("promo") else ""

        if demo:
            ask_html = """<h2>Tanya marketing</h2>
<p>Di halaman asli, tombol ini membuka WhatsApp marketing proyek dengan pesan yang sudah terisi:</p>
<p class="mono">"Halo, saya lihat Tipe 30/60 di Unitdex, harga Rp173.000.000. Apakah masih ada unit?"</p>
<p><span class="button" aria-disabled="true">WhatsApp marketing (contoh, tidak aktif)</span></p>
<p class="small">Setiap sales mendapat link sendiri ke halaman ini. Pembeli yang datang dari link itu langsung
terhubung ke WhatsApp sales tersebut.</p>"""
        elif number:
            # A link that ends in ?s=<code> points every WhatsApp button at that salesperson (see src/app.js).
            people = {
                person["code"].lower(): {"name": person["name"], "wa": phone_digits(person["whatsapp"]).lstrip("+")}
                for person in page.get("sales") or []
            }
            general = f"Halo, saya lihat {project_name} di Unitdex. Saya mau tanya harga dan unit yang masih ada."
            ask_html = f"""<section data-sales="{esc(json.dumps(people, ensure_ascii=False))}">
<h2>Tanya marketing</h2>
<p data-sales-note hidden></p>
<p>{ask(general, f"WhatsApp marketing {project_name}", "button")}</p>
<p class="small">Pesan Anda langsung masuk ke WhatsApp marketing proyek. Unitdex tidak menerima dan tidak menyimpan
pesan itu.</p>
</section>"""
        else:
            ask_html = ""

        qr_name = page_path.strip("/").replace("/", "-") + ".svg"
        qr_html = ""
        if (SRC / "qr" / qr_name).exists():
            qr_html = (
                f'<p class="small">Untuk spanduk dan brosur: <a href="{root}assets/qr/{esc(qr_name)}" download>unduh kode QR '
                "halaman ini</a>.</p>"
            )

        return f"""<div class="status checked">
  <p>{status}</p>
</div>

<div class="figures">
  {figures_html}
</div>

<h2>Price list{mark}</h2>
<div class="table-scroll"><table>
<thead><tr>{head}</tr></thead>
<tbody>{"".join(rows)}</tbody>
</table></div>
{promo_html}
{costs_html}
{ask_html}
{qr_html}"""

    def flpp_block(self, prices: list[int]) -> str:
        rules = self.settings["flpp"]
        rows = []
        for price in sorted(set(prices), reverse=True):
            down_payment = price * rules["min_down_payment_percent"] / 100
            loan = price - down_payment
            cells = "".join(
                f'<td class="num">{rupiah(monthly_payment(loan, rules["rate_percent"], years))}</td>'
                for years in (20, 15, 10)
            )
            rows.append(
                f'<tr><td class="num">{rupiah(price)}</td>{cells}<td class="num">{rupiah(down_payment)}</td></tr>'
            )
        return f"""<h2>Perkiraan cicilan KPR subsidi</h2>
<p>Hitungan kami dengan aturan KPR FLPP: bunga tetap {rules["rate_percent"]}% per tahun, uang muka mulai
{rules["min_down_payment_percent"]}%, cicilan sama setiap bulan. BP Tapera menulis jangka waktu paling lama
{rules["max_years"]} tahun; lama cicilan yang disetujui ditentukan bank. Angka pasti hanya dari bank.</p>
<div class="table-scroll"><table>
<thead><tr><th class="num">Harga</th><th class="num">20 tahun</th><th class="num">15 tahun</th>
<th class="num">10 tahun</th><th class="num">Uang muka {rules["min_down_payment_percent"]}%</th></tr></thead>
<tbody>{"".join(rows)}</tbody>
</table></div>
<h3>Cek sendiri: apakah Anda bisa ikut KPR subsidi?</h3>
<ul>
  <li>Warga negara Indonesia, belum menikah atau suami istri.</li>
  <li>Belum punya rumah.</li>
  <li>Belum pernah menerima subsidi atau bantuan pembiayaan rumah dari pemerintah.</li>
  <li>Penghasilan per bulan paling banyak {rupiah(rules["income_cap_single"])} (belum menikah) atau
  {rupiah(rules["income_cap_married"])} (menikah). Ini batas untuk Kepulauan Riau.</li>
  <li>Harga rumah subsidi di Kepulauan Riau paling banyak {rupiah(rules["price_cap"])}
  ({esc(rules["price_cap_rule"])}).</li>
</ul>
<p class="small">Sumber: <a href="{esc(rules["source_rules"])}" rel="nofollow noopener">halaman KPR FLPP BP Tapera</a>
dan <a href="{esc(rules["source_price_cap"])}" rel="nofollow noopener">{esc(rules["price_cap_rule"])}</a>,
dibuka {date_id(rules["opened_on"])}. Bank tetap memeriksa riwayat kredit dan kemampuan bayar Anda.</p>"""

    def calculator(self, options: list[tuple[str, int]], rate: str, down: str) -> str:
        if not options:
            return ""
        choices = "".join(f'<option value="{price}">{esc(label)}</option>' for label, price in options)
        return f"""<h3>Hitung sendiri</h3>
<form class="calc" data-calc onsubmit="return false">
  <label>Tipe dan harga<select name="price">{choices}</select></label>
  <label>Uang muka (%)<input name="down" inputmode="decimal" value="{esc(down)}"></label>
  <label>Lama cicilan (tahun)<input name="years" inputmode="numeric" value="20"></label>
  <label>Bunga per tahun (%)<input name="rate" inputmode="decimal" value="{esc(rate)}" placeholder="tanya bank"></label>
  <output>Isi harga, uang muka, lama cicilan dan bunga.</output>
</form>
<p class="small">Untuk rumah komersil, isi bunga sesuai penawaran bank Anda. Hitungan ini perkiraan, bukan penawaran.</p>"""

    # -- pages

    def card(self, project: dict) -> str:
        tags = []
        badges = []
        if project["unsold_subsidised"]:
            tags.append("subsidi")
        if project["unsold_commercial"]:
            tags.append("komersil")
        if project["days_since_sale"] is not None and project["days_since_sale"] <= 90:
            tags.append("aktif")
            badges.append('<span class="tag live">Penjualan tercatat 90 hari terakhir</span>')
        elif project["days_since_sale"] is None or project["days_since_sale"] > 365:
            badges.append('<span class="tag quiet">Tidak ada penjualan tercatat 12 bulan terakhir</span>')

        prices = project["subsidised_prices"] + project["commercial_prices"]
        price_label = "Harga di register"
        checked = self.checked.get((self.area["slug"], project["slug"]))
        if checked:
            # The badge is the only difference in the list. A checked page does not move up: order stays by last sale.
            tags.append("dicek")
            badges.insert(0, '<span class="tag live">Sudah dicek developer</span>')
            prices = [house_type["price"] for house_type in checked["types"]]
            price_label = f"Price list {date_id(checked['price_list_on'])}"
        if not prices:
            price_text = "tidak tertulis"
        elif min(prices) == max(prices):
            price_text = rupiah(min(prices))
        else:
            price_text = f"{rupiah(min(prices))} - {rupiah(max(prices))}"

        return f"""<li class="card" data-tags="{" ".join(tags)}">
  <h3><a href="{esc(project["slug"])}/">{esc(project["name"])}</a></h3>
  <div class="who">{esc(project["developer_name"])} · {esc(project["village"])}</div>
  <div>{"".join(badges)}</div>
  <dl>
    <dt>{price_label}</dt><dd>{price_text}</dd>
    <dt>Belum terjual, subsidi</dt><dd>{project["unsold_subsidised"]}</dd>
    <dt>Belum terjual, komersil</dt><dd>{project["unsold_commercial"]}</dd>
    <dt>Penjualan terakhir tercatat</dt><dd>{date_id(project["last_sale"])}</dd>
  </dl>
</li>"""

    def developer_card(self, project: dict) -> str:
        price = f"mulai {rupiah(project['price_from'])}" if project["price_from"] else "tidak ditampilkan"
        return f"""<li class="card">
  <h3><a href="{esc(project["slug"])}/">{esc(project["name"])}</a></h3>
  <div class="who">{esc(project["developer"])} · {esc(project["area_as_written"])}</div>
  <div><span class="tag">Komersil, dari situs developer</span></div>
  <dl>
    <dt>Harga di situs developer</dt><dd>{price}</dd>
    <dt>Sisa unit</dt><dd>tidak ditampilkan</dd>
  </dl>
</li>"""

    def build_area(self) -> None:
        projects = self.projects
        developer_projects = self.developer_projects
        rules = self.settings["flpp"]
        area_name = self.area["name"]
        area_slug = self.area["slug"]

        unsold_subsidised = sum(p["unsold_subsidised"] for p in projects)
        unsold_commercial = sum(p["unsold_commercial"] for p in projects)
        sales_this_year = sum(p["sales_this_year"] for p in projects)
        active = sum(1 for p in projects if p["days_since_sale"] is not None and p["days_since_sale"] <= 90)
        with_subsidised_price = [p for p in projects if p["subsidised_prices"]]
        below_cap = sum(1 for p in with_subsidised_price if max(p["subsidised_prices"]) < rules["price_cap"])
        city_total = sum(len(rows) for rows in self.city_list.values())

        city_sections = []
        for village in sorted(self.city_list):
            rows = self.city_list[village]
            items = "".join(
                f"<li>{esc(title_words(row['estate']))} <span>{esc(tidy_developer(row['developer']))}</span></li>"
                for row in rows
            )
            city_sections.append(f"<details><summary>{esc(village)} ({len(rows)})</summary><ul>{items}</ul></details>")

        if developer_projects:
            lede = (
                f"{len(projects)} proyek dari register pemerintah dan {len(developer_projects)} proyek komersil dari "
                "situs developer, dengan harga, sisa unit dan tanggal penjualan terakhir yang tercatat."
            )
            taken = (
                f"Angka diambil dari Sikumbang (BP Tapera) pada {date_id(self.pulled)} dan dari situs developer pada "
                f"{date_id(self.developer_pages['opened_on'])}."
            )
            developer_section = f"""<h2>Proyek komersil dari situs developer</h2>
<p>{len(developer_projects)} proyek yang halaman resminya bisa kami buka. Daftar ini belum lengkap: banyak developer di
{esc(area_name)} hanya memasang harga di brosur gambar, Facebook atau WhatsApp.</p>
<ul class="cards">
{"".join(self.developer_card(project) for project in developer_projects)}
</ul>"""
        else:
            lede = (
                f"{len(projects)} proyek dari register pemerintah, dengan harga, sisa unit dan tanggal penjualan "
                "terakhir yang tercatat."
            )
            taken = f"Angka diambil dari Sikumbang (BP Tapera) pada {date_id(self.pulled)}."
            developer_section = f"""<h2>Proyek komersil</h2>
<p>Belum ada. Halaman ini baru memuat proyek yang ada di register pemerintah, yang terutama menjual rumah subsidi.
Proyek komersil di {esc(area_name)} ditambahkan setelah developernya mengirim price list.</p>"""

        checked_here = sum(1 for district, _slug in self.checked if district == area_slug)
        if checked_here:
            checked_status = f"{checked_here} halaman sudah dicek developer."
            checked_filter = '\n  <button type="button" data-filter="dicek" aria-pressed="false">Sudah dicek developer</button>'
        else:
            checked_status = "Belum ada halaman yang dicek developer."
            checked_filter = ""

        if city_sections:
            city_section = f"""<h2>Semua {city_total} perumahan {esc(area_name)} di daftar Pemko Batam</h2>
<p>Daftar perumahan dari Dinas Perumahan Kota Batam (Geoportal Hang Jebat), termasuk perumahan lama yang sudah habis
terjual. Nama developer ditulis seperti di daftar itu.</p>
{"".join(city_sections)}"""
        else:
            city_section = ""

        body = f"""<p class="crumbs"><a href="../">Unitdex</a> / {esc(area_name)}</p>
<h1>Rumah baru di {esc(area_name)}, Batam</h1>
<p class="lede">{lede}</p>

<div class="status">
  <p><strong>{checked_status}</strong> {taken}
  Developer mengisi register itu sendiri, jadi sebagian angka sudah lama.</p>
</div>

<div class="figures">
  <div class="figure"><div class="label">Proyek di register</div><div class="value">{len(projects)}</div>
    <div class="note">Sikumbang, Kecamatan {esc(area_name)}</div></div>
  <div class="figure"><div class="label">Subsidi belum terjual</div><div class="value">{whole(unsold_subsidised)}</div>
    <div class="note">kavling, dibangun, ready stock</div></div>
  <div class="figure"><div class="label">Komersil belum terjual</div><div class="value">{whole(unsold_commercial)}</div>
    <div class="note">di proyek yang sama</div></div>
  <div class="figure"><div class="label">Terjual tercatat {self.today.year}</div><div class="value">{whole(sales_this_year)}</div>
    <div class="note">sampai {date_id(self.pulled)}</div></div>
  <div class="figure"><div class="label">Proyek aktif</div><div class="value">{active}</div>
    <div class="note">ada penjualan 90 hari terakhir</div></div>
</div>

<p>Di {below_cap} dari {len(with_subsidised_price)} proyek, harga subsidi tertinggi yang tertulis di register masih
di bawah {rupiah(rules["price_cap"])}, batas harga rumah subsidi Kepulauan Riau yang berlaku sekarang. Developer boleh
menjual di bawah batas, tetapi angka lama biasanya berarti register belum diperbarui. Tanyakan harga hari ini.</p>

<h2>Proyek di register pemerintah</h2>
<p>Urut dari penjualan terakhir yang tercatat. <span data-shown>{len(projects)}</span> proyek ditampilkan.</p>
<div class="filters" data-filters>
  <button type="button" data-filter="all" aria-pressed="true">Semua</button>
  <button type="button" data-filter="aktif" aria-pressed="false">Aktif 90 hari terakhir</button>
  <button type="button" data-filter="subsidi" aria-pressed="false">Ada subsidi</button>
  <button type="button" data-filter="komersil" aria-pressed="false">Ada komersil</button>{checked_filter}
</div>
<ul class="cards">
{"".join(self.card(project) for project in projects)}
</ul>

{developer_section}

{city_section}

<section class="claim">
  <h3>Proyek Anda belum ada, atau angkanya salah?</h3>
  <p>Kirim price list terbaru. Koreksi gratis, dan {self.settings["free_first"]} developer pertama mendapat halaman
  yang sudah dicek tanpa biaya.</p>
  <a class="button" href="../developer/">Untuk developer</a>
</section>
"""
        self.write(
            f"{area_slug}/index.html",
            self.layout(
                title=f"Rumah baru di {area_name}, Batam: harga dan sisa unit | Unitdex",
                description=(
                    f"{len(projects)} proyek rumah baru di {area_name} dari register Sikumbang dengan harga, sisa unit "
                    f"dan penjualan terakhir. Data {date_id(self.pulled)}."
                ),
                body=body,
                depth=1,
            ),
        )

    def build_register_project(self, project: dict) -> None:
        rules = self.settings["flpp"]
        counts = project["units"]["status_counts"]

        type_rows = []
        calculator_options = []
        for house_type in project["house_types"]:
            kind = "Subsidi" if house_type["kind"] == "subsidi" else "Komersil"
            size = f'{house_type["building_m2"]} / {house_type["land_m2"]} m²'
            rooms = f'{house_type["bedrooms"]} KT, {house_type["bathrooms"]} KM'
            type_rows.append(
                f"<tr><td>{esc(house_type['name'])}</td>"
                f'<td class="num">{rupiah(house_type["price"])}</td><td>{date_id(house_type["updated"])}</td>'
                f"<td>{kind}</td><td>{esc(size)}</td><td>{esc(rooms)}</td></tr>"
            )
            if house_type["price"]:
                calculator_options.append(
                    (f'{type_label(house_type["name"])}, {kind.lower()}, {rupiah(house_type["price"])}', house_type["price"])
                )

        status_rows = []
        for status, group, label, _unsold in UNIT_STATUS:
            if counts.get(status):
                status_rows.append(f'<tr><td>{group}</td><td>{label}</td><td class="num">{whole(counts[status])}</td></tr>')
        known_statuses = {status for status, *_ in UNIT_STATUS}
        for status, count in counts.items():
            if status not in known_statuses:
                status_rows.append(f'<tr><td>Lain</td><td>{esc(status)}</td><td class="num">{whole(count)}</td></tr>')

        office_rows = []
        for office in project["offices"]:
            phone = tidy_phone(office["phone"])
            phone_cell = f'<a href="tel:{esc(phone_digits(phone))}">{esc(phone)}</a>' if phone else "tidak tertulis"
            website = office["website"]
            if website:
                link = website if website.startswith("http") else f"https://{website}"
                phone_cell += f' · <a href="{esc(link)}" rel="nofollow noopener">{esc(website)}</a>'
            address = office["address"]
            if office["number"] and office["number"] not in address:
                address = f"{address} No. {office['number']}"
            office_rows.append(f"<tr><td>{esc(address)}</td><td>{phone_cell}</td></tr>")

        map_link = ""
        if project["latitude"] and project["longitude"]:
            map_link = (
                f'<p><a href="https://www.google.com/maps?q={esc(project["latitude"])},{esc(project["longitude"])}" '
                'rel="nofollow noopener">Buka lokasi proyek di Google Maps</a> (titik koordinat dari register).</p>'
            )

        sales_by_year = project["units"]["sales_by_year"]
        sales_text = ", ".join(f"{year}: {count}" for year, count in sorted(sales_by_year.items())[-3:]) or "tidak ada"

        subsidised_only = bool(project["subsidised_prices"]) and not project["commercial_prices"]
        flpp_html = self.flpp_block(project["subsidised_prices"]) if project["subsidised_prices"] else ""
        calculator_html = self.calculator(
            calculator_options,
            rate=str(rules["rate_percent"]) if subsidised_only else "",
            down=str(rules["min_down_payment_percent"]) if subsidised_only else "10",
        )
        if not flpp_html:
            calculator_html = "<h2>Perkiraan cicilan</h2>" + calculator_html

        stale_note = ""
        if project["days_since_sale"] is None or project["days_since_sale"] > 365:
            stale_note = (
                "<p><strong>Perhatian:</strong> register tidak mencatat penjualan dalam 12 bulan terakhir. "
                "Bisa berarti proyek sudah tidak dipasarkan, atau developer belum memperbarui datanya.</p>"
            )
        developer_note = ""
        if project["developer_note"]:
            developer_note = (
                f'<p><strong>Catatan developer, {date_id(project["developer_note"]["date"])}:</strong> '
                f'{esc(project["developer_note"]["text"])}</p>'
            )

        page_path = f"{self.area['slug']}/{project['slug']}/"
        checked = self.checked.get((self.area["slug"], project["slug"]))
        if checked:
            self.checked_built.add((self.area["slug"], project["slug"]))
            checked_prices = [house_type["price"] for house_type in checked["types"]]
            subsidised_checked = [t["price"] for t in checked["types"] if t["kind"].lower() == "subsidi"]
            flpp_html = self.flpp_block(subsidised_checked) if subsidised_checked else ""
            calculator_html = self.calculator(
                [(f'{t["name"]}, {t["kind"].lower()}, {rupiah(t["price"])}', t["price"]) for t in checked["types"]],
                rate=str(rules["rate_percent"]) if len(subsidised_checked) == len(checked_prices) else "",
                down=str(rules["min_down_payment_percent"]) if len(subsidised_checked) == len(checked_prices) else "10",
            )
            if not flpp_html:
                calculator_html = "<h2>Perkiraan cicilan</h2>" + calculator_html
            top_html = f"""{self.checked_blocks(checked, project["name"], "../../", page_path)}

<h2>Angka register pemerintah, sebagai pembanding</h2>
<p>Angka di bawah ini dari Sikumbang, register perumahan BP Tapera, diambil {date_id(self.pulled)}. Developer mengisi
register itu sendiri, dan sebagian angkanya bisa lebih lama dari price list di atas.</p>
{developer_note}"""
            gaps_html = ""
            claim_html = ""
        else:
            top_html = f"""<div class="status">
  <p><strong>Belum dicek developer.</strong> Semua angka di halaman ini dari Sikumbang, register perumahan BP Tapera,
  diambil {date_id(self.pulled)}. Developer mengisi register itu sendiri.</p>
  {stale_note}
  {developer_note}
</div>"""
            gaps_html = f"""<h2>Yang belum bisa kami cek</h2>
<p>Register tidak memuat hal-hal ini. Hanya developer yang bisa mengisinya.</p>
<ul class="gaps">{"".join(f"<li>{esc(gap)}</li>" for gap in GAPS)}</ul>"""
            claim_html = self.claim_block("../../", project["name"], page_path)

        body = f"""<p class="crumbs"><a href="../../">Unitdex</a> / <a href="../">{esc(self.area["name"])}</a> / {esc(project["name"])}</p>
<h1>{esc(project["name"])}</h1>
<p class="lede">{esc(project["developer_name"])} · Kelurahan {esc(project["village"])}, {esc(self.area["name"])}, Batam</p>

{top_html}

<div class="figures">
  <div class="figure"><div class="label">Subsidi belum terjual</div><div class="value">{whole(project["unsold_subsidised"])}</div>
    <div class="note">kavling, dibangun, ready stock</div></div>
  <div class="figure"><div class="label">Komersil belum terjual</div><div class="value">{whole(project["unsold_commercial"])}</div>
    <div class="note">menurut register</div></div>
  <div class="figure"><div class="label">Sudah terjual</div><div class="value">{whole(project["sold_total"])}</div>
    <div class="note">dari {whole(project["units"]["units_on_siteplan"])} unit di siteplan</div></div>
  <div class="figure"><div class="label">Penjualan terakhir</div><div class="value">{date_id(project["last_sale"])}</div>
    <div class="note">per tahun: {esc(sales_text)}</div></div>
</div>

<h2>Tipe dan harga di register</h2>
<div class="table-scroll"><table>
<thead><tr><th>Tipe</th><th class="num">Harga</th><th>Diisi atau diubah</th><th>Jenis</th><th>Bangunan / tanah</th><th>Kamar</th></tr></thead>
<tbody>{"".join(type_rows) or '<tr><td colspan="6">Register tidak memuat tipe rumah.</td></tr>'}</tbody>
</table></div>
<p class="small">Nama tipe ditulis seperti di register. Bila satu tipe muncul dengan beberapa harga, lihat tanggalnya:
baris terbaru yang paling mungkin berlaku. Batas harga rumah subsidi di Kepulauan Riau sekarang
{rupiah(rules["price_cap"])}.</p>

<h2>Status unit</h2>
<div class="table-scroll"><table>
<thead><tr><th>Jenis</th><th>Status di register</th><th class="num">Unit</th></tr></thead>
<tbody>{"".join(status_rows) or '<tr><td colspan="3">Register tidak memuat unit.</td></tr>'}</tbody>
</table></div>

{flpp_html}
{calculator_html}

{gaps_html}

<h2>Kantor pemasaran menurut register</h2>
<div class="table-scroll"><table>
<thead><tr><th>Alamat</th><th>Telepon</th></tr></thead>
<tbody>{"".join(office_rows) or '<tr><td colspan="2">Tidak tertulis.</td></tr>'}</tbody>
</table></div>
{map_link}
<p class="small">Nomor telepon disalin dari register dan belum kami coba hubungi. Jangan mentransfer uang ke rekening
pribadi; minta kuitansi atas nama perusahaan developer.</p>

<h2>Sumber</h2>
<p><a href="{esc(project["source_url"])}" rel="nofollow noopener">Sikumbang, ID lokasi
<span class="mono">{esc(project["id"])}</span></a>, terdaftar atas nama {esc(project["developer"])}
({esc(project["association"] or "asosiasi tidak tertulis")}). Diambil {date_id(self.pulled)}.</p>

{claim_html}
"""
        if checked:
            description = (
                f"{project['name']} oleh {project['developer_name']} di {project['village']}, Batam: price list developer "
                f"{date_id(checked['price_list_on'])}, mulai {rupiah(min(checked_prices))}, "
                f"{sum(t['units_left'] for t in checked['types'])} unit tersisa."
            )
        else:
            prices = project["subsidised_prices"] + project["commercial_prices"]
            price_phrase = f"harga di register mulai {rupiah(min(prices))}" if prices else "harga belum tertulis"
            description = (
                f"{project['name']} oleh {project['developer_name']} di {project['village']}, Batam: {price_phrase}, "
                f"{project['unsold_subsidised'] + project['unsold_commercial']} unit belum terjual. "
                f"Data Sikumbang {date_id(self.pulled)}."
            )
        self.write(
            f"{page_path}index.html",
            self.layout(
                title=f"{project['name']}, {self.area['name']}: harga dan sisa unit | Unitdex",
                description=description,
                body=body,
                depth=2,
            ),
        )

    def build_developer_project(self, project: dict) -> None:
        opened = self.developer_pages["opened_on"]
        type_rows = "".join(
            f"<tr><td>{esc(house_type['name'])}</td><td>{esc(house_type['size_as_written'])}</td>"
            '<td class="num">tidak ditampilkan</td></tr>'
            for house_type in project["house_types"]
        )
        types_html = ""
        if type_rows:
            types_html = f"""<h2>Tipe di situs developer</h2>
<div class="table-scroll"><table>
<thead><tr><th>Tipe</th><th>Keterangan di situs</th><th class="num">Harga per tipe</th></tr></thead>
<tbody>{type_rows}</tbody>
</table></div>"""

        sources = "".join(f'<li><a href="{esc(url)}" rel="nofollow noopener">{esc(url)}</a></li>' for url in project["sources"])
        office = project["office"]
        calculator_html = ""
        if project["price_from"]:
            calculator_html = "<h2>Perkiraan cicilan</h2>" + self.calculator(
                [(f'Harga mulai {rupiah(project["price_from"])}', project["price_from"])], rate="", down="10"
            )
        price_value = rupiah(project["price_from"]) if project["price_from"] else "tidak ditampilkan"
        price_label = "Harga mulai" if project["price_from"] else "Harga"

        page_path = f"{self.area['slug']}/{project['slug']}/"
        checked = self.checked.get((self.area["slug"], project["slug"]))
        if checked:
            self.checked_built.add((self.area["slug"], project["slug"]))
            calculator_html = "<h2>Perkiraan cicilan</h2>" + self.calculator(
                [(f'{t["name"]}, {t["kind"].lower()}, {rupiah(t["price"])}', t["price"]) for t in checked["types"]],
                rate="",
                down="10",
            )
            top_html = f"""{self.checked_blocks(checked, project["name"], "../../", page_path)}

<h2>Menurut situs developer, sebagai pembanding</h2>
<p>Bagian di bawah ini dari situs resmi developer, dibuka {date_id(opened)}.</p>"""
            claim_html = ""
        else:
            top_html = f"""<div class="status">
  <p><strong>Belum dicek developer.</strong> Halaman ini hanya memuat apa yang tertulis di situs resmi developer,
  dibuka {date_id(opened)}. Proyek ini tidak ada di register Sikumbang.</p>
</div>"""
            claim_html = self.claim_block("../../", project["name"], page_path)

        body = f"""<p class="crumbs"><a href="../../">Unitdex</a> / <a href="../">{esc(self.area["name"])}</a> / {esc(project["name"])}</p>
<h1>{esc(project["name"])}</h1>
<p class="lede">{esc(project["developer"])} · {esc(project["area_as_written"])}, {esc(self.area["name"])}, Batam</p>

{top_html}

<div class="figures">
  <div class="figure"><div class="label">{price_label}</div><div class="value">{price_value}</div>
    <div class="note">{esc(project["price_note"])}</div></div>
  <div class="figure"><div class="label">Jenis</div><div class="value" style="font-family:var(--font-body);font-size:1rem">{esc(project["kind_as_written"])}</div></div>
  <div class="figure"><div class="label">Sisa unit</div><div class="value">tidak ditampilkan</div>
    <div class="note">tanyakan ke developer</div></div>
</div>

{types_html}

<h2>Fasilitas menurut situs developer</h2>
<ul>{"".join(f"<li>{esc(item)}</li>" for item in project["facilities"])}</ul>

{calculator_html}

<h2>Yang tidak ditampilkan di situs developer</h2>
<ul class="gaps">{"".join(f"<li>{esc(gap)}</li>" for gap in project["not_shown"] + GAPS[2:])}</ul>

<h2>Kontak di situs developer</h2>
<div class="table-scroll"><table>
<thead><tr><th>Kantor</th><th>Telepon</th></tr></thead>
<tbody><tr><td>{esc(office["name"])}<br>{esc(office["address"])}</td>
<td><a href="tel:{esc(phone_digits(office["phone"]))}">{esc(office["phone"])}</a><br>
<span class="small">{esc(office["phone_note"])}</span></td></tr></tbody>
</table></div>

<h2>Sumber</h2>
<ul>{sources}</ul>
<p class="small">Dibuka {date_id(opened)}.</p>

{claim_html}
"""
        price_phrase = f"harga mulai {rupiah(project['price_from'])}" if project["price_from"] else "harga tidak ditampilkan"
        self.write(
            f"{self.area['slug']}/{project['slug']}/index.html",
            self.layout(
                title=f"{project['name']}, {self.area['name']} | Unitdex",
                description=f"{project['name']} oleh {project['developer']} di {self.area['name']}, Batam: {price_phrase} di situs developer.",
                body=body,
                depth=2,
            ),
        )

    def build_home(self) -> None:
        register_pages = sum(len(area["projects"]) for area in self.areas)
        developer_site_pages = sum(len(area["developer_projects"]) for area in self.areas)
        total_pages = register_pages + developer_site_pages
        unsold = sum(
            project["unsold_subsidised"] + project["unsold_commercial"] for area in self.areas for project in area["projects"]
        )
        active = sum(
            1
            for area in self.areas
            for project in area["projects"]
            if project["days_since_sale"] is not None and project["days_since_sale"] <= 90
        )
        latest_pull = max(area["pulled"] for area in self.areas)

        area_items = []
        for area in self.areas:
            pages_here = len(area["projects"]) + len(area["developer_projects"])
            unsold_here = sum(project["unsold_subsidised"] + project["unsold_commercial"] for project in area["projects"])
            active_here = sum(
                1 for project in area["projects"] if project["days_since_sale"] is not None and project["days_since_sale"] <= 90
            )
            area_items.append(
                f'<li class="open"><a class="name" href="{area["slug"]}/">{esc(area["name"])}</a>'
                f'<div class="small">{pages_here} proyek, {whole(unsold_here)} unit belum terjual menurut register. '
                f"{active_here} proyek ada penjualan 90 hari terakhir.</div></li>"
            )

        body = f"""<section class="hero">
  <p class="eyebrow">Indeks rumah baru Batam</p>
  <h1>{esc(self.settings["tagline_id"])}</h1>
  <p class="lede">Unitdex mendaftar proyek rumah baru di Batam, per kecamatan: harga per tipe, sisa unit,
  dan tanggal data itu diambil. Gratis untuk pencari rumah.</p>
  <a class="button" href="#kecamatan">Lihat {total_pages} proyek di {len(self.areas)} kecamatan</a>
</section>

<div class="figures">
  <div class="figure"><div class="label">Proyek</div><div class="value">{total_pages}</div>
    <div class="note">{register_pages} dari register, {developer_site_pages} dari situs developer</div></div>
  <div class="figure"><div class="label">Unit belum terjual</div><div class="value">{whole(unsold)}</div>
    <div class="note">menurut register, {date_id(latest_pull)}</div></div>
  <div class="figure"><div class="label">Proyek aktif</div><div class="value">{active}</div>
    <div class="note">ada penjualan 90 hari terakhir</div></div>
  <div class="figure"><div class="label">Dicek developer</div><div class="value">{len(self.checked)}</div>
    <div class="note">{"price list dikirim developer" if self.checked else "situs baru dibuka"}</div></div>
</div>

<h2>Kenapa situs ini ada</h2>
<p>Harga rumah baru di Batam jarang tertulis. Yang beredar brosur gambar di Facebook dan WhatsApp, dengan tulisan
"hubungi marketing". Harga, sisa unit dan biaya tambahan baru terbuka setelah Anda mengobrol dengan sales, dan tiap
sales bisa memberi angka yang berbeda.</p>
<p>Unitdex mengumpulkan angka yang memang sudah publik, menuliskannya di satu tempat, dan mencantumkan dari mana dan
kapan angka itu diambil. Developer yang mau bisa mengirim price list terbaru, dan halamannya diberi tanda sudah dicek.</p>

<h2 id="kecamatan">Kecamatan</h2>
<ul class="areas">
  {"".join(area_items)}
</ul>
<p class="small">Ini kecamatan yang punya proyek di register Sikumbang. Register itu terutama memuat proyek yang menjual
rumah subsidi; Batam Kota, Lubuk Baja, Bengkong dan Batu Ampar tidak punya proyek di sana, jadi belum ada halamannya.
Proyek komersil ditambahkan setelah developernya mengirim price list.</p>

<h2>Cara membaca halaman proyek</h2>
<ol class="steps">
  <li><strong>Lihat tandanya.</strong> "Belum dicek developer" berarti angka dari register pemerintah atau situs
  developer. "Sudah dicek" berarti developer mengirim price list dan tanggalnya tertulis.</li>
  <li><strong>Lihat tanggalnya.</strong> Setiap harga punya tanggal. Harga tanpa tanggal tidak kami muat.</li>
  <li><strong>Tanyakan yang belum terisi.</strong> Setiap halaman mendaftar apa yang belum dicek: biaya di luar harga,
  tahun UWT, jadwal serah terima.</li>
</ol>

<section class="claim">
  <h3>Untuk developer dan tim marketing</h3>
  <p>Halaman proyek Anda sudah ada. Ubah menjadi halaman yang sudah dicek, dengan price list dan tombol WhatsApp
  ke marketing Anda. Biaya tetap, tanpa komisi.</p>
  <a class="button" href="developer/">Lihat penawaran</a>
  <a class="button ghost" href="contoh/">Contoh halaman yang sudah dicek</a>
</section>
"""
        self.write(
            "index.html",
            self.layout(
                title="Unitdex: harga asli rumah baru di Batam",
                description=(
                    "Indeks proyek rumah baru di Batam per kecamatan: harga per tipe, sisa unit, dan tanggal datanya."
                ),
                body=body,
                depth=0,
            ),
        )

    def build_developer_offer(self) -> None:
        setup = rupiah(self.settings["setup_fee"])
        monthly = rupiah(self.settings["monthly_fee"])
        body = f"""<p class="crumbs"><a href="../">Unitdex</a> / Untuk developer</p>
<h1>Untuk developer dan tim marketing</h1>
<p class="lede">Halaman proyek Anda sudah ada di Unitdex, dibuat dari data publik. Yang belum ada: harga hari ini.
Kirim price list, dan sales Anda punya satu link untuk dibagikan sebagai pengganti brosur gambar.</p>

<h2>Isi halaman yang sudah dicek</h2>
<ul>
  <li>Price list per tipe, dengan tanggal berlakunya.</li>
  <li>Sisa unit per blok, diperbarui setiap minggu dari kabar Anda.</li>
  <li>Rincian biaya: booking fee, uang muka, AJB, BPHTB, biaya bank.</li>
  <li>Tahun berakhirnya UWT.</li>
  <li>Tabel cicilan dan daftar syarat KPR, supaya calon pembeli menyaring dirinya sendiri sebelum bertanya.</li>
  <li>Tombol WhatsApp langsung ke marketing Anda, dengan pesan yang sudah terisi nama tipe dan harganya.</li>
  <li>Link pribadi untuk setiap sales dan kode QR untuk spanduk.</li>
</ul>
<p><a class="button ghost" href="../contoh/">Lihat contoh halaman yang sudah dicek</a></p>

<h2>Biaya</h2>
<div class="figures">
  <div class="figure"><div class="label">Pembuatan halaman</div><div class="value">{setup}</div><div class="note">sekali, per proyek</div></div>
  <div class="figure"><div class="label">Pembaruan</div><div class="value">{monthly}</div><div class="note">per bulan, per proyek</div></div>
  <div class="figure"><div class="label">{self.settings["free_first"]} developer pertama</div><div class="value">Rp0</div>
    <div class="note">ditukar price list dan satu komentar jujur</div></div>
</div>
<ul>
  <li>Biaya tetap. Tidak ada komisi dari penjualan.</li>
  <li>Kami tidak memegang booking fee atau uang pembeli.</li>
  <li>Pertanyaan pembeli langsung masuk ke WhatsApp marketing Anda. Kami tidak menyimpan data pembeli.</li>
  <li>Proyek habis terjual: halaman ditandai habis dan tagihan berhenti.</li>
  <li>Koreksi atau penghapusan data di halaman yang belum dicek selalu gratis.</li>
</ul>

<h2>Caranya</h2>
<ol class="steps">
  <li>Kirim price list terbaru: foto, PDF atau link.</li>
  <li>Kami susun halamannya dan mengirim link untuk Anda periksa.</li>
  <li>Anda setuju, halaman diberi tanda "Sudah dicek developer" beserta tanggalnya.</li>
  <li>Setiap minggu Anda mengabari perubahan harga atau unit terjual, kami perbarui.</li>
</ol>
{self.contact_line()}
"""
        self.write(
            "developer/index.html",
            self.layout(
                title="Untuk developer: halaman proyek yang sudah dicek | Unitdex",
                description=f"Halaman proyek dengan price list, sisa unit dan tombol WhatsApp. {setup} sekali, {monthly} per bulan. Tanpa komisi.",
                body=body,
                depth=1,
            ),
        )

    def build_method(self) -> None:
        rules = self.settings["flpp"]
        body = f"""<p class="crumbs"><a href="../">Unitdex</a> / Cara kami mengecek</p>
<h1>Sumber data dan cara kami mengecek</h1>
<p class="lede">Setiap angka di Unitdex punya sumber dan tanggal. Halaman ini menjelaskan dari mana angka itu datang
dan apa yang tidak kami ketahui.</p>

<h2>Tiga sumber</h2>
<div class="table-scroll"><table>
<thead><tr><th>Sumber</th><th>Isinya</th><th>Kelemahannya</th><th>Diambil</th></tr></thead>
<tbody>
<tr><td><a href="https://sikumbang.tapera.go.id/" rel="nofollow noopener">Sikumbang</a>, register perumahan BP Tapera</td>
<td>Proyek, developer, tipe, harga, status setiap unit, kantor pemasaran</td>
<td>Diisi developer sendiri. Sebagian harga terakhir diubah tahun 2020 atau 2021. Hampir semua proyek di dalamnya
menjual rumah subsidi</td><td>{date_id(self.pulled)}</td></tr>
<tr><td>Situs resmi developer</td><td>Harga mulai, nama tipe, fasilitas, kontak</td>
<td>Jarang memuat harga per tipe atau sisa unit</td><td>{date_id(self.developer_pages["opened_on"])}</td></tr>
<tr><td>Daftar perumahan Pemko Batam (Dinas Perumahan, Geoportal Hang Jebat)</td>
<td>Nama perumahan, kelurahan, developer: {self.counts["city_list_total_estates"]} perumahan se-Batam</td>
<td>Termasuk perumahan lama. Tidak memuat harga</td><td>Desember 2026</td></tr>
</tbody></table></div>

<h2>Arti angka "belum terjual"</h2>
<p>Register memberi status untuk setiap unit. Kami menjumlahkan tiga status sebagai belum terjual: kavling (belum
dibangun), dalam pembangunan, dan ready stock. Unit berstatus "proses bank" dan "terjual" tidak dihitung.
"Penjualan terakhir" adalah tanggal jual paling baru yang tercatat di register untuk proyek itu.</p>
<p>Kami hanya menyimpan jumlah unit per status. Kami tidak menyimpan data per unit atau data pembeli.</p>

<h2>Aturan KPR subsidi yang kami pakai</h2>
<ul>
  <li>Bunga tetap {rules["rate_percent"]}% per tahun, uang muka mulai {rules["min_down_payment_percent"]}%, jangka waktu
  paling lama {rules["max_years"]} tahun. Sumber: <a href="{esc(rules["source_rules"])}" rel="nofollow noopener">BP Tapera</a>.</li>
  <li>Batas penghasilan Kepulauan Riau: {rupiah(rules["income_cap_single"])} (belum menikah),
  {rupiah(rules["income_cap_married"])} (menikah). Sumber yang sama.</li>
  <li>Batas harga rumah subsidi Kepulauan Riau: {rupiah(rules["price_cap"])}.
  Sumber: <a href="{esc(rules["source_price_cap"])}" rel="nofollow noopener">{esc(rules["price_cap_rule"])}</a>.</li>
  <li>Tabel cicilan dihitung dengan cicilan sama setiap bulan. Dibuka {date_id(rules["opened_on"])}.</li>
</ul>

<h2>Aturan kami</h2>
<ol class="steps">
  <li>Biaya tetap dari developer. Tidak ada komisi penjualan, tidak ada booking fee, tidak ada uang pembeli yang kami pegang.</li>
  <li>Harga hanya dari developer, brosur resminya, atau register pemerintah. Tidak ada yang disalin dari portal iklan.</li>
  <li>Setiap halaman menulis apa yang sudah dicek, oleh siapa, dan kapan.</li>
  <li>Pertanyaan pembeli langsung ke developer. Kami tidak punya database pembeli.</li>
  <li>Developer boleh meminta koreksi atau penghapusan kapan saja, gratis.</li>
</ol>

<h2>Yang belum kami lakukan</h2>
<ul>
  <li>{f"Baru {len(self.checked)} halaman yang sudah diperiksa developernya." if self.checked else "Belum ada developer yang memeriksa halamannya."}</li>
  <li>Nomor telepon kantor pemasaran belum kami coba hubungi.</li>
  <li>Kami belum mengunjungi lokasi proyek.</li>
  <li>Daftar proyek komersil belum lengkap.</li>
</ul>
"""
        self.write(
            "cara-cek/index.html",
            self.layout(
                title="Sumber data dan cara kami mengecek | Unitdex",
                description="Dari mana angka Unitdex berasal, kapan diambil, dan apa yang belum dicek.",
                body=body,
                depth=1,
            ),
        )

    def build_demo(self) -> None:
        """A made-up project that shows what a developer gets. Never indexed, labelled on every block."""
        rules = self.settings["flpp"]
        page = load_json("checked_page_example.json")
        check_checked_page(page, "data/checked_page_example.json")
        options = [
            (f'{house_type["name"]} ({house_type["kind"].lower()}) {rupiah(house_type["price"])}', house_type["price"])
            for house_type in page["types"]
        ]
        subsidised = [house_type["price"] for house_type in page["types"] if house_type["kind"].lower() == "subsidi"]
        body = f"""<p class="crumbs"><a href="../">Unitdex</a> / Contoh halaman</p>
<h1>Contoh Residence</h1>
<p class="lede">PT Contoh Developer · Kelurahan Contoh, Batam</p>

<div class="status demo">
  <p><strong>Ini contoh. Proyek ini tidak ada.</strong> Semua nama dan angka di halaman ini karangan, untuk
  menunjukkan bentuk halaman yang sudah dicek developer.</p>
</div>
{self.checked_blocks(page, "Contoh Residence", "../", "contoh/", demo=True)}

{self.flpp_block(subsidised)}
{self.calculator(options, rate=str(rules["rate_percent"]), down=str(rules["min_down_payment_percent"]))}

<section class="claim">
  <h3>Mau halaman seperti ini untuk proyek Anda?</h3>
  <a class="button" href="../developer/">Lihat penawaran untuk developer</a>
</section>
"""
        self.write(
            "contoh/index.html",
            self.layout(
                title="Contoh halaman yang sudah dicek | Unitdex",
                description="Contoh bentuk halaman proyek yang sudah dicek developer. Proyek dan angka di halaman ini karangan.",
                body=body,
                depth=1,
                never_index=True,
            ),
        )

    def build_static(self) -> None:
        assets = OUT / "assets"
        assets.mkdir(parents=True, exist_ok=True)
        for name in ("theme.css", "site.css", "app.js", "icon.svg", "og.png"):
            shutil.copyfile(SRC / name, assets / name)
        # QR codes for banners, one per checked page, made once with tools/make_qr.py.
        if (SRC / "qr").exists():
            shutil.copytree(SRC / "qr", assets / "qr", dirs_exist_ok=True)
        (OUT / ".nojekyll").write_text("", encoding="utf-8")

        site_url = self.settings["site_url"]
        if self.settings["indexable"]:
            pages = [path[: -len("index.html")] for path in self.written if path.endswith("index.html") and not path.startswith("contoh/")]
            sitemap = "\n".join(f"<url><loc>{esc(site_url + page)}</loc><lastmod>{self.pulled}</lastmod></url>" for page in pages)
            (OUT / "sitemap.xml").write_text(
                f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{sitemap}\n</urlset>\n',
                encoding="utf-8",
            )
            (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {site_url}sitemap.xml\n", encoding="utf-8")
        else:
            (OUT / "sitemap.xml").unlink(missing_ok=True)
            # Crawlers must be able to read each page to see its "noindex" line.
            (OUT / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")

        not_found = self.layout(
            title="Halaman tidak ditemukan | Unitdex",
            description="Halaman tidak ditemukan.",
            body=f'<h1>Halaman tidak ditemukan</h1><p><a class="button" href="{esc(site_url)}">Ke halaman depan Unitdex</a></p>',
            depth=0,
            never_index=True,
        )
        # A 404 page is served from any depth, so its links must be absolute.
        not_found = not_found.replace('href="./', f'href="{site_url}').replace('src="./', f'src="{site_url}')
        (OUT / "404.html").write_text(not_found, encoding="utf-8", newline="\n")

    def write_project_index(self) -> None:
        """A list of the built pages for the outreach sheet. Stays outside docs/."""
        site_url = self.settings["site_url"]
        rows = []
        for area in self.areas:
            self.use_area(area)
            self._index_rows(rows, site_url)
        (DATA / "built_projects.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    def _index_rows(self, rows: list[dict], site_url: str) -> None:
        district_slug = self.area["slug"]
        for project in self.projects:
            rows.append(
                {
                    "slug": project["slug"],
                    "name": project["name"],
                    "district": self.area["name"],
                    "developer": project["developer_name"],
                    "village": project["village"],
                    "url": f"{site_url}{district_slug}/{project['slug']}/",
                    "unsold_subsidised": project["unsold_subsidised"],
                    "unsold_commercial": project["unsold_commercial"],
                    "last_sale": project["last_sale"],
                    "sales_this_year": project["sales_this_year"],
                    "offices": project["offices"],
                    "source_kind": "register",
                }
            )
        for project in self.developer_projects:
            rows.append(
                {
                    "slug": project["slug"],
                    "name": project["name"],
                    "district": self.area["name"],
                    "developer": project["developer"],
                    "village": project["area_as_written"],
                    "url": f"{site_url}{district_slug}/{project['slug']}/",
                    "unsold_subsidised": None,
                    "unsold_commercial": None,
                    "last_sale": None,
                    "sales_this_year": None,
                    "offices": [{"address": project["office"]["address"], "phone": project["office"]["phone"], "email": "", "website": ""}],
                    "source_kind": "developer-site",
                }
            )

    def build(self) -> None:
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.mkdir(parents=True)
        self.build_home()
        for area in self.areas:
            self.use_area(area)
            self.build_area()
            for project in self.projects:
                self.build_register_project(project)
            for project in self.developer_projects:
                self.build_developer_project(project)
        self.build_developer_offer()
        self.build_method()
        self.build_demo()
        self.build_static()
        self.write_project_index()
        unknown = sorted(set(self.checked) - self.checked_built)
        if unknown:
            names = ", ".join(f"{district}/{slug}" for district, slug in unknown)
            raise SystemExit(f"data/checked_pages.json: no project page at {names}. Check the district and slug.")
        print(f"{len(self.written)} pages -> {OUT}")
        print(
            f"indexable: {self.settings['indexable']} | contact shown: {bool(self.settings['contact_whatsapp'].strip())} | "
            f"checked pages: {len(self.checked)}"
        )


if __name__ == "__main__":
    Site().build()
