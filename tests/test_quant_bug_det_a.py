# -*- coding: utf-8 -*-
"""quant-bug-08 失败测甲（回测层）：批详情必须联查末根权益点。

骨签：quant-bug-08-详情漏权益
半修（只改详情文案/只亮页灯）不得通过：详情数据必须真实联查权益点末根，
曲线末点、批次结束资金、详情末权益三者一致。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _prep(client):
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]
    load = await client.post(f"/api/symbols/{sid}/load")
    assert load.status_code == 200
    strat = await client.get("/api/strategies")
    strat_id = (await strat.get_json())["items"][0]["id"]
    return sid, strat_id


async def _run_batch(client, sid, strat_id, capital=500000):
    bt = await client.post(
        "/api/backtest/run",
        json={"strategy_id": strat_id, "symbol_id": sid, "capital": capital},
    )
    assert bt.status_code == 200
    body = await bt.get_json()
    assert body.get("ok") is True
    return body


async def test_batch_detail_joins_last_equity_point(client):
    await _login(client)
    sid, strat_id = await _prep(client)
    bt = await _run_batch(client, sid, strat_id)
    bid = bt["batch_id"]

    curve_resp = await client.get(f"/api/backtest/batches/{bid}/equity")
    points = (await curve_resp.get_json())["points"]
    assert points, "权益曲线不应为空"
    last_point = points[-1]

    detail_resp = await client.get(f"/api/backtest/batches/{bid}")
    assert detail_resp.status_code == 200, "批详情接口缺失即漏联查"
    detail = await detail_resp.get_json()

    last_eq = detail.get("末根权益")
    assert last_eq is not None, "批详情漏联查末根权益点"
    assert last_eq["序号"] == last_point["序号"]
    assert last_eq["时间"] == last_point["时间"]
    assert last_eq["净值"] == last_point["净值"], "详情末权益与曲线末点脱节"
    assert detail["batch"]["结束资金"] == last_point["净值"] == bt["end_capital"], "表与曲线脱节"
    assert detail.get("权益点数") == len(points)
    assert detail.get("齐套") is True


async def test_batch_list_carries_last_equity_keeps_order(client):
    await _login(client)
    sid, strat_id = await _prep(client)
    first = await _run_batch(client, sid, strat_id)
    second = await _run_batch(client, sid, strat_id)

    resp = await client.get("/api/backtest/batches")
    items = (await resp.get_json())["items"]
    ids = [b["id"] for b in items]
    assert ids == sorted(ids, reverse=True), "列表排序/分页口径不得改动"

    for bt in (first, second):
        row = next(b for b in items if b["id"] == bt["batch_id"])
        assert row.get("末根净值") == bt["end_capital"], "页面列表须见末根权益"
        assert row.get("末根时间"), "列表须带末根时间"


async def test_unknown_batch_detail_returns_404(client):
    await _login(client)
    resp = await client.get("/api/backtest/batches/999999")
    assert resp.status_code == 404
