# Unitdex

Real prices for new homes in Batam, by district: Sekupang, Sei Beduk, Sagulung, Nongsa and Batu Aji
(the five districts that have projects in the public housing register).

Live: https://juw12.github.io/unitdex/

## What it is

A static site. Every new-housing project gets one page with the price per type, units left,
the date each number was taken, and where it came from. Pages are marked "not checked by the developer"
until the developer sends a current price list.

## Where the numbers come from

- Sikumbang, the public housing register of BP Tapera (https://sikumbang.tapera.go.id/)
- The developer's own website, for projects that are not in the register
- The Batam city estate list (Disperkimtan Geoportal), as a name list only
- KPR FLPP rules from BP Tapera and Kepmen PKP 1722/KPTS/M/2026

## Rule

Only counts per status and dates are kept. No per-unit rows and no buyer data are stored or published.

## Refresh

The register's firewall answers GitHub's servers with a "Request Rejected" page instead of data
(two runs on 10 Dec 2026), so the weekly pull runs on a computer with a normal Indonesian connection:

```
python tools/refresh_and_publish.py
```

It pulls all five districts (31 minutes on 10 Dec 2026), rebuilds the site, runs the checks, and
commits and pushes only if they pass. A district whose pull fails keeps its last snapshot and its
older date.

Nothing runs that command on its own yet: someone runs it once a week, or schedules it on a
computer they own. `--no-pull` and `--no-push` do the same with one part left out.

Every Wednesday the workflow `Refresh and publish` rebuilds and checks the site on GitHub. If the
numbers are more than 9 days old by then, that run fails and GitHub mails the repo owner, so a
missed week is noticed within two days.

Step by step:

```
python tools/refresh_all.py        # every district in data/site.json
python build.py                    # writes docs/
python tools/check_site.py --against HEAD --max-age 14
python tools/test_paid_path.py
```

Districts are listed in `data/site.json` under `districts`. A district gets pages once its
`data/sikumbang_<slug>.json` exists.

## Going public

The site is `noindex` and shows no contact number until one command sets both:

```
python tools/set_public.py --whatsapp 081234567890
python build.py
```

Or without a computer: GitHub > Actions > Refresh and publish > Run workflow, type the number.
From then on every project page has a "Klaim lewat WhatsApp" button that opens a chat with the project
name and page address already typed, and search engines get a sitemap. The number is public on the
site and in the workflow log, so use a business number. `python tools/set_public.py --off` undoes it.

## Checked pages (what a developer pays for)

When a developer sends a price list:

1. Copy `data/checked_page_example.json` into the `pages` list of `data/checked_pages.json`.
   Set `district` and `slug` to the project's address on the site (`sekupang` and `renggali-sakura`
   for `/sekupang/renggali-sakura/`), then fill in types, prices, units left, costs, UWT year,
   handover, and `marketing_whatsapp`.
2. Each salesperson goes under `sales` with a short `code`. Their own link is the page address with
   `?s=<code>` behind it; buyers who arrive through it reach that salesperson's WhatsApp.
3. `python tools/make_qr.py sekupang/renggali-sakura` makes the QR code for banners (needs `pip install segno`).
4. `python build.py`, check, commit. The page now carries "Sudah dicek developer" with both dates,
   the price list, a WhatsApp button per type, and the register's numbers below as a comparison.
5. Weekly: change `units_left` and `units_updated_on` from what the developer reports.
   Sold out: set `"sold_out": true`, and stop billing.

The example page on the site (`/contoh/`) is drawn from `data/checked_page_example.json` by the same code.

## Corrections

Free, and they survive every refresh. In `data/corrections.json`, by register location ID
(shown under "Sumber" on each page):

- `hide_projects`: the page is no longer built.
- `hide_office_contacts`: the page stays, without the sales office rows.
- `notes`: `{"<ID>": {"date": "2026-12-10", "text": "..."}}` shows the developer's note at the top of the page.

## Checks

`tools/check_site.py` stops a publish when it finds anything that looks like personal data, a pull
that lost more than 30% of a district's projects, a page count or home-page total that disagrees with
the snapshots, a broken link, a public site without a contact number, or a removed page that came back.
`tools/test_paid_path.py` builds a throw-away copy with a made-up number, one checked page and one
correction of each kind, and looks at the result.

Unitdex is not an agent and not a developer. It takes no sales commission and holds no buyer money.
