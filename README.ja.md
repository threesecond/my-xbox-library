# My Xbox Library

[English](README.md) | [繁體中文](README.zh-TW.md) | [简体中文](README.zh-CN.md) | **日本語**

**Xbox アカウントの購入履歴棚卸し — アカウントにサインインし、買った / 受け取った全商品を取得、購入国別にストア情報を照会して、1ページの HTML レポートを生成します**

> Xbox has never had a usable "what did I buy" list. This tool signs in to your Microsoft account
> (device-code flow, no password handled), pulls your Store Collections, purchase Orders and TitleHub
> play history, looks every product up in the store of the country it was bought in, and renders a
> single-file interactive report (search / filter / CSV export). Xbox 360-era purchases cannot be listed by
> any web-reachable API, but ownership of each title you have *played* can be verified — see the notes below.

- 🔗 **3つのデータソース＋1つの検証**：Collections（所有リスト）、Orders（注文履歴：購入日／実支払額／市場）、TitleHub（プレイ履歴。Xbox 360 タイトルの一覧表示に使用）に加え、xbox.com ストアページの「所有しています」判定で Xbox 360 タイトルの所有状況を1件ずつ検証（**360 時代に購入した XBLA を認識**）
- 🌏 **購入国別に照会**：各商品の `purchasedCountry` を使ってその国の DisplayCatalog を照会し、ストアリンクはその国の xbox.com へ（Windows アプリは apps.microsoft.com へ）
- 📅 **購入日**：注文日を優先。直接の注文がないもの（バンドル／本体付属の子項目）は「付与時刻がある注文の履行から前後10分以内」から推定
- 📊 **1ページのレポート**：概要の統計とグラフ、すべての商品（種類／市場／状態／プラットフォーム／支払い方法／年で絞り込み可）、Xbox 360 タブ、CSV エクスポート、匿名版
- 🌐 **多言語対応**：レポート右上でその場で表示言語を切り替え可能（English／繁體中文／简体中文／日本語、再同期不要）。CLI のメッセージ言語は `--ui-lang` に従います（後述）

---

## クイックスタート

Python 3.10 以上が必要です（依存パッケージは `requests` と `jinja2` のみ）。

```powershell
git clone https://github.com/threesecond/my-xbox-library.git
cd my-xbox-library
pip install -r requirements.txt

python xlib.py --probe     # 初回：接続チェック（8桁のコードが表示されるので microsoft.com/link でサインイン）
python xlib.py --all       # 同期 + ストア情報照会 + report.html を生成
```

`report.html` をブラウザで開くだけです。同期は約20秒、ストア照会は約600件で20秒（7日間はキャッシュ利用）。

### 初回実行：アカウントのサインイン方法

このプログラムにパスワードを入力する必要は一切ありません — サインインは Microsoft 公式ページ上で行われ、本プログラムが受け取るのは Xbox Live の認可トークンのみで、それもローカル（`data/xbox_tokens.json`）にしか保存されません。

1. **接続チェック（DBには書き込みません）**
   ```powershell
   python xlib.py --probe
   ```
   ターミナルに次のように表示されます：
   ```
   ============================================================
     ブラウザで開いてください:  https://www.microsoft.com/link
     コードを入力:            XXXXXXXX
     続けて Microsoft（Xbox）アカウントでサインインしてください。
   ============================================================
   ```
2. **任意の端末のブラウザで `microsoft.com/link` を開き、その8桁のコードを入力して Xbox アカウントでサインインします**
   Microsoft のサインイン画面（二段階認証を含む）は通常どおり進み、「このデバイスのサインインを許可しますか？」には「はい」を選びます。
3. **ターミナルに戻ってチェック結果を確認します**：正常であれば MSA → XBL → XSTS → Collections（N 件）→ Orders（N 件）→ TitleHub（N 件のタイトル）の順に表示され、最後に「すべて成功しました ✅」と出ます。
4. **本番実行**
   ```powershell
   python xlib.py --all
   ```
   ログインは既にキャッシュされているので、コードの再入力は不要です。同期 → ストア照会（約600件20秒）→ `report.html` を生成します。

以降の日常利用は `python xlib.py --all`（下記コマンド一覧を参照）だけで済み、サインインフローを繰り返す必要はありません。トークンが失効した、またはアカウントを切り替えたいときだけ `--logout` してやり直してください。

### コマンド一覧

| コマンド | 用途 |
|---|---|
| `python xlib.py --probe` | 段階的な接続チェック（サインイン → Collections → Orders → TitleHub → ストア所有権の抽出チェック）。生レスポンスのみ保存し、DBには書き込みません |
| `python xlib.py --all` | 同期（Xbox 360 所有権検証を含む）＋ ストア情報照会 ＋ レポート生成 |
| `python xlib.py --all --skip-scrape` | ストア照会をせず、同期＋レポート生成のみ |
| `python xlib.py --sync` | 3つのデータソースの同期＋ Xbox 360 所有権検証のみ（ストア照会・レポート生成なし） |
| `python xlib.py --scrape [--force-scrape] [--verify-urls]` | ストア情報照会のみ。`--force-scrape` はキャッシュを無視、`--verify-urls` は各ストア URL を検証（約1秒/件） |
| `python xlib.py --report [--anonymous] [--output f.html]` | レポート生成のみ。`--anonymous` は gamertag／金額を除去し、日付を月までにします |
| `python xlib.py --all --market JP` | アカウントのデフォルト市場を上書き（デフォルトは `purchasedCountry` の最頻値） |
| `python xlib.py --scrape --force-scrape --lang en-US` | タイトルの表示言語（商品データ自体がどの言語で表示されるか）を切り替え（デフォルト `en-US`） |
| `python xlib.py --all --ui-lang ja` | CLI／レポートの表示言語を切り替え：`en`（デフォルト）／`zh-TW`／`zh-CN`／`ja`。環境変数 `XLIB_UI_LANG` でも指定可 |
| `python xlib.py --import-manual my.csv` | 手動で商品を追加（列：`product_id, title, kind, market, acquired_at, note`。`source=manual` で同期しても消えません） |
| `python xlib.py --logout` | ローカルの token キャッシュを削除 |
| `python -m pytest -q tests/` | ルールのテスト |

### 別の Xbox アカウントを使う

すべてのパス（token、`library.db`、`data/`、レポート出力）は `xlib.py` が置かれているディレクトリを基準にしており、カレントディレクトリには依存しません。
そのため、**プロジェクトディレクトリをコピーするごとに、それぞれが独立したアカウント用サンドボックスになります**。2つ目のアカウントを棚卸ししたい場合は、プロジェクトを別の場所にコピーして実行してください。
ただしコピーの際は**古いアカウントの token を絶対に持ち込まないでください**。持ち込むと `--all` が古いアカウントのログインをサイレントに使い続け、結局元のアカウントのレポートが出力されてしまいます。

| ファイル／ディレクトリ | 対応 | 理由 |
|---|---|---|
| `data/xbox_tokens.json` | **必ず削除** | 残しておくと、古いアカウントの refresh_token でサイレントにログインしてしまい、Device Code が表示されません |
| `library.db` | 削除推奨 | `--sync` は Collections／Orders のソースをクリアして丸ごと置き換えますが、`--import-manual` の項目や `sync_runs` の履歴は残ってしまいます |
| `data/raw/` | 削除推奨 | 古いアカウントの生レスポンス（個人情報を含む）。ファイル名にタイムスタンプが付くため上書きされることはありませんが、持ち込む必要はありません |
| `report*.html` | 削除推奨 | 古いアカウントのレポートで、gamertag／金額を含みます |
| `data/cache/catalog/` | **残してよい** | DisplayCatalog の商品データはアカウントに依存しないため、残しておくと同じ市場の PID が直接キャッシュにヒットし、照会時間を節約できます |
| `.venv/` | コピーしない | venv には絶対パスが含まれ、コピー後に壊れやすいです。新しいディレクトリで改めて `pip install -r requirements.txt` してください |

```powershell
# プロジェクトをコピー（アカウント関連ファイルと venv は除外。コピー先はクラウド同期フォルダの外を推奨）
robocopy .\my-xbox-library ..\xlib-account2 /E /XD .venv "data\raw" __pycache__ .pytest_cache /XF library.db "report*.html" "data\xbox_tokens.json" /NFL /NDL

cd ..\xlib-account2
python xlib.py --probe     # token がない → Device Code が表示される。2つ目のアカウントでサインインし、表示された gamertag が正しいか確認
python xlib.py --all
```

token を含めて丸ごとコピーしてしまった場合は、新しいディレクトリで `python xlib.py --logout` を実行後 `library.db` を削除すれば同じ効果が得られます。

---

## レポートの列

| 列 | 出所／ルール |
|---|---|
| 商品 | DisplayCatalog のタイトル（主言語 → その市場の言語 → en-US の順）。見つからない場合は注文のタイトルを使用。サブテキストは発売元／カテゴリ／Product ID（クリックでコピー） |
| 種類 | ゲーム／DLC／アプリ／サブスク／消耗品（Collections の `productKind`。DisplayCatalog の `ProductType` で補完） |
| プラットフォーム | `XboxConsoleGenCompatible`（One／Series X\|S）＋ `PlatformDependencies`（PC） |
| 市場 | `purchasedCountry` → 注文の市場 → アカウントのデフォルト市場。`?` は Collections に市場情報がないことを示します |
| 購入日 | 注文日。「同一注文」＝直接の注文はなく、近接する注文の履行時刻から推定。「開始日」＝再付与（⚠）で、商品の開始日を代わりに表示。「付与」＝付与日のみ判明している場合 |
| 支払額 | 注文明細の実支払額（税込）。無料／《商品》に含まれる／返金済み／—（注文なし） |
| 現在価格 | 照会時点でのその市場の価格。取り消し線は定価（セール中）。「販売終了／購入不可」＝購入可能または無料受け取り可能な availability がない場合 |
| 状態 | Active／Expired／Revoked。サブスクは期限日を表示 |
| ストア | その国のストアページ（`--verify-urls` 後、失効リンクは灰色表示）。市場の言語が主言語と異なる場合は主言語版へのリンクも表示 |
| ストア確認（バッジ） | Collections にも注文にもないが、xbox.com のストアページで所有と確認された商品：Xbox 360 時代に購入した XBLA のデジタル版で、購入日／金額なし |

---

## Xbox 360 時代の購入履歴について

検証（2026-09）の結果、Microsoft ストアの Collections API と Orders API は Xbox 360 時代の購入について**常に0件**を返します。アカウントデータは2021年（現行の商取引システムへの移行後）以降しか遡れません。
Web API で360時代の購入を**一覧取得**できる手段もなく、一覧できるのはサインインし直した Xbox One／Series 本体の「完全なライブラリ」とモバイル Xbox アプリの「マイ ライブラリ」だけです。

さらに厄介なことに、**2021年以降に現行ストアで購入した Xbox 360／初代 Xbox の後方互換タイトルも Collections には見えません**（DOA4、忍者外伝2、鉄拳6…など）。注文履歴だけが痕跡として残ります。
そこで本ツールは、成立した注文にはあるが Collections にない商品も所有リストに加えます（「注文のみ」タグ）。

**できること**：xbox.com ストアページの「所有しています」ボタンの裏にあるデータソース（`mp.microsoft.com` の認可トークン付き）は**360時代の XBLA デジタル権利を認識できます**。
そこで同期時に、TitleHub の「プレイ済み」360タイトル（後方互換版があるもの）＋注文のみ＋手動インポートの商品 ID を集め、1件ずつストアに所有状況を照会します。
所有済みのものは Xbox 360 タブの「メディアライブラリ」欄に「ストア確認」タグが付き、全商品一覧にも追加されます（購入日／金額なし）。ストアが「インストール＋所有するには購入」と返すものは「Game Pass」タグ（プレイはできるが購入していない）。「購入可能」と返るものは「未所有」タグ（プレイしたディスク版）です。
2008年から使っている古いアカウントで検証：プレイ済みの後方互換タイトル16本のうち、XBLA 5本（KOF2002UM、KOF98UM、NBC、VF5FS、Virtual-On OT）はすべて認識されました。別のアカウントでは、2021〜2025年に現行ストアで購入した後方互換タイトル16本もすべて認識されました。

**それでも一覧に出せないもの**：買ったが一度もプレイしておらず（TitleHub に記録なし）、注文もない360ゲーム、および後方互換版のない純粋な360タイトル（照会できる現行ストア ID がない）。
これらは本体／モバイルアプリのライブラリと照合のうえ、`--import-manual` で登録してください（列：`product_id, title, kind, market, acquired_at, note`。`kind` は game／dlc／app／subscription／consumable のいずれか。`market` と `acquired_at` は空欄可。ローカルの `docs/manual_import_example.csv` に具体例があります）。調査の詳細はローカルの `docs/DATA_SOURCE_PROBE.md` に記録しています（このリポジトリには含めていません — 実際のアカウントの gamertag／xuid が記載されているため）。

---

## プロジェクト構成

```
xlib.py             CLI エントリーポイント
config.py           パス、エンドポイント、市場 → 言語の対応表
i18n.py              --ui-lang のメッセージカタログ（locales/*.json）
locales/             en.json / zh-TW.json / zh-CN.json / ja.json
auth.py              Device Code OAuth → XBL → XSTS
library_sync.py      Collections / Orders / TitleHub → 正規化 → SQLite
catalog.py           DisplayCatalog を市場ごとに照会、ストア URL 生成、種類／プラットフォーム／価格のルール
database.py          SQLite スキーマ
html_generator.py    商品ごとのJSON → Jinja2
templates/report.html
tests/test_rules.py
docs/ACCOUNT_SYNC_DESIGN.md   認証チェーンと4つのエンドポイント（3つのソース＋ストア所有権検証）の詳細
docs/DATA_SOURCE_PROBE.md     データソース調査記録
```

`library.db`、`data/`（token、生レスポンス、キャッシュ）、`report*.html`（個人の購入記録を含む）、`docs/`（調査記録に実際のアカウントの gamertag／xuid を含む）は Git 管理対象外です。

同期時は3つのソースに加え、Xbox 360 関連商品ごとに xbox.com ストアページの所有権判定 API を1件ずつ呼び出します（1件あたり約0.3秒、通常20〜40件）。

---

## セキュリティ

- xbox.com のウェブサイト自体が使う公開サインインクライアント（Microsoft 純正）を利用し、権限は Xbox Live サインインのみです。パスワードは Microsoft 公式ページ以外では一切入力しません。
- トークンはローカルの `data/xbox_tokens.json` にのみ保存され、ログに出力されることもありません。[account.microsoft.com/privacy/app-access](https://account.microsoft.com/privacy/app-access) で取り消せます。

## License

MIT
