# My Xbox Library

[English](README.md) | **繁體中文** | [简体中文](README.zh-CN.md) | [日本語](README.ja.md)

**Xbox 帳號購買紀錄盤點 — 登入帳號、撈出買過 / 領過的全部商品、依購買國別反查商店資訊、產出一頁式 HTML 報表**

> Xbox has never had a usable "what did I buy" list. This tool signs in to your Microsoft account
> (device-code flow, no password handled), pulls your Store Collections, purchase Orders and TitleHub
> play history, looks every product up in the store of the country it was bought in, and renders a
> single-file interactive report (search / filter / CSV export). Xbox 360-era purchases cannot be listed by
> any web-reachable API, but ownership of each title you have *played* can be verified — see the notes below.

- 🔗 **三個來源 + 一個驗證**：Collections（擁有清單）、Orders（訂單歷史：購買日期 / 實付金額 / 市場）、TitleHub（遊玩紀錄，用來列出 Xbox 360 標題），再拿 xbox.com 商店頁的「您擁有此」判定逐一驗證 Xbox 360 標題的擁有狀態（**認得 360 時代買的 XBLA**）
- 🌏 **依購買國別反查**：每筆商品用它的 `purchasedCountry` 打該國 DisplayCatalog，商店連結導向該國 xbox.com（Windows App 導向 apps.microsoft.com）
- 📅 **購買日期**：訂單日期優先；沒有直接訂單的（組合包 / 本體附贈的子項目）用「授權時間落在某筆訂單履約 ±10 分鐘」推定
- 📊 **一頁式報表**：總覽統計與圖表、全部商品（可依類型 / 市場 / 狀態 / 平台 / 付費方式 / 年份篩選）、Xbox 360 分頁、匯出 CSV、匿名版
- 🌐 **多語系**：報表右上角可直接切換介面語言（English / 繁體中文 / 简体中文 / 日本語，不用重新同步）；CLI 訊息語言跟著 `--ui-lang` 走（見下方）

---

## 快速開始

需要 Python ≥ 3.10（相依套件只有 `requests` 與 `jinja2`）。

```powershell
git clone https://github.com/threesecond/my-xbox-library.git
cd my-xbox-library
pip install -r requirements.txt

python xlib.py --probe     # 第一次：連線健檢（會印一組 8 碼代碼，到 microsoft.com/link 登入）
python xlib.py --all       # 同步 + 反查商店 + 產出 report.html
```

用瀏覽器開啟 `report.html` 即可。同步約 20 秒，商店反查約 600 筆 20 秒（7 天內走快取）。

### 第一次執行：帳號登入怎麼跑

不需要輸入密碼給本程式——登入發生在微軟官方網頁，本程式只拿到一組 Xbox Live 授權 token，並且只存在你本機（`data/xbox_tokens.json`）。

1. **連線健檢（不寫資料庫）**
   ```powershell
   python xlib.py --probe
   ```
   終端會印出：
   ```
   ============================================================
     請用瀏覽器開啟:  https://www.microsoft.com/link
     輸入代碼:        XXXXXXXX
     然後用你的 Microsoft 帳號登入 (Xbox 帳號)。
   ============================================================
   ```
2. **用任何裝置的瀏覽器開 `microsoft.com/link`，輸入那 8 碼代碼，用你的 Xbox 帳號登入**
   微軟登入頁（含兩步驟驗證）走正常流程；問「是否允許此裝置登入」按繼續。
3. **回到終端看健檢結果**：正常會逐段印出 MSA → XBL → XSTS → Collections（N 筆）→ Orders（N 張）→ TitleHub（N 個標題），最後「全部通過 ✅」。
4. **正式跑**
   ```powershell
   python xlib.py --all
   ```
   登入已快取，不用再輸入代碼。同步 → 反查商店（約 600 筆 20 秒）→ 產出 `report.html`。

之後日常使用只需要 `python xlib.py --all`（見下方全部指令），不用再重複登入流程；token 過期或想換帳號才需要 `--logout` 重新走一次。

### 全部指令

| 指令 | 用途 |
|---|---|
| `python xlib.py --probe` | 逐段連線健檢（登入 → Collections → Orders → TitleHub → 商店授權抽查），只存原始回應，不寫資料庫 |
| `python xlib.py --all` | 同步（含 Xbox 360 擁有驗證）+ 反查商店 + 報表 |
| `python xlib.py --all --skip-scrape` | 不重查商店，只同步 + 報表 |
| `python xlib.py --sync` | 只同步三個來源 + Xbox 360 擁有驗證（不反查商店、不產報表） |
| `python xlib.py --scrape [--force-scrape] [--verify-urls]` | 只反查商店資訊；`--force-scrape` 無視快取；`--verify-urls` 逐一驗證商店網址（約 1 秒/筆） |
| `python xlib.py --report [--anonymous] [--output f.html]` | 只產出報表；`--anonymous` 去除 gamertag / 金額、日期只到月 |
| `python xlib.py --all --market JP` | 覆寫帳號預設市場（預設取 `purchasedCountry` 眾數） |
| `python xlib.py --scrape --force-scrape --lang en-US` | 換標題主語系（商品資料本身顯示哪國語言；預設 `en-US`） |
| `python xlib.py --all --ui-lang ja` | 換 CLI / 報表的介面語言：`en`（預設）/ `zh-TW` / `zh-CN` / `ja`；也可用環境變數 `XLIB_UI_LANG` |
| `python xlib.py --import-manual my.csv` | 手動補登（欄位 `product_id, title, kind, market, acquired_at, note`；`source=manual`，同步不會清掉） |
| `python xlib.py --logout` | 刪除本機 token 快取 |
| `python -m pytest -q tests/` | 規則測試 |

### 用另一個 Xbox 帳號

所有路徑（token、`library.db`、`data/`、報表輸出）都錨定在 `xlib.py` 所在目錄，不看目前工作目錄，
所以**每個複製出來的專案目錄就是一個獨立的帳號沙盒**。要盤點第二個帳號，把專案複製到別處再執行即可；
但複製時**務必不要帶著舊帳號的 token**，否則 `--all` 會靜默沿用舊帳號登入，產出來的還是原帳號的報表。

| 檔案 / 目錄 | 處理 | 原因 |
|---|---|---|
| `data/xbox_tokens.json` | **必須刪除** | 留著就會用舊帳號的 refresh_token 靜默登入，不會跳出 Device Code |
| `library.db` | 建議刪除 | `--sync` 會清掉 Collections / Orders 來源並整批取代訂單，但 `--import-manual` 的項目與 `sync_runs` 歷史會殘留 |
| `data/raw/` | 建議刪除 | 舊帳號的原始回應（含個資），檔名有時間戳不會互相覆蓋，但沒必要帶過去 |
| `report*.html` | 建議刪除 | 舊帳號的報表，內含 gamertag / 金額 |
| `data/cache/catalog/` | **可以保留** | DisplayCatalog 商品資料與帳號無關，留著能讓同市場的 PID 直接命中快取，省下反查時間 |
| `.venv/` | 不要複製 | venv 內含絕對路徑，複製後容易壞；在新目錄重新 `pip install -r requirements.txt` 即可 |

```powershell
# 複製專案，排除帳號相關檔案與 venv（目的地建議放在雲端同步資料夾之外）
robocopy .\my-xbox-library ..\xlib-account2 /E /XD .venv "data\raw" __pycache__ .pytest_cache /XF library.db "report*.html" "data\xbox_tokens.json" /NFL /NDL

cd ..\xlib-account2
python xlib.py --probe     # 沒有 token → 跳出 Device Code，改用第二個帳號登入；確認印出的 gamertag 正確
python xlib.py --all
```

若已經整包複製過去（含 token），在新目錄先跑 `python xlib.py --logout` 再刪掉 `library.db`，效果相同。

---

## 報表欄位

| 欄位 | 來源 / 規則 |
|---|---|
| 商品 | DisplayCatalog 標題（主語系 → 該市場語系 → en-US），查不到時用訂單標題；副標為發行商 / 分類 / Product ID（點一下複製） |
| 類型 | 遊戲 / DLC / App / 訂閱 / 消耗品（Collections `productKind`，DisplayCatalog `ProductType` 補漏） |
| 平台 | `XboxConsoleGenCompatible`（One / Series X\|S）+ `PlatformDependencies`（PC） |
| 國別 | `purchasedCountry` → 訂單市場 → 帳號預設市場；`?` 表示 Collections 沒有國別 |
| 購買日期 | 訂單日期；「同單」= 沒有直接訂單、由同筆訂單履約時間推定；「起始日」= 重新授權（⚠）改用商品起始日；「授權」= 只有授權日期 |
| 實付 | 訂單明細實付（含稅）；免費 / 隨《某商品》取得 / 已退款 / —（無訂單） |
| 目前售價 | 反查當下該市場售價；劃線 = 原價（特價中）；「已下架 / 不可購買」= 沒有可購買或可免費領取的 availability |
| 狀態 | Active / Expired / Revoked；訂閱顯示到期日 |
| 商店 | 該國商店頁（`--verify-urls` 後失效連結變灰字）；市場語系 ≠ 主語系時另給主語系連結 |
| 商店授權（badge） | Collections 與訂單都沒有、但 xbox.com 商店頁認定已擁有的商品：Xbox 360 時代買的 XBLA 數位版，無購買日期 / 金額 |

---

## Xbox 360 時代的購買紀錄

實測（2026-09）微軟商店 Collections API 與 Orders API 對 Xbox 360 時代的購買**一律回 0 筆**；帳號資料最早只到 2021（現代商務系統遷移後）。
沒有任何網頁 API 能**列出** 360 時代買過什麼——能列的只有清空重登的 Xbox One / Series 主機「完整媒體櫃」與手機 Xbox App「我的媒體櫃」。

更麻煩的是：**2021 年後在現代商店買的 Xbox 360 / 初代 Xbox 向下相容標題，Collections 也看不到**（含 DOA4、NINJA GAIDEN II、Tekken 6…），只有訂單歷史留下痕跡。
所以本工具把成交訂單中 Collections 沒有的商品也算進擁有清單（標「僅訂單」）。

**能做到的**：xbox.com 商店頁「您擁有此」按鈕的資料源（帶 `mp.microsoft.com` 的授權 token）**認得 360 時代的 XBLA 數位授權**，
所以同步時會拿「Xbox 360 分頁玩過的（有向下相容版）＋ 僅訂單 ＋ 手動匯入」的商品 ID 逐一問商店是否已擁有：
已擁有的在 Xbox 360 分頁「媒體櫃」欄標「商店授權」，並補進全部商品（無購買日期 / 金額）；商店回「安裝＋購買以擁有」的標「Game Pass」（可玩但沒買）；回「可購買」的標「未擁有」（玩過的光碟版）。
實測一個 2008 年起的舊帳號：玩過的 16 款向下相容標題中 5 款 XBLA（KOF2002UM、KOF98UM、NBC、VF5FS、Virtual-On OT）全部認得；另一個帳號 2021–2025 在現代商店買的 16 款向下相容標題也全部認得。

**仍然列不出來的**：買過但從沒玩過（TitleHub 沒紀錄）、也沒有訂單的 360 遊戲，以及沒有向下相容版本的純 360 標題（沒有現代商店 ID 可問）。
這些請對照主機 / 手機 App 的媒體櫃用 `--import-manual` 登錄（欄位：`product_id, title, kind, market, acquired_at, note`；`kind` 為 game / dlc / app / subscription / consumable，`market` 與 `acquired_at` 可留空；本機 checkout 裡的 `docs/manual_import_example.csv` 有完整範例）。探測細節記在本機 `docs/DATA_SOURCE_PROBE.md`（不進這個 repo——裡面有實測帳號的 gamertag/xuid）。

---

## 專案結構

```
xlib.py             CLI 入口
config.py           路徑、端點、市場 → 語系對照表
i18n.py              --ui-lang 介面訊息目錄（locales/*.json）
locales/             en.json / zh-TW.json / zh-CN.json / ja.json
auth.py              Device Code OAuth → XBL → XSTS
library_sync.py      Collections / Orders / TitleHub → 正規化 → SQLite
catalog.py           DisplayCatalog 依市場批量反查、商店網址、類型 / 平台 / 價格規則
database.py          SQLite schema
html_generator.py    每商品一列的 JSON → Jinja2
templates/report.html
tests/test_rules.py
docs/ACCOUNT_SYNC_DESIGN.md   認證鏈與四個端點（三個來源 + 商店授權驗證）的細節
docs/DATA_SOURCE_PROBE.md     資料源探測紀錄
```

`library.db`、`data/`（token、原始回應、快取）、`report*.html`（含個人購買紀錄）與 `docs/`（探測紀錄含實測帳號 gamertag/xuid）不進版控。

同步時除了三個來源，還會對 Xbox 360 相關商品逐一呼叫 xbox.com 商店頁的擁有判定 API（每個約 0.3 秒，通常 20–40 筆）。

---

## 安全

- 使用 xbox.com 網頁本身的公開登入 client（微軟第一方），權限只有 Xbox Live 登入；密碼只輸入在 microsoft.com 官方頁面。
- token 只存本機 `data/xbox_tokens.json`；log 不印 token；可到 [account.microsoft.com/privacy/app-access](https://account.microsoft.com/privacy/app-access) 撤銷。

## License

MIT
