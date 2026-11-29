"""盈亏日结生成。"""
from __future__ import annotations

from datetime import date

from app.db import rows_to_list
from services import 回测 as bt_svc


def list_daily_pnl(conn, limit: int = 60) -> list[dict]:
    cur = conn.execute(
        """SELECT id, 交易日, 实现盈亏, 浮动盈亏, 手续费合计, 净盈亏, 收盘权益, 生成时刻
           FROM 盈亏日结 ORDER BY 交易日 DESC LIMIT ?""",
        (limit,),
    )
    return rows_to_list(cur)


def generate_daily_settlement(conn, trade_day: str | None = None) -> dict:
    day = trade_day or date.today().isoformat()
    realized = conn.execute(
        """SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='已平'
           AND date(开仓时间)=date(?)""",
        (day,),
    ).fetchone()["s"]
    floating = conn.execute(
        "SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='持仓'"
    ).fetchone()["s"]
    fees = conn.execute(
        """SELECT COALESCE(SUM(手续费),0) s FROM 仿真成交
           WHERE date(成交时间)=date(?)""",
        (day,),
    ).fetchone()["s"]
    net = realized + floating - fees
    last_eq = conn.execute(
        "SELECT 收盘权益 FROM 盈亏日结 ORDER BY 交易日 DESC LIMIT 1"
    ).fetchone()
    base = float(last_eq["收盘权益"]) if last_eq else 1_000_000.0
    close_eq = round(base + net, 2)
    exists = conn.execute("SELECT id FROM 盈亏日结 WHERE 交易日=?", (day,)).fetchone()
    if exists:
        conn.execute(
            """UPDATE 盈亏日结 SET 实现盈亏=?, 浮动盈亏=?, 手续费合计=?, 净盈亏=?, 收盘权益=?,
               生成时刻=datetime('now') WHERE 交易日=?""",
            (realized, floating, fees, net, close_eq, day),
        )
    else:
        conn.execute(
            """INSERT INTO 盈亏日结 (交易日, 实现盈亏, 浮动盈亏, 手续费合计, 净盈亏, 收盘权益)
               VALUES (?,?,?,?,?,?)""",
            (day, realized, floating, fees, net, close_eq),
        )
    row = conn.execute("SELECT * FROM 盈亏日结 WHERE 交易日=?", (day,)).fetchone()
    return {k: row[k] for k in row.keys()}


def equity_alignment(conn, batch_id: int) -> dict:
    """盈亏层影子对账：核对批详情末根权益点是否真实联查。

    漏联查（末根缺失或与批次结束资金脱节）必须显式报红，
    禁止把漏查影误标成曲线齐绿（假绿）。
    """
    batch = conn.execute(
        "SELECT id, 结束资金 FROM 回测批次 WHERE id=?", (batch_id,)
    ).fetchone()
    last_eq = bt_svc.last_equity_point(conn, batch_id)
    if batch is None:
        return {
            "batch_id": batch_id,
            "漏末根": True,
            "假绿": True,
            "状态": "待核红",
            "末根净值": None,
        }
    end_cap = batch["结束资金"]
    missing = last_eq is None or end_cap is None or round(float(last_eq["净值"]), 2) != round(float(end_cap), 2)
    if missing:
        return {
            "batch_id": batch_id,
            "漏末根": True,
            "假绿": True,
            "状态": "漏末根红",
            "末根净值": None if last_eq is None else last_eq["净值"],
        }
    return {
        "batch_id": batch_id,
        "漏末根": False,
        "假绿": False,
        "状态": "齐绿",
        "末根净值": last_eq["净值"],
        "末根时间": last_eq["时间"],
    }


def pnl_overview(conn) -> dict:
    latest = conn.execute(
        "SELECT * FROM 盈亏日结 ORDER BY 交易日 DESC LIMIT 1"
    ).fetchone()
    week = conn.execute(
        """SELECT COALESCE(SUM(净盈亏),0) s FROM 盈亏日结
           WHERE 交易日 >= date('now', '-7 day')"""
    ).fetchone()["s"]
    if not latest:
        return {"today_net": 0, "week_net": week, "equity": 1_000_000}
    return {
        "today_net": latest["净盈亏"],
        "week_net": week,
        "equity": latest["收盘权益"],
        "trade_day": latest["交易日"],
    }