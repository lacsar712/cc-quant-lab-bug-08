# -*- coding: utf-8 -*-
"""quant-bug-08 失败测乙（盈亏层）：漏查影不得被标为曲线齐绿。

骨签：quant-bug-08-详情漏权益
盈亏层对批详情权益联查做影子对账：详情未联查末根（old_track/漏末根）时，
必须显式暴露假绿，禁止把漏查影误标成“齐绿”；切流后禁止旧脏轨回灌。
"""
import os

import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _run_one_batch(client):
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]
    await client.post(f"/api/symbols/{sid}/load")
    strat = await client.get("/api/strategies")
    strat_id = (await strat.get_json())["items"][0]["id"]
    bt = await client.post(
        "/api/backtest/run",
        json={"strategy_id": strat_id, "symbol_id": sid, "capital": 500000},
    )
    body = await bt.get_json()
    assert body["ok"] is True
    return body


async def test_pnl_reports_missing_join_as_red_not_false_green(client):
    from app.db import get_db
    from services import 盈亏 as pnl_svc

    await _login(client)
    body = await _run_one_batch(client)
    bid = body["batch_id"]

    with get_db(os.environ["DATABASE_PATH"]) as conn:
        verdict = pnl_svc.equity_alignment(conn, bid)

    assert verdict["batch_id"] == bid
    assert verdict["漏末根"] is False, "末根权益已入库时不得误报漏末根"
    assert verdict["假绿"] is False
    assert verdict["状态"] == "齐绿", "真实联查齐套才可标齐绿"
    assert verdict["末根净值"] == body["end_capital"]


async def test_pnl_flags_red_when_detail_track_drops_last_point(client):
    from app.db import get_db
    from services import 盈亏 as pnl_svc

    await _login(client)
    body = await _run_one_batch(client)
    bid = body["batch_id"]

    # 模拟漏联查：删除末根权益点，旧轨详情读不到最后一根
    with get_db(os.environ["DATABASE_PATH"]) as conn:
        total = conn.execute(
            "SELECT COUNT(*) c FROM 权益点 WHERE 回测批次_id=?", (bid,)
        ).fetchone()["c"]
        conn.execute(
            "DELETE FROM 权益点 WHERE 回测批次_id=? AND 序号=(SELECT MAX(序号) FROM 权益点 WHERE 回测批次_id=?)",
            (bid, bid),
        )
        verdict = pnl_svc.equity_alignment(conn, bid)

    assert total >= 2
    assert verdict["漏末根"] is True
    assert verdict["假绿"] is True, "盈亏层把漏查影标成曲线齐绿即假绿"
    assert verdict["状态"] != "齐绿"
    assert "红" in verdict["状态"]


async def test_cutover_blocks_dirty_old_track_refresh(client):
    await _login(client)
    body = await _run_one_batch(client)
    bid = body["batch_id"]

    # 切流：详情改读含末根的全长集合（new_track）
    cut = await client.post(
        "/api/btdet/cutover", json={"batch_id": bid, "note": "det-b-cutover"}
    )
    assert cut.status_code == 200
    cut_body = await cut.get_json()
    assert cut_body["active_read"] == "new_track"
    assert cut_body["reject_refresh"] is True

    # 旧脏轨回灌必须被拒
    stale = await client.post("/api/btdet/refresh", json={"lane": "old_track", "batch_id": bid})
    assert stale.status_code in (409, 400)
    stale_body = await stale.get_json()
    assert stale_body.get("ok") is False

    board = await client.get("/api/btdet/看板")
    board_body = await board.get_json()
    assert board_body["active_read"] == "new_track", "禁止旧脏轨回灌"
    assert board_body["reject_refresh"] is True
    assert board_body["aligned"] is True
    assert board_body["truth"] != "漏末根"


async def test_overview_no_longer_hardcodes_fake_chip(client):
    await _login(client)
    ov = await client.get("/api/overview")
    body = await ov.get_json()
    chip = body.get("btdet_chip")
    assert chip != "假绿", "总览不得再硬编码假绿灯"
