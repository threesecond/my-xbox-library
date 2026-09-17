"""
My Xbox Library - SQLite 資料層 (schema 見 CLAUDE.md §8)
"""

import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Tuple

from config import DB_PATH

SCHEMA = """
-- 1. 擁有清單 (Collections 正規化；一筆 = 一次授權)
CREATE TABLE IF NOT EXISTS library_items (
    product_id TEXT NOT NULL,
    sku_id TEXT NOT NULL DEFAULT '',
    acquired_at TEXT NOT NULL DEFAULT '',
    start_date TEXT, end_date TEXT,
    status TEXT,
    product_kind TEXT,
    purchased_country TEXT,
    market TEXT NOT NULL,
    is_trial INTEGER DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'collections',
    date_suspect INTEGER DEFAULT 0,
    note TEXT,
    sync_time TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (product_id, sku_id, acquired_at, source)
);

-- 2. 訂單 (Orders API)
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    placed_at TEXT,
    market TEXT, currency TEXT, language TEXT,
    total_amount REAL, total_tax REAL,
    order_state TEXT,
    device_type TEXT
);
CREATE TABLE IF NOT EXISTS order_lines (
    line_item_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    product_id TEXT NOT NULL, sku_id TEXT, availability_id TEXT,
    title TEXT, description TEXT,
    product_type TEXT,
    list_price REAL, retail_price REAL, total_amount REAL, currency TEXT,
    quantity INTEGER,
    billing_state TEXT, fulfillment_state TEXT, fulfilled_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_order_lines_pid ON order_lines(product_id);

-- 3. Xbox 360 遊玩紀錄 (TitleHub)
CREATE TABLE IF NOT EXISTS titles_360 (
    title_id TEXT PRIMARY KEY,
    modern_title_id TEXT,
    name TEXT NOT NULL,
    media_item_type TEXT,
    devices TEXT,
    bc_product_id TEXT,
    last_played_at TEXT,
    publisher TEXT, developer TEXT, release_date TEXT, description TEXT,
    image_url TEXT
);

-- 4. 商店資訊 (DisplayCatalog，每 PID × 市場一筆)
CREATE TABLE IF NOT EXISTS products (
    product_id TEXT NOT NULL,
    market TEXT NOT NULL,
    locale TEXT NOT NULL,
    title TEXT, title_lang TEXT, title_market TEXT,
    short_desc TEXT,
    product_type TEXT,
    kind TEXT NOT NULL,
    platform TEXT,
    category TEXT,
    publisher TEXT, developer TEXT,
    release_date TEXT,
    price REAL, msrp REAL, currency TEXT,
    is_purchasable INTEGER,
    is_unresolved INTEGER DEFAULT 0,
    store_url TEXT, store_url_home TEXT, url_status INTEGER,
    image_url TEXT,
    fetched_at TIMESTAMP,
    PRIMARY KEY (product_id, market)
);

-- 5. 商店授權驗證 (Emerald productActions，每 PID 一筆；Install = 已擁有，含 Xbox 360 時代的 XBLA 授權)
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
"""


class Database:
    def __init__(self, path=DB_PATH):
        self.path = path
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ------------------------------------------------------------ helpers
    def _rows(self, sql: str, params: Tuple = ()) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    @staticmethod
    def _insert_sql(table: str, cols: Iterable[str], replace: bool = True) -> str:
        cols = list(cols)
        verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
        return f"{verb} INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})"

    def _bulk(self, table: str, rows: List[Dict[str, Any]], replace: bool = True):
        if not rows:
            return
        cols = list(rows[0].keys())
        self.conn.executemany(self._insert_sql(table, cols, replace), [tuple(r.get(c) for c in cols) for r in rows])

    # ------------------------------------------------------------ library_items
    def replace_library_items(self, rows: List[Dict[str, Any]], source: str = "collections"):
        self.conn.execute("DELETE FROM library_items WHERE source = ?", (source,))
        self._bulk("library_items", rows)
        self.conn.commit()

    def get_library_items(self) -> List[Dict[str, Any]]:
        return self._rows("SELECT * FROM library_items ORDER BY product_id, acquired_at DESC")

    def get_library_markets(self) -> List[Tuple[str, str]]:
        """需要查商店資訊的 (product_id, market) 組合"""
        return [(r["product_id"], r["market"]) for r in
                self._rows("SELECT DISTINCT product_id, market FROM library_items")]

    # ------------------------------------------------------------ orders
    def replace_orders(self, orders: List[Dict[str, Any]], lines: List[Dict[str, Any]]):
        self.conn.execute("DELETE FROM order_lines")
        self.conn.execute("DELETE FROM orders")
        self._bulk("orders", orders)
        self._bulk("order_lines", lines)
        self.conn.commit()

    def get_order_lines(self) -> List[Dict[str, Any]]:
        return self._rows("""
            SELECT l.*, o.placed_at, o.market AS order_market, o.device_type, o.order_state
            FROM order_lines l JOIN orders o ON o.order_id = l.order_id
            ORDER BY o.placed_at""")

    def get_order_titles(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for r in self._rows("SELECT product_id, title FROM order_lines WHERE title IS NOT NULL AND title != ''"):
            out.setdefault(r["product_id"], r["title"])
        return out

    def get_order_markets(self) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for r in self._rows("SELECT l.product_id, o.market FROM order_lines l JOIN orders o ON o.order_id = l.order_id"):
            if r["market"]:
                out.setdefault(r["product_id"], r["market"])
        return out

    # ------------------------------------------------------------ titles_360
    def replace_titles_360(self, rows: List[Dict[str, Any]]):
        self.conn.execute("DELETE FROM titles_360")
        self._bulk("titles_360", rows)
        self.conn.commit()

    def get_titles_360(self) -> List[Dict[str, Any]]:
        return self._rows("SELECT * FROM titles_360 ORDER BY last_played_at DESC")

    # ------------------------------------------------------------ web_ownership
    def replace_web_ownership(self, rows: List[Dict[str, Any]]):
        self.conn.execute("DELETE FROM web_ownership")
        self._bulk("web_ownership", rows)
        self.conn.commit()

    def get_web_ownership(self) -> Dict[str, Dict[str, Any]]:
        return {r["product_id"]: r for r in self._rows("SELECT * FROM web_ownership")}

    # ------------------------------------------------------------ products
    def upsert_products(self, rows: List[Dict[str, Any]]):
        self._bulk("products", rows)
        self.conn.commit()

    def get_products(self) -> Dict[Tuple[str, str], Dict[str, Any]]:
        return {(r["product_id"], r["market"]): r for r in self._rows("SELECT * FROM products")}

    def get_products_by_pid(self) -> Dict[str, Dict[str, Any]]:
        """同一 PID 有多個市場時取任一 (供 360 BC 對照等不挑市場的用途)"""
        out: Dict[str, Dict[str, Any]] = {}
        for r in self._rows("SELECT * FROM products ORDER BY market"):
            out.setdefault(r["product_id"], r)
        return out

    def set_url_status(self, product_id: str, market: str, status: Optional[int]):
        self.conn.execute("UPDATE products SET url_status = ? WHERE product_id = ? AND market = ?",
                          (status, product_id, market))

    def commit(self):
        self.conn.commit()

    # ------------------------------------------------------------ sync_runs
    def add_sync_run(self, **kw):
        cols = list(kw.keys())
        self.conn.execute(self._insert_sql("sync_runs", cols), tuple(kw[c] for c in cols))
        self.conn.commit()

    def last_sync_run(self) -> Optional[Dict[str, Any]]:
        rows = self._rows("SELECT * FROM sync_runs ORDER BY run_id DESC LIMIT 1")
        return rows[0] if rows else None

    def update_last_run(self, **kw):
        last = self.last_sync_run()
        if not last:
            return
        sets = ", ".join(f"{k} = ?" for k in kw)
        self.conn.execute(f"UPDATE sync_runs SET {sets} WHERE run_id = ?", (*kw.values(), last["run_id"]))
        self.conn.commit()

    # ------------------------------------------------------------ stats
    def get_stats(self) -> Dict[str, int]:
        q = lambda sql: self.conn.execute(sql).fetchone()[0]
        return {
            "library_items": q("SELECT COUNT(*) FROM library_items"),
            "unique_products": q("SELECT COUNT(DISTINCT product_id) FROM library_items"),
            "orders_only": q("SELECT COUNT(*) FROM library_items WHERE source = 'orders'"),
            "store_only": q("SELECT COUNT(*) FROM library_items WHERE source = 'store'"),
            "web_owned": q("SELECT COUNT(*) FROM web_ownership WHERE owned = 1"),
            "orders": q("SELECT COUNT(*) FROM orders"),
            "order_lines": q("SELECT COUNT(*) FROM order_lines"),
            "titles_360": q("SELECT COUNT(*) FROM titles_360"),
            "products": q("SELECT COUNT(*) FROM products"),
            "unresolved": q("SELECT COUNT(*) FROM products WHERE is_unresolved = 1"),
        }
