"""navigation.estimate：只算不导 + origin 槽（QA 卡 Q8 / I-016 与 I-029②）。

两条缺口本来是**一件事**：能力面里只有「导航过去」这一个工具，于是
- 「从A到B多远多久」被 planner 就近挑成 navigate_to，**真的开始导航**（I-016）；
- 「从X出发」没有槽可放，被静默丢掉或塞进 destination（I-029②，探针 SL4 四轮 12/13 红）。

所以这份测试的两组断言只有一个主张：**能力面上「问数」与「动身」是两件事，
起点是用户能说了算的一维。**
"""
import asyncio
import json

from agents._sdk.testing import make_context, run_handle
from agents.navigation.src.agent import NavigationAgent
from agents.navigation.src.providers.base import POI

_HERE = {"current_lat": "22.5410", "current_lng": "113.9412"}


def _agent(search_results=None, route=None):
    agent = NavigationAgent()
    calls = {"search": [], "route": []}

    async def search(keyword, near=None, **kwargs):
        calls["search"].append(keyword)
        hits = search_results or {}
        if isinstance(hits, dict):
            return list(hits.get(keyword, []))
        return list(hits)

    async def get_route(a, b, **kwargs):
        calls["route"].append((a, b))
        return dict(route or {"distance_km": 21.4, "duration_min": 33})

    agent.poi.search = search
    agent.poi.get_route = get_route
    return agent, calls


_CIVIC = POI(id="o1", name="深圳市民中心", address="福中路", lat=22.5460, lng=114.0590)
_NORTH = POI(id="d1", name="深圳北站", address="致远中路28号", lat=22.6100, lng=114.0290)
_XIAMEN = POI(id="x1", name="厦门火车站", address="厦禾路900号", lat=24.4680, lng=118.1170)
#: 「从深圳欢乐海岸出发去世界之窗」那几条的桩：名字要和说法沾边——名字毫不相干的兜底结果不再当起终点（2026-10-08）
_COAST = POI(id="o2", name="欢乐海岸", address="白石路东8号", lat=22.5460, lng=114.0590)
_WINDOW = POI(id="d2", name="世界之窗", address="深南大道9037号", lat=22.6100, lng=114.0290)


def _estimate(agent, slots, raw_text, meta=None):
    return asyncio.run(run_handle(agent, "navigation.estimate", slots=slots,
                                  raw_text=raw_text, ctx=make_context(),
                                  meta=dict(meta if meta is not None else _HERE)))


def test_navigation_goes_to_the_exact_displayed_point_for_an_explicit_ordinal():
    agent, calls = _agent(search_results=[])
    slot = {"destination": "上一轮列表的第二项"}
    point = {"index": 2, "name": "火锅(乙店)", "lat": 22.58, "lng": 113.99}
    async def go(extra):
        return await run_handle(agent, "navigation.navigate_to", slots=slot, raw_text="就去第二家",
                                ctx=make_context(), meta={**_HERE, **extra})
    ok = asyncio.run(go({"focus_selected_destination": json.dumps(point)}))
    assert len(ok.actions) == 1 and ok.actions[0]["type"] == "navigate"
    assert ok.ui_card["destination"] == point["name"]
    assert ok.ui_card["destination_loc"] == {"lat": point["lat"], "lng": point["lng"]}
    assert calls["search"] == []
    for raw in ("null", "broken", json.dumps({**point, "index": 1}), json.dumps({**point, "lng": 300})):
        miss = asyncio.run(go({"focus_selected_destination": raw}))
        assert not miss.actions and miss.missing_slots == ["destination"]
    assert calls["search"] == []


def test_a_resumed_navigation_prompt_can_still_use_its_own_numbered_choices():
    from unittest.mock import AsyncMock
    from runtime.slots import STEP_ORIGIN_META
    agent, calls = _agent()
    ctx = make_context()
    ctx.load_shared_state = AsyncMock(return_value={"items": [
        {"name": "远处", "lat": 26, "lng": 116}, {"name": "近处", "lat": 22.56, "lng": 113.97}]})
    ctx.save_shared_state = AsyncMock()
    res = asyncio.run(run_handle(agent, "navigation.navigate_to", slots={"destination": "第二个"},
                                 raw_text="就去第二个", ctx=ctx, meta={**_HERE, STEP_ORIGIN_META: "导航去地标"}))
    assert res.ui_card["destination"] == "近处" and calls["search"] == []


def test_estimate_answers_the_number_and_never_navigates():
    """本卡的**危险形态**：纯查询不得产生导航动作。"""
    agent, _ = _agent({"深圳市民中心": [_CIVIC], "深圳北站": [_NORTH]})
    res = _estimate(agent, {"origin": "深圳市民中心", "destination": "深圳北站"},
                    "从深圳市民中心到深圳北站开车大概多远、要多久")
    assert res.status == "ok"
    assert not res.actions, f"只算不导却发了动作：{res.actions}"
    assert "21.4公里" in res.speech and "33分钟" in res.speech
    assert res.ui_card["estimate"] is True
    assert res.ui_card["origin"] == "深圳市民中心"
    assert res.ui_card["destination"] == "深圳北站"


def test_estimate_defaults_origin_to_current_position():
    agent, calls = _agent({"深圳北站": [_NORTH]})
    res = _estimate(agent, {"destination": "深圳北站"}, "到深圳北站还有多远")
    assert not res.actions
    assert res.ui_card["origin"] == "当前位置"
    start, _end = calls["route"][0]
    assert (round(start.lat, 4), round(start.lng, 4)) == (22.5410, 113.9412)


def test_a_placeholder_origin_from_the_planner_is_the_current_position():
    """2026-10-04 真栈：规划器把「去上海虹桥站要开多久」的起点写成字面「当前位置」，估算拿这四个字去搜地点，
    搜到一个停车场入口当起点（还因此跳过了续航提醒）。占位值就是没给起点（判据 `runtime.slots`）。"""
    for placeholder in ("当前位置", "我的位置", "这里"):
        agent, calls = _agent({"深圳北站": [_NORTH], placeholder: [_CIVIC]})
        res = _estimate(agent, {"destination": "深圳北站", "origin": placeholder}, "去深圳北站要开多久")
        assert res.ui_card["origin"] == "当前位置" and placeholder not in calls["search"]
        start, _end = calls["route"][0]
        assert (round(start.lat, 4), round(start.lng, 4)) == (22.5410, 113.9412)


def test_estimate_without_position_asks_instead_of_guessing():
    """**没有起点就没有路程**——不许拿一个假起点算出一个像模像样的数。"""
    agent, calls = _agent({"深圳北站": [_NORTH]})
    res = _estimate(agent, {"destination": "深圳北站"}, "到深圳北站还有多远", meta={})
    assert res.status == "need_slot"
    assert "origin" in res.missing_slots
    assert not calls["route"], "拿不到起点却仍然算了一次路"


def test_estimate_unresolvable_destination_is_honest():
    agent, calls = _agent({})
    res = _estimate(agent, {"destination": "不存在的地方"}, "到不存在的地方多远")
    assert not res.actions and not calls["route"]
    assert "没找到" in res.speech


def test_an_origin_the_user_never_said_is_ignored():
    """2026-10-08 真栈：「去深南大道9028号要开多久」规划器填了 origin「北京」，估出 2164 公里——原话里一个字都不沾的起点
    不算，按当前位置算（估算与到目的地导航两条路）；规划器给起点加了城市（「深圳欢乐海岸」之于原话「欢乐海岸」）照样认。"""
    beijing = POI(id="bj", name="北京", address="北京市", lat=39.9042, lng=116.4074)
    agent, calls = _agent({"深圳北站": [_NORTH], "北京": [beijing]})
    res = _estimate(agent, {"destination": "深圳北站", "origin": "北京"}, "去深圳北站要开多久")
    start, _end = calls["route"][0]
    assert (round(start.lat, 4), round(start.lng, 4)) == (22.5410, 113.9412) and res.ui_card["origin"] == "当前位置"
    assert "北京" not in calls["search"]
    agent, calls = _agent({"世界之窗": [_WINDOW], "北京": [beijing]})
    res = asyncio.run(run_handle(agent, "navigation.navigate_to", slots={"destination": "世界之窗", "origin": "北京"},
                                 raw_text="导航去世界之窗", ctx=make_context(), meta=dict(_HERE)))
    assert res.ui_card["origin"] == "当前位置" and "北京" not in calls["search"]
    agent, calls = _agent({"深圳欢乐海岸": [_COAST], "深圳北站": [_NORTH]})
    res = _estimate(agent, {"destination": "深圳北站", "origin": "深圳欢乐海岸"}, "从欢乐海岸到深圳北站多远")
    assert res.ui_card["origin"] == "欢乐海岸"


def test_a_resumed_step_keeps_the_origin_from_its_planned_utterance():
    """被续接的那一步读到的原话是本轮回答：「从欢乐海岸出发要开多久」→ 问去哪 →「深圳北站」。起点在这一步被规划时那句里
    （引擎恢复挂起时随 meta 下发 `STEP_ORIGIN_META`）就认；两句都不沾的照样不算；前序步结果填出的起点（`_trusted_slot_refs`）不查。"""
    import json
    from runtime.slots import STEP_ORIGIN_META

    agent, _ = _agent({"欢乐海岸": [_COAST], "深圳北站": [_NORTH]})
    res = _estimate(agent, {"destination": "深圳北站", "origin": "欢乐海岸"}, "深圳北站",
                    meta={**_HERE, STEP_ORIGIN_META: "从欢乐海岸出发要开多久"})
    assert res.ui_card["origin"] == "欢乐海岸"
    beijing = POI(id="bj", name="北京", address="北京市", lat=39.9042, lng=116.4074)
    agent, calls = _agent({"深圳北站": [_NORTH], "北京": [beijing]})
    res = _estimate(agent, {"destination": "深圳北站", "origin": "北京"}, "深圳北站",
                    meta={**_HERE, STEP_ORIGIN_META: "去深圳北站要开多久"})
    assert res.ui_card["origin"] == "当前位置" and "北京" not in calls["search"]
    charger = POI(id="c1", name="特来电(科技园站)", address="科技园", lat=22.5400, lng=113.9500)
    agent, _ = _agent({"特来电(科技园站)": [charger], "深圳北站": [_NORTH]})
    refs = json.dumps({"origin": {"ref": "s1.data.items.0.name", "producer_intent": "charging.find"}})
    res = _estimate(agent, {"destination": "深圳北站", "origin": "特来电(科技园站)"},
                    "先找个充电站，再算从那儿到深圳北站多久", meta={**_HERE, "_trusted_slot_refs": refs})
    assert res.ui_card["origin"] == "特来电(科技园站)"


def test_the_origin_promised_by_the_ask_survives_the_resume():
    """2026-10-08 真栈：「从深南大道9028号出发要开多久」被规划成 `origin: 当前位置, destination: 深南大道9028号`，导航追问
    「从…出发到哪里」；续接只覆盖目的地、起点还是占位 ⇒ 修前从当前位置算。续接时（`STEP_ORIGIN_META`）起点空着 / 是占位，
    就取这一步被规划时那句里「从 X 出发」的 X；那句里的起点本身是占位、或不是续接，照旧按当前位置。"""
    from runtime.slots import STEP_ORIGIN_META

    slots = {"origin": "当前位置", "destination": "深圳北站"}
    agent, _ = _agent({"欢乐海岸": [_COAST], "深圳北站": [_NORTH]})
    res = _estimate(agent, dict(slots), "深圳北站", meta={**_HERE, STEP_ORIGIN_META: "从欢乐海岸出发要开多久"})
    assert res.ui_card["origin"] == "欢乐海岸"
    agent, calls = _agent({"欢乐海岸": [_COAST], "深圳北站": [_NORTH]})
    res = _estimate(agent, {"destination": "深圳北站"}, "深圳北站", meta={**_HERE, STEP_ORIGIN_META: "从这里出发要开多久"})
    assert res.ui_card["origin"] == "当前位置"
    agent, calls = _agent({"欢乐海岸": [_COAST], "深圳北站": [_NORTH]})
    res = _estimate(agent, dict(slots), "去深圳北站要开多久")
    assert res.ui_card["origin"] == "当前位置" and "欢乐海岸" not in calls["search"]
    # 新请求不走这条：「从现在出发」的「现在」不是地点（collector 90 天真实用户没有说「从 X 出发」的，新请求里规划器丢起点未量）
    agent, calls = _agent({"深圳北站": [_NORTH]})
    res = _estimate(agent, dict(slots), "从现在出发去深圳北站要开多久")
    assert res.ui_card["origin"] == "当前位置" and "现在" not in calls["search"]


def test_navigate_to_uses_the_spoken_origin():
    """I-029②：用户明说了出发地，算路/卡片/动作载荷三处都要按它来。

    这条是 SL4 的单测对应物——探针判的是卡片里不再是「当前位置」。
    """
    agent, calls = _agent({"深圳欢乐海岸": [_COAST], "世界之窗": [_WINDOW]})
    res = asyncio.run(run_handle(
        agent, "navigation.navigate_to",
        slots={"origin": "深圳欢乐海岸", "destination": "世界之窗"},
        raw_text="从深圳欢乐海岸出发去世界之窗",
        ctx=make_context(), meta=dict(_HERE)))
    assert res.ui_card["origin"] == "欢乐海岸"      # provider 桩返回的 POI 名
    start, _end = calls["route"][0]
    assert (round(start.lat, 4), round(start.lng, 4)) == (22.5460, 114.0590), \
        "算路仍然用了当前位置——静默回落正是本条要修的形态"
    payload = res.actions[0]["payload"]
    assert round(payload["origin_lat"], 4) == 22.5460


def test_navigate_to_unresolvable_origin_asks_instead_of_silently_falling_back():
    agent, calls = _agent({"世界之窗": [_WINDOW]})
    res = asyncio.run(run_handle(
        agent, "navigation.navigate_to",
        slots={"origin": "查无此地", "destination": "世界之窗"},
        raw_text="从查无此地出发去世界之窗",
        ctx=make_context(), meta=dict(_HERE)))
    assert res.status == "need_slot" and "origin" in res.missing_slots
    assert not calls["route"]


def test_navigate_to_without_origin_is_unchanged():
    """反向对照：没说出发地时，行为与本批之前逐字一致（当前位置起算）。"""
    agent, calls = _agent({"世界之窗": [_WINDOW]})
    res = asyncio.run(run_handle(
        agent, "navigation.navigate_to", slots={"destination": "世界之窗"},
        raw_text="导航去世界之窗", ctx=make_context(), meta=dict(_HERE)))
    assert res.ui_card["origin"] == "当前位置"
    start, _end = calls["route"][0]
    assert (round(start.lat, 4), round(start.lng, 4)) == (22.5410, 113.9412)
    assert res.actions and res.actions[0]["type"] == "navigate"


# ── navigation.cancel：终止当前导航（QA 卡 Q8 / I-017）──────────────────────
# 它同时是**同批那条判据收窄的必要配套**：`pending_cancel._no_substance_left` 把
# 「取消导航」从前置闸里放了出来，放开一条路却不给它落点，是把一个错换成另一个错。

def _session_meta(destination="深圳科技园", lat=22.53, lng=113.95):
    import json
    import time as _t
    return {"focus_active_route": json.dumps(
        {"destination": destination, "lat": lat, "lng": lng, "waypoints": [],
         "strategy": "", "ts": int(_t.time())}, ensure_ascii=False)}


def test_cancel_ends_the_route_and_clears_the_server_side_fact():
    agent, _ = _agent()
    res = asyncio.run(run_handle(agent, "navigation.cancel", slots={},
                                 raw_text="取消导航", ctx=make_context(),
                                 meta=_session_meta()))
    assert res.status == "ok"
    assert "深圳科技园" in res.speech, "没说清取消的是哪一趟"
    assert res.data["_route_session_end"] is True, "服务端事实没被清掉"
    assert res.ui_card["cancelled"] is True
    assert res.actions and res.actions[0]["type"] == "navigate_cancel"


def test_cancel_without_active_route_is_honest_not_a_fake_ack():
    """**没有正在导航时不许回「已取消」**——那正是 I-017 里用户看到「已取消」
    却什么都没变的来源。"""
    agent, _ = _agent()
    res = asyncio.run(run_handle(agent, "navigation.cancel", slots={},
                                 raw_text="取消导航", ctx=make_context(), meta={}))
    assert "没有正在进行的导航" in res.speech
    assert not res.actions
    assert "已取消" not in res.speech and "已结束" not in res.speech


# ─── CA2-19 S4：出发前问「多远 / 多久」，续航覆盖不了就提电量（与导航同一个判断）───

def _long_trip(reading=None, slots=None, raw_text="去厦门火车站要开多久"):
    agent, _ = _agent({"厦门火车站": [_XIAMEN], "深圳北站": [_NORTH]},
                      route={"distance_km": 600.3, "duration_min": 373})
    ctx = make_context(context_values={"vehicle.battery": reading} if reading is not None else None)
    return asyncio.run(run_handle(agent, "navigation.estimate", slots=slots or {"destination": "厦门火车站"},
                                  raw_text=raw_text, ctx=ctx, meta=dict(_HERE)))


def test_estimate_from_here_mentions_charging_when_the_reading_cannot_cover_the_trip():
    res = _long_trip("40")
    assert "提醒一下：当前电量约40%（模拟车读数）（估算续航约200公里）" in res.speech
    assert res.speech.endswith("需要我导航过去吗？") and not res.actions


def test_estimate_says_nothing_about_battery_without_a_reading_or_on_a_short_trip():
    assert "电量" not in _long_trip().speech
    short, _ = _agent({"深圳北站": [_NORTH]})
    near = asyncio.run(run_handle(short, "navigation.estimate", slots={"destination": "深圳北站"},
                                  raw_text="去深圳北站多远",
                                  ctx=make_context(context_values={"vehicle.battery": "40"}), meta=dict(_HERE)))
    assert "电量" not in near.speech


def test_estimate_from_another_origin_ignores_the_current_battery():
    """「从深圳北站到厦门多远」：车现在的电量跟那段路无关。"""
    res = _long_trip("40", slots={"origin": "深圳北站", "destination": "厦门火车站"},
                     raw_text="从深圳北站到厦门火车站多远")
    assert "电量" not in res.speech


# ─── 核心旅程 NB04（200×5，`70b179b7`）：估算过的目的地是下一句「那附近」的中心 ───

_MIXC = POI(id="m1", name="深圳万象天地", address="深南大道9668号", lat=22.5405, lng=113.9412)
#: NB04 的会话位置在福田（冻结设计 §11.7：缺省位置在南山时判不出焦点迁移）
_FUTIAN = {"current_lat": "22.5410", "current_lng": "114.0579"}


def test_estimate_hands_over_the_destination_coordinates():
    """与导航结果同一组键：焦点只从 navigation 域的 data.lat / lng 登记目的地坐标。"""
    agent, _ = _agent({"深圳万象天地": [_MIXC]})
    res = _estimate(agent, {"destination": "深圳万象天地"}, "去深圳万象天地要开多久", meta=_FUTIAN)
    assert not res.actions
    assert (res.data["destination"], res.data["lat"], res.data["lng"]) == ("深圳万象天地", 22.5405, 113.9412)


def test_the_estimated_destination_is_the_center_of_the_next_deictic_nearby_search():
    """「去万象天地要开多久」→「那附近有停车场吗」，规划器没填 location（`70b179b7` 只读车道 4 遍里 2 遍）。
    周边 Agent 的指代用例一直是直接往 meta 里塞焦点坐标——而估算这个生产方从没交过坐标，那两遍按会话位置搜到了福田。
    这里走真实的生产方 → 焦点抽取 → 按 location 范围下发 → 周边 Agent 定中心。"""
    from agents.nearby.src.agent import NearbyAgent
    from orchestrator.cloud.context import extract_focus
    from orchestrator.cloud.engine import PlannerEngine
    from orchestrator.cloud.models import Plan, Step, StepResult, StepStatus

    agent, _ = _agent({"深圳万象天地": [_MIXC]})
    res = _estimate(agent, {"destination": "深圳万象天地"}, "去深圳万象天地要开多久", meta=_FUTIAN)
    estimate = Plan(steps=[Step(id="s1", agent_id="navigation", intent="navigation.estimate",
                                slots={"destination": "深圳万象天地"})])
    focus = extract_focus(estimate, [StepResult(step_id="s1", status=StepStatus.OK, data=res.data)])
    assert (focus.destination_lat, focus.destination_lng) == (22.5405, 113.9412)

    follow = Plan(steps=[Step(id="s1", agent_id="nearby", intent="nearby.search",
                              slots={"category": "停车场"}, context_scopes=["location"])])
    PlannerEngine._apply_focus_meta(follow, focus)
    nearby, seen = NearbyAgent(), {}

    async def search(keyword, **kwargs):
        seen.update(kwargs)
        return []

    nearby.place.search = search
    asyncio.run(run_handle(nearby, "nearby.search", slots={"category": "停车场"},
                           raw_text="那附近有停车场吗", meta={**_FUTIAN, **follow.steps[0].meta}))
    assert (seen["near"].lat, seen["near"].lng) == (22.5405, 113.9412), "中心应是估算过的目的地，不是福田的会话位置"


def test_a_destination_cut_short_by_the_planner_gets_its_anchor_back():
    """核心旅程 NV16（`70b179b7` 4 / 5）：规划器把「小梅沙海滩」截成「小梅沙」，锚词复核失效，落到「小梅沙海滨乐园」。
    原话里紧跟着槽值的正好是一个类目锚词时用原话那份；别的情形一个字不动。"""
    restore = NavigationAgent._restore_anchor
    assert restore("小梅沙", "去小梅沙海滩要开多久") == "小梅沙海滩"
    assert restore("宝安", "去宝安机场要开多久") == "宝安机场"
    assert restore("小梅沙海滩", "去小梅沙海滩要开多久") == "小梅沙海滩"          # 本来就带锚词
    assert restore("小梅沙", "去小梅沙，海滩那边人多吗") == "小梅沙"            # 后面跟的不是锚词
    assert restore("深圳", "从深圳出发去深圳机场") == "深圳"                    # 原话里出现两次，指不准
    assert restore("世界之窗", "去世界之窗要开多久") == "世界之窗"

    agent, calls = _agent({"小梅沙海滩": [POI(id="b1", name="小梅沙沙滩", address="盐田", lat=22.60, lng=114.32)]})
    res = _estimate(agent, {"destination": "小梅沙"}, "去小梅沙海滩要开多久")
    assert calls["search"] and calls["search"][0] == "小梅沙海滩"
    assert "小梅沙沙滩" in res.speech


def _estimate_with_memory(slots, raw_text, remembered):
    """估算一次，返回（结果, 每次算路用的 strategy）；记忆里放 `remembered` 这几条路线偏好。"""
    agent, _ = _agent({"深圳北站": [_NORTH]})
    strategies = []

    async def get_route(a, b, **kwargs):
        strategies.append(kwargs.get("strategy"))
        return {"distance_km": 24.0, "duration_min": 37}

    agent.poi.get_route = get_route
    ctx = make_context()
    ctx._memory.recall.return_value = remembered
    res = asyncio.run(run_handle(agent, "navigation.estimate", slots=slots, raw_text=raw_text,
                                 ctx=ctx, meta=dict(_HERE)))
    return res, strategies


def test_an_estimate_follows_the_remembered_route_preference_like_navigation_does():
    """「记住，我开车不喜欢走高速」之后问「去机场要开多久」：算的应是那条真要开的路，并说明按的是记住的偏好。
    核心旅程 E05（`284b52ce`）：此前估算只认本句的 route_pref，规划器没把偏好抄进槽的 3 / 5 遍算成了走高速。"""
    remembered = [{"text": "开车不喜欢走高速", "predicate": "route.avoid_highway", "polarity": "dislike"}]
    res, strategies = _estimate_with_memory({"destination": "深圳北站"}, "去深圳北站要开多久", remembered)
    assert strategies == ["6"]
    assert "不走高速" in res.speech and not res.actions

    # 本句说了别的偏好，照本句（与导航的 `test_route_pref_slot_beats_memory` 同一条规则）
    _res, strategies = _estimate_with_memory({"destination": "深圳北站", "route_pref": "避堵"},
                                             "避开拥堵去深圳北站要开多久", remembered)
    assert strategies == ["4"]

    # 没有记住的偏好：照旧按缺省策略算
    _res, strategies = _estimate_with_memory({"destination": "深圳北站"}, "去深圳北站要开多久", [])
    assert strategies == [""]

