# My Xbox Library — 開發規格書 (CLAUDE.md)

登入 Xbox 帳號，撈出「這個帳號在微軟商店買過 / 領過的全部商品」，依**購買國別**反查該國商店資訊與商店網址，產出一頁式互動 HTML 報表（我的遊戲庫盤點）。不限國家、不限商品種類（遊戲本體 / DLC / App / 消耗品 / 訂閱），**每樣商品一列、一個網址**，不做組合包拆解。

前身：[doa5&6_store_allin1](../doa5&6_store_allin1/)（DOA 專用 DLC 盤點）。本專案沿用它的 Xbox 帳號認證鏈、DisplayCatalog 查詢與 `templates/report.html` 視覺範本，拿掉拆解 / 矩陣 / 精算器，新增國別與購買日期欄位。

---

## 1. 全域慣例

- **Shell**：一律 **PowerShell 7+（`pwsh`）**。禁止 Windows 內建 PowerShell 5.1。
- **Python 工具鏈**：本機開發可用 `uv`（`uv run script.py`），**對外文件與範例指令一律寫 `python ...` / `pip install`**。相依套件同時維護於 `pyproject.toml` 與 `requirements.txt`（目前只需 `requests`、`jinja2`）。
- **路徑與 Markdown**：專案位於 OneDrive 同步資料夾，Markdown 提及或連結檔案**一律相對路徑**，嚴禁含磁碟機代號的絕對路徑。
- **執行驗證（Read-Back）**：任何外部命令或檔案變更後，必須讀回確認檔案存在、內容與大小無誤；同步後印出各來源筆數與命中率。
- **含中文的 `.ps1`** 存成 UTF-8 with BOM。
- **個資**：token、原始 API 回應、含個人擁有資料的報表**不進 git**（見 §10）。

---

## 2. 目錄結構規劃

```
my-xbox-library/
├── CLAUDE.md                  # 本文件：規格與架構
├── IMPLEMENTATION_PLAN.md     # 開發階段與待辦
├── README.md                  # 對外說明（python 指令）
├── docs/
│   ├── ACCOUNT_SYNC_DESIGN.md # 認證鏈 + 各資料源端點細節（自舊專案複製後擴充 orders / titlehub）
│   └── DATA_SOURCE_PROBE.md   # 資料源探測紀錄（§4 的完整版，含原始回應片段）
├── pyproject.toml / requirements.txt
├── .gitignore
├── xlib.py                    # CLI 入口 (--all / --sync / --scrape / --report / --probe / --logout / --anonymous / --market)
├── config.py                  # 路徑、端點、MARKET_LOCALE 對照表、預設值
├── auth.py                    # Device Code OAuth → XBL → XSTS（自舊專案 account_sync.py 抽出，純認證）
├── library_sync.py            # 三個來源 (Collections / Orders / TitleHub) → 正規化 → SQLite；+ Emerald 逐 PID 擁有驗證
├── catalog.py                 # DisplayCatalog 依 (market, locale) 批量反查 + 商店網址產生器 + 平台/類型判定
├── database.py                # SQLite schema / 遷移 / upsert
├── html_generator.py          # JSON 內嵌 + Jinja2
├── templates/report.html      # 前端（沿用舊範本外觀：Bootstrap 5 + DataTables + Chart.js，CDN）
├── tests/test_rules.py        # 純函式規則測試（市場→語系、網址產生、類型判定、日期合併）
├── data/                      # 不進 git
│   ├── xbox_tokens.json       # refresh_token 快取
│   ├── raw/                   # 每次同步的原始回應 (collections / orders / titlehub / ownership)
│   └── cache/catalog/<MARKET>/<PID>.json
└── library.db                 # SQLite（不進 git）
```

---

## 3. 資料流總覽

```
[A] Collections API  ─┐  擁有清單 (productId, productKind, status, acquiredDate, purchasedCountry)
[B] Orders API       ─┼─► library_sync ─► library.db ─► catalog.py (DisplayCatalog per market) ─► html_generator ─► report.html
[C] TitleHub         ─┤  訂單 (日期/金額/幣別/市場/標題)；360 遊玩紀錄 (titleId/名稱/BC PID)
[D] Emerald          ─┘  商店授權驗證：對 [C] 的 BC PID + 僅訂單 / 手動匯入的 PID 逐一問 xbox.com 商店「已擁有?」(§4.1)
```

1. `--sync`：登入 → 拉 [A][B][C] → 原始回應存 `data/raw/` → 正規化寫入 `library_items` / `orders` / `order_lines` / `titles_360` → [D] 逐 PID 驗證寫 `web_ownership`，已擁有且清單沒有的補進 `library_items`（`source='store'`）。
2. `--scrape`：把 `library_items` 依 `(market, locale)` 分組打 DisplayCatalog（每批 20 筆），寫 `products`；查不到者以訂單標題 / TitleHub 名稱補標題並標 `is_unresolved`。
3. `--report`：合併三表成每商品一列的 JSON 內嵌進 `templates/report.html`。
4. `--all` = 1 → 2 → 3。`--all --skip-scrape` 只用快取。

---

## 4. 資料源與探測紀錄（2026-09-15，以本人帳號實測）

| 來源 | 端點 | 結果 | 用途 |
| :--- | :--- | :--- | :--- |
| **[A] Collections** | `POST collections.mp.microsoft.com/v7.0/collections/query`（XSTS RP `http://mp.microsoft.com/`） | 590 筆（570 唯一 PID）；Durable 390 / Game 103 / Application 65 / Pass 23 / Consumable 9；`purchasedCountry` TW 586 / US 1 / None 3；**最早 acquiredDate 2021** | 擁有清單主來源、國別、狀態 |
| **[B] Orders** | `GET purchase.mp.microsoft.com/v7.0/users/me/orders`（**不帶任何參數**；帶 `market=TW` 會 400；同一張 XSTS）；`@nextLink` 分頁 | 251 張訂單 / 307 條 line item；市場 TW 242 / JP 7 / US 2；也是 **2021 起**；成交者 197 張（其餘是購物車） | 購買日期（`orderPlacedDate`）、實付金額、幣別、訂單市場、**商品標題與說明**（下架商品的標題備援）、**Collections 看不到的 360 BC 商品**（§4.1） |
| **[C] TitleHub** | `GET titlehub.xboxlive.com/users/xuid({xuid})/titles/titlehistory/decoration/detail`（XSTS RP `http://xboxlive.com`） | 152 個標題；`devices` 含 `Xbox360` 者 40 個（`mediaItemType` = Xbox360Game / XboxArcadeGame / XboxOriginalGame）；其中 26 個 `detail.availabilities[].ProductId` 給出現代商店 PID（BC 版），14 個純 360 無 PID | **Xbox 360 時代唯一還撈得到的資料**（遊玩紀錄，非購買紀錄） |
| **[D] Emerald productActions** | `GET emerald.xboxservices.com/xboxcomfd/productActions/{pid}?locale=zh-TW`，header `x-ms-api-version: 1.0` + `ms-cv`，**必須帶 RP `http://mp.microsoft.com/` 的 XSTS**（同 Collections）；帶 `xboxlive.com` 的不會報錯但靜默退化成未登入結果 | xbox.com 商店頁「您擁有此」按鈕的資料源。商品層 `Install` 且無 `BuyToOwn` = 已擁有；`Install` + `BuyToOwn` (+ `Cart`) = **Game Pass 可玩、未擁有**（新帳號對 Blinx / Conker / 王牌飛行員）；sku 層 `Acquisition` / `Cart` = 可購買（未擁有）；`NotSoldSeparately` / 只剩 `Wishlist` = 判斷不了。**認得 Xbox 360 時代的 XBLA 數位授權**（舊帳號 5 款 2008–2010 年購買全部回 `Install`），但一次只能查一個 PID（批次 / POST 皆 404） | Xbox 360 擁有判定（唯一辦法）、僅訂單商品的二次確認 |
| **DisplayCatalog** | `GET displaycatalog.mp.microsoft.com/v7.0/products?bigIds=...&market=XX&languages=...` | 570 PID → **566 命中**；未命中 4 筆：3 個 `CFQ7TT*` 訂閱（Game Pass Core / Ultimate 早期 SKU）、1 個無國別 DLC | 標題 / 說明 / 發行商 / 分類 / 發售日 / 圖片 / 目前售價 / 是否還在賣 / 平台 / 世代相容 |

### 4.1 Xbox 360 時代購買紀錄的缺口（重要）

- Collections 全量查詢、指名 26 個 BC PID 查詢、加 `productTypes`、換 `market`（US/JP/HK）——**全部 0 筆 360 時代資料**。
- Orders 也是 2021 起（微軟現代商務系統遷移後的訂單）。
- ~~xbox.com 商店頁「已擁有」按鈕背後的 Emerald `productActions/{pid}`，對 26 個 BC 標題全部回 `Acquisition`（可購買）→ 網頁身分不認 360 舊授權。~~ **2026-09-15 更正：那次是帶錯 XSTS（`xboxlive.com`），改帶 `mp.microsoft.com/` 的就認得**（用 Claude in Chrome 攔截 xbox.com 商店頁的 fetch 比對出來的，細節見 `docs/DATA_SOURCE_PROBE.md`「突破」）。這是目前唯一認得 360 時代 XBLA 數位授權的網頁 API，但只能逐 PID 驗證、不能列舉。
- `inventory.xboxlive.com/users/me/inventory`（Xbox One 舊 inventory 服務）403；`purchase.mp.microsoft.com/v7.0/users/me/orderhistory` 404。
- 使用者經驗（人類實證）：**只有主機**（One / Series 全新登入）「我的遊戲與應用程式 → 完整媒體櫃」看得到 360 時代數位購買（且限相容清單內的數位版）。主機是用 device token + title token 的 XSTS 身分打服務，網頁 client 拿不到那個 claim。
- **盲區比「360 時代」更大**：成交訂單裡有 17 條 / 16 個 PID 完全不在 Collections，全是 Xbox 360 / 初代 Xbox 向下相容標題（DOA1U、DOA3、DOA4、NG2、NG Black、NG3RE、Tekken 6、TTT2、失落的奧德賽、NieR、Ikaruga、VF2、Radiant Silvergun、SSFIV AE + 其 DLC、Sega Vintage）——**2021–2025 在現代商店付費購買的也一樣**，這類商品的授權走舊 360 系統，Collections 看不到，只有訂單與商店頁的擁有判定 [D] 留下痕跡（新帳號重跑實測：16 款全部回 `Install`；「商店頁對 NG2 也顯示可購買」是帶錯 XSTS 的誤判）。
  → `library_sync.orders_only_items()`：成交訂單（Purchased / Refunded 且 Charged / Refunded）中 Collections 沒有的 PID 以 `source='orders'` 補進 `library_items`（同 PID 取 Charged 優先），報表標「僅訂單」，Xbox 360 分頁的「媒體櫃：已擁有」據此判定（本帳號 26 款 BC 中 11 款）。

**因此本專案對 360 的處理分三層**：

1. **清單**：TitleHub 的 360 遊玩紀錄當「Xbox 360」分頁的列（光碟 / 數位都會出現）；有 BC PID 者給現代商店網址與 DisplayCatalog 資訊，純 360 者只有 TitleHub `detail` 的說明 / 發行商（360 商店已於 2024-07-29 關閉，無網址可給）。
2. **擁有判定**（`library_sync.sync_ownership`，`--sync` 第 4 步）：候選 PID = TitleHub 的 BC PID ∪ `source in ('orders','manual')` 的 PID，逐一打 Emerald `productActions`（`xsts_store`），結果存 `web_ownership`；`owned=1` 且 Collections / Orders / manual 都沒有的 → `library_items.source='store'`（無日期、無金額、`product_kind='Game'`、市場 = 帳號預設、`note` = TitleHub 名稱）。報表 360 分頁「媒體櫃」欄顯示來源（商店授權 / 訂單 / 擁有清單 / 手動）或「未擁有」（商店回可購買）；全部商品標「商店授權」。舊帳號實測：17 個候選 → 已擁有 5（全是 2008–2010 買的 XBLA）/ 未擁有 8（玩過的光碟片）/ 判斷不了 4（`NotSoldSeparately` 下架品 + 一筆禮品卡）。新帳號：31 個候選 → 已擁有 16（= 全部僅訂單商品）/ 未擁有 13（含 3 款 Game Pass 可玩的初代 Xbox 遊戲，報表標「Game Pass」）/ 判斷不了 2。
3. **列不出來的**（使用者決定不再深挖，只在 README / 報表註解說明）：買過但從沒玩過（TitleHub 沒紀錄）也沒訂單的 360 遊戲、沒有 BC 版本的純 360 標題。手機 Xbox App「我的媒體櫃」能列出這些，但其列舉端點未找到（`emerald …/xboxcomfd/library` 只是 Collections 的包裝）。用 `--import-manual` 補登。
   - 不做：模擬主機身分、MITM 主機 / 手機流量、Windows Xbox App（只顯示有 PC 版的遊戲）。

### 4.2 已知資料怪癖

- Collections 有 2 筆 `acquiredDate` = 同步當下、`startDate` = 2015（重新授權 / regrant）。**購買日期以 Orders 的 `orderPlacedDate`（無則 `createdTime`）為準**，Collections `acquiredDate` 只當備援，並在 `acquiredDate − startDate > 1 年` 時標 `date_suspect`（報表改顯示 `startDate` 並標「起始日」）。
- **Orders 含未結帳購物車**：`orderState` CheckingOut 43 / Editing 9（明細 `billingState` None）、JP 4 筆 `RiskTokenRetrieved`。只有 Purchased / Refunded 是成交；實付累計只算 `billingState=Charged`（本帳號 TWD 60,051）。
- **只有 225 個 PID 有直接訂單**；其餘 352 筆中 347 筆的 `acquiredDate` 落在某張成交訂單 `fulfillmentDate` ±10 分鐘內 → 推定為該訂單商品（組合包 / 本體 / 季票）的內含項目（`pay=bundle`、標「同單」、沿用該訂單日期）。剩 5 筆真的無訂單（Game Pass 領取 / 贈送）。
- **DisplayCatalog 售價**：同一 SKU 有多個 availability，`['Details','Purchase','Curate']` 的 0 元是條件式價格，不能取最低。規則：先取同時含 Purchase + Fulfill 者的最低價（特價）→ 有正價的 Purchase → 全 0 元 Purchase 視為免費 → Fulfill / Redeem 且 0 元 = 免費領取（可取得）→ 只剩 License = 不可取得。略過 `SkuType=trial`。
- `MarketProperties[0].OriginalReleaseDate` 常是 `9998-12-30` 佔位，改取 availability `Properties.OriginalReleaseDate` 最早者。
- 同一 PID 可重複出現（590 筆 / 570 唯一）：訂閱續期（Expired + Active）、消耗品多次購買。`library_items` 以 `(product_id, sku_id, acquired_at)` 為鍵保留全部，報表預設顯示每 PID 最新一筆並可展開歷次。
- Collections `productTitleId` 幾乎全是 `-129071`，無用。`acquisitionType` 全 None，無法區分付費 / 免費 → 改由 Orders `totalAmount == 0` 判「免費領取」，Orders 沒有的（如 Game Pass 內領取的 DLC）標「未知」。
- Windows App（`ProductType=Application`）在 `xbox.com/.../games/store/x/{pid}` 一律 404，要導向 `apps.microsoft.com/detail/{pid}?hl={locale}&gl={market}`（實測連只在 Xbox 平台的 App 也一樣）。
- DisplayCatalog 142 筆沒有 `Packages[].PlatformDependencies`（多為 DLC）；平台欄位改以 `Properties.XboxConsoleGenCompatible`（ConsoleGen8 / ConsoleGen9）為主、PlatformDependencies（Windows.Xbox / Windows.Desktop）為輔，都沒有則 `—`。
- 68 筆沒有 zh-TW 語系（多為 US / JP 市場或純英文商品）：標題語言優先序 = 主語系（`--lang`，預設 zh-TW）→ 該市場語系 → en-US → 第一個。

---

## 5. 認證鏈（沿用舊專案，細節見 `docs/ACCOUNT_SYNC_DESIGN.md`）

1. **Device Code**：`POST login.microsoftonline.com/consumers/oauth2/v2.0/devicecode`，`client_id=1f907974-e22b-4810-a9de-d9647380c97e`（xbox.com 網頁本身的 Azure AD 公開 client，第一方身分，Collections 才會回完整清單），`scope=XboxLive.signin offline_access`。refresh_token 存 `data/xbox_tokens.json`（權限 600），下次靜默續期。
2. **XBL**：`POST user.auth.xboxlive.com/user/authenticate`，`RpsTicket: "d=<access_token>"`。
3. **XSTS**：RP `http://xboxlive.com`（gamertag / xuid；TitleHub 用）與 RP `http://mp.microsoft.com/`（Collections / Orders 用）各一張。Header `Authorization: XBL3.0 x=<uhs>;<xsts>`。
4. `auth.py` 只負責 1–3 並回傳 `{uhs, xuid, gamertag, xsts_live, xsts_store}`；不碰資料庫。
5. `--probe`：逐段印狀態 + 每個來源前幾筆，不寫 DB。第一次執行先跑。

---

## 6. 國別 / 地區處理

- **每筆商品的市場** = Collections `purchasedCountry`；為 None 時取 Orders 該 PID 的 `market`；再沒有就用**帳號預設市場**。
- **帳號預設市場** = Collections `purchasedCountry` 眾數（本帳號 = TW）；可用 `--market XX` 覆寫。同步時印出各市場筆數。
- **市場 → 商店語系**對照表 `config.MARKET_LOCALE`（`TW→zh-TW, HK→zh-HK, JP→ja-JP, US→en-US, GB→en-GB, KR→ko-KR, CN→zh-CN, DE→de-DE, FR→fr-FR, ES→es-ES, IT→it-IT, CA→en-CA, AU→en-AU, BR→pt-BR, MX→es-MX, SG→en-SG, ...`），查不到者 `en-US`。
- DisplayCatalog 依 `(market, locale)` 分組查詢，`languages={主語系},{市場語系},en-US`，這樣一次拿到可讀標題與該市場價格 / 幣別。
- **商店網址一律用該商品的市場語系**（買 JP 的連到 ja-JP 商店頁），報表另給主語系連結欄位（`?` 同 PID 換 locale）供對照。
- 幣別跟著市場走：Orders 的實付金額用訂單 `currencyCode`；DisplayCatalog 目前售價用該市場幣別（`_extract_price` 邏輯沿用舊專案，只採 `Actions` 含 `Purchase` 的 availability，最低價為特價）。

---

## 7. 商店資訊反查與網址規則（`catalog.py`）

### 7.1 商店網址
| 條件 | 網址 |
| :--- | :--- |
| `ProductType` ∈ {Game, Durable, Consumable, UnmanagedConsumable, PASS} | `https://www.xbox.com/{locale}/games/store/x/{pid}`（實測 `x` 佔位 slug 直接 200，不需真實 slug） |
| `ProductType = Application` | `https://apps.microsoft.com/detail/{pid}?hl={locale}&gl={market}` |
| Xbox 360 有 BC PID | 同第一列 |
| Xbox 360 無 BC PID | 無網址（360 商店已關閉），顯示 titleId |
| DisplayCatalog 查不到 | 仍給第一列網址並標 `is_unresolved`（頁面可能 404） |

`--verify-urls`（選用）：對每個網址 HEAD/GET 一次，`url_status` 記錄 200 / 404，報表用灰字標示失效連結。

### 7.2 類型（`kind`）判定順序
1. Collections `productKind`：Game → `game`；Durable → `dlc`；Consumable / UnmanagedConsumable → `consumable`；Application → `app`；Pass → `subscription`。
2. DisplayCatalog `ProductType` 補漏（`PASS` → subscription）。
3. TitleHub 360 項目 → `x360`（子類 `mediaItemType`：Xbox360Game / XboxArcadeGame / XboxOriginalGame）。
4. `source='store'`（商店授權補進來的 360 時代 XBLA）→ `product_kind='Game'`，DisplayCatalog 有資料時以其 `ProductType` 為準。

### 7.5 擁有判定（`library_sync.ownership_from_actions`）
Emerald `productActions` 回應 → `(owned, actions)`：商品層含 `BuyToOwn` → `False`（Game Pass 可玩）；否則含 `Install` → `True`；sku 層含 `Acquisition` / `Cart` → `False`；其餘（`NotSoldSeparately`、空回應 / 404）→ `None`。報表以 `actions` 含 `BuyToOwn` 標「Game Pass」。

### 7.3 平台（`platform`）
`Properties.XboxConsoleGenCompatible` → `Xbox One` / `Xbox Series` / 兩者；`PlatformDependencies` 含 `Windows.Desktop` → 加 `PC`；360 → `Xbox 360`（+ BC 者加 One / Series）。

### 7.4 快取
`data/cache/catalog/<MARKET>/<PID>.json` 存 DisplayCatalog 單筆原始回應；`--scrape` 預設跳過 7 天內快取，`--force-scrape` 全部重抓。

---

## 8. 資料庫設計（`library.db`）

```sql
-- 1. 擁有清單（Collections 正規化；一筆 = 一次授權）
CREATE TABLE IF NOT EXISTS library_items (
    product_id TEXT NOT NULL,
    sku_id TEXT,
    acquired_at TEXT,                  -- Collections acquiredDate (ISO)
    start_date TEXT, end_date TEXT,
    status TEXT,                       -- Active / Expired / Revoked
    product_kind TEXT,                 -- Game / Durable / Application / Pass / Consumable / UnmanagedConsumable
    purchased_country TEXT,            -- 原始值，可為 NULL
    market TEXT NOT NULL,              -- 解析後市場 (§6)
    is_trial INTEGER DEFAULT 0,
    source TEXT DEFAULT 'collections', -- collections | orders (成交訂單有、Collections 沒有) | store (商店授權驗證為已擁有、前兩者都沒有；360 時代購買) | manual
    date_suspect INTEGER DEFAULT 0,    -- acquiredDate 與 startDate 差 > 1 年
    note TEXT,                         -- manual 匯入的標題 / 備註
    sync_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (product_id, sku_id, acquired_at, source)
);

-- 2. 訂單 (Orders API)
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    placed_at TEXT,                    -- orderPlacedDate / createdTime
    market TEXT, currency TEXT, language TEXT,
    total_amount REAL, total_tax REAL,
    order_state TEXT,
    device_type TEXT                   -- clientContext.deviceType (XboxOne / Windows / Web)
);
CREATE TABLE IF NOT EXISTS order_lines (
    line_item_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    product_id TEXT NOT NULL, sku_id TEXT, availability_id TEXT,
    title TEXT, description TEXT,      -- 下架商品標題備援
    product_type TEXT,
    list_price REAL, retail_price REAL, total_amount REAL, currency TEXT,
    quantity INTEGER,
    billing_state TEXT, fulfillment_state TEXT, fulfilled_at TEXT
);

-- 3. Xbox 360 遊玩紀錄 (TitleHub)
CREATE TABLE IF NOT EXISTS titles_360 (
    title_id TEXT PRIMARY KEY,
    modern_title_id TEXT,
    name TEXT NOT NULL,
    media_item_type TEXT,              -- Xbox360Game / XboxArcadeGame / XboxOriginalGame
    devices TEXT,                      -- JSON 陣列
    bc_product_id TEXT,                -- detail.availabilities[].ProductId（可為 NULL）
    last_played_at TEXT,
    publisher TEXT, developer TEXT, release_date TEXT, description TEXT,
    image_url TEXT
);

-- 4. 商店資訊 (DisplayCatalog，每 PID × 市場一筆)
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT NOT NULL,
    market TEXT NOT NULL,
    locale TEXT NOT NULL,
    title TEXT, title_lang TEXT,       -- 依 §4.2 語系優先序挑出的標題與其語言
    title_market TEXT,                 -- 該市場語系的原文標題 (報表可切換顯示)
    short_desc TEXT,
    product_type TEXT,                 -- DisplayCatalog ProductType
    kind TEXT NOT NULL,                -- §7.2
    platform TEXT,                     -- §7.3
    category TEXT,                     -- Properties.Category (Fighting / Action & adventure ...)
    publisher TEXT, developer TEXT,
    release_date TEXT,
    price REAL, msrp REAL, currency TEXT,
    is_purchasable INTEGER,            -- 目前可取得 (可買或可免費領取；規則見 §4.2)
    is_unresolved INTEGER DEFAULT 0,   -- DisplayCatalog 查不到，標題來自訂單 / TitleHub
    store_url TEXT, store_url_home TEXT, url_status INTEGER,
    image_url TEXT,                    -- BoxArt / Poster 優先
    fetched_at TIMESTAMP,
    PRIMARY KEY (product_id, market)
);

-- 5. 商店授權驗證 (Emerald productActions，每 PID 一筆)
CREATE TABLE IF NOT EXISTS web_ownership (
    product_id TEXT PRIMARY KEY,
    owned INTEGER,                     -- 1 已擁有 / 0 可購買 (未擁有) / NULL 判斷不了
    actions TEXT,                      -- 原始 actionType 清單 (JSON)
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 6. 同步紀錄
CREATE TABLE IF NOT EXISTS sync_runs (
    run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    gamertag TEXT, xuid TEXT, default_market TEXT,
    n_collections INTEGER, n_orders INTEGER, n_titles_360 INTEGER, n_catalog_hit INTEGER
);
```

寫入策略：`library_items` 每次同步先清 `source='collections'` / `'orders'` / `'store'` 再各自整批寫入（`manual` 不動）；`orders` / `order_lines` / `titles_360` / `web_ownership` 全量取代；`products` upsert。

---

## 9. 報表規範（`templates/report.html`）

沿用舊範本的外觀（漸層 header、統計卡、Tab、DataTables、Chart.js、右上「XBOX 帳號同步說明」），**移除**：遊戲面板切換、季票 / 組合包卡片、角色 × 系列矩陣、系列總覽、精算器、手動勾選擁有（本專案的擁有狀態全部來自同步，無需勾選）。

### 9.1 頂層 Tab
1. **總覽**：統計卡（商品總數 / 遊戲 / DLC / App / 訂閱 / Xbox 360 / 已下架或不可購買 / 累計實付金額依幣別，點卡片跳到對應篩選）；圖表：各年購買數（依類型堆疊）、各年實付金額（依幣別；只算成交且 Charged）、類型甜甜圈、市場分布。
2. **全部商品**（預設）：DataTables，欄位見 9.2；篩選：類型、市場、狀態（Active / Expired / Revoked）、平台、付費 / 免費 / 未知、只看不可再購買、只看查不到商店資料；搜尋含標題與 PID。
3. **遊戲** / **DLC** / **App** / **訂閱與消耗品**：同一張表預設套不同類型篩選（用同一份 DataTable 換 filter，不重複渲染）。
4. **Xbox 360**：TitleHub 的 360 標題；欄位：標題 / 子類型（360 / Arcade / 原版 Xbox）/ 裝置相容 / 最後遊玩 / BC 商店連結 / 現代商店售價 / **媒體櫃**（已擁有 + 來源 商店授權 / 訂單 / 擁有清單 / 手動；Game Pass；未擁有；無法查；—）；頁首 `note` 說明清單是遊玩紀錄、媒體櫃欄才是擁有判定，以及「買過但沒玩過也沒訂單的 360 遊戲仍列不出來」。
5. **XBOX 帳號同步說明**：操作步驟（沿用舊範本 guide 區塊改寫）+ §4.1 的 360 限制說明。

### 9.2 「全部商品」欄位
| 欄位 | 來源 |
| :--- | :--- |
| 標題（點開 modal 看說明 / 圖片 / 原始欄位） | products.title → order_lines.title → titles_360.name；`source='store'` 加 badge「商店授權」 |
| 類型 badge | kind |
| 平台 | platform |
| **國別**（市場旗幟 emoji + 代碼） | library_items.market |
| **購買日期** | 直接訂單 placed_at → 同單推定（§4.2，標「同單」）→ regrant 用 start_date（標「起始日」⚠）→ acquired_at（標「授權」） |
| 實付金額 / 幣別 | order_lines.total_amount（0 =「免費」；同單推定 =「隨《母商品》」；Refunded =「已退款」；無訂單「—」） |
| 目前售價 | products.price / msrp（特價中顯示劃線 MSRP）；不可購買顯示「已下架」 |
| 狀態 | Active / Expired / Revoked（Expired 訂閱灰字） |
| 商店連結 | store_url（外開）；url_status=404 灰字 |
| PID | 小字 + 一鍵複製 |

### 9.3 其他
- 單檔 HTML，JSON 內嵌 `<script type="application/json">`（`</` 逸出）；CSS/JS 走 CDN（離線化列為待辦）。
- `--anonymous`：不內嵌 gamertag / xuid，購買日期精度降到月、實付金額與訂單明細移除、金額圖表不畫（供分享用）；`report*.html` 一律不進 git。
- 「匯出 CSV」輸出目前篩選結果（UTF-8 BOM，Excel 可直接開）。
- 標題語言依 `--lang` 主語系；表格另有「原文標題」欄可切換顯示市場語系標題。

---

## 10. CLI 與版控

```
python xlib.py --probe                 # 逐段健檢，不寫 DB（第一次先跑）
python xlib.py --all                   # 同步 + 反查商店 + 產報表
python xlib.py --sync                  # 只同步三個來源 + 商店授權驗證
python xlib.py --scrape [--force-scrape] [--verify-urls]
python xlib.py --report [--anonymous] [--lang zh-TW] [--output report_anon.html]
python xlib.py --all --market TW       # 覆寫帳號預設市場
python xlib.py --all --no-interactive  # 沒有 token 快取就直接失敗 (排程用)
python xlib.py --import-manual file.csv  # 手動匯入 (source=manual)
python xlib.py --logout                # 刪除 token 快取
python -m pytest -q tests/             # 規則測試
```

- `.gitignore`：`library.db`、`data/`、`report*.html`、`.venv/`、`*.bak`、`.claude/launch.json`。
- 對外 README 只寫 `python` 指令；token 只存本機；log 不印 token；可在 account.microsoft.com/privacy/app-access 撤銷授權。

### 10.1 多帳號：一個目錄 = 一個帳號沙盒

`config.py` 所有路徑（`TOKEN_FILE` / `DB_PATH` / `DATA_DIR` / 報表輸出）皆以 `BASE_DIR = Path(__file__).resolve().parent` 為基準，不看 CWD；**不做**帳號切換參數或多帳號 profile，要盤點另一個帳號就把專案複製到另一個目錄執行。

- 複製時**必須排除** `data/xbox_tokens.json`（否則 `--all` 靜默沿用舊帳號的 refresh_token，不會跳 Device Code）；
  **建議排除** `library.db`（`manual` 項目與 `sync_runs` 會殘留）、`data/raw/`、`report*.html`（舊帳號個資）、`.venv/`（含絕對路徑）。
- `data/cache/catalog/` 與帳號無關，可保留以共用 DisplayCatalog 快取。
- 新目錄先跑 `--probe` 確認 gamertag 再 `--all`；已整包複製者改跑 `--logout` + 刪 `library.db`。
- 操作細節與 `robocopy` 範例見 README「用另一個 Xbox 帳號」。

---

## 11. 開發狀態與驗證方式

Phase 1–4 已完成（2026-09-15），見 `IMPLEMENTATION_PLAN.md`；Phase 5（Xbox 360）以「逐 PID 商店授權驗證」收斂，使用者決定不再深挖列舉端點。

- 改規則後：`python -m pytest -q tests/` → `python xlib.py --scrape`（快取重新解析）→ `python xlib.py --report`。
- 報表驗證：桌面版 Claude 的內建瀏覽器對 700 KB 單檔 HTML 會卡在載入（本機 http.server 也只吐出 20 KB），但 127 KB 的小報表用 `navigate file://…` 開得起來，
  可直接 `read_console_messages` / `find` / 截圖檢查。大檔改用 Playwright headless（`playwright` 套件 + `playwright install chromium`；2026-09-15 確認本機 `ms-playwright` 尚未安裝），
  開 `file://` 跑 DataTables / 篩選 / modal / Chart 檢查並截圖；真實瀏覽器開檔案沒有問題。
