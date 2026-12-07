# My Xbox Library

**English** | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

**Xbox account purchase inventory — sign in, pull every product you've ever bought or claimed, look up store info by purchase country, and produce a single-page HTML report.**

> Xbox has never had a usable "what did I buy" list. This tool signs in to your Microsoft account
> (device-code flow, no password handled), pulls your Store Collections, purchase Orders and TitleHub
> play history, looks every product up in the store of the country it was bought in, and renders a
> single-file interactive report (search / filter / CSV export). Xbox 360-era purchases cannot be listed by
> any web-reachable API, but ownership of each title you have *played* can be verified — see the notes below.

- 🔗 **Three sources + one verification**: Collections (ownership list), Orders (order history: purchase date / amount paid / market), TitleHub (play history, used to list Xbox 360 titles), plus a one-by-one ownership check against xbox.com's store page for Xbox 360 titles (**recognizes XBLA purchases from the 360 era**)
- 🌏 **Looked up by purchase country**: each item is queried against that country's DisplayCatalog using its `purchasedCountry`; store links point to that country's xbox.com (Windows apps go to apps.microsoft.com)
- 📅 **Purchase date**: order date is preferred; items with no direct order (bundle / base-game inclusions) are inferred from "the grant time falls within ±10 minutes of some order's fulfillment"
- 📊 **Single-page report**: overview stats and charts, all items (filterable by type / market / status / platform / payment / year), Xbox 360 tab, CSV export, anonymous version
- 🌐 **Multi-language**: the report has an in-browser language switcher (English / 繁體中文 / 简体中文 / 日本語, no re-sync needed); CLI messages follow `--ui-lang` (see below)

---

## Quick start

Requires Python ≥ 3.10 (the only dependencies are `requests` and `jinja2`).

```powershell
git clone https://github.com/threesecond/my-xbox-library.git
cd my-xbox-library
pip install -r requirements.txt

python xlib.py --probe     # first run: connectivity check (prints an 8-character code, sign in at microsoft.com/link)
python xlib.py --all       # sync + catalog lookup + produce report.html
```

Open `report.html` in a browser. Sync takes ~20s; catalog lookup is ~20s for 600 items (cached for 7 days).

### First run: how account sign-in works

You never enter your password into this program — sign-in happens on Microsoft's own web page, and this program only ever receives an Xbox Live authorization token, stored solely on your machine (`data/xbox_tokens.json`).

1. **Connectivity check (does not write to the database)**
   ```powershell
   python xlib.py --probe
   ```
   The terminal prints:
   ```
   ============================================================
     Open in your browser:  https://www.microsoft.com/link
     Enter code:             XXXXXXXX
     Then sign in with your Microsoft (Xbox) account.
   ============================================================
   ```
2. **On any device, open `microsoft.com/link` in a browser, enter that 8-character code, and sign in with your Xbox account**
   The Microsoft sign-in page (including two-factor auth) works as usual; when asked "Allow this device to sign in?", continue.
3. **Back in the terminal, check the results**: it should print each step in turn — MSA → XBL → XSTS → Collections (N items) → Orders (N orders) → TitleHub (N titles), ending with "all passed ✅".
4. **Run it for real**
   ```powershell
   python xlib.py --all
   ```
   The login is now cached, no need to enter a code again. Sync → catalog lookup (~600 items, 20s) → produces `report.html`.

After this, everyday use only needs `python xlib.py --all` (see the command table below) — no need to repeat the sign-in flow. You'll only need `--logout` and to sign in again if the token expires or you want to switch accounts.

### All commands

| Command | Purpose |
|---|---|
| `python xlib.py --probe` | Step-by-step connectivity check (sign-in → Collections → Orders → TitleHub → store-ownership spot check); only saves raw responses, doesn't write to the database |
| `python xlib.py --all` | Sync (including Xbox 360 ownership verification) + catalog lookup + report |
| `python xlib.py --all --skip-scrape` | Skip catalog lookup, sync + report only |
| `python xlib.py --sync` | Sync the three sources + Xbox 360 ownership verification only (no catalog lookup, no report) |
| `python xlib.py --scrape [--force-scrape] [--verify-urls]` | Catalog lookup only; `--force-scrape` ignores the cache; `--verify-urls` verifies each store URL (~1s/item) |
| `python xlib.py --report [--anonymous] [--output f.html]` | Generate the report only; `--anonymous` strips gamertag/amounts, dates to month only |
| `python xlib.py --all --market JP` | Override the account's default market (default: mode of `purchasedCountry`) |
| `python xlib.py --scrape --force-scrape --lang en-US` | Change the title locale (which language product data is shown in; default `en-US`) |
| `python xlib.py --all --ui-lang ja` | Change the CLI/report interface language: `en` (default) / `zh-TW` / `zh-CN` / `ja`; also via env var `XLIB_UI_LANG` |
| `python xlib.py --import-manual my.csv` | Manually add items (columns `product_id, title, kind, market, acquired_at, note`; `source=manual`, not cleared by sync) |
| `python xlib.py --logout` | Delete the local token cache |
| `python -m pytest -q tests/` | Rule tests |

### Using a second Xbox account

All paths (token, `library.db`, `data/`, report output) are anchored to the directory `xlib.py` lives in, not the current working directory —
**so each copy of the project directory is its own independent account sandbox.** To inventory a second account, copy the project elsewhere and run it there;
just make sure **not to carry over the old account's token**, or `--all` will silently keep using the old account's login and produce that account's report again.

| File / directory | Action | Why |
|---|---|---|
| `data/xbox_tokens.json` | **Must delete** | Keeping it means `--all` silently signs in with the old account's refresh_token instead of showing a Device Code |
| `library.db` | Recommended: delete | `--sync` clears and replaces the Collections/Orders sources, but `--import-manual` items and `sync_runs` history would linger |
| `data/raw/` | Recommended: delete | The old account's raw responses (contain personal data); filenames are timestamped so they won't collide, but there's no reason to carry them over |
| `report*.html` | Recommended: delete | The old account's report, containing gamertag / amounts |
| `data/cache/catalog/` | **OK to keep** | DisplayCatalog product data isn't account-specific — keeping it lets PIDs in the same market hit the cache directly, saving lookup time |
| `.venv/` | Don't copy | A venv contains absolute paths and breaks easily when copied; just `pip install -r requirements.txt` again in the new directory |

```powershell
# Copy the project, excluding account-specific files and the venv (best to put the destination outside any cloud-synced folder)
robocopy .\my-xbox-library ..\xlib-account2 /E /XD .venv "data\raw" __pycache__ .pytest_cache /XF library.db "report*.html" "data\xbox_tokens.json" /NFL /NDL

cd ..\xlib-account2
python xlib.py --probe     # no token cached -> shows a Device Code, sign in with the second account; confirm the printed gamertag is correct
python xlib.py --all
```

If you already copied everything (including the token), just run `python xlib.py --logout` in the new directory and delete `library.db` — same effect.

---

## Report columns

| Column | Source / rule |
|---|---|
| Product | DisplayCatalog title (primary locale → that market's locale → en-US), falling back to the order title when not found; subtitle shows publisher / category / Product ID (click to copy) |
| Type | Game / DLC / App / Subscription / Consumable (Collections `productKind`, with DisplayCatalog `ProductType` filling gaps) |
| Platform | `XboxConsoleGenCompatible` (One / Series X\|S) + `PlatformDependencies` (PC) |
| Market | `purchasedCountry` → order market → account default market; `?` means Collections had no market |
| Purchase date | Order date; "same order" = no direct order, inferred from a nearby order's fulfillment time; "start date" = re-grant (⚠), showing the product's start date instead; "grant" = only a grant date is available |
| Paid | Order line item's amount paid (tax included); free / included with 《some item》 / refunded / — (no order) |
| Current price | The market's price at lookup time; strikethrough = original price (on sale); "delisted / not purchasable" = no purchasable or free-claimable availability |
| Status | Active / Expired / Revoked; subscriptions show their expiry date |
| Store | That country's store page (dead links after `--verify-urls` are greyed out); a separate link to the primary-locale page is shown when the market locale differs |
| Store-verified (badge) | Items missing from both Collections and Orders, but confirmed owned by xbox.com's store page: Xbox 360-era digital (XBLA) purchases, with no purchase date / amount |

---

## Xbox 360-era purchase history

Testing (2026-09) shows the Microsoft Store's Collections API and Orders API return **zero results** for Xbox 360-era purchases; account data only goes back to 2021 (after the migration to the modern commerce system).
No web API can **enumerate** what was bought in the 360 era — the only things that can list it are a freshly signed-in Xbox One/Series console's "Full library" and the mobile Xbox app's "My library."

It gets worse: **Collections also can't see Xbox 360 / original Xbox backward-compatible titles bought in the modern store after 2021** (including DOA4, NINJA GAIDEN II, Tekken 6…) — only order history leaves a trace.
So this tool also counts items from completed orders that are missing from Collections as part of the ownership list (tagged "orders only").

**What can be recovered**: the data source behind xbox.com's "You own this" button (with an `mp.microsoft.com` authorization token) **does recognize 360-era XBLA digital entitlements**.
So during sync, this tool takes the PIDs of "played" Xbox 360 titles (with a backward-compatible version) + orders-only items + manual imports, and checks ownership for each one against the store:
owned items are tagged "Store-verified" in the Xbox 360 tab's "Library" column and added to the full item list (with no purchase date/amount); a store reply of "Install + Buy to own" is tagged "Game Pass" (playable but not bought); a reply of "Available to buy" is tagged "Not owned" (a disc you've played).
Tested on an old account active since 2008: of 16 played backward-compatible titles, all 5 XBLA ones (KOF2002UM, KOF98UM, NBC, VF5FS, Virtual-On OT) were recognized; on another account, all 16 backward-compatible titles bought in the modern store from 2021–2025 were also recognized.

**Still not listable**: a 360 game you bought but never played (no TitleHub record), with no order either, and titles with no backward-compatible version (no modern-store ID to check).
For these, cross-reference your console's or mobile app's library and add them with `--import-manual` (columns: `product_id, title, kind, market, acquired_at, note`; `kind` is one of game / dlc / app / subscription / consumable; `market` and `acquired_at` may be left blank — see `docs/manual_import_example.csv` in your local checkout for a worked example). Investigation notes live in `docs/DATA_SOURCE_PROBE.md` locally (not checked into this repo — it records real account data such as gamertag/xuid from testing).

---

## Project structure

```
xlib.py             CLI entry point
config.py           paths, endpoints, market -> locale table
i18n.py              --ui-lang message catalog (locales/*.json)
locales/             en.json / zh-TW.json / zh-CN.json / ja.json
auth.py              Device Code OAuth -> XBL -> XSTS
library_sync.py      Collections / Orders / TitleHub -> normalize -> SQLite
catalog.py           DisplayCatalog lookup by market, store URLs, type / platform / price rules
database.py          SQLite schema
html_generator.py    per-item JSON -> Jinja2
templates/report.html
tests/test_rules.py
docs/ACCOUNT_SYNC_DESIGN.md   the auth chain and the four endpoints (three sources + store-ownership verification) in detail
docs/DATA_SOURCE_PROBE.md     data source investigation notes
```

`library.db`, `data/` (token, raw responses, cache), `report*.html` (contain personal purchase data), and `docs/` (investigation notes with real account gamertag/xuid) are not checked into git.

Besides the three sources, sync also calls the xbox.com store-ownership API once per Xbox 360-related item (~0.3s each, typically 20–40 items).

---

## Security

- Uses xbox.com's own public sign-in client (first-party Microsoft), scoped to Xbox Live sign-in only; your password is only ever entered on Microsoft's official page.
- The token is stored solely at `data/xbox_tokens.json`; logs never print it; you can revoke access at [account.microsoft.com/privacy/app-access](https://account.microsoft.com/privacy/app-access).

## License

MIT
