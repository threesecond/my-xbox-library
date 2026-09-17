# Implementation Plan

規格見 [CLAUDE.md](CLAUDE.md)。前身專案：[doa5&6_store_allin1](../doa5&6_store_allin1/)。

## 目前狀態（2026-09-15）

Phase 1–4 完成，可日常使用：`python xlib.py --all` 約 60 秒產出 `report.html`（新帳號 589 筆商品 / 40 筆 Xbox 360；舊帳號 44 / 26）。Phase 5 以「逐 PID 商店授權驗證」收斂。

- [x] 資料源探測（[docs/DATA_SOURCE_PROBE.md](docs/DATA_SOURCE_PROBE.md)）：Collections 590 筆、Orders 251 張、TitleHub 152 標題（360 × 40）、DisplayCatalog 592/596 命中
- [x] 確認 Xbox 360 時代購買紀錄無法**列舉**（Collections / Orders / TitleHub 皆無），但可逐 PID 用 Emerald `productActions`（mp.microsoft.com XSTS）**驗證擁有**，含 360 時代 XBLA
- [x] 商店網址規則：xbox.com `/games/store/x/{pid}`；Windows App 走 apps.microsoft.com
- [x] Orders API 正確用法：`GET /v7.0/users/me/orders` 不帶參數、`@nextLink` 分頁；只採 Purchased / Refunded（CheckingOut / Editing 是購物車）

## Phase 1 — 骨架與認證 ✅

- [x] `config.py`：路徑、端點、`MARKET_LOCALE`（40 個市場）、`DEFAULT_LANG`
- [x] `auth.py`：Device Code / refresh / XBL / XSTS，`--no-interactive` 無快取直接失敗
- [x] `database.py`：schema + 全量取代 / upsert / sync_runs
- [x] `xlib.py`：`--probe / --all / --sync / --scrape / --report / --import-manual / --logout` 與各旗標
- [x] `.gitignore` / `pyproject.toml` / `requirements.txt` / LICENSE

## Phase 2 — 同步（`library_sync.py`）✅

- [x] Collections 全量 + 分頁 → `library_items`（市場解析、`date_suspect`、trial）
- [x] Orders 全量 + `@nextLink` 分頁 → `orders` / `order_lines`
- [x] TitleHub → `titles_360`（`devices` 含 Xbox360；`bc_product_id`）
- [x] 帳號預設市場 = 眾數；`--market` 覆寫；印各市場筆數
- [x] `sync_runs` 紀錄；原始回應存 `data/raw/`
- [x] `--import-manual` CSV（`source=manual`，同步不清）

## Phase 3 — 商店反查（`catalog.py`）✅

- [x] 依 `(market, locale)` 分組、每批 20 筆、`languages={主語系},{市場語系},en-US`；重試 / 退避
- [x] 語系優先序挑標題 + 該市場原文標題；價格規則（Purchase+Fulfill 優先、略過條件式 0 元與 trial、免費領取可取得）
- [x] `kind` / `platform` / `category` / publisher / release_date（略過 9998 佔位）/ image
- [x] 商店網址產生器 + `--verify-urls`（`url_status`）
- [x] 查不到者：訂單標題備援、`is_unresolved`；備援市場 US 再試
- [x] 快取 `data/cache/catalog/<MARKET>/<PID>.json`，7 天內跳過（含 negative cache）；`--force-scrape`
- [x] Xbox 360 BC PID 一併反查（帳號預設市場）

## Phase 4 — 報表 ✅

- [x] 範本改寫：總覽 / 全部商品 / 遊戲 / DLC / App / 訂閱與消耗品 / Xbox 360 / 同步說明
- [x] 每商品一列；歷次授權與訂單在 modal；同單推定（`via`）
- [x] 篩選：類型 / 市場 / 狀態 / 平台 / 付費方式 / 年份 / 只看不可購買 / 只看查無資料 / 原文標題；匯出 CSV
- [x] 總覽圖表：各年購買數（類型堆疊）/ 各年實付（幣別）/ 類型 / 市場；統計卡可點跳篩選
- [x] `--anonymous`（無 gamertag / 金額 / 訂單明細，日期只到月）
- [x] Playwright headless 驗證（篩選計數、modal、圖表、截圖）；`tests/test_rules.py` 19 條

## Phase 5 — Xbox 360 購買紀錄深挖（獨立、不阻塞）

依 CLAUDE.md §4.1，成本由低到高：

- [x] 2026-09-15 **逐 PID 擁有驗證**：用 Claude in Chrome 攔截 xbox.com 商店頁的 fetch，發現「您擁有此」= Emerald `productActions` + `mp.microsoft.com` 的 XSTS，認得 360 時代 XBLA 授權。已做成 `--sync` 第 4 步（`library_sync.sync_ownership` → `web_ownership` 表 → `library_items.source='store'`），報表 360 分頁「媒體櫃」欄顯示來源。舊帳號實測 5 款 2008–2010 XBLA 全部命中。
- [ ] 主帳號重跑 `--sync`，確認 16 款「僅訂單」BC 標題回 `Install`
- [~] ~~Xbox App（Windows）「我的媒體櫃」抓封包~~ 不做：Windows App 只顯示有 PC 版的遊戲
- [~] ~~Xbox 手機 App 抓封包~~ 使用者決定不做：逐 PID 驗證「玩過的」已足夠；「買過但沒玩過也沒訂單」的缺口寫在 README / 報表註解
- [ ] `account.microsoft.com/billing/orders`：用本人瀏覽器登入後匯出頁面 JSON，看是否含 2021 以前 / MS Points 時代紀錄；可行則做「匯入」功能
- [ ] 手動匯入的 UI 說明與範例 CSV（功能已有：`--import-manual`）

## Phase 6 — i18n（2026-09-17 完成）

範圍：CLI 主控台訊息 + README + `report.html` 報表 UI 全部四語系；**不含**商品資料本身（標題 / 說明仍是 DisplayCatalog 依市場回傳的原文，跟語言切換無關，維持 `--lang` 現有行為）。

四語系：`en`（預設）／`zh-TW`／`zh-CN`／`ja`。

### 6.0 命名：新增獨立參數 `--ui-lang`，不沿用 `--lang`

`--lang` 現有語意是 DisplayCatalog 標題語系（BCP-47 locale，如 `zh-TW` / `en-US`，跟市場配對決定看到哪國語言的商品標題），細粒度、per-market。
新的「介面訊息語言」是四選一、粗粒度，語意完全不同，混用 `--lang` 會讓 `--lang ja-JP` 這種指令產生歧義（換商品標題語系？還是換 CLI 訊息語言？）。
→ 新增 `--ui-lang {en,zh-TW,zh-CN,ja}`，只管 CLI 訊息與 `--report` 產出報表的預設顯示語言；`--lang` 不變。
優先序：`--ui-lang` 參數 > 環境變數 `XLIB_UI_LANG` > 預設 `en`（**不**依系統 locale 自動偵測，避免非目標語系使用者跑出非預期語言）。

### 6.1 訊息目錄結構

```
locales/
├── en.json
├── zh-TW.json
├── zh-CN.json
└── ja.json
i18n.py        # load_locale(ui_lang) -> dict；t(key, **kwargs) 用 str.format 帶入動態值；缺 key 時 fallback 到 en 並印一次 warning
```

- 扁平 key，用模組前綴分命名空間，例如：
  `probe.header` / `probe.device_code`（含 `{url}` `{code}` 佔位）/ `sync.collections_done`（`{n}`）/ `error.no_token_cached` / `cli.done_report`…
- `xlib.py` / `auth.py` / `library_sync.py` / `catalog.py` 裡目前的中文 `print(f"...")` 全部改成 `print(t("key", **kwargs))`；先盤點現有 print/log 語句清單再定 key 表（估計 60–90 條）。
- 動態值（筆數、gamertag、市場代碼、PID）一律用具名佔位符，四語系字串各自決定語序，不用位置佔位符。

### 6.2 `report.html`：Runtime 切換，不是產生時烘焙

現有 `--report` 已經是「JSON 內嵌單檔 HTML」的模式（`--anonymous` 是產生時決定，因為牽涉到資料本身要不要拿掉）。
但**介面文字**（Tab 名稱、欄位標題、同步說明、篩選標籤、JS 動態字串如「已下架」「同單」「Game Pass」）不牽涉資料，適合做成**開啟後可切換**，好處是分享報表給別人時對方可自行切換語言、不用重新同步一次：

- `html_generator.py` 把 `locales/*.json` 全部內嵌成另一個 `<script type="application/json" id="ui-strings">`（4 語系全塞進去，字串量小，檔案增量可忽略）。
- `report.html` 內既有的字串改成走一個小的 `t(key)` JS function + `data-i18n` 屬性掃描（同 CLI 那套 key 表，共用同一份 `locales/*.json`，避免兩邊分叉）。
- 右上角加語言切換下拉（記在 `localStorage`，下次開啟記住選擇）；預設值 = 產生報表時的 `--ui-lang`（沒指定則 `en`）。
- Chart.js 圖表的軸標籤 / tooltip 文字、DataTables 的「搜尋 / 顯示 N 筆」等外掛內建文字，需另外查 DataTables 官方 i18n 設定檔（用它自己的 language 物件，不用自幹）。

### 6.3 README

- `README.md`：改寫成**英文**（新的預設 / 主要語言）。
- `README.zh-TW.md` / `README.zh-CN.md` / `README.ja.md`：對應翻譯。
- 四份檔案開頭都放一行語言切換：`English | 繁體中文 | 简体中文 | 日本語`（連結彼此）。
- 內容結構保持一致（含這次新增的「第一次執行」段落），避免四份分叉、之後改一處要改四處忘記同步。

### 6.4 驗證

- `tests/test_rules.py` 新增一條：四份 `locales/*.json` 的 key 集合必須完全一致（各自跑 `set(keys)` 互相 diff），避免漏翻。
- 手動跑 `python xlib.py --probe --ui-lang ja` / `--ui-lang zh-CN` 等，確認終端輸出語言正確、佔位符有正確代入。
- `python xlib.py --report --ui-lang en` 產出報表，瀏覽器切換四語系人工過一輪（Tab / 欄位 / guide / 篩選 / 匯出 CSV 按鈕文字）。

### 6.5 施工順序（已完成，2026-09-17）

1. [x] 盤點 `xlib.py` / `auth.py` / `library_sync.py` / `catalog.py` / `html_generator.py` 現有 print/log 語句 → 定 key 表 → 寫 `locales/en.json`（288 key，canonical 版本）
2. [x] 寫 `i18n.py`（`set_ui_lang` / `t` / `resolve_ui_lang` / `all_locales`）+ 接上 `xlib.py` 的 `--ui-lang` 參數（含 argparse help 文字本身也吃得到語言）
3. [x] 補 `locales/zh-TW.json`、`zh-CN.json`、`ja.json`（key 數與 en 一致，`tests/test_rules.py::test_locale_files_have_matching_keys` 鎖住）
4. [x] `templates/report.html` 全面改寫：`data-i18n` / `data-i18n-vars` 屬性 + JS `T()` / `applyI18n()`，右上角語言下拉即時切換（含 DataTables / Chart.js 重建），語言選擇存 `localStorage`；`html_generator.py` 把 `KIND_LABELS` / `STATUS_LABELS` / `MEDIA_TYPE_LABELS` 改成 `_multilang_labels()` 四語系版本，整份 `locales/*.json`（`all_locales()`）內嵌進報表 JSON 供 JS 用
5. [x] 四份 README（`README.md` 英文為新預設、`README.zh-TW.md` / `README.zh-CN.md` / `README.ja.md`）+ 互連語言切換列
6. [x] `tests/test_rules.py` 新增 `test_locale_files_have_matching_keys` + `test_i18n_t_formats_placeholders_and_falls_back`；用 Claude Browser 手動過一輪 en/ja 切換（Tab、統計卡、圖表、清單欄位、Xbox 360 分頁、guide 全文），`--ui-lang zh-TW/zh-CN/ja` CLI 輸出以檔案方式驗證（Windows 終端機 cp950 codepage 顯示 CJK 會亂碼，純顯示問題，檔案本身是正確 UTF-8）

不在這次範圍內（有意識的取捨）：`--lang`（商品標題語系）與商品資料本身（標題/說明）不受 `--ui-lang` 影響；DataTables 內建的 zh-TW 語系檔沒有另外接官方 i18n 設定檔，是直接用 `locales/*.json` 的 `ui.dt.*` key 手刻對照表。

## 待辦 / 後續

- [ ] **下一個 session 先做**：三筆「查無商店資料」的訂閱附屬授權 `CFQ7TTC0L7S5`（×3）/ `CFQ7TTBZT8LN` / `CFQ7TTBZT8K1`
      —— 新帳號 Collections `productKind=Pass`、market TW、2026-06-24 同單推定隨《Xbox Game Pass Ultimate》取得、有效至 2027-01-05；
      DisplayCatalog 換 TW / US / JP / GB / NEUTRAL 都查不到，Emerald productSummaries 404。使用者知道原因（紀錄很新），待其說明後再決定標題來源 / 顯示方式。
- [ ] 報表離線化（內嵌 CDN 資源）
- [ ] 去個資範例報表（GitHub Pages）
- [ ] DLC 所屬本體遊戲（DisplayCatalog `RelatedProducts` 方向待驗證）→ 報表可依遊戲分組；同單推定已能間接看出母商品
- [ ] 排程：`--all --no-interactive` 定期跑，比對前後差異（新購 / 下架 / 價格變動）

## 已知問題

- 桌面版 Claude 內建瀏覽器 / 本機 `python -m http.server` 對 700 KB 單檔報表載入會卡住（只吐 20 KB），非報表問題；真實瀏覽器開檔案正常。開發驗證改用 Playwright headless（見 CLAUDE.md §11）。
- headless Chromium 沒有 emoji 字型，截圖看不到國旗；真實瀏覽器正常。
