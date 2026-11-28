"""批详情漏权益审计汇总。"""
from __future__ import annotations

from services import btdet as core
from backend.services import btdet_cutover as cut
from backend.services import btdet_dualwrite as dual


def audit_summary():
    return {
        "core": core.dashboard(),
        "cutover": cut.board(),
        "dual": dual.dual_board(),
        "half": core.half_fix_display(),
    }
