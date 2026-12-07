"""純函式規則測試: 市場→語系、商店網址、類型/平台判定、價格擷取、日期合併、bundle 推定
執行: python -m pytest -q tests/
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from catalog import (classify_kind, detect_platform, extract_price, extract_release_date, parse_product,
                     pick_localized, store_url)
from config import locale_for_market
from html_generator import _bundle_parent, _closest_line, _day
from library_sync import (default_market_from_items, is_date_suspect, normalize_collection_item,
                          normalize_order, normalize_title_360, parse_iso, resolve_market)


# ------------------------------------------------------------ 市場 / 語系
def test_locale_for_market():
    assert locale_for_market("TW") == "zh-TW"
    assert locale_for_market("tw") == "zh-TW"
    assert locale_for_market("JP") == "ja-JP"
    assert locale_for_market("XX") == "en-US"
    assert locale_for_market("") == "en-US"


def test_resolve_market_priority():
    assert resolve_market("JP", "TW", "US") == "JP"
    assert resolve_market(None, "TW", "US") == "TW"
    assert resolve_market(None, None, "US") == "US"
    assert resolve_market("", "", "") == "US"   # FALLBACK_MARKET


def test_default_market_mode_and_override():
    items = [{"purchasedCountry": "TW"}, {"purchasedCountry": "TW"}, {"purchasedCountry": "US"}, {"purchasedCountry": None}]
    assert default_market_from_items(items) == "TW"
    assert default_market_from_items(items, "jp") == "JP"
    assert default_market_from_items([]) == "US"


# ------------------------------------------------------------ 商店網址
def test_store_url_game_vs_app():
    assert store_url("9NKDM3XL3P86", "Game", "TW") == "https://www.xbox.com/zh-TW/games/store/x/9NKDM3XL3P86"
    assert store_url("9NKDM3XL3P86", "dlc", "JP") == "https://www.xbox.com/ja-JP/games/store/x/9NKDM3XL3P86"
    assert store_url("9P3395VX91NR", "Application", "TW") == "https://apps.microsoft.com/detail/9P3395VX91NR?hl=zh-TW&gl=TW"
    assert store_url("9P3395VX91NR", "app", "US") == "https://apps.microsoft.com/detail/9P3395VX91NR?hl=en-US&gl=US"
    # 指定 locale (主語系連結)
    assert store_url("X", "Game", "JP", "zh-TW") == "https://www.xbox.com/zh-TW/games/store/x/X"


# ------------------------------------------------------------ 類型 / 平台
def test_classify_kind():
    assert classify_kind("Game") == "game"
    assert classify_kind("Durable") == "dlc"
    assert classify_kind("Application") == "app"
    assert classify_kind("Pass") == "subscription"
    assert classify_kind(None, "PASS") == "subscription"
    assert classify_kind("UnmanagedConsumable") == "consumable"
    assert classify_kind(None, None) == "unknown"
    assert classify_kind("weird", "Game") == "game"


def _raw(gens=None, deps=None):
    return {
        "Properties": {"XboxConsoleGenCompatible": gens} if gens is not None else {},
        "DisplaySkuAvailabilities": [{"Sku": {"Properties": {"Packages": [{"PlatformDependencies": [{"PlatformName": d} for d in (deps or [])]}]}}}],
    }


def test_detect_platform():
    assert detect_platform(_raw(["ConsoleGen8", "ConsoleGen9"])) == "Xbox One / Series X|S"
    assert detect_platform(_raw(["ConsoleGen9"], ["Windows.Desktop"])) == "Xbox Series X|S + PC"
    assert detect_platform(_raw(None, ["Windows.Xbox"])) == "Xbox"
    assert detect_platform(_raw(None, ["Windows.Desktop"])) == "PC"
    assert detect_platform(_raw(None, [])) is None


# ------------------------------------------------------------ 價格
def _avail(actions, lp, msrp=None, cur="TWD", sku_type="full"):
    return {"Sku": {"SkuType": sku_type}, "Availabilities": [{"Actions": actions,
            "OrderManagementData": {"Price": {"ListPrice": lp, "MSRP": msrp if msrp is not None else lp, "CurrencyCode": cur}}}]}


def test_extract_price_prefers_retail_and_ignores_conditional_zero():
    raw = {"DisplaySkuAvailabilities": [
        _avail(["Details", "Fulfill", "Purchase"], 290, 290),
        _avail(["Details", "Purchase", "Curate"], 0, 0),          # 條件式 0 元，不能當售價
        _avail(["License", "Details"], 0, 0, "USD"),
        _avail(["Details", "License", "Fulfill"], 0, 0, "USD", "trial"),
    ]}
    assert extract_price(raw) == (290.0, 290.0, "TWD", True)


def test_extract_price_sale_takes_lowest_retail():
    raw = {"DisplaySkuAvailabilities": [_avail(["Fulfill", "Purchase"], 890, 890), _avail(["Fulfill", "Purchase"], 445, 890)]}
    assert extract_price(raw) == (445.0, 890.0, "TWD", True)


def test_extract_price_free_and_delisted():
    assert extract_price({"DisplaySkuAvailabilities": [_avail(["Details", "Fulfill"], 0)]}) == (0.0, 0.0, "TWD", True)
    assert extract_price({"DisplaySkuAvailabilities": [_avail(["License", "Details"], 0)]}) == (None, None, None, False)
    assert extract_price({"DisplaySkuAvailabilities": []}) == (None, None, None, False)


def test_extract_release_date_skips_placeholder():
    raw = {"MarketProperties": [{"OriginalReleaseDate": "9998-12-30T00:00:00Z"}],
           "DisplaySkuAvailabilities": [{"Availabilities": [{"Properties": {"OriginalReleaseDate": "2018-04-17T00:00:00Z"}},
                                                             {"Properties": {"OriginalReleaseDate": "2007-12-04T00:00:00Z"}}]}]}
    assert extract_release_date(raw) == "2007-12-04T00:00:00Z"
    assert extract_release_date({"MarketProperties": [{"OriginalReleaseDate": "2021-01-01T00:00:00Z"}]}) == "2021-01-01T00:00:00Z"
    assert extract_release_date({}) is None


# ------------------------------------------------------------ 語系
def test_pick_localized_priority_and_alias():
    raw = {"LocalizedProperties": [{"Language": "en-us", "ProductTitle": "EN"}, {"Language": "zh-hant", "ProductTitle": "繁中"}, {"Language": "ja-jp", "ProductTitle": "JA"}]}
    assert pick_localized(raw, ["zh-TW", "ja-JP", "en-US"])[0]["ProductTitle"] == "繁中"
    assert pick_localized(raw, ["ko-KR", "ja-JP"])[0]["ProductTitle"] == "JA"
    assert pick_localized(raw, ["ko-KR"])[0]["ProductTitle"] == "EN"   # 退而求其次: 第一個有標題者
    assert pick_localized({}, ["zh-TW"]) == ({}, None)


def test_parse_product_end_to_end():
    raw = {"ProductId": "9ABC", "ProductType": "Application",
           "LocalizedProperties": [{"Language": "en-us", "ProductTitle": "Debian", "ShortDescription": "d", "PublisherName": "P",
                                    "Images": [{"ImagePurpose": "Screenshot", "Uri": "//s"}, {"ImagePurpose": "Logo", "Uri": "//logo"}]}],
           "Properties": {"Category": "Developer tools"},
           "MarketProperties": [{"OriginalReleaseDate": "2020-01-01T00:00:00Z"}],
           "DisplaySkuAvailabilities": [_avail(["Fulfill", "Purchase"], 0)]}
    row = parse_product(raw, "TW", "zh-TW", "Application")
    assert row["kind"] == "app" and row["title"] == "Debian" and row["title_lang"] == "en-us"
    assert row["store_url"].startswith("https://apps.microsoft.com/detail/9ABC?hl=zh-TW")
    assert row["store_url_home"] is None      # 主語系 = 市場語系，不重複給
    assert row["image_url"] == "https://logo"
    assert row["price"] == 0 and row["is_purchasable"] == 1 and row["is_unresolved"] == 0


# ------------------------------------------------------------ 日期
def test_parse_iso_handles_7_digit_fraction_and_z():
    assert parse_iso("2026-09-14T15:53:13.1692775+00:00").year == 2026
    assert parse_iso("2026-08-30T13:52:00.8686312Z").tzinfo is not None
    assert parse_iso("2015-07-29T04:00:00+00:00").month == 7
    assert parse_iso("") is None and parse_iso("garbage") is None


def test_date_suspect():
    assert is_date_suspect("2026-09-14T16:32:10+00:00", "2015-07-29T04:00:00+00:00") is True
    assert is_date_suspect("2021-11-27T15:02:51+00:00", "2021-11-27T14:47:51+00:00") is False
    assert is_date_suspect(None, "2015-07-29T04:00:00+00:00") is False


def test_day_and_anonymous():
    assert len(_day("2021-11-27T15:02:51+00:00")) == 10
    assert len(_day("2021-11-27T15:02:51+00:00", anonymous=True)) == 7
    assert _day(None) is None


def test_closest_line_and_bundle_parent():
    lines = [{"placed_at": "2022-02-01T00:00:00+00:00", "t": "a"}, {"placed_at": "2023-02-01T00:00:00+00:00", "t": "b"}]
    assert _closest_line(lines, "2023-01-25T00:00:00+00:00")["t"] == "b"
    assert _closest_line([], "2023-01-25T00:00:00+00:00") is None
    timeline = [(parse_iso("2026-09-13T04:25:07+00:00"), {"title": "DOA6LR", "placed_at": "2026-09-13T04:24:50+00:00"})]
    assert _bundle_parent(timeline, "2026-09-13T04:27:00+00:00")["title"] == "DOA6LR"     # 2 分鐘內
    assert _bundle_parent(timeline, "2026-09-13T05:27:00+00:00") is None                  # 1 小時外
    assert _bundle_parent(timeline, None) is None


# ------------------------------------------------------------ 正規化
def test_normalize_collection_item():
    it = {"productId": "9X", "skuId": "0010", "acquiredDate": "2026-09-14T16:32:10+00:00", "startDate": "2015-07-29T04:00:00+00:00",
          "endDate": "9999-12-31T23:59:59+00:00", "status": "Active", "productKind": "Game", "purchasedCountry": None, "skuType": "Trial"}
    row = normalize_collection_item(it, "TW", {"9X": "JP"})
    assert row["market"] == "JP" and row["is_trial"] == 1 and row["date_suspect"] == 1 and row["source"] == "collections"
    assert normalize_collection_item({"productKind": "Game"}, "TW", {}) is None


def test_normalize_order_and_lines():
    o = {"orderId": "o1", "orderPlacedDate": None, "createdTime": "2021-04-14T00:00:00+00:00", "market": "tw", "currencyCode": "TWD",
         "totalAmount": 1170.0, "orderState": "Purchased", "clientContext": {"deviceType": "XboxOne"},
         "orderLineItems": [{"lineItemId": "l1", "productId": "C0SN83QXPL00", "title": "DOA5LR", "totalAmount": 1170.0, "billingState": "Charged"},
                            {"lineItemId": "l2", "productId": None}]}
    order, lines = normalize_order(o)
    assert order["placed_at"] == "2021-04-14T00:00:00+00:00" and order["market"] == "TW" and order["device_type"] == "XboxOne"
    assert len(lines) == 1 and lines[0]["currency"] == "TWD" and lines[0]["order_id"] == "o1"


def test_normalize_title_360():
    t = {"titleId": 1413679061, "modernTitleId": "272855377", "name": "NINJA GAIDEN II", "mediaItemType": "Xbox360Game",
         "devices": ["Xbox360", "XboxOne"], "titleHistory": {"lastTimePlayed": "2026-08-30T13:52:00Z"},
         "detail": {"availabilities": [{"ProductId": "BSCSRTX27ZH3"}], "publisherName": "Tecmo", "shortDescription": "s"}}
    row = normalize_title_360(t)
    assert row["title_id"] == "1413679061" and row["bc_product_id"] == "BSCSRTX27ZH3" and row["publisher"] == "Tecmo"
    assert normalize_title_360({"devices": ["XboxOne"]}) is None


def test_orders_only_items_dedup_and_status():
    from library_sync import orders_only_items
    lines = [
        {"product_id": "A", "order_state": "Purchased", "billing_state": "Refunded", "placed_at": "2021-11-16T00:00:00+00:00",
         "fulfilled_at": None, "order_market": "TW", "product_type": "Game", "title": "DOA1U", "sku_id": "0001"},
        {"product_id": "A", "order_state": "Purchased", "billing_state": "Charged", "placed_at": "2021-11-19T00:00:00+00:00",
         "fulfilled_at": "2021-11-19T00:01:00+00:00", "order_market": "TW", "product_type": "Game", "title": "DOA1U", "sku_id": "0001"},
        {"product_id": "B", "order_state": "CheckingOut", "billing_state": None, "placed_at": "2022-01-01T00:00:00+00:00",
         "fulfilled_at": None, "order_market": "JP", "product_type": "Game", "title": "cart", "sku_id": ""},
        {"product_id": "C", "order_state": "Refunded", "billing_state": "Refunded", "placed_at": "2022-02-01T00:00:00+00:00",
         "fulfilled_at": None, "order_market": None, "product_type": "Durable", "title": "refunded dlc", "sku_id": ""},
        {"product_id": "K", "order_state": "Purchased", "billing_state": "Charged", "placed_at": "2022-03-01T00:00:00+00:00",
         "fulfilled_at": None, "order_market": "TW", "product_type": "Game", "title": "known", "sku_id": ""},
    ]
    rows = {r["product_id"]: r for r in orders_only_items(lines, {"K"}, "US")}
    assert set(rows) == {"A", "C"}                        # 購物車 B 不算；K 已在 Collections
    assert rows["A"]["status"] == "Active" and rows["A"]["acquired_at"].startswith("2021-11-19")   # Charged 優先
    assert rows["A"]["source"] == "orders" and rows["A"]["product_kind"] == "Game" and rows["A"]["market"] == "TW"
    assert rows["C"]["status"] == "Revoked" and rows["C"]["product_kind"] == "Durable" and rows["C"]["market"] == "US"


# ------------------------------------------------------------ 商店授權 (Emerald productActions)
def _actions(product, sku):
    return {"productActions": [{"productId": "X", "productActions": [{"actionType": a} for a in product],
                                "skuActionsBySkuId": {"0001": [{"actionType": a} for a in sku]}}]}


def test_ownership_from_actions():
    from library_sync import ownership_from_actions
    owned, acts = ownership_from_actions(_actions(["Install", "RedeemACode"], ["Wishlist"]))
    assert owned is True and "Install" in acts
    owned, _ = ownership_from_actions(_actions(["RedeemACode"], ["Acquisition", "Cart", "Wishlist"]))
    assert owned is False
    owned, _ = ownership_from_actions(_actions(["Install", "BuyToOwn", "RedeemACode"], ["Cart", "Wishlist"]))   # Game Pass 可玩
    assert owned is False
    owned, _ = ownership_from_actions(_actions(["RedeemACode"], ["Wishlist"]))   # 下架: 判斷不了
    assert owned is None
    assert ownership_from_actions({}) == (None, [])


def test_store_owned_items_skips_known():
    from library_sync import store_owned_items
    t360 = [{"bc_product_id": "AAA", "name": "KOF2002UM"}, {"bc_product_id": None, "name": "disc"}]
    rows = store_owned_items(["AAA", "BBB", "CCC"], {"BBB"}, t360, "TW")
    assert [r["product_id"] for r in rows] == ["AAA", "CCC"]
    assert rows[0]["source"] == "store" and rows[0]["note"] == "KOF2002UM" and rows[0]["market"] == "TW"
    assert rows[0]["acquired_at"] == "" and rows[0]["product_kind"] == "Game"


# ------------------------------------------------------------ i18n (locales/*.json)
def test_locale_files_have_matching_keys():
    """四語系缺一個 key 都會在這裡爆炸，逼著改規則時同步四份檔案 (見 CLAUDE.md Phase 6)。"""
    import json
    from config import LOCALES_DIR, SUPPORTED_UI_LANGS

    key_sets = {}
    for lang in SUPPORTED_UI_LANGS:
        data = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
        assert isinstance(data, dict) and data, f"{lang}.json is empty"
        key_sets[lang] = set(data.keys())

    base_lang, base_keys = SUPPORTED_UI_LANGS[0], key_sets[SUPPORTED_UI_LANGS[0]]
    for lang in SUPPORTED_UI_LANGS[1:]:
        missing = base_keys - key_sets[lang]
        extra = key_sets[lang] - base_keys
        assert not missing, f"{lang}.json missing keys present in {base_lang}.json: {sorted(missing)}"
        assert not extra, f"{lang}.json has extra keys not in {base_lang}.json: {sorted(extra)}"


def test_i18n_t_formats_placeholders_and_falls_back():
    from i18n import set_ui_lang, t

    set_ui_lang("zh-TW")
    assert t("auth.no_gamertag") == "(無 gamertag)"
    assert "2" in t("sync.ownership_progress", i=2, total=10)
    set_ui_lang("xx-not-a-lang")   # 不支援的語言 -> 退回 en
    assert t("auth.no_gamertag") == "(no gamertag)"
    set_ui_lang("en")


# ------------------------------------------------------------ locale plumbing
def test_accept_language_follows_lang():
    from config import accept_language
    assert accept_language("en-US") == "en-US,en;q=0.9"
    assert accept_language("zh-TW") == "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7"
    assert accept_language("") .startswith("en-US")


def test_auth_header_uses_lang():
    from auth import XboxAuth
    assert XboxAuth.auth_header("u", "x")["Accept-Language"].startswith("en-US")
    assert XboxAuth.auth_header("u", "x", lang="ja-JP")["Accept-Language"].startswith("ja-JP")


def test_request_market_defaults_to_fallback():
    from config import FALLBACK_MARKET
    from library_sync import LibrarySync
    s = LibrarySync.__new__(LibrarySync)  # skip __init__ (no DB / network)
    s.market_override = None
    assert s.request_market() == FALLBACK_MARKET
    s.market_override = "tw"
    assert s.request_market() == "TW"
