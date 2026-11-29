# -*- coding: utf-8 -*-
"""quant-bug-08 失败测丙（争用/双写/影子）：跑批与读详情并发不得互盖。

骨签：quant-bug-08-详情漏权益
双写两轨：正式轨写全长权益集合，影子轨只沉末根；切流后读集合按轨分流，
半截沉归档只读末根，且禁止旧脏轨回灌。
"""
import asyncio

import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _prep(client):
    sym = await client.get("/api/symbols")
    sid = (await sym.get_json())["items"][0]["id"]
    await client.post(f"/api/symbols/{sid}/load")
    strat = await client.get("/api/strategies")
    strat_id = (await strat.get_json())["items"][0]["id"]
    return sid, strat_id


async def test_concurrent_run_and_detail_read_do_not_overwrite(client):
    await _login(client)
    sid, strat_id = await _prep(client)

    async def run_one(i):
        resp = await client.post(
            "/api/backtest/run",
            json={"strategy_id": strat_id, "symbol_id": sid, "capital": 500000 + i},
        )
        assert resp.status_code == 200
        return (await resp.get_json())["batch_id"]

    batch_ids = await asyncio.gather(*(run_one(i) for i in range(3)))
    assert len(set(batch_ids)) == 3, "并发跑批批次不得互盖"

    async def read_detail(bid):
        resp = await client.get(f"/api/backtest/batches/{bid}")
        assert resp.status_code == 200
        body = await resp.get_json()
        curve = await client.get(f"/api/backtest/batches/{bid}/equity")
        points = (await curve.get_json())["points"]
        assert body["末根权益"]["净值"] == points[-1]["净值"]
        assert body["batch"]["结束资金"] == points[-1]["净值"]
        return body

    details = await asyncio.gather(*(read_detail(bid) for bid in batch_ids))
    end_caps = [d["batch"]["结束资金"] for d in details]
    assert len(set(end_caps)) == 3, "并发读详情不得串批互盖"


async def test_dualwrite_shadow_keeps_only_last_root(client):
    await _login(client)
    sid, strat_id = await _prep(client)
    bt = await client.post(
        "/api/backtest/run",
        json={"strategy_id": strat_id, "symbol_id": sid, "capital": 500000},
    )
    body = await bt.get_json()
    bid = body["batch_id"]

    resp = await client.post("/api/btdet/dualwrite", json={"batch_id": bid, "note": "det-c-shadow"})
    assert resp.status_code == 200
    out = await resp.get_json()
    assert out["ok"] is True
    assert out["lanes"]["live"] == "full_set", "正式轨只读全长曲线集"
    assert out["lanes"]["shadow"] == "last_root", "半截沉归档只读末根"
    assert out["shadow"]["batch_id"] == bid
    assert out["shadow"]["末根净值"] == body["end_capital"]
    assert out["shadow"]["点数"] == 1, "影子轨只沉末根一根"

    # 双写后正式轨数据完整无损
    curve = await client.get(f"/api/backtest/batches/{bid}/equity")
    points = (await curve.get_json())["points"]
    assert len(points) >= 10
    detail = await client.get(f"/api/backtest/batches/{bid}")
    d = await detail.get_json()
    assert d["末根权益"]["净值"] == points[-1]["净值"]


async def test_cutover_routes_reads_by_lane_and_rejects_stale(client):
    await _login(client)
    sid, strat_id = await _prep(client)
    bt = await client.post(
        "/api/backtest/run",
        json={"strategy_id": strat_id, "symbol_id": sid, "capital": 500000},
    )
    bid = (await bt.get_json())["batch_id"]

    before = await client.get("/api/btdet/看板")
    before_body = await before.get_json()
    assert before_body["active_read"] == "old_track"

    cut = await client.post("/api/btdet/cutover", json={"batch_id": bid})
    cut_body = await cut.get_json()
    assert cut_body["active_read"] == "new_track"
    assert cut_body["aligned"] is True

    stale = await client.post("/api/btdet/refresh", json={"lane": "old_track", "batch_id": bid})
    assert stale.status_code in (409, 400)

    after = await client.get("/api/btdet/看板")
    after_body = await after.get_json()
    assert after_body["active_read"] == "new_track"
    assert after_body["reject_refresh"] is True
