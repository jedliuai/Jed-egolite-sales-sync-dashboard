"""
Generate a purely synthetic demo SQLite database (data/reseller.db) so anyone cloning
this repository can immediately preview the full analytics dashboard without real data.

Safety: Refuses to overwrite an existing data/reseller.db unless --force is passed.
"""

import os
import random
import sqlite3
import sys
from datetime import datetime, timedelta

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "reseller.db")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_db  # noqa: E402

DEMO_PRODUCTS = [
    (1, "chatgpt-plus", "ChatGPT Plus 月卡（菲区官方）", "ChatGPT Plus", 118.0, 149.0, 50),
    (10, "chatgpt-plus-ios", "ChatGPT Plus 月卡（iOS礼品卡）", "ChatGPT Plus", 128.0, 158.0, 12),
    (11, "chatgpt-pro-5x", "ChatGPT 5X Pro 月卡", "ChatGPT Pro", 639.0, 798.0, 4),
    (12, "chatgpt-pro-10x", "ChatGPT Pro 10x 月卡", "ChatGPT Pro", 1070.0, 1378.0, 2),
    (16, "claude-api-100", "Claude 中转站 100美金 API", "Claude 系列", 85.0, 128.0, 8),
    (14, "codex-sms", "Codex 接码验证（美国号码）", "Codex 接码", 5.5, 6.9, 28),
    (9, "apple-id", "美区/港区 Apple ID", "Apple ID", 16.0, 26.8, 6),
]


def main():
    if os.path.exists(DB_PATH) and "--force" not in sys.argv:
        print(f"Refusing to overwrite existing database at {DB_PATH}.")
        print("Pass --force if you intentionally want to replace it with synthetic demo data.")
        sys.exit(1)

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    rng = random.Random(42)
    conn = sqlite3.connect(DB_PATH)
    try:
        build_db.init_schema(conn)
        cur = conn.cursor()

        start = datetime(2026, 9, 15, 10, 0, 0)
        end = datetime(2026, 12, 15, 20, 0, 0)
        cur_dt = start

        weights = [p[6] for p in DEMO_PRODUCTS]
        order_idx = 1
        ledger_id = 1000
        prod_counts = {p[0]: 0 for p in DEMO_PRODUCTS}

        total_sales = total_cost = total_profit = 0.0
        comp_cnt = tot_cnt = 0
        pending_amt = 0.0
        pending_cnt = 0
        available_amt = 0.0
        withdrawn_amt = 0.0

        while cur_dt <= end:
            # Simulate realistic monthly growth
            day_orders = 1 if cur_dt.month == 9 else (2 if cur_dt.month == 10 else (3 if cur_dt.month == 11 else 6))
            for _ in range(rng.randint(max(0, day_orders - 1), day_orders + 2)):
                hour = rng.choices([9, 10, 11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22], k=1)[0]
                ts = cur_dt.replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))
                prod = rng.choices(DEMO_PRODUCTS, weights=weights, k=1)[0]
                pid, slug, title, cat, cost, price, _ = prod
                # Simulate early promotional pricing in Sep/Oct
                if pid == 1 and ts.month <= 10:
                    price = 138.0
                profit = round(price - cost, 2)
                margin = round(profit * 100.0 / price, 2)
                status = "canceled" if rng.random() < 0.16 else "completed"
                order_no = f"DEMO{ts.strftime('%Y%m%d%H%M%S')}{order_idx:04d}"
                iso = ts.strftime("%Y-%m-%dT%H:%M:%S+08:00")
                avail_iso = (ts + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S+08:00")

                days_ago = (end - ts).days
                if status == "completed":
                    if days_ago < 3:
                        p_status, l_status = "pending", "pending_confirm"
                        pending_amt += profit
                        pending_cnt += 1
                    elif days_ago < 10:
                        p_status, l_status = "credited", "available"
                        available_amt += profit
                    else:
                        p_status, l_status = "credited", "withdrawn"
                        withdrawn_amt += profit
                    total_sales += price
                    total_cost += cost
                    total_profit += profit
                    comp_cnt += 1
                    prod_counts[pid] += 1
                    cur.execute(
                        """
                        INSERT INTO ledger_entries (
                            id, order_id, type, amount, currency, status,
                            withdraw_request_id, available_at, created_at, entry_month, entry_date
                        ) VALUES (?, ?, 'order_profit', ?, 'CNY', ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            ledger_id,
                            order_idx,
                            profit,
                            l_status,
                            101 if l_status == "withdrawn" else None,
                            avail_iso,
                            iso,
                            iso[:7],
                            iso[:10],
                        ),
                    )
                    ledger_id += 1
                else:
                    p_status = "unavailable"

                cur.execute(
                    """
                    INSERT INTO orders (
                        order_no, status, currency, total_amount, base_amount, profit_amount,
                        margin_rate, profit_status, domain, buyer_label, items_count,
                        inferred_product, inferred_category, created_at, paid_at,
                        order_month, order_date, order_hour
                    ) VALUES (?, ?, 'CNY', ?, ?, ?, ?, ?, 'demo-shop.example.com', 'u***@example.com', 1, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_no,
                        status,
                        price,
                        cost,
                        profit,
                        margin,
                        p_status,
                        title,
                        cat,
                        iso,
                        iso if status == "completed" else None,
                        iso[:7],
                        iso[:10],
                        hour,
                    ),
                )
                order_idx += 1
                tot_cnt += 1
            cur_dt += timedelta(days=1)

        # Insert demo products
        for pid, slug, title, cat, cost, price, _ in DEMO_PRODUCTS:
            up = round(price - cost, 2)
            mr = round(up * 100.0 / price, 2)
            cnt = prod_counts[pid]
            cur.execute(
                """
                INSERT INTO products (
                    product_id, slug, title, settlement_price, selling_price,
                    unit_profit, margin_rate, is_active, is_listed,
                    completed_orders, completed_quantity
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?)
                """,
                (pid, slug, title, cost, price, up, mr, cnt, cnt),
            )

        # Insert synthetic withdrawal records totaling withdrawn_amt
        w1 = round(withdrawn_amt * 0.45, 2)
        w2 = round(withdrawn_amt - w1, 2)
        cur.execute(
            """
            INSERT INTO withdrawals (id, amount, currency, channel, account, payee_name, status, created_at, processed_at, withdraw_month, processing_hours)
            VALUES (101, ?, 'CNY', 'alipay', 'demo***@example.com', 'Demo User', 'paid', '2026-11-15T14:00:00+08:00', '2026-11-18T10:00:00+08:00', '2026-11', 68.0),
                   (102, ?, 'CNY', 'alipay', 'demo***@example.com', 'Demo User', 'paid', '2026-12-05T15:00:00+08:00', '2026-12-08T11:00:00+08:00', '2026-12', 68.0)
            """,
            (w1, w2),
        )

        cur.execute(
            """
            INSERT INTO account_snapshots (
                scraped_at, shop_domain, available_balance, pending_settlement,
                pending_order_count, locked_amount, total_withdrawn, total_orders,
                completed_orders, total_sales, total_cost, total_profit, ledger_net_profit
            ) VALUES (?, 'demo-shop.example.com', ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                end.strftime("%Y-%m-%d %H:%M:%S"),
                round(available_amt, 2),
                round(pending_amt, 2),
                pending_cnt,
                round(withdrawn_amt, 2),
                tot_cnt,
                comp_cnt,
                round(total_sales, 2),
                round(total_cost, 2),
                round(total_profit, 2),
                round(total_profit, 2),
            ),
        )

        conn.commit()
        print(f"Synthetic demo DB created at {DB_PATH}: {tot_cnt} orders ({comp_cnt} completed), Sales=¥{total_sales:,.2f}, Profit=¥{total_profit:,.2f}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
