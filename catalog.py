"""
My Xbox Library - DisplayCatalog 依 (market, locale) 批量反查 + 商店網址產生器 + 類型 / 平台判定

  python xlib.py --scrape [--force-scrape] [--verify-urls] [--lang zh-TW]
"""

import json
import logging
import time
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (CACHE_DIR, CATALOG_BATCH_SIZE, CATALOG_CACHE_TTL_DAYS, CATALOG_URL, DEFAULT_LANG,
                    FALLBACK_MARKET, HTTP_HEADERS, accept_language, locale_for_market)
from database import Database
from i18n import t

logger = logging.getLogger("catalog")
_KIND_MAP = {
    "game": "game", "durable": "dlc", "application": "app", "pass": "subscription",
    "consumable": "consumable", "unmanagedconsumable": "consumable",
}
IMAGE_PRIORITY = ["BoxArt", "Poster", "TitledHeroArt", "SuperHeroArt", "BrandedKeyArt", "Logo", "Tile", "Screenshot"]


def build_session() -> requests.Session:
    """帶重試/退避的 Session: 429 / 5xx 自動退避 1,2,4,8,16 秒"""
    s = requests.Session()
    retry = Retry(total=5, connect=3, read=3, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=frozenset({"GET", "POST", "HEAD"}), respect_retry_after_header=True,
                  raise_on_status=False)
    adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=8)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update(HTTP_HEADERS)
    return s


# ============================================================ 純函式 (可測試)
def classify_kind(product_kind: Optional[str], product_type: Optional[str] = None) -> str:
    """Collections productKind 優先，DisplayCatalog ProductType 補漏"""
    for v in (product_kind, product_type):
        k = _KIND_MAP.get((v or "").strip().lower())
        if k:
            return k
    return "unknown"


def store_url(pid: str, kind_or_type: Optional[str], market: str, locale: Optional[str] = None) -> str:
    """遊戲 / DLC / 消耗品 / 訂閱 -> xbox.com；Windows App -> apps.microsoft.com (xbox.com 對 App 一律 404)"""
    market = (market or FALLBACK_MARKET).upper()
    locale = locale or locale_for_market(market)
    v = (kind_or_type or "").strip().lower()
    if v in ("app", "application"):
        return f"https://apps.microsoft.com/detail/{pid}?hl={locale}&gl={market}"
    return f"https://www.xbox.com/{locale}/games/store/x/{pid}"


def pick_localized(raw: Dict[str, Any], prefer: Iterable[str]) -> Tuple[Dict[str, Any], Optional[str]]:
    """依語系優先序挑 LocalizedProperties；回傳 (lp, 語言)。zh-TW 與 zh-Hant 視為相同。"""
    lps = raw.get("LocalizedProperties") or []
    if not lps:
        return {}, None
    alias = {"zh-tw": {"zh-tw", "zh-hant", "zh-hant-tw"}, "zh-hk": {"zh-hk", "zh-hant-hk", "zh-hant"},
             "zh-cn": {"zh-cn", "zh-hans", "zh-hans-cn"}}
    for want in prefer:
        w = (want or "").lower()
        if not w:
            continue
        accept = alias.get(w, {w}) | {w}
        for lp in lps:
            if (lp.get("Language") or "").lower() in accept:
                return lp, lp.get("Language")
    # 退而求其次: 任何有標題者
    for lp in lps:
        if lp.get("ProductTitle"):
            return lp, lp.get("Language")
    return lps[0], lps[0].get("Language")


def extract_price(raw: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[str], bool]:
    """回傳 (list_price, msrp, currency, is_obtainable)。
    規則 (實測 DisplayCatalog 的怪癖):
      - 略過 SkuType=trial 的 SKU。
      - 真正的零售 availability 是 Actions 同時含 Purchase 與 Fulfill 者；只有 Purchase 沒有 Fulfill 的 0 元項目是
        條件式 (升級 / 會員) 價格，不能當售價。多個零售 availability 取最低 (特價)。
      - 沒有零售 availability 時: 有正價的 Purchase 取最低；全是 0 元 Purchase 視為免費；
        再不然 Fulfill / Redeem 且 0 元 = 免費領取 (可取得)；只剩 License 的視為不可取得 (已下架)。
    """
    cands = []
    for sku in raw.get("DisplaySkuAvailabilities") or []:
        if ((sku.get("Sku") or {}).get("SkuType") or "").lower() == "trial":
            continue
        for avail in sku.get("Availabilities") or []:
            actions = set(avail.get("Actions") or [])
            price = ((avail.get("OrderManagementData") or {}).get("Price") or {})
            if price.get("ListPrice") is None:
                continue
            lp = float(price["ListPrice"])
            msrp = float(price["MSRP"]) if price.get("MSRP") is not None else lp
            cands.append((lp, msrp, price.get("CurrencyCode"), actions))
    if not cands:
        return None, None, None, False
    retail = [c for c in cands if {"Purchase", "Fulfill"} <= c[3]]
    if retail:
        best = min(retail, key=lambda c: c[0])
        return best[0], best[1], best[2], True
    pos = [c for c in cands if "Purchase" in c[3] and c[0] > 0]
    if pos:
        best = min(pos, key=lambda c: c[0])
        return best[0], best[1], best[2], True
    zero = [c for c in cands if "Purchase" in c[3]]
    if zero:
        return 0.0, 0.0, zero[0][2], True
    free = [c for c in cands if c[0] == 0 and (c[3] & {"Fulfill", "Redeem"})]   # 只有 License 沒有 Fulfill = 不可取得
    if free:
        return 0.0, 0.0, free[0][2], True
    return None, None, None, False


def extract_release_date(raw: Dict[str, Any]) -> Optional[str]:
    """MarketProperties.OriginalReleaseDate 常是 9998-12-30 佔位值，改取 availability 的 OriginalReleaseDate"""
    def ok(d):
        return d and d[:4].isdigit() and int(d[:4]) < 9000
    mprops = (raw.get("MarketProperties") or [{}])[0] or {}
    d = mprops.get("OriginalReleaseDate")
    if ok(d):
        return d
    dates = []
    for sku in raw.get("DisplaySkuAvailabilities") or []:
        for avail in sku.get("Availabilities") or []:
            ad = (avail.get("Properties") or {}).get("OriginalReleaseDate")
            if ok(ad):
                dates.append(ad)
    return min(dates) if dates else None


def detect_platform(raw: Dict[str, Any]) -> Optional[str]:
    """XboxConsoleGenCompatible 為主，Packages[].PlatformDependencies 為輔"""
    props = raw.get("Properties") or {}
    gens = set(props.get("XboxConsoleGenCompatible") or [])
    deps = set()
    for sku in raw.get("DisplaySkuAvailabilities") or []:
        for pk in ((sku.get("Sku") or {}).get("Properties") or {}).get("Packages") or []:
            for d in pk.get("PlatformDependencies") or []:
                if d.get("PlatformName"):
                    deps.add(d["PlatformName"])
    parts: List[str] = []
    if {"ConsoleGen8", "ConsoleGen9"} <= gens:
        parts.append("Xbox One / Series X|S")
    elif "ConsoleGen9" in gens:
        parts.append("Xbox Series X|S")
    elif "ConsoleGen8" in gens:
        parts.append("Xbox One")
    elif "Windows.Xbox" in deps:
        parts.append("Xbox")
    if "Windows.Desktop" in deps or "Windows.Universal" in deps:
        parts.append("PC")
    return " + ".join(parts) if parts else None


def pick_image(lp: Dict[str, Any]) -> Optional[str]:
    imgs = lp.get("Images") or []
    by_purpose = {}
    for im in imgs:
        by_purpose.setdefault(im.get("ImagePurpose"), im.get("Uri"))
    for p in IMAGE_PRIORITY:
        uri = by_purpose.get(p)
        if uri:
            return "https:" + uri if uri.startswith("//") else uri
    return None


def parse_product(raw: Dict[str, Any], market: str, lang: str = DEFAULT_LANG,
                  product_kind: Optional[str] = None) -> Dict[str, Any]:
    """DisplayCatalog 單筆 -> products 資料列"""
    locale = locale_for_market(market)
    lp, lang_hit = pick_localized(raw, [lang, locale, "en-US"])
    lp_market, _ = pick_localized(raw, [locale, "en-US"])
    ptype = raw.get("ProductType")
    price, msrp, cur, purchasable = extract_price(raw)
    props = raw.get("Properties") or {}
    kind = classify_kind(product_kind, ptype)
    pid = raw.get("ProductId")
    return {
        "product_id": pid,
        "market": market,
        "locale": locale,
        "title": (lp.get("ProductTitle") or "").strip() or None,
        "title_lang": lang_hit,
        "title_market": (lp_market.get("ProductTitle") or "").strip() or None,
        "short_desc": (lp.get("ShortDescription") or lp.get("ProductDescription") or "")[:600] or None,
        "product_type": ptype,
        "kind": kind,
        "platform": detect_platform(raw),
        "category": props.get("Category") or ((props.get("Categories") or [None])[0]),
        "publisher": lp.get("PublisherName"),
        "developer": lp.get("DeveloperName"),
        "release_date": extract_release_date(raw),
        "price": price, "msrp": msrp, "currency": cur,
        "is_purchasable": 1 if purchasable else 0,
        "is_unresolved": 0,
        "store_url": store_url(pid, ptype or kind, market, locale),
        "store_url_home": store_url(pid, ptype or kind, market, lang) if lang.lower() != locale.lower() else None,
        "url_status": None,
        "image_url": pick_image(lp),
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def unresolved_product(pid: str, market: str, lang: str, product_kind: Optional[str],
                       fallback_title: Optional[str]) -> Dict[str, Any]:
    locale = locale_for_market(market)
    kind = classify_kind(product_kind)
    return {
        "product_id": pid, "market": market, "locale": locale,
        "title": fallback_title or None, "title_lang": None, "title_market": None, "short_desc": None,
        "product_type": None, "kind": kind, "platform": None, "category": None,
        "publisher": None, "developer": None, "release_date": None,
        "price": None, "msrp": None, "currency": None, "is_purchasable": 0, "is_unresolved": 1,
        "store_url": store_url(pid, kind, market, locale),
        "store_url_home": store_url(pid, kind, market, lang) if lang.lower() != locale.lower() else None,
        "url_status": None, "image_url": None,
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


# ============================================================ 抓取器
class CatalogScraper:
    def __init__(self, lang: str = DEFAULT_LANG, force: bool = False):
        self.lang = lang
        self.force = force
        self.session = build_session()
        self.session.headers["Accept-Language"] = accept_language(lang)
        self.db = Database()

    # ------------------------------------------------------ 快取
    def _cache_path(self, market: str, pid: str):
        d = CACHE_DIR / market.upper()
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{pid}.json"

    def _read_cache(self, market: str, pid: str, langs: List[str]) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """回傳 (快取有效, product)。product 為 None 且有效 = 上次也查不到 (negative cache)"""
        p = self._cache_path(market, pid)
        if self.force or not p.exists():
            return False, None
        try:
            j = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return False, None
        fetched = j.get("_fetched_at")
        if not fetched or datetime.fromisoformat(fetched) < datetime.now() - timedelta(days=CATALOG_CACHE_TTL_DAYS):
            return False, None
        if not set(l.lower() for l in langs) <= set(l.lower() for l in j.get("_langs", [])):
            return False, None
        return True, j.get("product")

    def _write_cache(self, market: str, pid: str, langs: List[str], product: Optional[Dict[str, Any]]):
        self._cache_path(market, pid).write_text(
            json.dumps({"_fetched_at": datetime.now().isoformat(timespec="seconds"), "_langs": langs, "product": product},
                       ensure_ascii=False), encoding="utf-8")

    # ------------------------------------------------------ 查詢
    def _langs_for(self, market: str) -> List[str]:
        loc = locale_for_market(market)
        langs = [self.lang]
        for l in (loc, "en-US"):
            if l.lower() not in [x.lower() for x in langs]:
                langs.append(l)
        return langs

    def fetch(self, pairs: List[Tuple[str, str]]) -> Dict[Tuple[str, str], Optional[Dict[str, Any]]]:
        """(pid, market) -> 原始 Product (None = 查不到)；依市場分組、每批 20 筆、7 天快取"""
        out: Dict[Tuple[str, str], Optional[Dict[str, Any]]] = {}
        by_market: Dict[str, List[str]] = {}
        for pid, mk in dict.fromkeys(pairs):
            by_market.setdefault(mk.upper(), []).append(pid)
        for market, pids in by_market.items():
            langs = self._langs_for(market)
            todo = []
            for pid in pids:
                valid, cached = self._read_cache(market, pid, langs)
                if valid:
                    out[(pid, market)] = cached
                else:
                    todo.append(pid)
            logger.info(t("catalog.query_summary", market=market, langs=','.join(langs), count=len(pids),
                           hit=len(pids) - len(todo), todo=len(todo)))
            for i in range(0, len(todo), CATALOG_BATCH_SIZE):
                batch = todo[i:i + CATALOG_BATCH_SIZE]
                got = self._query(batch, market, langs)
                for pid in batch:
                    out[(pid, market)] = got.get(pid)
                    self._write_cache(market, pid, langs, got.get(pid))
                time.sleep(0.2)
        return out

    def _query(self, pids: List[str], market: str, langs: List[str]) -> Dict[str, Dict[str, Any]]:
        params = {"bigIds": ",".join(pids), "market": market, "languages": ",".join(langs),
                  "MS-CV": f"{uuid.uuid4().hex.upper()}.0"}
        got: Dict[str, Dict[str, Any]] = {}
        try:
            r = self.session.get(CATALOG_URL, params=params, timeout=30)
            if r.status_code == 200:
                for p in r.json().get("Products", []):
                    if p.get("ProductId"):
                        got[p["ProductId"]] = p
            else:
                logger.warning(t("catalog.http_error", status=r.status_code, market=market, count=len(pids), body=r.text[:200]))
        except requests.RequestException as e:
            logger.warning(t("catalog.connection_error", market=market, error=e))
        # 整批沒回的 PID 再單筆試一次 (批次中一個壞 ID 有時會拖累整批)
        missing = [p for p in pids if p not in got]
        if missing and len(pids) > 1 and len(missing) == len(pids):
            for pid in missing:
                got.update(self._query([pid], market, langs))
                time.sleep(0.2)
        return got

    def fetch_with_fallback_markets(self, pid: str, market: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """該市場查不到時改試 US / NEUTRAL (訂閱類 CFQ7 商品常只在部分市場有目錄)"""
        for mk in (market, "US"):
            langs = self._langs_for(mk)
            got = self._query([pid], mk, langs)
            if got.get(pid):
                return got[pid], mk
            time.sleep(0.2)
        return None, market

    # ------------------------------------------------------ 主流程
    def scrape(self, verify_urls: bool = False) -> Dict[str, int]:
        items = self.db.get_library_items()
        kind_by_pid: Dict[str, str] = {}
        for it in items:
            kind_by_pid.setdefault(it["product_id"], it.get("product_kind"))
        pairs = self.db.get_library_markets()
        # Xbox 360 BC 商店 PID 也查 (用帳號預設市場)
        last = self.db.last_sync_run() or {}
        default_market = (last.get("default_market") or FALLBACK_MARKET).upper()
        t360_pids = [t["bc_product_id"] for t in self.db.get_titles_360() if t.get("bc_product_id")]
        existing = {p for p, _ in pairs}
        for pid in t360_pids:
            if pid not in existing:
                pairs.append((pid, default_market))
                kind_by_pid.setdefault(pid, "Game")
        logger.info(t("catalog.need_lookup", count=len(pairs), bc=len([p for p in t360_pids if p not in existing])))

        raw = self.fetch(pairs)
        order_titles = self.db.get_order_titles()
        # 重查不清掉上次 --verify-urls 的結果 (網址沒變就沿用)
        prev = self.db.get_products()
        rows: List[Dict[str, Any]] = []
        n_hit = n_fallback = n_unres = 0
        for pid, market in pairs:
            product = raw.get((pid, market))
            if product is None:
                product, used_market = self.fetch_with_fallback_markets(pid, market)
                if product:
                    n_fallback += 1
                    logger.info(t("catalog.fallback_market", market=used_market, pid=pid))
            if product:
                n_hit += 1
                row = parse_product(product, market, self.lang, kind_by_pid.get(pid))
            else:
                n_unres += 1
                title = order_titles.get(pid)
                logger.warning(t("catalog.not_found", pid=pid, market=market, kind=kind_by_pid.get(pid), title=repr(title)))
                row = unresolved_product(pid, market, self.lang, kind_by_pid.get(pid), title)
            old = prev.get((pid, market))
            if old and old.get("store_url") == row["store_url"]:
                row["url_status"] = old.get("url_status")
            rows.append(row)
        self.db.upsert_products(rows)
        self.db.update_last_run(n_catalog_hit=n_hit)
        logger.info(t("catalog.done", hit=n_hit, total=len(pairs), fallback=n_fallback, unresolved=n_unres))
        stats = {"pairs": len(pairs), "hit": n_hit, "fallback": n_fallback, "unresolved": n_unres}
        if verify_urls:
            stats["url_404"] = self.verify_urls()
        return stats

    def verify_urls(self) -> int:
        """對每個商店網址做一次 GET (不下載內容)，記錄 HTTP 狀態；約 1 秒/筆"""
        prods = list(self.db.get_products().values())
        bad = 0
        logger.info(t("catalog.verify_start", count=len(prods)))
        for i, p in enumerate(prods, 1):
            url = p.get("store_url")
            if not url:
                continue
            try:
                r = self.session.get(url, timeout=20, allow_redirects=True, stream=True)
                status = r.status_code
                r.close()
            except requests.RequestException:
                status = 0
            if status != 200:
                bad += 1
            self.db.set_url_status(p["product_id"], p["market"], status)
            if i % 50 == 0:
                self.db.commit()
                logger.info(t("catalog.verify_progress", done=i, total=len(prods), bad=bad))
            time.sleep(0.25)
        self.db.commit()
        logger.info(t("catalog.verify_done", bad=bad))
        return bad
