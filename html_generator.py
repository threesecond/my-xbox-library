"""
My Xbox Library - HTML 報表產生器

資料流: SQLite (library_items / orders / order_lines / products / titles_360)
        -> 每商品一列的精簡 JSON -> 內嵌於 templates/report.html -> 前端 DataTables / Chart.js
"""

import json
import logging
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from jinja2 import Environment, FileSystemLoader

from config import BASE_DIR, DEFAULT_LANG, TEMPLATES_DIR, locale_for_market
from database import Database
from i18n import all_locales, get_ui_lang
from i18n import t as _t
from library_sync import parse_iso

logger = logging.getLogger("html_gen")

REAL_ORDER_STATES = {"Purchased", "Refunded"}
BUNDLE_WINDOW_SEC = 600

KIND_CODES = ["game", "dlc", "app", "subscription", "consumable", "x360", "unknown"]
STATUS_CODES = ["Active", "Expired", "Revoked"]
MEDIA_TYPE_CODES = ["Xbox360Game", "XboxArcadeGame", "XboxOriginalGame"]


def _multilang_labels() -> Dict[str, Dict[str, Dict[str, str]]]:
    """report.html 的語言切換用: 每個介面語言各一份 kind / status / media_type 代碼 -> 顯示文字對照表"""
    locales = all_locales()
    out: Dict[str, Dict[str, Dict[str, str]]] = {"kind": {}, "status": {}, "media": {}}
    for lang, d in locales.items():
        out["kind"][lang] = {c: d.get(f"label.kind.{c}", c) for c in KIND_CODES}
        out["status"][lang] = {c: d.get(f"label.status.{c}", c) for c in STATUS_CODES}
        out["media"][lang] = {c: d.get(f"label.media.{c}", c) for c in MEDIA_TYPE_CODES}
    return out


def _json_for_html(obj: Any) -> str:
    """嵌入 <script> 的 JSON: 避免 </script> 提前結束"""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def _to_local(ts: Any) -> Any:
    """SQLite CURRENT_TIMESTAMP 是 UTC，顯示時轉本地時間"""
    if not ts:
        return ts
    try:
        dt = datetime.strptime(str(ts), "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M")
    except Exception:
        return ts


def _day(iso: Optional[str], anonymous: bool = False) -> Optional[str]:
    """ISO 時間 -> 'YYYY-MM-DD' (本地時區)；anonymous -> 'YYYY-MM'"""
    dt = parse_iso(iso)
    if not dt:
        return None
    local = dt.astimezone()
    return local.strftime("%Y-%m") if anonymous else local.strftime("%Y-%m-%d")


def _closest_line(lines: List[Dict[str, Any]], acquired_at: Optional[str]) -> Optional[Dict[str, Any]]:
    """同 PID 多條訂單明細 (訂閱續期 / 消耗品) 時，挑 placed_at 最接近 acquiredDate 的那條"""
    if not lines:
        return None
    a = parse_iso(acquired_at)
    if not a:
        return lines[0]
    best, best_diff = None, None
    for l in lines:
        p = parse_iso(l.get("placed_at"))
        if not p:
            continue
        diff = abs((p - a).total_seconds())
        if best is None or diff < best_diff:
            best, best_diff = l, diff
    return best or lines[0]


def _bundle_parent(timeline: List, acquired_at: Optional[str]) -> Optional[Dict[str, Any]]:
    """授權時間與某訂單履約時間相差 < 10 分鐘 -> 回傳那條訂單明細 (最接近者)"""
    a = parse_iso(acquired_at)
    if not a or not timeline:
        return None
    best, best_diff = None, None
    for t, l in timeline:
        diff = abs((t - a).total_seconds())
        if diff <= BUNDLE_WINDOW_SEC and (best is None or diff < best_diff):
            best, best_diff = l, diff
    return best


class ReportGenerator:
    def __init__(self, lang: str = DEFAULT_LANG, ui_lang: Optional[str] = None):
        self.db = Database()
        self.lang = lang
        self.ui_lang = ui_lang or get_ui_lang()
        self.env = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)))

    # ------------------------------------------------------------ 資料
    def build_payload(self, anonymous: bool = False) -> Dict[str, Any]:
        items = self.db.get_library_items()
        products = self.db.get_products()
        products_any = self.db.get_products_by_pid()
        # 只採真正成立的訂單 (Purchased / Refunded)；CheckingOut / Editing 是未結帳的購物車
        real_lines = [l for l in self.db.get_order_lines() if (l.get("order_state") or "") in REAL_ORDER_STATES]
        lines_by_pid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for l in real_lines:
            lines_by_pid[l["product_id"]].append(l)
        timeline = [(parse_iso(l.get("fulfilled_at") or l.get("placed_at")), l) for l in real_lines]
        timeline = [(t, l) for t, l in timeline if t]
        t360 = self.db.get_titles_360()
        web_own = self.db.get_web_ownership()     # pid -> {owned: 1/0/None}
        last_run = self.db.last_sync_run() or {}

        grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for it in items:
            grouped[it["product_id"]].append(it)

        rows: List[Dict[str, Any]] = []
        for pid, grants in grouped.items():
            grants.sort(key=lambda g: g.get("acquired_at") or "", reverse=True)
            latest = grants[0]
            market = latest["market"]
            prod = products.get((pid, market)) or products_any.get(pid) or {}
            lines = lines_by_pid.get(pid, [])
            line = _closest_line(lines, latest.get("acquired_at"))
            first_line = min(lines, key=lambda l: l.get("placed_at") or "9999") if lines else None
            via = None
            if not line:
                # 沒有直接訂單: 授權時間若落在某張訂單履約前後 10 分鐘內，視為該訂單商品 (組合包 / 本體附贈) 的子項目
                via = _bundle_parent(timeline, latest.get("acquired_at"))

            if line and line.get("placed_at"):
                date, dsrc = _day(line["placed_at"], anonymous), "order"
            elif via:
                date, dsrc = _day(via["placed_at"], anonymous), "bundle"
            elif latest.get("date_suspect") and latest.get("start_date"):
                # 重新授權: acquiredDate 是同步當下，改用商品起始日
                date, dsrc = _day(latest["start_date"], anonymous), "start"
            else:
                date, dsrc = _day(latest.get("acquired_at"), anonymous), "collections"
            if lines:
                pay = "refunded" if (line.get("billing_state") == "Refunded") else ("free" if (line.get("total_amount") or 0) == 0 else "paid")
            elif via:
                pay = "bundle"
            else:
                pay = "unknown"
            title = prod.get("title") or (line or {}).get("title") or latest.get("note") or _t("label.unknown_product", pid=pid)
            if latest.get("source") == "store":
                # 商店授權驗證補進來的 (Xbox 360 時代購買的 XBLA): 沒有購買日期與訂單
                date, dsrc = None, "none"
            kind = prod.get("kind") or {"Game": "game", "Durable": "dlc", "Application": "app", "Pass": "subscription",
                                        "Consumable": "consumable", "UnmanagedConsumable": "consumable"}.get(latest.get("product_kind") or "", "unknown")
            row = {
                "id": pid,
                "t": title,
                "tl": prod.get("title_lang"),
                "tm": prod.get("title_market") if prod.get("title_market") != title else None,
                "kind": kind,
                "pt": prod.get("product_type") or latest.get("product_kind"),
                "plat": prod.get("platform"),
                "mk": market,
                "loc": prod.get("locale") or locale_for_market(market),
                "pc": latest.get("purchased_country"),
                "date": date,
                "dsrc": dsrc,
                "dsus": int(latest.get("date_suspect") or 0) if dsrc in ("collections", "start") else 0,
                "via": None if not via else {"t": via.get("title"), "id": via.get("product_id"), "at": _day(via.get("placed_at"), anonymous)},
                "first": _day(first_line["placed_at"], anonymous) if first_line and first_line.get("placed_at") else None,
                "pay": pay,
                "paid": None if anonymous else ((line or {}).get("total_amount")),
                "pcur": None if anonymous else ((line or {}).get("currency")),
                "price": prod.get("price"),
                "msrp": prod.get("msrp"),
                "cur": prod.get("currency"),
                "buy": int(prod.get("is_purchasable") or 0),
                "unres": int(prod.get("is_unresolved") or 0) if prod else 1,
                "st": latest.get("status") or "Active",
                "trial": int(latest.get("is_trial") or 0),
                "src": latest.get("source"),
                "web": (web_own.get(pid) or {}).get("owned"),
                "gp": 1 if "BuyToOwn" in ((web_own.get(pid) or {}).get("actions") or "") else 0,
                "url": prod.get("store_url"),
                "urlh": prod.get("store_url_home"),
                "urlst": prod.get("url_status"),
                "img": prod.get("image_url"),
                "pub": prod.get("publisher"),
                "dev": prod.get("developer"),
                "rel": (prod.get("release_date") or "")[:10] or None,
                "cat": prod.get("category"),
                "desc": prod.get("short_desc"),
                "n": len(grants),
                "grants": [{"sku": g.get("sku_id"), "at": _day(g.get("acquired_at"), anonymous), "st": g.get("status"),
                            "end": _day(g.get("end_date"), anonymous) if (g.get("end_date") or "").startswith(("19", "20")) else None,
                            "src": g.get("source")} for g in grants],
                "orders": [] if anonymous else [{"at": _day(l.get("placed_at")), "amt": l.get("total_amount"), "cur": l.get("currency"),
                                                  "mk": l.get("order_market"), "dev": l.get("device_type"), "t": l.get("title"), "bs": l.get("billing_state")}
                                                 for l in sorted(lines, key=lambda l: l.get("placed_at") or "")],
            }
            rows.append(row)
        rows.sort(key=lambda r: (r["date"] or "", r["t"]), reverse=True)

        lib_src: Dict[str, set] = defaultdict(set)
        for pid, grants in grouped.items():
            for g in grants:
                lib_src[pid].add(g.get("source") or "collections")
        x360_rows = []
        for t in t360:
            bc = t.get("bc_product_id")
            prod = products_any.get(bc) if bc else None
            web = (web_own.get(bc) or {}).get("owned") if bc else None
            gp = 1 if (bc and "BuyToOwn" in ((web_own.get(bc) or {}).get("actions") or "")) else 0
            # 擁有來源: orders (成交訂單) / collections / manual / store (xbox.com 商店授權，含 360 時代 XBLA 購買)
            own = sorted(lib_src.get(bc, set())) if bc else []
            if web == 1 and "store" not in own:
                own.append("store")
            try:
                devices = json.loads(t.get("devices") or "[]")
            except Exception:
                devices = []
            x360_rows.append({
                "tid": t["title_id"], "name": t["name"],
                "mtype": t.get("media_item_type"),
                "devices": devices, "bc": 1 if bc else 0, "bcpid": bc,
                "inlib": 1 if own else 0,
                "own": own,
                "web": web,
                "gp": gp,
                "last": _day(t.get("last_played_at"), anonymous),
                "url": (prod or {}).get("store_url"), "price": (prod or {}).get("price"), "msrp": (prod or {}).get("msrp"),
                "cur": (prod or {}).get("currency"), "buy": int((prod or {}).get("is_purchasable") or 0) if prod else 0,
                "pub": t.get("publisher"), "dev": t.get("developer"), "rel": (t.get("release_date") or "")[:10] or None,
                "img": t.get("image_url"), "desc": t.get("description"),
                "bctitle": (prod or {}).get("title"),
            })

        stats = self._stats(rows, x360_rows, anonymous)
        meta = {
            "gamertag": None if anonymous else last_run.get("gamertag"),
            "sync_time": _to_local(last_run.get("run_at")),
            "default_market": last_run.get("default_market"),
            "lang": self.lang,
            "ui_lang": self.ui_lang,
            "anonymous": anonymous,
            "generated_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        return {"meta": meta, "items": rows, "x360": x360_rows, "stats": stats,
                "labels": _multilang_labels(), "i18n": all_locales()}

    def _stats(self, rows: List[Dict[str, Any]], x360: List[Dict[str, Any]], anonymous: bool) -> Dict[str, Any]:
        by_kind = Counter(r["kind"] for r in rows)
        by_market = Counter(r["mk"] for r in rows)
        by_status = Counter(r["st"] for r in rows)
        by_year = Counter((r["date"][:4] if r["date"] else "unknown") for r in rows)
        by_year_kind: Dict[str, Counter] = defaultdict(Counter)
        for r in rows:
            by_year_kind[r["date"][:4] if r["date"] else "unknown"][r["kind"]] += 1
        spend: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))   # year -> currency -> amount
        spend_total: Dict[str, float] = defaultdict(float)
        if not anonymous:
            for l in self.db.get_order_lines():
                amt = l.get("total_amount") or 0
                if amt <= 0 or (l.get("order_state") or "") not in REAL_ORDER_STATES or (l.get("billing_state") or "") != "Charged":
                    continue
                d = _day(l.get("placed_at"))
                y = d[:4] if d else "unknown"
                cur = l.get("currency") or "?"
                spend[y][cur] += amt
                spend_total[cur] += amt
        years = sorted(set(by_year) | set(spend))
        return {
            "total": len(rows),
            "by_kind": dict(by_kind),
            "by_market": dict(by_market),
            "by_status": dict(by_status),
            "unresolved": sum(1 for r in rows if r["unres"]),
            "not_purchasable": sum(1 for r in rows if not r["buy"] and not r["unres"]),
            "free": sum(1 for r in rows if r["pay"] == "free"),
            "paid": sum(1 for r in rows if r["pay"] == "paid"),
            "bundle": sum(1 for r in rows if r["pay"] == "bundle"),
            "unknown_pay": sum(1 for r in rows if r["pay"] == "unknown"),
            "orders_only": sum(1 for r in rows if r["src"] == "orders"),
            "x360": len(x360),
            "x360_bc": sum(1 for x in x360 if x["bc"]),
            "x360_owned": sum(1 for x in x360 if x["inlib"]),
            "x360_owned_store": sum(1 for x in x360 if x["web"] == 1),
            "x360_owned_orders": sum(1 for x in x360 if "orders" in x["own"]),
            "x360_not_owned": sum(1 for x in x360 if x["web"] == 0 and not x["inlib"]),
            "x360_gamepass": sum(1 for x in x360 if x["gp"] and not x["inlib"]),
            "store_only": sum(1 for r in rows if r["src"] == "store"),
            "years": years,
            "spend_years": sorted(spend.keys()),
            "by_year": dict(by_year),
            "by_year_kind": {y: dict(c) for y, c in by_year_kind.items()},
            "spend": {y: dict(c) for y, c in spend.items()},
            "spend_total": {k: round(v, 2) for k, v in spend_total.items()},
        }

    # ------------------------------------------------------------ 輸出
    def generate(self, output_filename: str = "report.html", anonymous: bool = False) -> Path:
        logger.info(_t("report.generating") + (_t("report.generating_anonymous") if anonymous else ""))
        payload = self.build_payload(anonymous=anonymous)
        template = self.env.get_template("report.html")
        rendered = template.render(
            meta=payload["meta"], stats=payload["stats"],
            ui=payload["i18n"][self.ui_lang], ui_lang=self.ui_lang,
            data_json=_json_for_html(payload),
        )
        output_path = BASE_DIR / output_filename
        output_path.write_text(rendered, encoding="utf-8")
        size = output_path.stat().st_size
        st = payload["stats"]
        logger.info(_t("report.done", name=output_path.name, size=f"{size:,}", total=st['total'],
                        games=st['by_kind'].get('game', 0), dlc=st['by_kind'].get('dlc', 0),
                        apps=st['by_kind'].get('app', 0), subscriptions=st['by_kind'].get('subscription', 0),
                        consumables=st['by_kind'].get('consumable', 0), x360=st['x360'], unresolved=st['unresolved']))
        return output_path


def main():
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s - %(message)s", datefmt="%H:%M:%S")
    ReportGenerator().generate("report.html")


if __name__ == "__main__":
    main()
