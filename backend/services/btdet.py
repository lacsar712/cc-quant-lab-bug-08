"""批详情权益联查：双写两轨 + 切流分流的真实状态机。

轨别：
- old_track（半截沉归档）：只读末根；切流前的旧轨，页灯不得假绿。
- new_track（全长集合）：详情联查含末根的完整权益点集合，切流后正式轨。

双写：正式轨保留全长权益曲线，影子轨只沉末根一根，供对账。
切流后读集合按轨分流，旧脏轨回刷一律拒绝，禁止回灌。
"""
from __future__ import annotations

from app.db import get_db, row_to_dict
from services import 回测 as bt_svc
from services import 盈亏 as pnl_svc

_SLUG = "btdet"
_OK = "联查已亮"
_BAD = "漏末根"
OLD_TRACK = "old_track"
NEW_TRACK = "new_track"


def _boot(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS 规则键值(
               键 TEXT PRIMARY KEY, 值 TEXT NOT NULL,
               说明 TEXT, 更新时间 TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )
    # 影子轨：每个批次只沉末根一根
    conn.execute(
        """CREATE TABLE IF NOT EXISTS 权益点影子(
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               回测批次_id INTEGER NOT NULL UNIQUE,
               序号 INTEGER NOT NULL,
               时间 TEXT NOT NULL,
               净值 REAL NOT NULL,
               轨 TEXT NOT NULL DEFAULT 'last_root',
               生成时刻 TEXT NOT NULL DEFAULT (datetime('now'))
           )"""
    )


def _get(conn, k, default=""):
    _boot(conn)
    r = conn.execute("SELECT 值 FROM 规则键值 WHERE 键=?", (k,)).fetchone()
    return r[0] if r else default


def _set(conn, k, v):
    _boot(conn)
    conn.execute(
        "INSERT INTO 规则键值(键,值) VALUES (?,?) ON CONFLICT(键) DO UPDATE SET 值=excluded.值",
        (k, v),
    )


def _active(conn) -> str:
    return _get(conn, f"{_SLUG}_active", OLD_TRACK) or OLD_TRACK


def _reject(conn) -> bool:
    return _get(conn, f"{_SLUG}_reject_refresh", "0") == "1"


def panel_chip():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_chip", _BAD)


def truth_flag():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_truth", _BAD)


def dashboard(conn=None) -> dict:
    def _build(c):
        active = _active(c)
        aligned = active == NEW_TRACK and not _reject_stale_fp(c)
        chip = _get(c, f"{_SLUG}_chip", _BAD)
        truth = _get(c, f"{_SLUG}_truth", _BAD)
        return {
            "title": "批详情漏权益",
            "panel_chip": chip,
            "truth": truth,
            "active_read": active,
            "aligned": bool(aligned),
            # 仅当页灯亮但真相仍是漏末根时才是面板/实物错配（假绿）
            "panel_pack_mismatch": chip == _OK and truth == _BAD,
            "reject_refresh": _reject(c),
        }

    if conn is not None:
        return _build(conn)
    with get_db() as c:
        return _build(c)


def _reject_stale_fp(conn) -> bool:
    # 切流指纹仍为 stale-fp 视为未完成切流
    return _get(conn, f"{_SLUG}_cutover_fp", "stale-fp") == "stale-fp"


def commit_action(payload=None):
    """初始化/复位为诚实的旧轨态：不再只亮页灯掩盖漏末根。"""
    payload = payload or {}
    with get_db() as conn:
        _boot(conn)
        _set(conn, f"{_SLUG}_chip", _BAD)
        _set(conn, f"{_SLUG}_truth", _BAD)
        _set(conn, f"{_SLUG}_active", OLD_TRACK)
        _set(conn, f"{_SLUG}_bypass", "0")
        _set(conn, f"{_SLUG}_reject_refresh", "0")
        _set(conn, f"{_SLUG}_cutover_fp", "stale-fp")
        conn.commit()
    return {"ok": True, "chip": _BAD, "truth": _BAD, "title": "批详情漏权益"}


def half_fix_display():
    # 半截文案修复不改变真相，仍如实暴露漏末根
    snap = dashboard()
    return {"half_fixed": True, **snap}


def paint_panel_only():
    # 禁止只刷页灯：页灯必须跟真相一致
    with get_db() as conn:
        truth = _get(conn, f"{_SLUG}_truth", _BAD)
        _set(conn, f"{_SLUG}_chip", truth)
        conn.commit()
    return {"panel_only": False, **dashboard()}


def archive_rows(conn=None) -> list[dict]:
    def _q(c):
        _boot(c)
        rows = c.execute(
            "SELECT 键,值 FROM 规则键值 WHERE 键 LIKE ?",
            (f"{_SLUG}_archive_%",),
        ).fetchall()
        return [{"键": r[0], "值": r[1]} for r in rows]

    if conn is not None:
        return _q(conn)
    with get_db() as c:
        return _q(c)


def cutover_fp():
    with get_db() as conn:
        return _get(conn, f"{_SLUG}_cutover_fp", "stale-fp")


def reject_refresh():
    with get_db() as conn:
        return _reject(conn)


def reconcile_lane(note: str = "") -> dict:
    with get_db() as conn:
        _set(conn, f"{_SLUG}_lane_note", note[:120])
        conn.commit()
        snap = dashboard(conn)
    snap["archive"] = archive_rows()
    snap["reject_refresh"] = reject_refresh()
    snap["cutover_fp"] = cutover_fp()
    snap["note"] = note
    return snap


def shadow_last_root(conn, batch_id: int) -> dict | None:
    _boot(conn)
    row = conn.execute(
        "SELECT 回测批次_id, 序号, 时间, 净值, 轨 FROM 权益点影子 WHERE 回测批次_id=?",
        (batch_id,),
    ).fetchone()
    return row_to_dict(row)


def dual_write(conn, batch_id: int, note: str = "") -> dict:
    """双写两轨：正式轨全长曲线集，影子轨只沉末根。"""
    _boot(conn)
    last_eq = bt_svc.last_equity_point(conn, batch_id)
    if last_eq is None:
        return {"ok": False, "error": "批次无权益点，无法双写末根", "batch_id": batch_id}
    conn.execute(
        """INSERT INTO 权益点影子 (回测批次_id, 序号, 时间, 净值, 轨)
           VALUES (?,?,?,?,'last_root')
           ON CONFLICT(回测批次_id) DO UPDATE SET
             序号=excluded.序号, 时间=excluded.时间, 净值=excluded.净值, 轨=excluded.轨""",
        (batch_id, last_eq["序号"], last_eq["时间"], last_eq["净值"]),
    )
    _set(conn, f"{_SLUG}_archive_{batch_id}", "shadow-last-root")
    if note:
        _set(conn, f"{_SLUG}_lane_note", note[:120])
    shadow = shadow_last_root(conn, batch_id)
    count = conn.execute(
        "SELECT COUNT(*) c FROM 权益点影子 WHERE 回测批次_id=?", (batch_id,)
    ).fetchone()["c"]
    snap = dashboard(conn)
    return {
        "ok": True,
        "lanes": {"live": "full_set", "shadow": "last_root"},
        "shadow": {
            "batch_id": batch_id,
            "序号": shadow["序号"],
            "末根时间": shadow["时间"],
            "末根净值": shadow["净值"],
            "点数": count,
        },
        **snap,
    }


def cutover(conn, batch_id: int, note: str = "") -> dict:
    """切流：详情改读含末根的全长集合；对账不通过则拒绝切流。"""
    _boot(conn)
    verdict = pnl_svc.equity_alignment(conn, batch_id)
    if verdict["漏末根"]:
        return {"ok": False, "error": "末根权益未联查，禁止切流", "verdict": verdict}
    _set(conn, f"{_SLUG}_active", NEW_TRACK)
    _set(conn, f"{_SLUG}_reject_refresh", "1")
    _set(conn, f"{_SLUG}_cutover_fp", f"fresh-{batch_id}")
    _set(conn, f"{_SLUG}_chip", _OK)
    _set(conn, f"{_SLUG}_truth", _OK)
    if note:
        _set(conn, f"{_SLUG}_lane_note", note[:120])
    conn.commit()
    return {"ok": True, **dashboard(conn)}


def stale_refresh(conn, lane: str, batch_id: int | None = None) -> dict:
    """切流后旧脏轨回刷一律拒绝，禁止回灌。"""
    _boot(conn)
    active = _active(conn)
    if active == NEW_TRACK and lane == OLD_TRACK:
        return {
            "ok": False,
            "rejected": True,
            "code": 409,
            "error": "已切流新轨，旧脏轨回刷拒绝",
            "active_read": active,
            "batch_id": batch_id,
        }
    return {"ok": True, "rejected": False, "active_read": active, "batch_id": batch_id}
