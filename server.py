import calendar
import csv
import io
import json
import mimetypes
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import urllib.parse
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.stdout.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DB_PATH = os.path.join(BASE_DIR, "data", "reseller.db")
WEB_DIR = os.path.join(BASE_DIR, "web")
SYNC_SCRIPT = os.path.join(BASE_DIR, "scripts", "sync_from_edge.py")
SYNC_EGO_SCRIPT = os.path.join(BASE_DIR, "scripts", "sync_from_ego.mjs")
BUILD_DB_SCRIPT = os.path.join(BASE_DIR, "scripts", "build_db.py")


def load_config():
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


APP_CONFIG = load_config()
HOST = "127.0.0.1"
PORT = int(os.environ.get("DASHBOARD_PORT", str(APP_CONFIG.get("port", 8765))))


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def mask_account(acc: str) -> str:
    if not acc:
        return ""
    if "@" in acc:
        name, dom = acc.split("@", 1)
        if len(name) <= 2:
            return f"{name[0]}***@{dom}"
        return f"{name[:2]}***{name[-1]}@{dom}"
    if len(acc) >= 7:
        return f"{acc[:3]}****{acc[-4:]}"
    return acc


def query_monthly_data(conn):
    rows = conn.execute("SELECT * FROM v_monthly_summary ORDER BY month ASC").fetchall()
    last_date_row = conn.execute("SELECT MAX(order_date) AS max_d, MIN(order_date) AS min_d FROM orders").fetchone()
    max_d = last_date_row["max_d"] or ""
    latest_month = max_d[:7] if max_d else ""
    latest_day = int(max_d[8:10]) if len(max_d) >= 10 else 30

    # Ledger monthly breakdown
    led_rows = conn.execute(
        """
        SELECT
            entry_month AS month,
            ROUND(SUM(amount), 2) AS net_profit,
            ROUND(SUM(CASE WHEN type = 'order_profit' THEN amount ELSE 0 END), 2) AS gross_profit,
            ROUND(SUM(CASE WHEN type = 'refund_deduct' THEN amount ELSE 0 END), 2) AS refund_deduct,
            COUNT(*) AS entry_count
        FROM ledger_entries
        GROUP BY entry_month
        """
    ).fetchall()
    led_map = {r["month"]: dict(r) for r in led_rows}

    # Withdrawals monthly
    wd_rows = conn.execute(
        """
        SELECT withdraw_month AS month, ROUND(SUM(amount), 2) AS withdrawn_amount, COUNT(*) AS withdraw_count
        FROM withdrawals
        WHERE status = 'paid'
        GROUP BY withdraw_month
        """
    ).fetchall()
    wd_map = {r["month"]: dict(r) for r in wd_rows}

    result = []
    prev = None
    for r in rows:
        d = dict(r)
        ym = d["month"]
        y, m = int(ym[:4]), int(ym[5:7])
        days_in_month = calendar.monthrange(y, m)[1]
        is_partial = (ym == latest_month and latest_day < days_in_month)
        days_elapsed = latest_day if is_partial else days_in_month

        comp = d["completed_orders"] or 0
        tot = d["total_orders"] or 0
        sales = float(d["sales_amount"] or 0)
        cost = float(d["cost_amount"] or 0)
        profit = float(d["profit_amount"] or 0)

        d["days_in_month"] = days_in_month
        d["days_elapsed"] = days_elapsed
        d["is_partial_month"] = is_partial
        d["conversion_rate_pct"] = round(comp * 100.0 / tot, 1) if tot > 0 else 0.0
        d["cancel_rate_pct"] = round((d["canceled_orders"] or 0) * 100.0 / tot, 1) if tot > 0 else 0.0
        d["avg_order_value"] = round(sales / comp, 2) if comp > 0 else 0.0
        d["avg_order_profit"] = round(profit / comp, 2) if comp > 0 else 0.0
        d["daily_sales_avg"] = round(sales / days_elapsed, 2) if days_elapsed > 0 else 0.0
        d["daily_profit_avg"] = round(profit / days_elapsed, 2) if days_elapsed > 0 else 0.0
        d["projected_sales"] = round(d["daily_sales_avg"] * days_in_month, 2) if is_partial else sales
        d["projected_profit"] = round(d["daily_profit_avg"] * days_in_month, 2) if is_partial else profit

        if prev and prev["sales_amount"] > 0:
            d["mom_sales_pct"] = round((sales - prev["sales_amount"]) * 100.0 / prev["sales_amount"], 1)
            d["mom_daily_sales_pct"] = round((d["daily_sales_avg"] - prev["daily_sales_avg"]) * 100.0 / prev["daily_sales_avg"], 1) if prev["daily_sales_avg"] > 0 else None
        else:
            d["mom_sales_pct"] = None
            d["mom_daily_sales_pct"] = None

        if prev and prev["profit_amount"] > 0:
            d["mom_profit_pct"] = round((profit - prev["profit_amount"]) * 100.0 / prev["profit_amount"], 1)
            d["mom_daily_profit_pct"] = round((d["daily_profit_avg"] - prev["daily_profit_avg"]) * 100.0 / prev["daily_profit_avg"], 1) if prev["daily_profit_avg"] > 0 else None
        else:
            d["mom_profit_pct"] = None
            d["mom_daily_profit_pct"] = None

        led = led_map.get(ym, {})
        d["ledger_net_profit"] = led.get("net_profit", 0.0)
        d["refund_deduct"] = led.get("refund_deduct", 0.0)
        wd = wd_map.get(ym, {})
        d["withdrawn_amount"] = wd.get("withdrawn_amount", 0.0)
        d["withdraw_count"] = wd.get("withdraw_count", 0)

        result.append(d)
        prev = d
    return result


def build_overview(conn):
    snap = conn.execute("SELECT * FROM account_snapshots ORDER BY id DESC LIMIT 1").fetchone()
    snap_d = dict(snap) if snap else {}

    agg = conn.execute(
        """
        SELECT
            COUNT(*) AS total_orders,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
            SUM(CASE WHEN status = 'canceled' THEN 1 ELSE 0 END) AS canceled_orders,
            SUM(CASE WHEN status = 'refunded' THEN 1 ELSE 0 END) AS refunded_orders,
            ROUND(SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 2) AS total_sales,
            ROUND(SUM(CASE WHEN status = 'completed' THEN base_amount ELSE 0 END), 2) AS total_cost,
            ROUND(SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END), 2) AS total_profit,
            MIN(order_date) AS first_date,
            MAX(order_date) AS last_date,
            COUNT(DISTINCT CASE WHEN status = 'completed' THEN order_date END) AS active_days
        FROM orders
        """
    ).fetchone()
    agg_d = dict(agg)

    comp_qty = conn.execute("SELECT COALESCE(SUM(completed_quantity), 0) FROM products").fetchone()[0]
    led_stats = conn.execute(
        """
        SELECT
            ROUND(SUM(amount), 2) AS ledger_net_profit,
            ROUND(SUM(CASE WHEN status = 'withdrawn' THEN amount ELSE 0 END), 2) AS led_withdrawn,
            ROUND(SUM(CASE WHEN status = 'locked' THEN amount ELSE 0 END), 2) AS led_locked,
            ROUND(SUM(CASE WHEN status = 'available' THEN amount ELSE 0 END), 2) AS led_available,
            ROUND(SUM(CASE WHEN status = 'pending_confirm' THEN amount ELSE 0 END), 2) AS led_pending,
            SUM(CASE WHEN status = 'pending_confirm' THEN 1 ELSE 0 END) AS led_pending_cnt,
            ROUND(SUM(CASE WHEN type = 'refund_deduct' THEN amount ELSE 0 END), 2) AS refund_deduct_total,
            COUNT(*) AS total_entries
        FROM ledger_entries
        """
    ).fetchone()
    led_d = dict(led_stats)

    wd_agg = conn.execute(
        "SELECT COUNT(*) AS cnt, ROUND(COALESCE(SUM(amount), 0), 2) AS total, ROUND(AVG(processing_hours), 1) AS avg_hours FROM withdrawals WHERE status = 'paid'"
    ).fetchone()
    wd_pend = conn.execute(
        "SELECT COUNT(*) AS cnt, ROUND(COALESCE(SUM(amount), 0), 2) AS total FROM withdrawals WHERE status != 'paid'"
    ).fetchone()

    total_sales = float(agg_d["total_sales"] or 0)
    total_cost = float(agg_d["total_cost"] or 0)
    total_profit = float(agg_d["total_profit"] or 0)
    comp_orders = int(agg_d["completed_orders"] or 0)
    tot_orders = int(agg_d["total_orders"] or 0)
    margin_pct = round(total_profit * 100.0 / total_sales, 2) if total_sales > 0 else 0.0
    aov = round(total_sales / comp_orders, 2) if comp_orders > 0 else 0.0
    avg_profit = round(total_profit / comp_orders, 2) if comp_orders > 0 else 0.0

    # Calendar span
    cal_days = 1
    if agg_d["first_date"] and agg_d["last_date"]:
        d1 = date.fromisoformat(agg_d["first_date"])
        d2 = date.fromisoformat(agg_d["last_date"])
        cal_days = max(1, (d2 - d1).days + 1)

    monthly = query_monthly_data(conn)
    latest_m = monthly[-1] if monthly else None
    prev_m = monthly[-2] if len(monthly) >= 2 else None

    # Plus pricing evolution by month
    plus_evo = conn.execute(
        """
        SELECT
            order_month AS month,
            COUNT(*) AS cnt,
            ROUND(AVG(total_amount / CASE WHEN base_amount >= 200 THEN 2 ELSE 1 END), 2) AS avg_price,
            ROUND(AVG(profit_amount / CASE WHEN base_amount >= 200 THEN 2 ELSE 1 END), 2) AS avg_profit,
            ROUND(SUM(profit_amount) * 100.0 / SUM(total_amount), 2) AS margin_pct
        FROM orders
        WHERE status = 'completed' AND inferred_product = 'ChatGPT Plus 月卡（菲区官方）'
        GROUP BY order_month
        ORDER BY order_month ASC
        """
    ).fetchall()

    # Best day ever
    best_day = conn.execute(
        "SELECT date, sales_amount, profit_amount, completed_orders FROM v_daily_summary ORDER BY profit_amount DESC LIMIT 1"
    ).fetchone()

    # Product contribution highlights
    top_prods = conn.execute(
        """
        SELECT
            inferred_product AS product,
            COUNT(*) AS cnt,
            ROUND(SUM(total_amount), 2) AS sales,
            ROUND(SUM(profit_amount), 2) AS profit
        FROM orders
        WHERE status = 'completed'
        GROUP BY inferred_product
        ORDER BY profit DESC
        """
    ).fetchall()
    top_prod = dict(top_prods[0]) if top_prods else {}
    pro_summary = conn.execute(
        """
        SELECT COUNT(*) AS cnt, ROUND(COALESCE(SUM(total_amount), 0), 2) AS sales, ROUND(COALESCE(SUM(profit_amount), 0), 2) AS profit
        FROM orders
        WHERE status = 'completed' AND inferred_category = 'ChatGPT Pro'
        """
    ).fetchone()

    # Build sharp, actionable Chinese insights
    insights = []
    if latest_m and prev_m and latest_m["is_partial_month"]:
        pace_diff = latest_m.get("mom_daily_profit_pct")
        insights.append({
            "tag": "增长爆发",
            "tone": "positive",
            "title": f"{latest_m['month']} 前 {latest_m['days_elapsed']} 天日均利润 ¥{latest_m['daily_profit_avg']:.1f}，环比提速 +{pace_diff:.1f}%" if pace_diff and pace_diff > 0 else f"{latest_m['month']} 运行节奏",
            "detail": (
                f"{latest_m['month']} 仅过 {latest_m['days_elapsed']} 天已实现销售额 ¥{latest_m['sales_amount']:,.2f}、"
                f"净利润 ¥{latest_m['profit_amount']:,.2f}（已完成上月全月利润的 {latest_m['profit_amount']*100/prev_m['profit_amount']:.1f}%）。"
                f"按当前日均速度推算，全月预计销售额约 ¥{latest_m['projected_sales']:,.0f}、利润约 ¥{latest_m['projected_profit']:,.0f}。"
            ),
        })

    if len(monthly) >= 3:
        m_oct = next((m for m in monthly if m["month"] == "2026-10"), monthly[-3])
        m_nov = next((m for m in monthly if m["month"] == "2026-11"), monthly[-2])
        if m_oct and m_nov and m_oct["sales_amount"] > 0:
            s_chg = (m_nov["sales_amount"] - m_oct["sales_amount"]) * 100.0 / m_oct["sales_amount"]
            p_chg = (m_nov["profit_amount"] - m_oct["profit_amount"]) * 100.0 / m_oct["profit_amount"]
            margin_lift = m_nov["margin_pct"] - m_oct["margin_pct"]
            insights.append({
                "tag": "提价增效",
                "tone": "positive",
                "title": f"{m_nov['month']} 利润暴涨 +{p_chg:.1f}%，毛利率跃升至 {m_nov['margin_pct']:.2f}%",
                "detail": (
                    f"对比 {m_oct['month']}，{m_nov['month']} 销售额增长 {s_chg:+.1f}%（¥{m_oct['sales_amount']:,.0f} → ¥{m_nov['sales_amount']:,.0f}），"
                    f"但净利润大涨 {p_chg:+.1f}%（¥{m_oct['profit_amount']:,.0f} → ¥{m_nov['profit_amount']:,.0f}），毛利率提升 {margin_lift:+.2f} 个百分点。"
                    f"主因是主力款 ChatGPT Plus 菲区月卡售价稳步上调至 ¥149（单笔利润从 ¥18~¥20 提升至 ¥31）。"
                ),
            })

    codex_qty_row = conn.execute(
        "SELECT COALESCE(completed_quantity, 0) FROM products WHERE product_id = 14"
    ).fetchone()
    codex_qty = int(codex_qty_row[0]) if codex_qty_row else 0

    if top_prod and pro_summary:
        top_share = top_prod["profit"] * 100.0 / total_profit if total_profit > 0 else 0
        pro_avg = pro_summary["profit"] / pro_summary["cnt"] if pro_summary["cnt"] > 0 else 0
        insights.append({
            "tag": "核心结构",
            "tone": "info",
            "title": f"核心现金牛贡献 {top_share:.1f}% 利润，Pro 高客单利润惊人",
            "detail": (
                f"「{top_prod['product']}」成交 {top_prod['cnt']} 单，贡献销售额 ¥{top_prod['sales']:,.2f}、净利润 ¥{top_prod['profit']:,.2f}（占总利润 {top_share:.1f}%）。"
                f"ChatGPT Pro 系列虽仅 {pro_summary['cnt']} 单，但贡献了 ¥{pro_summary['profit']:,.2f} 利润（单均净利 ¥{pro_avg:.1f}）；"
                f"Codex 接码（{codex_qty} 件）作为低价引流品，近期降至 ¥6 后单笔利润仅 ¥0.5，适合搭配主推 Plus/Pro 提升客单。"
            ),
        })

    cancel_rate = round((agg_d["canceled_orders"] or 0) * 100.0 / tot_orders, 1) if tot_orders > 0 else 0
    avail_bal = float(snap_d.get("available_balance", led_d.get("led_available") or 0))
    locked_bal = float(snap_d.get("locked_amount", led_d.get("led_locked") or 0))
    pend_bal = float(snap_d.get("pending_settlement", led_d.get("led_pending") or 0))
    locked_note = f"另有 ¥{locked_bal:,.2f} 提现打款处理中、" if locked_bal > 0 else ""
    insights.append({
        "tag": "转化与资金",
        "tone": "warning",
        "title": f"取消率 {cancel_rate:.1f}%｜可提现 ¥{avail_bal:,.2f}" + (f" / 打款中 ¥{locked_bal:,.0f}" if locked_bal > 0 else ""),
        "detail": (
            f"历史共 {tot_orders} 笔订单中 {agg_d['canceled_orders']} 笔未支付取消、仅 {agg_d['refunded_orders']} 笔退款（扣回利润 ¥{abs(led_d.get('refund_deduct_total') or 0):.0f}），整体履约稳定。"
            f"目前可提现余额 ¥{avail_bal:,.2f}，{locked_note}另有 ¥{pend_bal:,.2f} 待 3 天结算期满自动入账，已打款 {wd_agg['cnt']} 笔平均约 {(wd_agg['avg_hours'] or 0)/24:.1f} 天到账。"
        ),
    })

    return {
        "shop_domain": snap_d.get("shop_domain") or APP_CONFIG.get("shop_domain") or "my-shop.local",
        "dashboard_title": APP_CONFIG.get("dashboard_title") or "AI 代充经营分析看板",
        "scraped_at": snap_d.get("scraped_at", ""),
        "date_range": {
            "first_date": agg_d["first_date"],
            "last_date": agg_d["last_date"],
            "calendar_days": cal_days,
            "active_days": agg_d["active_days"],
        },
        "kpi": {
            "total_sales": total_sales,
            "total_cost": total_cost,
            "total_profit": total_profit,
            "margin_pct": margin_pct,
            "total_orders": tot_orders,
            "completed_orders": comp_orders,
            "completed_quantity": comp_qty,
            "canceled_orders": int(agg_d["canceled_orders"] or 0),
            "refunded_orders": int(agg_d["refunded_orders"] or 0),
            "conversion_rate_pct": round(comp_orders * 100.0 / tot_orders, 1) if tot_orders > 0 else 0.0,
            "cancel_rate_pct": cancel_rate,
            "avg_order_value": aov,
            "avg_order_profit": avg_profit,
            "daily_avg_sales": round(total_sales / cal_days, 2),
            "daily_avg_profit": round(total_profit / cal_days, 2),
        },
        "cashflow": {
            "total_withdrawn": float(wd_agg["total"] or 0),
            "withdraw_count": int(wd_agg["cnt"] or 0),
            "pending_withdraw_count": int(wd_pend["cnt"] or 0),
            "locked_amount": locked_bal,
            "avg_withdraw_days": round((wd_agg["avg_hours"] or 0) / 24.0, 1),
            "available_balance": avail_bal,
            "pending_settlement": pend_bal,
            "pending_order_count": int(snap_d.get("pending_order_count", led_d.get("led_pending_cnt") or 0)),
            "ledger_net_profit": float(led_d.get("ledger_net_profit") or 0),
            "ledger_entries_count": int(led_d.get("total_entries") or 0),
            "reconciliation_diff": round(total_profit - float(led_d.get("ledger_net_profit") or 0), 2),
        },
        "current_month": latest_m,
        "previous_month": prev_m,
        "best_day": dict(best_day) if best_day else None,
        "plus_pricing_evolution": [dict(r) for r in plus_evo],
        "insights": insights,
    }


def build_daily(conn, month_filter="all"):
    where = ""
    params = []
    if month_filter and month_filter != "all":
        where = "WHERE order_month = ?"
        params.append(month_filter)

    rows = conn.execute(
        f"""
        SELECT
            order_date AS date,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_orders,
            SUM(CASE WHEN status = 'canceled' THEN 1 ELSE 0 END) AS canceled_orders,
            ROUND(SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 2) AS sales_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN base_amount ELSE 0 END), 2) AS cost_amount,
            ROUND(SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END), 2) AS profit_amount
        FROM orders
        {where}
        GROUP BY order_date
        ORDER BY order_date ASC
        """,
        params,
    ).fetchall()
    day_map = {r["date"]: dict(r) for r in rows}

    # Fill continuous dates for clean timeline
    series = []
    if rows:
        start_d = date.fromisoformat(rows[0]["date"])
        end_d = date.fromisoformat(rows[-1]["date"])
        cur_d = start_d
        while cur_d <= end_d:
            ds = cur_d.isoformat()
            item = day_map.get(ds, {
                "date": ds,
                "completed_orders": 0,
                "canceled_orders": 0,
                "sales_amount": 0.0,
                "cost_amount": 0.0,
                "profit_amount": 0.0,
            })
            item["margin_pct"] = round(item["profit_amount"] * 100.0 / item["sales_amount"], 1) if item["sales_amount"] > 0 else 0.0
            series.append(item)
            cur_d += timedelta(days=1)

    # Hourly distribution (completed orders)
    h_where = "WHERE status = 'completed'" + (" AND order_month = ?" if month_filter and month_filter != "all" else "")
    hour_rows = conn.execute(
        f"""
        SELECT
            order_hour AS hour,
            COUNT(*) AS orders,
            ROUND(SUM(total_amount), 2) AS sales,
            ROUND(SUM(profit_amount), 2) AS profit
        FROM orders
        {h_where}
        GROUP BY order_hour
        ORDER BY order_hour ASC
        """,
        params,
    ).fetchall()
    hour_map = {r["hour"]: dict(r) for r in hour_rows}
    hourly = [
        hour_map.get(h, {"hour": h, "orders": 0, "sales": 0.0, "profit": 0.0})
        for h in range(24)
    ]

    # Weekday distribution (0=Mon..6=Sun)
    wd_agg = {i: {"weekday": i, "label": lbl, "orders": 0, "sales": 0.0, "profit": 0.0}
              for i, lbl in enumerate(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])}
    for item in day_map.values():
        w = date.fromisoformat(item["date"]).weekday()
        wd_agg[w]["orders"] += item["completed_orders"]
        wd_agg[w]["sales"] = round(wd_agg[w]["sales"] + item["sales_amount"], 2)
        wd_agg[w]["profit"] = round(wd_agg[w]["profit"] + item["profit_amount"], 2)

    return {
        "month": month_filter,
        "daily": series,
        "hourly": hourly,
        "weekday": [wd_agg[i] for i in range(7)],
    }


def build_products(conn, month_filter="all"):
    where = "WHERE status = 'completed'"
    params = []
    if month_filter and month_filter != "all":
        where += " AND order_month = ?"
        params.append(month_filter)

    prod_rows = conn.execute(
        f"""
        SELECT
            inferred_product AS product,
            inferred_category AS category,
            COUNT(*) AS orders,
            ROUND(SUM(total_amount), 2) AS sales,
            ROUND(SUM(base_amount), 2) AS cost,
            ROUND(SUM(profit_amount), 2) AS profit
        FROM orders
        {where}
        GROUP BY inferred_product, inferred_category
        ORDER BY profit DESC
        """,
        params,
    ).fetchall()

    tot_sales = sum(float(r["sales"]) for r in prod_rows) or 1.0
    tot_profit = sum(float(r["profit"]) for r in prod_rows) or 1.0
    by_product = []
    for r in prod_rows:
        d = dict(r)
        d["margin_pct"] = round(d["profit"] * 100.0 / d["sales"], 2) if d["sales"] > 0 else 0.0
        d["avg_price"] = round(d["sales"] / d["orders"], 2) if d["orders"] > 0 else 0.0
        d["avg_profit"] = round(d["profit"] / d["orders"], 2) if d["orders"] > 0 else 0.0
        d["sales_share_pct"] = round(d["sales"] * 100.0 / tot_sales, 1)
        d["profit_share_pct"] = round(d["profit"] * 100.0 / tot_profit, 1)
        by_product.append(d)

    catalog = [
        dict(r)
        for r in conn.execute(
            """
            SELECT * FROM products
            ORDER BY completed_quantity DESC, unit_profit DESC
            """
        ).fetchall()
    ]

    return {
        "month": month_filter,
        "by_product": by_product,
        "catalog": catalog,
    }


def build_orders(conn, qs):
    month = qs.get("month", ["all"])[0]
    status = qs.get("status", ["all"])[0]
    category = qs.get("category", ["all"])[0]
    q = qs.get("q", [""])[0].strip()
    sort = qs.get("sort", ["created_at_desc"])[0]
    page = max(1, int(qs.get("page", ["1"])[0] or 1))
    page_size = min(200, max(10, int(qs.get("page_size", ["20"])[0] or 20)))

    conds = []
    params = []
    if month and month != "all":
        conds.append("order_month = ?")
        params.append(month)
    if status and status != "all":
        conds.append("status = ?")
        params.append(status)
    if category and category != "all":
        conds.append("inferred_category = ?")
        params.append(category)
    if q:
        conds.append("(order_no LIKE ? OR inferred_product LIKE ? OR buyer_label LIKE ?)")
        like = f"%{q}%"
        params.extend([like, like, like])

    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    order_by_map = {
        "created_at_desc": "created_at DESC",
        "created_at_asc": "created_at ASC",
        "amount_desc": "total_amount DESC, created_at DESC",
        "profit_desc": "profit_amount DESC, created_at DESC",
    }
    order_by = order_by_map.get(sort, "created_at DESC")

    summary = conn.execute(
        f"""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_count,
            ROUND(COALESCE(SUM(CASE WHEN status = 'completed' THEN total_amount ELSE 0 END), 0), 2) AS sales,
            ROUND(COALESCE(SUM(CASE WHEN status = 'completed' THEN base_amount ELSE 0 END), 0), 2) AS cost,
            ROUND(COALESCE(SUM(CASE WHEN status = 'completed' THEN profit_amount ELSE 0 END), 0), 2) AS profit
        FROM orders
        {where}
        """,
        params,
    ).fetchone()

    offset = (page - 1) * page_size
    rows = conn.execute(
        f"SELECT * FROM orders {where} ORDER BY {order_by} LIMIT ? OFFSET ?",
        params + [page_size, offset],
    ).fetchall()

    categories = [
        r[0] for r in conn.execute("SELECT DISTINCT inferred_category FROM orders ORDER BY inferred_category").fetchall()
    ]

    return {
        "page": page,
        "page_size": page_size,
        "total": summary["total"],
        "summary": dict(summary),
        "categories": categories,
        "items": [dict(r) for r in rows],
    }


def build_ledger(conn, qs):
    month = qs.get("month", ["all"])[0]
    status = qs.get("status", ["all"])[0]
    ltype = qs.get("type", ["all"])[0]
    page = max(1, int(qs.get("page", ["1"])[0] or 1))
    page_size = min(200, max(10, int(qs.get("page_size", ["20"])[0] or 20)))

    conds = []
    params = []
    if month and month != "all":
        conds.append("entry_month = ?")
        params.append(month)
    if status and status != "all":
        conds.append("status = ?")
        params.append(status)
    if ltype and ltype != "all":
        conds.append("type = ?")
        params.append(ltype)

    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    summary = conn.execute(
        f"SELECT COUNT(*) AS total, ROUND(COALESCE(SUM(amount), 0), 2) AS total_amount FROM ledger_entries {where}",
        params,
    ).fetchone()

    offset = (page - 1) * page_size
    rows = conn.execute(
        f"SELECT * FROM ledger_entries {where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
        params + [page_size, offset],
    ).fetchall()

    return {
        "page": page,
        "page_size": page_size,
        "total": summary["total"],
        "summary": dict(summary),
        "items": [dict(r) for r in rows],
    }


def build_withdrawals(conn):
    rows = conn.execute("SELECT * FROM withdrawals ORDER BY created_at DESC").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["account_masked"] = mask_account(d.get("account", ""))
        items.append(d)
    paid_items = [x for x in items if x["status"] == "paid"]
    pending_items = [x for x in items if x["status"] != "paid"]
    total = round(sum(x["amount"] for x in paid_items), 2)
    pending_total = round(sum(x["amount"] for x in pending_items), 2)
    avg_h = round(sum(x["processing_hours"] or 0 for x in paid_items) / len(paid_items), 1) if paid_items else 0
    return {
        "total_amount": total,
        "pending_amount": pending_total,
        "paid_count": len(paid_items),
        "pending_count": len(pending_items),
        "count": len(items),
        "avg_processing_hours": avg_h,
        "items": items,
    }


def export_csv(conn, table):
    buf = io.StringIO()
    writer = csv.writer(buf)
    if table == "orders":
        writer.writerow(["订单号", "状态", "推算商品", "分类", "成交金额(CNY)", "进货成本(CNY)", "净利润(CNY)", "毛利率(%)", "利润状态", "买家", "下单时间", "支付时间"])
        rows = conn.execute("SELECT order_no, status, inferred_product, inferred_category, total_amount, base_amount, profit_amount, margin_rate, profit_status, buyer_label, created_at, paid_at FROM orders ORDER BY created_at DESC").fetchall()
        for r in rows:
            writer.writerow(list(r))
    else:
        writer.writerow(["流水ID", "关联订单ID", "类型", "金额(CNY)", "状态", "提现单ID", "可用时间", "创建时间"])
        rows = conn.execute("SELECT id, order_id, type, amount, status, withdraw_request_id, available_at, created_at FROM ledger_entries ORDER BY created_at DESC").fetchall()
        for r in rows:
            writer.writerow(list(r))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data, content_type, filename=None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path.startswith("/api/"):
            try:
                conn = get_conn()
                try:
                    if path == "/api/overview":
                        self._send_json(build_overview(conn))
                    elif path == "/api/monthly":
                        self._send_json({"months": query_monthly_data(conn)})
                    elif path == "/api/daily":
                        self._send_json(build_daily(conn, qs.get("month", ["all"])[0]))
                    elif path == "/api/products":
                        self._send_json(build_products(conn, qs.get("month", ["all"])[0]))
                    elif path == "/api/orders":
                        self._send_json(build_orders(conn, qs))
                    elif path == "/api/ledger":
                        self._send_json(build_ledger(conn, qs))
                    elif path == "/api/withdrawals":
                        self._send_json(build_withdrawals(conn))
                    elif path == "/api/export/orders.csv":
                        self._send_bytes(export_csv(conn, "orders"), "text/csv; charset=utf-8", "chatgpt_orders.csv")
                    elif path == "/api/export/ledger.csv":
                        self._send_bytes(export_csv(conn, "ledger"), "text/csv; charset=utf-8", "chatgpt_ledger.csv")
                    else:
                        self._send_json({"error": "Not found"}, 404)
                finally:
                    conn.close()
            except Exception as e:
                self._send_json({"error": str(e)}, 500)
            return

        # Serve static frontend files
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        safe_path = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not safe_path.startswith(os.path.normpath(WEB_DIR)) or not os.path.isfile(safe_path):
            self._send_json({"error": "File not found"}, 404)
            return
        mime, _ = mimetypes.guess_type(safe_path)
        if safe_path.endswith(".js"):
            mime = "application/javascript; charset=utf-8"
        elif safe_path.endswith(".css"):
            mime = "text/css; charset=utf-8"
        elif safe_path.endswith(".html"):
            mime = "text/html; charset=utf-8"
        with open(safe_path, "rb") as f:
            self._send_bytes(f.read(), mime or "application/octet-stream")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/sync":
            try:
                ego_bin = shutil.which("ego-browser")
                if not ego_bin:
                    cand = os.path.expandvars(r"%USERPROFILE%\.local\share\ego\active_version_dir\ego-browser.exe")
                    if os.path.isfile(cand):
                        ego_bin = cand
                if not ego_bin:
                    self._send_json({"ok": False, "error": "未找到 ego-browser 可执行文件，请确认已安装 ego lite。"}, 500)
                    return

                ego_uri = pathlib.Path(SYNC_EGO_SCRIPT).resolve().as_uri()
                proc = subprocess.run(
                    [ego_bin, "nodejs", "-e", f"await import('{ego_uri}')"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=180,
                )
                if proc.returncode != 0:
                    err_msg = (proc.stderr or proc.stdout or "ego-browser 返回非零退出码").strip()
                    self._send_json({"ok": False, "error": err_msg[-1000:]}, 500)
                    return
                proc2 = subprocess.run(
                    [sys.executable, BUILD_DB_SCRIPT],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=60,
                )
                if proc2.returncode != 0:
                    err_msg = (proc2.stderr or proc2.stdout or "build_db 入库失败").strip()
                    self._send_json({"ok": False, "error": err_msg[-1000:]}, 500)
                else:
                    self._send_json({"ok": True, "log": (proc.stderr + "\n" + proc.stdout + "\n" + proc2.stdout)[-2000:]})
            except Exception as e:
                self._send_json({"ok": False, "error": str(e)}, 500)
            return
        self._send_json({"error": "Not found"}, 404)


def main():
    if not os.path.exists(DB_PATH):
        print(f"ERROR: Database not found at {DB_PATH}")
        sys.exit(1)
    server = ThreadingHTTPServer((HOST, PORT), DashboardHandler)
    print(f"ChatGPT 代充经营分析看板已启动 -> http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
