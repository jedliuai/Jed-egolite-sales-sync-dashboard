import json
import os
import sqlite3
import sys
from datetime import datetime

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "data", "reseller.db")
RAW_DIR = os.path.join(BASE_DIR, "data", "raw")


def load_local_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

DEFAULT_RAW_SCRAPE = os.path.join(RAW_DIR, "raw_scrape_ego.json")
DEFAULT_RAW_SUPPLEMENT = os.path.join(RAW_DIR, "raw_supplement_ego.json")


def infer_product(base_amount: float, total_amount: float, items_count: int):
    """Map an order's cost/price/quantity to its exact product line (verified against /orders/stats)."""
    cost = round(base_amount, 2)
    qty = int(items_count or 1)
    if qty == 2 and cost == 133.50:
        return ("组合单：ChatGPT Plus(iOS) + Codex接码", "组合订单")
    if cost in (118.00, 120.00, 236.00):
        return ("ChatGPT Plus 月卡（菲区官方）", "ChatGPT Plus")
    if cost == 128.00:
        return ("ChatGPT Plus 月卡（iOS礼品卡）", "ChatGPT Plus")
    if cost == 5.50:
        return ("Codex 接码验证（美国号码）", "Codex 接码")
    if cost == 85.00:
        return ("Claude 中转站 100美金 API", "Claude 系列")
    if cost in (639.00, 645.00, 659.00, 635.00):
        return ("ChatGPT 5X Pro 月卡", "ChatGPT Pro")
    if cost in (1070.00, 1080.00, 1275.00):
        return ("ChatGPT Pro 10x 月卡", "ChatGPT Pro")
    if cost == 3155.00:
        return ("ChatGPT Pro 25x 月卡", "ChatGPT Pro")
    if cost == 680.00:
        return ("Gemini Ultra 5x 美区直充", "Gemini 系列")
    if cost == 1350.00:
        return ("Gemini Ultra 20x 美区直充", "Gemini 系列")
    if cost == 16.00:
        return ("美区/港区 Apple ID", "Apple ID")
    if cost == 15.00:
        return ("Muse AI 成品账号", "其他 AI 工具")
    if cost in (141.00, 285.00):
        return ("Claude Pro 成品号", "Claude 系列")
    if cost == 1.90:
        return ("Codex 邀请点数", "Codex 接码")
    return (f"其他商品（底价 ¥{cost:.2f}）", "其他")


def parse_iso_parts(iso_str: str):
    if not iso_str:
        return ("", "", None)
    # e.g. 2026-12-07T18:27:44.123456+08:00
    ym = iso_str[:7]
    ymd = iso_str[:10]
    hour = None
    try:
        hour = int(iso_str[11:13])
    except Exception:
        pass
    return (ym, ymd, hour)


def init_schema(conn: sqlite3.Connection):
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS orders (
            order_no TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            currency TEXT NOT NULL DEFAULT 'CNY',
            total_amount REAL NOT NULL,
            base_amount REAL NOT NULL,
            profit_amount REAL NOT NULL,
            margin_rate REAL NOT NULL,
            profit_status TEXT NOT NULL,
            domain TEXT,
            buyer_label TEXT,
            items_count INTEGER NOT NULL DEFAULT 1,
            inferred_product TEXT,
            inferred_category TEXT,
            created_at TEXT NOT NULL,
            paid_at TEXT,
            order_month TEXT NOT NULL,
            order_date TEXT NOT NULL,
            order_hour INTEGER
        );

        CREATE INDEX IF NOT EXISTS idx_orders_month ON orders(order_month);
        CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(order_date);
        CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status);

        CREATE TABLE IF NOT EXISTS ledger_entries (
            id INTEGER PRIMARY KEY,
            order_id INTEGER,
            type TEXT NOT NULL,
            amount REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'CNY',
            status TEXT NOT NULL,
            withdraw_request_id INTEGER,
            available_at TEXT,
            created_at TEXT NOT NULL,
            entry_month TEXT NOT NULL,
            entry_date TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_ledger_month ON ledger_entries(entry_month);
        CREATE INDEX IF NOT EXISTS idx_ledger_status ON ledger_entries(status);
        CREATE INDEX IF NOT EXISTS idx_ledger_order_id ON ledger_entries(order_id);

        CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY,
            amount REAL NOT NULL,
            currency TEXT NOT NULL DEFAULT 'CNY',
            channel TEXT,
            account TEXT,
            payee_name TEXT,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            processed_at TEXT,
            withdraw_month TEXT NOT NULL,
            processing_hours REAL
        );

        CREATE TABLE IF NOT EXISTS products (
            product_id INTEGER PRIMARY KEY,
            slug TEXT,
            title TEXT NOT NULL,
            settlement_price REAL,
            selling_price REAL,
            unit_profit REAL,
            margin_rate REAL,
            is_active INTEGER DEFAULT 1,
            is_listed INTEGER DEFAULT 1,
            completed_orders INTEGER DEFAULT 0,
            completed_quantity INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS account_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scraped_at TEXT NOT NULL,
            shop_domain TEXT,
            available_balance REAL NOT NULL,
            pending_settlement REAL NOT NULL,
            pending_order_count INTEGER NOT NULL,
            locked_amount REAL NOT NULL DEFAULT 0,
            total_withdrawn REAL NOT NULL,
            total_orders INTEGER NOT NULL,
            completed_orders INTEGER NOT NULL,
            total_sales REAL NOT NULL,
            total_cost REAL NOT NULL,
            total_profit REAL NOT NULL,
            ledger_net_profit REAL NOT NULL
        );

        DROP VIEW IF EXISTS v_monthly_summary;
        CREATE VIEW v_monthly_summary AS
        SELECT
            order_month AS month,
            COUNT(*) AS total_orders,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
            SUM(CASE WHEN status = 'canceled' THEN 1 ELSE 0 END) AS canceled_orders,
            SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) AS refunded_orders,
            SUM(CASE WHEN status = 'completed' THEN items_count ELSE 0 END) AS completed_items,
            ROUND(SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 2) AS sales_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN base_amount ELSE 0 END), 2) AS cost_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END), 2) AS profit_amount,
            CASE
                WHEN SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END) > 0
                THEN ROUND(
                    SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END) * 100.0
                    / SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 2
                )
                ELSE 0
            END AS margin_pct,
            COUNT(DISTINCT CASE WHEN status = 'completed' THEN order_date END) AS active_days
        FROM orders
        GROUP BY order_month
        ORDER BY order_month ASC;

        DROP VIEW IF EXISTS v_daily_summary;
        CREATE VIEW v_daily_summary AS
        SELECT
            order_date AS date,
            order_month AS month,
            COUNT(*) AS total_orders,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
            SUM(CASE WHEN status = 'canceled' THEN 1 ELSE 0 END) AS canceled_orders,
            ROUND(SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 2) AS sales_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN base_amount ELSE 0 END), 2) AS cost_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END), 2) AS profit_amount
        FROM orders
        GROUP BY order_date, order_month
        ORDER BY order_date ASC;
        """
    )


def build_from_files(raw_scrape_path: str, raw_sup_path: str, db_path: str = DB_PATH):
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    os.makedirs(RAW_DIR, exist_ok=True)

    with open(raw_scrape_path, encoding="utf-8") as f:
        raw = json.load(f)
    with open(raw_sup_path, encoding="utf-8") as f:
        sup = json.load(f)

    # Archive clean raw JSON backups inside project data/raw (skip overwrite if same path)
    dst_scrape = os.path.join(RAW_DIR, "raw_scrape.json")
    dst_sup = os.path.join(RAW_DIR, "raw_supplement.json")
    if os.path.abspath(raw_scrape_path) != os.path.abspath(dst_scrape):
        with open(dst_scrape, "w", encoding="utf-8") as f:
            json.dump(raw, f, ensure_ascii=False, indent=2)
    if os.path.abspath(raw_sup_path) != os.path.abspath(dst_sup):
        with open(dst_sup, "w", encoding="utf-8") as f:
            json.dump(sup, f, ensure_ascii=False, indent=2)

    # 1. Merge orders JSON (page 1..11)
    orders_map = {}
    for item in sup.get("orders_p1", []) + raw["sections"]["orders"].get("network", []):
        if "/reseller/orders?" in item.get("url", "") and isinstance(item.get("body"), dict):
            for row in item["body"].get("data", []):
                if "order_no" in row:
                    orders_map[row["order_no"]] = row

    # 2. Merge ledger JSON (page 1..9)
    ledger_map = {}
    for item in raw["sections"].get("ledger_page1_net", []) + raw["sections"]["ledger"].get("network", []):
        if "ledger-entries" in item.get("url", "") and isinstance(item.get("body"), dict):
            for row in item["body"].get("data", []):
                if "id" in row:
                    ledger_map[row["id"]] = row

    # 3. Extract product stats, withdrawals, finance, products catalog
    product_stats = {}
    for item in sup.get("orders_p1", []):
        if "/orders/stats" in item.get("url", "") and isinstance(item.get("body"), dict):
            for ps in item["body"].get("data", {}).get("product_sales", []):
                product_stats[ps["product_id"]] = ps

    withdrawals_list = []
    for item in sup.get("withdraws", []):
        if "/reseller/withdraws" in item.get("url", "") and isinstance(item.get("body"), dict):
            withdrawals_list = item["body"].get("data", [])
            break

    dashboard_data = {}
    for item in sup.get("finance", []):
        if "/reseller/dashboard" in item.get("url", "") and isinstance(item.get("body"), dict):
            dashboard_data = item["body"].get("data", {})
            break

    products_catalog = []
    for item in sup.get("products", []):
        if "/reseller/product-settings?" in item.get("url", "") and isinstance(item.get("body"), dict):
            products_catalog = item["body"].get("data", [])
            break

    conn = sqlite3.connect(db_path)
    try:
        init_schema(conn)
        cur = conn.cursor()

        # Upsert orders
        for o in orders_map.values():
            total_amt = float(o["total_amount"])
            base_amt = float(o["base_amount"])
            profit_amt = float(o["profit_amount"])
            margin = round((profit_amt / total_amt * 100.0), 2) if total_amt > 0 else 0.0
            ym, ymd, hour = parse_iso_parts(o["created_at"])
            qty = int(o.get("items_count") or 1)
            prod_name, prod_cat = infer_product(base_amt, total_amt, qty)
            cur.execute(
                """
                INSERT INTO orders (
                    order_no, status, currency, total_amount, base_amount, profit_amount,
                    margin_rate, profit_status, domain, buyer_label, items_count,
                    inferred_product, inferred_category, created_at, paid_at,
                    order_month, order_date, order_hour
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(order_no) DO UPDATE SET
                    status=excluded.status,
                    total_amount=excluded.total_amount,
                    base_amount=excluded.base_amount,
                    profit_amount=excluded.profit_amount,
                    margin_rate=excluded.margin_rate,
                    profit_status=excluded.profit_status,
                    paid_at=excluded.paid_at,
                    inferred_product=excluded.inferred_product,
                    inferred_category=excluded.inferred_category
                """,
                (
                    o["order_no"],
                    o["status"],
                    o.get("currency", "CNY"),
                    total_amt,
                    base_amt,
                    profit_amt,
                    margin,
                    o.get("profit_status", ""),
                    o.get("domain", ""),
                    o.get("buyer_label", ""),
                    qty,
                    prod_name,
                    prod_cat,
                    o["created_at"],
                    o.get("paid_at"),
                    ym,
                    ymd,
                    hour,
                ),
            )

        # Upsert ledger entries
        for l in ledger_map.values():
            ym, ymd, _ = parse_iso_parts(l["created_at"])
            cur.execute(
                """
                INSERT INTO ledger_entries (
                    id, order_id, type, amount, currency, status,
                    withdraw_request_id, available_at, created_at, entry_month, entry_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    order_id=excluded.order_id,
                    type=excluded.type,
                    amount=excluded.amount,
                    status=excluded.status,
                    withdraw_request_id=excluded.withdraw_request_id,
                    available_at=excluded.available_at,
                    created_at=excluded.created_at,
                    entry_month=excluded.entry_month,
                    entry_date=excluded.entry_date
                """,
                (
                    int(l["id"]),
                    l.get("order_id"),
                    l["type"],
                    float(l["amount"]),
                    l.get("currency", "CNY"),
                    l["status"],
                    l.get("withdraw_request_id"),
                    l.get("available_at"),
                    l["created_at"],
                    ym,
                    ymd,
                ),
            )

        # Upsert withdrawals
        for w in withdrawals_list:
            ym, _, _ = parse_iso_parts(w["created_at"])
            proc_hours = None
            try:
                if w.get("created_at") and w.get("processed_at"):
                    t1 = datetime.fromisoformat(w["created_at"])
                    t2 = datetime.fromisoformat(w["processed_at"])
                    proc_hours = round((t2 - t1).total_seconds() / 3600.0, 2)
            except Exception:
                pass
            cur.execute(
                """
                INSERT INTO withdrawals (
                    id, amount, currency, channel, account, payee_name,
                    status, created_at, processed_at, withdraw_month, processing_hours
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    processed_at=excluded.processed_at,
                    processing_hours=excluded.processing_hours
                """,
                (
                    int(w["id"]),
                    float(w["amount"]),
                    w.get("currency", "CNY"),
                    w.get("channel", ""),
                    w.get("account", ""),
                    w.get("payee_name", ""),
                    w.get("status", ""),
                    w["created_at"],
                    w.get("processed_at"),
                    ym,
                    proc_hours,
                ),
            )

        # Upsert products (merge catalog + product_stats including any unlisted historical products like Muse AI)
        seen_pids = set()
        for item in products_catalog:
            prod = item["product"]
            pid = int(prod["id"])
            seen_pids.add(pid)
            title = prod.get("title", {}).get("zh-CN") or prod.get("slug", "")
            skus = item.get("skus", [])
            if skus:
                s0 = skus[0]
                settle = float(s0.get("settlement_price_amount") or prod.get("settlement_price_amount") or 0)
                sell = float(s0.get("effective_price_amount") or prod.get("price_amount") or 0)
                listed = 1 if (s0.get("setting") or {}).get("is_listed", True) else 0
            else:
                settle = float(prod.get("settlement_price_amount") or 0)
                sell = float(prod.get("price_amount") or 0)
                listed = 1
            unit_profit = round(sell - settle, 2)
            margin = round(unit_profit / sell * 100.0, 2) if sell > 0 else 0.0
            ps = product_stats.get(pid, {})
            cur.execute(
                """
                INSERT INTO products (
                    product_id, slug, title, settlement_price, selling_price,
                    unit_profit, margin_rate, is_active, is_listed,
                    completed_orders, completed_quantity
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    title=excluded.title,
                    settlement_price=excluded.settlement_price,
                    selling_price=excluded.selling_price,
                    unit_profit=excluded.unit_profit,
                    margin_rate=excluded.margin_rate,
                    is_active=excluded.is_active,
                    is_listed=excluded.is_listed,
                    completed_orders=excluded.completed_orders,
                    completed_quantity=excluded.completed_quantity
                """,
                (
                    pid,
                    prod.get("slug", ""),
                    title,
                    settle,
                    sell,
                    unit_profit,
                    margin,
                    1 if prod.get("is_active", True) else 0,
                    listed,
                    int(ps.get("order_count", 0)),
                    int(ps.get("quantity", 0)),
                ),
            )

        # Historical products in product_stats not in current catalog (e.g. Muse AI)
        for pid, ps in product_stats.items():
            if pid in seen_pids:
                continue
            title = ps.get("title", {}).get("zh-CN") or f"Product #{pid}"
            cur.execute(
                """
                INSERT INTO products (
                    product_id, slug, title, settlement_price, selling_price,
                    unit_profit, margin_rate, is_active, is_listed,
                    completed_orders, completed_quantity
                ) VALUES (?, ?, ?, NULL, NULL, NULL, NULL, 0, 0, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    title=excluded.title,
                    completed_orders=excluded.completed_orders,
                    completed_quantity=excluded.completed_quantity
                """,
                (pid, f"historical-{pid}", title, int(ps.get("order_count", 0)), int(ps.get("quantity", 0))),
            )

        # Record account snapshot
        bal = (dashboard_data.get("balances") or [{}])[0]
        pend = (dashboard_data.get("pending_settlements") or [{}])[0]
        avail_bal = float(bal.get("available_amount") or 0)
        locked_amt = float(bal.get("locked_amount") or 0)
        pend_amt = float(pend.get("amount") or 0)
        pend_cnt = int(pend.get("order_count") or 0)

        tot_withdrawn = round(sum(float(w["amount"]) for w in withdrawals_list if w.get("status") == "paid"), 2)
        comp_orders = [o for o in orders_map.values() if o["status"] == "completed"]
        tot_sales = round(sum(float(o["total_amount"]) for o in comp_orders), 2)
        tot_cost = round(sum(float(o["base_amount"]) for o in comp_orders), 2)
        tot_profit = round(sum(float(o["profit_amount"]) for o in comp_orders), 2)
        led_net = round(sum(float(l["amount"]) for l in ledger_map.values()), 2)

        cfg = load_local_config()
        inferred_domain = next((o.get("domain") for o in orders_map.values() if o.get("domain")), "")
        shop_domain = cfg.get("shop_domain") or inferred_domain or "my-shop.local"

        cur.execute(
            """
            INSERT INTO account_snapshots (
                scraped_at, shop_domain, available_balance, pending_settlement,
                pending_order_count, locked_amount, total_withdrawn, total_orders,
                completed_orders, total_sales, total_cost, total_profit, ledger_net_profit
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                raw.get("scraped_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                shop_domain,
                avail_bal,
                pend_amt,
                pend_cnt,
                locked_amt,
                tot_withdrawn,
                len(orders_map),
                len(comp_orders),
                tot_sales,
                tot_cost,
                tot_profit,
                led_net,
            ),
        )

        conn.commit()

        # Verify database contents
        print("=== SQLITE DATABASE BUILT SUCCESSFULLY ===")
        print("DB Path:", db_path)
        for tbl in ("orders", "ledger_entries", "withdrawals", "products", "account_snapshots"):
            cnt = cur.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            print(f"  Table {tbl:18s}: {cnt} rows")
        print("\n=== v_monthly_summary ===")
        for row in cur.execute("SELECT * FROM v_monthly_summary").fetchall():
            print(" ", row)
        print(f"\nReconciliation: OrdersProfit={tot_profit:.2f} | LedgerNet={led_net:.2f} | CashSum(Withdrawn+Locked+Avail+Pending)={tot_withdrawn + locked_amt + avail_bal + pend_amt:.2f}")
    finally:
        conn.close()


if __name__ == "__main__":
    raw_p = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_RAW_SCRAPE
    sup_p = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_RAW_SUPPLEMENT
    build_from_files(raw_p, sup_p, DB_PATH)
