"""批详情漏权益切流：读集合按轨分流，旧脏轨回刷拒绝。"""
from __future__ import annotations

from app.db import get_db
from services import btdet as core


def board():
    d = core.dashboard()
    d["cutover_fp"] = core.cutover_fp()
    d["reject_refresh"] = core.reject_refresh()
    return d


def append_cutover(ref_id: int, note: str = "") -> dict:
    with get_db() as conn:
        out = core.cutover(conn, int(ref_id), note or f"cutover-{ref_id}")
        conn.commit()
    d = board()
    d.update(out)
    d["ref_id"] = ref_id
    # 切流成功即实物对齐，不再错配
    d["panel_pack_mismatch"] = d.get("panel_pack_mismatch", False)
    return d


def stale_refresh_guard(lane: str = "", batch_id: int | None = None) -> dict:
    with get_db() as conn:
        guard = core.stale_refresh(conn, lane or core.OLD_TRACK, batch_id)
    guard["chip"] = core.panel_chip()
    return guard
