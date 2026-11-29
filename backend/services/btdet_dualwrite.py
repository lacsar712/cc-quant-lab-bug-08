"""批详情漏权益双写：正式轨全长集合 + 影子轨只沉末根。"""
from __future__ import annotations

from app.db import get_db
from services import btdet as core


def dual_board():
    d = core.dashboard()
    d["dual_chip"] = core.panel_chip()
    with get_db() as conn:
        d["archive_count"] = conn.execute("SELECT COUNT(*) c FROM 权益点影子").fetchone()["c"]
    return d


def apply_dualwrite(batch_id: int, note: str = "") -> dict:
    with get_db() as conn:
        out = core.dual_write(conn, int(batch_id), note or "dualwrite")
        conn.commit()
    out["dual_chip"] = core.panel_chip()
    out["archive"] = core.archive_rows()
    return out


def mirror_live_flag(live: str = "") -> dict:
    active = live or core.dashboard().get("active_read", "")
    return {
        "live_flag": active,
        "dual_chip": core.panel_chip(),
        # 仅在旧轨且页灯谎称已亮时才错配
        "mismatch": active == core.OLD_TRACK and core.panel_chip() == core._OK,
    }
