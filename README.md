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

```
python tools/pull_sikumbang.py 217103 sekupang    # one to two minutes each
python tools/pull_sikumbang.py 217107 sei-beduk
python tools/pull_sikumbang.py 217111 sagulung
python tools/pull_sikumbang.py 217104 nongsa
python tools/pull_sikumbang.py 217112 batu-aji
python build.py                                   # writes docs/
```

Districts are listed in `data/site.json` under `districts`. A district gets pages once its
`data/sikumbang_<slug>.json` exists.

Settings are in `data/site.json`. The site stays `noindex` until `indexable` is true and a contact
WhatsApp number is set.

Unitdex is not an agent and not a developer. It takes no sales commission and holds no buyer money.
