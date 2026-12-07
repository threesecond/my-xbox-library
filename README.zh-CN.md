# My Xbox Library

[English](README.md) | [繁體中文](README.zh-TW.md) | **简体中文** | [日本語](README.ja.md)

**Xbox 账号购买记录盘点 — 登录账号、抓取买过 / 领过的全部商品、依购买国家/地区反查商店信息、产出一页式 HTML 报表**

> Xbox has never had a usable "what did I buy" list. This tool signs in to your Microsoft account
> (device-code flow, no password handled), pulls your Store Collections, purchase Orders and TitleHub
> play history, looks every product up in the store of the country it was bought in, and renders a
> single-file interactive report (search / filter / CSV export). Xbox 360-era purchases cannot be listed by
> any web-reachable API, but ownership of each title you have *played* can be verified — see the notes below.

- 🔗 **三个来源 + 一个验证**：Collections（拥有清单）、Orders（订单历史：购买日期 / 实付金额 / 市场）、TitleHub（游玩记录，用来列出 Xbox 360 标题），再拿 xbox.com 商店页的「你拥有此内容」判定逐一验证 Xbox 360 标题的拥有状态（**能识别 360 时代买的 XBLA**）
- 🌏 **依购买国家/地区反查**：每条商品用它的 `purchasedCountry` 查询当地 DisplayCatalog，商店链接指向当地 xbox.com（Windows App 指向 apps.microsoft.com）
- 📅 **购买日期**：订单日期优先；没有直接订单的（组合包 / 本体附赠的子项目）用「授权时间落在某笔订单履约 ±10 分钟」推定
- 📊 **一页式报表**：总览统计与图表、全部商品（可依类型 / 市场 / 状态 / 平台 / 付费方式 / 年份筛选）、Xbox 360 分页、导出 CSV、匿名版
- 🌐 **多语言**：报表右上角可直接切换界面语言（English / 繁體中文 / 简体中文 / 日本語，无需重新同步）；CLI 消息语言跟随 `--ui-lang`（见下文）

---

## 快速开始

需要 Python ≥ 3.10（依赖包只有 `requests` 与 `jinja2`）。

```powershell
git clone https://github.com/threesecond/my-xbox-library.git
cd my-xbox-library
pip install -r requirements.txt

python xlib.py --probe     # 第一次：连接健检（会打印一组 8 位代码，到 microsoft.com/link 登录）
python xlib.py --all       # 同步 + 反查商店 + 产出 report.html
```

用浏览器打开 `report.html` 即可。同步约 20 秒，商店反查约 600 条 20 秒（7 天内走缓存）。

### 第一次运行：账号登录怎么走

不需要向本程序输入密码——登录发生在微软官方网页，本程序只拿到一组 Xbox Live 授权 token，并且只存在你本机（`data/xbox_tokens.json`）。

1. **连接健检（不写数据库）**
   ```powershell
   python xlib.py --probe
   ```
   终端会打印：
   ```
   ============================================================
     请用浏览器打开:  https://www.microsoft.com/link
     输入代码:        XXXXXXXX
     然后用你的 Microsoft 账号登录 (Xbox 账号)。
   ============================================================
   ```
2. **用任意设备的浏览器打开 `microsoft.com/link`，输入那 8 位代码，用你的 Xbox 账号登录**
   微软登录页（含两步验证）按正常流程走；问「是否允许此设备登录」时点继续。
3. **回到终端看健检结果**：正常会逐段打印 MSA → XBL → XSTS → Collections（N 条）→ Orders（N 张）→ TitleHub（N 个标题），最后「全部通过 ✅」。
4. **正式运行**
   ```powershell
   python xlib.py --all
   ```
   登录已缓存，不用再输入代码。同步 → 反查商店（约 600 条 20 秒）→ 产出 `report.html`。

之后日常使用只需要 `python xlib.py --all`（见下方全部命令），不用再重复登录流程；token 过期或想换账号才需要 `--logout` 重新走一次。

### 全部命令

| 命令 | 用途 |
|---|---|
| `python xlib.py --probe` | 逐段连接健检（登录 → Collections → Orders → TitleHub → 商店授权抽查），只保存原始响应，不写数据库 |
| `python xlib.py --all` | 同步（含 Xbox 360 拥有验证）+ 反查商店 + 报表 |
| `python xlib.py --all --skip-scrape` | 不重查商店，只同步 + 报表 |
| `python xlib.py --sync` | 只同步三个来源 + Xbox 360 拥有验证（不反查商店、不产出报表） |
| `python xlib.py --scrape [--force-scrape] [--verify-urls]` | 只反查商店信息；`--force-scrape` 无视缓存；`--verify-urls` 逐一验证商店网址（约 1 秒/条） |
| `python xlib.py --report [--anonymous] [--output f.html]` | 只产出报表；`--anonymous` 去除 gamertag / 金额、日期只到月 |
| `python xlib.py --all --market JP` | 覆盖账号默认市场（默认取 `purchasedCountry` 众数） |
| `python xlib.py --scrape --force-scrape --lang en-US` | 切换标题主语言（商品数据本身显示哪种语言；默认 `en-US`） |
| `python xlib.py --all --ui-lang ja` | 切换 CLI / 报表的界面语言：`en`（默认）/ `zh-TW` / `zh-CN` / `ja`；也可用环境变量 `XLIB_UI_LANG` |
| `python xlib.py --import-manual my.csv` | 手动补登（字段 `product_id, title, kind, market, acquired_at, note`；`source=manual`，同步不会清掉） |
| `python xlib.py --logout` | 删除本机 token 缓存 |
| `python -m pytest -q tests/` | 规则测试 |

### 使用另一个 Xbox 账号

所有路径（token、`library.db`、`data/`、报表输出）都锚定在 `xlib.py` 所在目录，不看当前工作目录，
所以**每个复制出来的项目目录就是一个独立的账号沙盒**。要盘点第二个账号，把项目复制到别处再运行即可；
但复制时**务必不要带着旧账号的 token**，否则 `--all` 会静默沿用旧账号登录，产出来的还是原账号的报表。

| 文件 / 目录 | 处理 | 原因 |
|---|---|---|
| `data/xbox_tokens.json` | **必须删除** | 留着就会用旧账号的 refresh_token 静默登录，不会弹出 Device Code |
| `library.db` | 建议删除 | `--sync` 会清掉 Collections / Orders 来源并整批替换订单，但 `--import-manual` 的条目与 `sync_runs` 历史会残留 |
| `data/raw/` | 建议删除 | 旧账号的原始响应（含个人信息），文件名带时间戳不会互相覆盖，但没必要带过去 |
| `report*.html` | 建议删除 | 旧账号的报表，包含 gamertag / 金额 |
| `data/cache/catalog/` | **可以保留** | DisplayCatalog 商品数据与账号无关，留着能让同市场的 PID 直接命中缓存，节省反查时间 |
| `.venv/` | 不要复制 | venv 内含绝对路径，复制后容易损坏；在新目录重新 `pip install -r requirements.txt` 即可 |

```powershell
# 复制项目，排除账号相关文件与 venv（建议将目标目录放在云同步文件夹之外）
robocopy .\my-xbox-library ..\xlib-account2 /E /XD .venv "data\raw" __pycache__ .pytest_cache /XF library.db "report*.html" "data\xbox_tokens.json" /NFL /NDL

cd ..\xlib-account2
python xlib.py --probe     # 没有 token → 弹出 Device Code，改用第二个账号登录；确认打印出的 gamertag 正确
python xlib.py --all
```

若已经整包复制过去（含 token），在新目录先运行 `python xlib.py --logout` 再删除 `library.db`，效果相同。

---

## 报表字段

| 字段 | 来源 / 规则 |
|---|---|
| 商品 | DisplayCatalog 标题（主语言 → 该市场语言 → en-US），查不到时用订单标题；副标题为发行商 / 分类 / Product ID（点击复制） |
| 类型 | 游戏 / DLC / App / 订阅 / 消耗品（Collections `productKind`，DisplayCatalog `ProductType` 补漏） |
| 平台 | `XboxConsoleGenCompatible`（One / Series X\|S）+ `PlatformDependencies`（PC） |
| 国家/地区 | `purchasedCountry` → 订单市场 → 账号默认市场；`?` 表示 Collections 没有该信息 |
| 购买日期 | 订单日期；「同单」= 没有直接订单、由同笔订单履约时间推定；「起始日」= 重新授权（⚠）改用商品起始日；「授权」= 只有授权日期 |
| 实付 | 订单明细实付（含税）；免费 / 随《某商品》获得 / 已退款 / —（无订单） |
| 目前售价 | 反查当下该市场售价；删除线 = 原价（特价中）；「已下架 / 不可购买」= 没有可购买或可免费领取的 availability |
| 状态 | Active / Expired / Revoked；订阅显示到期日 |
| 商店 | 当地商店页（`--verify-urls` 后失效链接变灰）；市场语言 ≠ 主语言时另给主语言链接 |
| 商店授权（徽章） | Collections 与订单都没有、但 xbox.com 商店页认定已拥有的商品：Xbox 360 时代购买的 XBLA 数字版，无购买日期 / 金额 |

---

## Xbox 360 时代的购买记录

实测（2026-09）微软商店 Collections API 与 Orders API 对 Xbox 360 时代的购买**一律返回 0 条**；账号数据最早只到 2021（现代商务系统迁移后）。
没有任何网页 API 能**列出** 360 时代买过什么——能列出的只有重新登录的 Xbox One / Series 主机「完整媒体库」与手机 Xbox App「我的媒体库」。

更麻烦的是：**2021 年后在现代商店购买的 Xbox 360 / 初代 Xbox 向下兼容标题，Collections 也看不到**（含 DOA4、忍者外传2、铁拳6…），只有订单历史留下痕迹。
所以本工具把成交订单中 Collections 没有的商品也算进拥有清单（标「仅订单」）。

**能做到的**：xbox.com 商店页「你拥有此内容」按钮的数据源（带 `mp.microsoft.com` 的授权 token）**能识别 360 时代的 XBLA 数字授权**，
所以同步时会拿「Xbox 360 分页玩过的（有向下兼容版）＋ 仅订单 ＋ 手动导入」的商品 ID 逐一询问商店是否已拥有：
已拥有的在 Xbox 360 分页「媒体库」栏标「商店授权」，并补进全部商品（无购买日期 / 金额）；商店回「安装＋购买以拥有」的标「Game Pass」（可玩但没买）；回「可购买」的标「未拥有」（玩过的光盘版）。
实测一个 2008 年起的旧账号：玩过的 16 款向下兼容标题中 5 款 XBLA（KOF2002UM、KOF98UM、NBC、VF5FS、Virtual-On OT）全部识别；另一个账号 2021–2025 在现代商店购买的 16 款向下兼容标题也全部识别。

**仍然列不出来的**：买过但从没玩过（TitleHub 没记录）、也没有订单的 360 游戏，以及没有向下兼容版本的纯 360 标题（没有现代商店 ID 可查）。
这些请对照主机 / 手机 App 的媒体库用 `--import-manual` 登记（字段：`product_id, title, kind, market, acquired_at, note`；`kind` 为 game / dlc / app / subscription / consumable，`market` 与 `acquired_at` 可留空；本机 checkout 里的 `docs/manual_import_example.csv` 有完整示例）。调查细节记在本机 `docs/DATA_SOURCE_PROBE.md`（不纳入本 repo——里面含实测账号的 gamertag/xuid）。

---

## 项目结构

```
xlib.py             CLI 入口
config.py           路径、接口、市场 → 语言对照表
i18n.py              --ui-lang 界面消息目录（locales/*.json）
locales/             en.json / zh-TW.json / zh-CN.json / ja.json
auth.py              Device Code OAuth → XBL → XSTS
library_sync.py      Collections / Orders / TitleHub → 规范化 → SQLite
catalog.py           DisplayCatalog 依市场批量反查、商店网址、类型 / 平台 / 价格规则
database.py          SQLite schema
html_generator.py    每商品一行的 JSON → Jinja2
templates/report.html
tests/test_rules.py
docs/ACCOUNT_SYNC_DESIGN.md   认证链与四个接口（三个来源 + 商店授权验证）的细节
docs/DATA_SOURCE_PROBE.md     数据源调查记录
```

`library.db`、`data/`（token、原始响应、缓存）、`report*.html`（含个人购买记录）与 `docs/`（调查记录含实测账号 gamertag/xuid）不纳入版本控制。

同步时除了三个来源，还会对 Xbox 360 相关商品逐一调用 xbox.com 商店页的拥有判定 API（每个约 0.3 秒，通常 20–40 条）。

---

## 安全性

- 使用 xbox.com 网页本身的公开登录客户端（微软第一方），权限只有 Xbox Live 登录；密码只在 microsoft.com 官方页面输入。
- token 只存本机 `data/xbox_tokens.json`；日志不打印 token；可到 [account.microsoft.com/privacy/app-access](https://account.microsoft.com/privacy/app-access) 撤销。

## License

MIT
