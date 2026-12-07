"""
My Xbox Library - 三個來源同步 (Collections / Orders / TitleHub) → 正規化 → SQLite

  python xlib.py --probe     # 逐段健檢，只存原始回應，不寫 DB
  python xlib.py --sync      # 登入 + 同步三個來源
"""

import csv
import json
import logging
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from auth import XboxAuth, XboxAuthError
from config import (DEFAULT_LANG, COLLECTIONS_URL, DATE_SUSPECT_DAYS, EMERALD_ACTIONS_URL, FALLBACK_MARKET, ORDERS_URL,
                    RAW_DIR, TITLEHUB_URL, locale_for_market)
from database import Database
from i18n import t

logger = logging.getLogger("library_sync")

KIND_BY_PRODUCT_KIND = {
    "game": "game", "durable": "dlc", "application": "app", "pass": "subscription",
    "consumable": "consumable", "unmanagedconsumable": "consumable",
}


# ============================================================ 純函式 (可測試)
def parse_iso(s: Optional[str]) -> Optional[datetime]:
    """'2026-09-14T15:53:13.1692775+00:00' / '...Z' -> aware datetime；解析失敗回 None"""
    if not s:
        return None
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    # Python fromisoformat 只吃 6 位以下的小數秒
    if "." in s:
        head, tail = s.split(".", 1)
        frac = ""
        tz = ""
        for i, ch in enumerate(tail):
            if ch.isdigit():
                frac += ch
            else:
                tz = tail[i:]
                break
        s = f"{head}.{frac[:6].ljust(6, '0')}{tz}"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def is_date_suspect(acquired: Optional[str], start: Optional[str], threshold_days: int = DATE_SUSPECT_DAYS) -> bool:
    """acquiredDate 比 startDate 晚超過門檻 -> 重新授權 (regrant)，acquiredDate 不代表購買日"""
    a, b = parse_iso(acquired), parse_iso(start)
    if not a or not b:
        return False
    return (a - b).days > threshold_days


def resolve_market(purchased_country: Optional[str], order_market: Optional[str], default_market: str) -> str:
    for cand in (purchased_country, order_market, default_market, FALLBACK_MARKET):
        if cand and str(cand).strip():
            return str(cand).strip().upper()
    return FALLBACK_MARKET


def default_market_from_items(items: List[Dict[str, Any]], override: Optional[str] = None) -> str:
    """帳號預設市場 = purchasedCountry 眾數；--market 覆寫"""
    if override:
        return override.upper()
    c = Counter((i.get("purchasedCountry") or "").upper() for i in items)
    c.pop("", None)
    return c.most_common(1)[0][0] if c else FALLBACK_MARKET


def normalize_collection_item(it: Dict[str, Any], default_market: str,
                              order_markets: Dict[str, str]) -> Optional[Dict[str, Any]]:
    pid = it.get("productId") or it.get("ProductId")
    if not pid:
        return None
    acquired = it.get("acquiredDate") or ""
    start = it.get("startDate")
    return {
        "product_id": pid,
        "sku_id": it.get("skuId") or "",
        "acquired_at": acquired,
        "start_date": start,
        "end_date": it.get("endDate"),
        "status": it.get("status") or "Active",
        "product_kind": it.get("productKind"),
        "purchased_country": it.get("purchasedCountry") or None,
        "market": resolve_market(it.get("purchasedCountry"), order_markets.get(pid), default_market),
        "is_trial": 1 if (it.get("isTrial") or (it.get("skuType") == "Trial")) else 0,
        "source": "collections",
        "date_suspect": 1 if is_date_suspect(acquired, start) else 0,
        "note": None,
    }


def normalize_order(o: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    oid = o.get("orderId")
    order = {
        "order_id": oid,
        "placed_at": o.get("orderPlacedDate") or o.get("createdTime"),
        "market": (o.get("market") or "").upper() or None,
        "currency": o.get("currencyCode"),
        "language": o.get("language"),
        "total_amount": o.get("totalAmount"),
        "total_tax": o.get("totalTaxAmount"),
        "order_state": o.get("orderState"),
        "device_type": (o.get("clientContext") or {}).get("deviceType"),
    }
    lines = []
    for li in o.get("orderLineItems") or []:
        lines.append({
            "line_item_id": li.get("lineItemId") or f"{oid}:{li.get('productId')}:{li.get('skuId')}",
            "order_id": oid,
            "product_id": li.get("productId"),
            "sku_id": li.get("skuId"),
            "availability_id": li.get("availabilityId"),
            "title": li.get("title"),
            "description": li.get("description"),
            "product_type": li.get("productType"),
            "list_price": li.get("listPrice"),
            "retail_price": li.get("retailPrice"),
            "total_amount": li.get("totalAmount"),
            "currency": li.get("currencyCode") or o.get("currencyCode"),
            "quantity": li.get("quantity"),
            "billing_state": li.get("billingState"),
            "fulfillment_state": li.get("fulfillmentState"),
            "fulfilled_at": li.get("fulfillmentDate"),
        })
    return order, [l for l in lines if l["product_id"]]


def normalize_title_360(t: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    devices = t.get("devices") or []
    if "Xbox360" not in devices:
        return None
    detail = t.get("detail") or {}
    pids = sorted({a.get("ProductId") for a in (detail.get("availabilities") or []) if a.get("ProductId")})
    img = t.get("displayImage")
    return {
        "title_id": str(t.get("titleId")),
        "modern_title_id": t.get("modernTitleId"),
        "name": t.get("name") or "",
        "media_item_type": t.get("mediaItemType"),
        "devices": json.dumps(devices),
        "bc_product_id": pids[0] if pids else None,
        "last_played_at": (t.get("titleHistory") or {}).get("lastTimePlayed"),
        "publisher": detail.get("publisherName"),
        "developer": detail.get("developerName"),
        "release_date": detail.get("releaseDate"),
        "description": detail.get("shortDescription") or detail.get("description"),
        "image_url": img,
    }


REAL_ORDER_STATES = {"Purchased", "Refunded"}
_KIND_BY_ORDER_TYPE = {"game": "Game", "durable": "Durable", "application": "Application", "pass": "Pass",
                       "consumable": "Consumable", "unmanagedconsumable": "UnmanagedConsumable"}


def orders_only_items(lines: List[Dict[str, Any]], known_pids: set, default_market: str) -> List[Dict[str, Any]]:
    """成交訂單 (Purchased / Refunded 且 Charged / Refunded) 裡、Collections 沒有的 PID -> library_items (source='orders')。
    實測: Xbox 360 / 初代 Xbox 向下相容標題即使在現代商店購買，授權走舊系統，Collections 一律看不到 (本帳號 17 筆)。
    同一 PID 多條 (退款後重買) 取 Charged 優先、時間最新者。
    lines 需含 order_state / placed_at / order_market (database.get_order_lines 的格式)。"""
    best: Dict[str, Dict[str, Any]] = {}
    for l in lines:
        pid = l.get("product_id")
        if not pid or pid in known_pids:
            continue
        if (l.get("order_state") or "") not in REAL_ORDER_STATES or (l.get("billing_state") or "") not in ("Charged", "Refunded"):
            continue
        charged = l.get("billing_state") == "Charged"
        key = (1 if charged else 0, l.get("fulfilled_at") or l.get("placed_at") or "")
        cur = best.get(pid)
        if cur is None or key > cur["_key"]:
            best[pid] = {"_key": key, "line": l}
    rows = []
    for pid, b in best.items():
        l = b["line"]
        market = resolve_market(l.get("order_market"), None, default_market)
        rows.append({
            "product_id": pid, "sku_id": l.get("sku_id") or "",
            "acquired_at": l.get("fulfilled_at") or l.get("placed_at") or "",
            "start_date": l.get("placed_at"), "end_date": None,
            "status": "Active" if l.get("billing_state") == "Charged" else "Revoked",
            "product_kind": _KIND_BY_ORDER_TYPE.get((l.get("product_type") or "").lower(), l.get("product_type") or "Game"),
            "purchased_country": l.get("order_market"), "market": market,
            "is_trial": 0, "source": "orders", "date_suspect": 0, "note": l.get("title"),
        })
    return rows


def ownership_from_actions(payload: Dict[str, Any]) -> Tuple[Optional[bool], List[str]]:
    """Emerald productActions 回應 -> (已擁有?, 所有 actionType)。
    規則 (以 xbox.com 商店頁「您擁有此」按鈕實測): 商品層 action 含 Install 且**沒有 BuyToOwn** = 已擁有；
    Install + BuyToOwn (+ Cart) = Game Pass 可玩但未擁有 (實測: 有 GP 的帳號對 Blinx / Conker / 王牌飛行員)；
    sku 層有 Acquisition / Cart = 可購買 (未擁有)；兩者皆無 (下架 NotSoldSeparately / 只剩 Wishlist) = None 判斷不了。
    注意: 必須用 mp.microsoft.com 的 XSTS 查，xboxlive.com 的會靜默回未登入結果 (全部 Acquisition)。"""
    entries = payload.get("productActions") or []
    if not entries:
        return None, []
    e = entries[0]
    product_actions = [a.get("actionType") for a in (e.get("productActions") or []) if a.get("actionType")]
    sku_actions = [a.get("actionType") for acts in (e.get("skuActionsBySkuId") or {}).values()
                   for a in (acts or []) if a.get("actionType")]
    all_actions = product_actions + sorted(set(sku_actions))
    if "BuyToOwn" in product_actions:
        return False, all_actions
    if "Install" in product_actions:
        return True, all_actions
    if any(a in ("Acquisition", "Cart") for a in sku_actions):
        return False, all_actions
    return None, all_actions


def store_owned_items(owned_pids: List[str], known_pids: set, titles_360: List[Dict[str, Any]],
                      default_market: str) -> List[Dict[str, Any]]:
    """商店授權驗證為已擁有、但 Collections / Orders / manual 都沒有的 PID -> library_items (source='store')。
    典型: Xbox 360 時代購買的 XBLA 數位版 (2021 前，無訂單)。沒有購買日期與金額，標題暫取 TitleHub 名稱。"""
    name_by_pid = {t["bc_product_id"]: t["name"] for t in titles_360 if t.get("bc_product_id")}
    rows = []
    for pid in owned_pids:
        if pid in known_pids:
            continue
        rows.append({
            "product_id": pid, "sku_id": "", "acquired_at": "",
            "start_date": None, "end_date": None, "status": "Active", "product_kind": "Game",
            "purchased_country": None, "market": default_market,
            "is_trial": 0, "source": "store", "date_suspect": 0, "note": name_by_pid.get(pid),
        })
    return rows


# ============================================================ 同步器
class LibrarySync:
    def __init__(self, market_override: Optional[str] = None, allow_interactive: bool = True,
                 lang: str = DEFAULT_LANG):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        self.auth = XboxAuth(self.session)
        self.db = Database()
        self.market_override = market_override
        self.allow_interactive = allow_interactive
        self.lang = lang
        self._stamp = datetime.now().strftime("%Y-%m-%d")

    def _dump_raw(self, name: str, data: Any):
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        path = RAW_DIR / f"{name}_{self._stamp}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        logger.info(t("sync.raw_saved", path=path.relative_to(RAW_DIR.parent.parent), size=f"{path.stat().st_size:,}"))

    # ------------------------------------------------------ [A] Collections
    def request_market(self) -> str:
        """Market for requests made before the account market is known: --market, else FALLBACK_MARKET"""
        return (self.market_override or FALLBACK_MARKET).upper()

    def fetch_collections(self, ctx: Dict[str, Any], market: Optional[str] = None) -> List[Dict[str, Any]]:
        market = market or self.request_market()
        headers = self.auth.auth_header(ctx["uhs"], ctx["xsts_store"], lang=self.lang)
        headers["Content-Type"] = "application/json"
        body: Dict[str, Any] = {
            "maxPageSize": 100,
            "excludeDuplicates": True,
            "market": market,
            "validityType": "All",
            # localTicketReference 必填 (任意字串)
            "beneficiaries": [{"identityType": "xuid", "identityValue": ctx["xuid"], "localTicketReference": "xlib"}],
        }
        items: List[Dict[str, Any]] = []
        token, page = None, 0
        while True:
            page += 1
            if token:
                body["continuationToken"] = token
            r = self.session.post(COLLECTIONS_URL, json=body, headers=headers, timeout=30)
            if r.status_code != 200:
                raise XboxAuthError(t("sync.collections_failed", status=r.status_code, body=r.text[:400]))
            j = r.json()
            got = j.get("items") or []
            items.extend(got)
            token = j.get("continuationToken")
            logger.info(t("sync.collections_page", page=page, count=len(got), total=len(items)))
            if not token or not got:
                break
        return items

    # ------------------------------------------------------ [B] Orders
    def fetch_orders(self, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
        """注意: 不能帶 market / language 參數 (會 400)；用 @nextLink 分頁"""
        headers = self.auth.auth_header(ctx["uhs"], ctx["xsts_store"], lang=self.lang)
        orders: List[Dict[str, Any]] = []
        url: Optional[str] = ORDERS_URL
        page = 0
        while url and page < 500:
            page += 1
            r = self.session.get(url, headers=headers, timeout=30)
            if r.status_code != 200:
                raise XboxAuthError(t("sync.orders_failed", status=r.status_code, body=r.text[:400]))
            j = r.json()
            got = j.get("items") or []
            orders.extend(got)
            url = j.get("@nextLink")
            if page % 5 == 0 or not url:
                logger.info(t("sync.orders_page", page=page, total=len(orders)))
        return orders

    # ------------------------------------------------------ [C] TitleHub
    def fetch_titlehub(self, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
        headers = self.auth.auth_header(ctx["uhs"], ctx["xsts_live"], lang=self.lang)
        r = self.session.get(TITLEHUB_URL.format(xuid=ctx["xuid"]), params={"maxItems": 5000},
                             headers=headers, timeout=60)
        if r.status_code != 200:
            raise XboxAuthError(t("sync.titlehub_failed", status=r.status_code, body=r.text[:400]))
        titles = r.json().get("titles") or []
        logger.info(t("sync.titlehub_done", count=len(titles)))
        return titles

    # ------------------------------------------------------ [D] Emerald 商店授權
    def fetch_product_actions(self, ctx: Dict[str, Any], pid: str, locale: Optional[str] = None) -> Dict[str, Any]:
        """xbox.com 商店頁的擁有判定；一次只能查一個 PID (批次 / POST 都 404)。要用 xsts_store。"""
        locale = locale or locale_for_market(self.request_market())
        headers = self.auth.auth_header(ctx["uhs"], ctx["xsts_store"], lang=self.lang)
        headers["x-ms-api-version"] = "1.0"
        r = self.session.get(EMERALD_ACTIONS_URL.format(pid=pid), params={"locale": locale}, headers=headers, timeout=20)
        if r.status_code == 404:
            return {}
        if r.status_code != 200:
            raise XboxAuthError(t("sync.product_actions_failed", pid=pid, status=r.status_code, body=r.text[:200]))
        return r.json()

    def verify_ownership(self, ctx: Dict[str, Any], pids: List[str],
                         locale: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = []
        for i, pid in enumerate(pids, 1):
            try:
                payload = self.fetch_product_actions(ctx, pid, locale)
            except (XboxAuthError, requests.RequestException) as e:
                logger.warning(t("sync.ownership_error", pid=pid, error=e))
                continue
            owned, actions = ownership_from_actions(payload)
            rows.append({"product_id": pid, "owned": None if owned is None else int(owned), "actions": json.dumps(actions)})
            if i % 10 == 0 or i == len(pids):
                logger.info(t("sync.ownership_progress", i=i, total=len(pids)))
        return rows

    def sync_ownership(self, ctx: Dict[str, Any], default_market: str) -> Dict[str, int]:
        """對「已知候選 PID」逐一問 xbox.com 商店是否已擁有:
        TitleHub 有 BC PID 的 360 標題 + 僅訂單 / 手動匯入的商品。
        已擁有但擁有清單沒有的 -> library_items source='store' (Xbox 360 時代的 XBLA 購買)。
        限制: 只能逐 PID 驗證、無法列舉，買過但沒玩過也沒訂單的 360 遊戲仍列不出來。"""
        t360 = self.db.get_titles_360()
        items = self.db.get_library_items()
        known = {it["product_id"] for it in items if it["source"] != "store"}
        candidates: List[str] = []
        for title in t360:
            if title.get("bc_product_id") and title["bc_product_id"] not in candidates:
                candidates.append(title["bc_product_id"])
        for it in items:
            if it["source"] in ("orders", "manual") and it["product_id"] not in candidates:
                candidates.append(it["product_id"])
        rows = self.verify_ownership(ctx, candidates, locale_for_market(default_market)) if candidates else []
        self._dump_raw("ownership", rows)
        self.db.replace_web_ownership(rows)
        owned = [r["product_id"] for r in rows if r["owned"] == 1]
        store_rows = store_owned_items(owned, known, t360, default_market)
        self.db.replace_library_items(store_rows, source="store")
        n_no = sum(1 for r in rows if r["owned"] == 0)
        n_unk = sum(1 for r in rows if r["owned"] is None)
        logger.info(t("sync.ownership_summary", total=len(rows), owned=len(owned), no=n_no, unknown=n_unk,
                       store_rows=len(store_rows)))
        return {"checked": len(rows), "owned": len(owned), "store_rows": len(store_rows)}

    # ------------------------------------------------------ 主流程
    def login(self) -> Dict[str, Any]:
        return self.auth.login(allow_interactive=self.allow_interactive)

    def sync(self) -> Dict[str, Any]:
        ctx = self.login()
        logger.info(t("sync.step1"))
        items = self.fetch_collections(ctx)
        self._dump_raw("collections", items)
        logger.info(t("sync.step2"))
        try:
            orders_raw = self.fetch_orders(ctx)
            self._dump_raw("orders", orders_raw)
        except XboxAuthError as e:
            logger.warning(t("sync.step2_failed", error=e))
            orders_raw = []
        logger.info(t("sync.step3"))
        try:
            titles_raw = self.fetch_titlehub(ctx)
            self._dump_raw("titlehub", titles_raw)
        except XboxAuthError as e:
            logger.warning(t("sync.step3_failed", error=e))
            titles_raw = []
        result = self.write(ctx, items, orders_raw, titles_raw)
        logger.info(t("sync.step4"))
        try:
            result["ownership"] = self.sync_ownership(ctx, result["default_market"])
        except XboxAuthError as e:
            logger.warning(t("sync.step4_failed", error=e))
        return result

    def write(self, ctx: Dict[str, Any], items: List[Dict[str, Any]], orders_raw: List[Dict[str, Any]],
              titles_raw: List[Dict[str, Any]]) -> Dict[str, Any]:
        # Orders 先寫，market 解析要用
        orders, lines = [], []
        for o in orders_raw:
            od, ls = normalize_order(o)
            if od["order_id"]:
                orders.append(od)
                lines.extend(ls)
        self.db.replace_orders(orders, lines)
        order_markets = self.db.get_order_markets()

        default_market = default_market_from_items(items, self.market_override)
        rows = [r for r in (normalize_collection_item(it, default_market, order_markets) for it in items) if r]
        # 同 (pid, sku, acquired) 重複時保留最後一筆
        self.db.replace_library_items(rows, source="collections")
        # Collections 看不到的成交訂單商品 (360 / 初代 Xbox 向下相容標題) 以 source='orders' 補進擁有清單
        order_rows = orders_only_items(self.db.get_order_lines(), {r["product_id"] for r in rows}, default_market)
        self.db.replace_library_items(order_rows, source="orders")

        t360 = [r for r in (normalize_title_360(t) for t in titles_raw) if r]
        self.db.replace_titles_360(t360)

        mk = Counter(r["market"] for r in rows)
        kinds = Counter(r["product_kind"] for r in rows)
        suspects = sum(r["date_suspect"] for r in rows)
        logger.info(t("sync.done", gamertag=ctx.get('gamertag')))
        logger.info(t("sync.summary_items", count=len(rows), unique=len({r['product_id'] for r in rows}),
                       markets=dict(mk), kinds=dict(kinds), suspects=suspects))
        logger.info(t("sync.summary_orders", orders=len(orders), lines=len(lines),
                       markets=dict(Counter(o['market'] for o in orders)), order_only=len(order_rows)))
        logger.info(t("sync.summary_360", count=len(t360), with_pid=sum(1 for t in t360 if t['bc_product_id'])))
        logger.info(t("sync.summary_market", market=default_market) +
                    (t("sync.summary_market_override") if self.market_override else t("sync.summary_market_mode")))
        self.db.add_sync_run(gamertag=ctx.get("gamertag"), xuid=ctx.get("xuid"), default_market=default_market,
                             n_collections=len(rows), n_orders=len(orders), n_titles_360=len(t360), n_catalog_hit=None)
        return {"default_market": default_market, "n_items": len(rows), "n_orders": len(orders), "n_360": len(t360),
                "n_orders_only": len(order_rows), "gamertag": ctx.get("gamertag")}

    def probe(self) -> bool:
        ok = True
        try:
            print(t("probe.step1"))
            msa = self.auth.get_msa_token(allow_interactive=self.allow_interactive)
            print(t("probe.step1_ok", length=len(msa)))
            print(t("probe.step2"))
            xbl, uhs = self.auth.get_xbl_token(msa)
            print(t("probe.step2_ok", uhs=uhs))
            print(t("probe.step3"))
            from auth import RP_STORE, RP_XBOXLIVE
            live = self.auth.get_xsts_token(xbl, RP_XBOXLIVE)
            xui = live["DisplayClaims"]["xui"][0]
            store = self.auth.get_xsts_token(xbl, RP_STORE)
            ctx = {"uhs": uhs, "xuid": xui.get("xid"), "gamertag": xui.get("gtg"),
                   "xsts_live": live["Token"], "xsts_store": store["Token"]}
            print(t("probe.step3_ok", gamertag=ctx['gamertag'], xuid=ctx['xuid']))

            print(t("probe.step4_collections"))
            items = self.fetch_collections(ctx)
            c = Counter(i.get("productKind") for i in items)
            m = Counter(i.get("purchasedCountry") for i in items)
            years = Counter((i.get("acquiredDate") or "????")[:4] for i in items)
            print(t("probe.step4_collections_ok", count=len(items), kinds=dict(c), countries=dict(m),
                     years=dict(sorted(years.items()))))
            self._dump_raw("collections", items)

            print(t("probe.step4_orders"))
            try:
                orders = self.fetch_orders(ctx)
                lines = sum(len(o.get("orderLineItems") or []) for o in orders)
                years = Counter((o.get("orderPlacedDate") or o.get("createdTime") or "????")[:4] for o in orders)
                print(t("probe.step4_orders_ok", orders=len(orders), lines=lines,
                         markets=dict(Counter(o.get('market') for o in orders)), years=dict(sorted(years.items()))))
                self._dump_raw("orders", orders)
            except XboxAuthError as e:
                ok = False
                print(t("probe.error", error=e))

            print(t("probe.step5"))
            bc_pids: List[str] = []
            try:
                titles = self.fetch_titlehub(ctx)
                dev = Counter(d for t in titles for d in (t.get("devices") or []))
                x360 = [t for t in titles if "Xbox360" in (t.get("devices") or [])]
                bc_pids = [normalize_title_360(t)["bc_product_id"] for t in x360 if normalize_title_360(t)["bc_product_id"]]
                print(t("probe.step5_ok", count=len(titles), devices=dict(dev), x360=len(x360), bc=len(bc_pids)))
                self._dump_raw("titlehub", titles)
            except XboxAuthError as e:
                ok = False
                print(t("probe.error", error=e))

            print(t("probe.step6"))
            try:
                for pid in bc_pids[:5]:
                    owned, actions = ownership_from_actions(self.fetch_product_actions(ctx, pid))
                    status = t("probe.step6_owned") if owned else (t("probe.step6_not_owned") if owned is False else t("probe.step6_unknown"))
                    print(t("probe.step6_row", pid=pid, status=status, actions=actions))
                if not bc_pids:
                    print(t("probe.step6_none"))
            except XboxAuthError as e:
                ok = False
                print(t("probe.error", error=e))
        except XboxAuthError as e:
            ok = False
            print(t("probe.error_top", error=e))
        print(t("probe.result"), t("probe.result_ok") if ok else t("probe.result_fail"))
        return ok

    # ------------------------------------------------------ 手動匯入
    def import_manual(self, csv_path: str, default_market: Optional[str] = None) -> int:
        """CSV 欄位: product_id, title(選填), kind(選填 game/dlc/app...), market(選填), acquired_at(選填), note(選填)
        用途: 主機完整媒體櫃看得到、但 API 撈不到的商品 (例如 Xbox 360 時代購買)。"""
        last = self.db.last_sync_run()
        default_market = (default_market or (last or {}).get("default_market") or FALLBACK_MARKET).upper()
        rows = []
        with open(csv_path, encoding="utf-8-sig", newline="") as f:
            for rec in csv.DictReader(f):
                pid = (rec.get("product_id") or "").strip()
                if not pid:
                    continue
                kind = (rec.get("kind") or "game").strip().lower()
                pk = {"game": "Game", "dlc": "Durable", "app": "Application", "subscription": "Pass",
                      "consumable": "Consumable"}.get(kind, "Game")
                rows.append({
                    "product_id": pid, "sku_id": "", "acquired_at": (rec.get("acquired_at") or "").strip(),
                    "start_date": None, "end_date": None, "status": "Active", "product_kind": pk,
                    "purchased_country": (rec.get("market") or "").strip().upper() or None,
                    "market": resolve_market(rec.get("market"), None, default_market),
                    "is_trial": 0, "source": "manual", "date_suspect": 0,
                    "note": (rec.get("note") or rec.get("title") or "").strip() or None,
                })
        self.db.replace_library_items(rows, source="manual")
        logger.info(t("sync.manual_imported", count=len(rows)))
        return len(rows)
