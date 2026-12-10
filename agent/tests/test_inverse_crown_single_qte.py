"""2026-12-10 团队：队友 QTE 接进单体路径，厄债条读数加整屏闪光检查。

背景见台账 §2.639。逆冕的升阶技能「繁时·源起」在切换入场、释放必杀拔刀、满蓄力源响／终声时激活队友未冷却的 QTE；
就绪的头像外圈是饱和的红环（万事）或黄环（骇影）。设备录像里紧跟按球读满松手点的两下，队友都是出场打一下就退；
大招之后的普攻结束再点同一个亮环、或同一轮里第二次读满松手再点，队友都被换了进场（2026-12-11 囚笼 B 区），
所以只在按球读满松手后的一小段时间里点，而且每个头像一轮只点一次。
被队友顶下场之后由会话点逆冕自己的头像换回来，用例也在这个文件里。
合成帧按设备录像量到的数值画，不是真帧（真实取证截图不进测试夹具）。
"""

import numpy as np
import pytest

from action.combat.core.team import TeamSnapshot
from action.combat.roles import inverse_crown as module
from test_inverse_crown_single import BALL, _debt_frame, _downs, _record_holds, _taps, setup_role
from test_inverse_crown_stationary import observations
from test_support.fakes import make_hit

RED = (40, 20, 230)  # BGR：饱和红环（万事）
YELLOW = (30, 220, 240)  # BGR：饱和黄环（骇影）
WHITE = (230, 230, 230)  # 没亮的白环
BEIGE = (170, 205, 225)  # 没亮的米色环
UPPER, LOWER = (1167, 160), (1166, 275)


def _paint_ring(frame, center, color, share=1.0):
    """在 ``center`` 周围半径 50–56 的环上涂 ``color``；``share`` 是涂到的环的比例。"""
    x, y = center
    patch = frame[y - 56:y + 56, x - 56:x + 56]
    rows, columns = np.ogrid[-56:56, -56:56]
    distance2 = rows * rows + columns * columns
    band = (distance2 >= 50 * 50) & (distance2 < 56 * 56)
    if share < 1.0:
        ys, xs = np.nonzero(band)
        keep = np.arange(len(ys)) < share * len(ys)
        painted = np.zeros_like(band)
        painted[ys[keep], xs[keep]] = True
        band = painted
    patch[band] = color
    return frame


def _ring_frame(*rings, lit=0):
    frame = _debt_frame(lit)
    for center, color in rings:
        _paint_ring(frame, center, color)
    return frame


def _with_qte_nodes(role):
    context = role.combat.context
    context.node_data["qte1"] = {"action": {"type": "Click", "param": {
        "target": [1162, 154], "target_offset": [0, 0, 0, 0]}}}
    context.node_data["qte2"] = {"action": {"type": "Click", "param": {"target": [1162, 265]}}}


@pytest.mark.parametrize("color, expected", [(RED, "red"), (YELLOW, "yellow"), (WHITE, None), (BEIGE, None)])
def test_ring_reader_needs_a_saturated_ring(color, expected):
    assert module.qte_ring_ready(_ring_frame((UPPER, color)), UPPER) is expected
    assert module.qte_ring_ready(_ring_frame((LOWER, color)), LOWER) is expected


def test_ring_reader_shares_and_bounds():
    frame = _ring_frame((UPPER, RED), (LOWER, YELLOW))
    assert module.qte_ring_shares(frame, UPPER) == pytest.approx((1.0, 0.0))
    assert module.qte_ring_shares(frame, LOWER) == pytest.approx((0.0, 1.0))
    # 设备录像：亮环占环的 60–91% 算就绪，没亮时不到 30%。涂满六成刚够，四成不够。
    assert module.qte_ring_ready(_paint_ring(_debt_frame(0), UPPER, RED, 0.6), UPPER) == "red"
    assert module.qte_ring_ready(_paint_ring(_debt_frame(0), UPPER, RED, 0.4), UPPER) is None
    assert module.qte_ring_shares(np.zeros((2, 2, 3), np.uint8), UPPER) is None
    assert module.qte_ring_shares(_debt_frame(0), (10, 160)) is None
    assert module.qte_ring_shares(_debt_frame(0), (1167, 700)) is None


def test_ring_reader_does_not_overflow_on_fully_saturated_colours():
    """纯红 (255,0,0) 的 chroma*255＝65025，int16 会溢出成负数，整圈都读成不亮。"""
    pure_red = _paint_ring(_debt_frame(0), UPPER, (0, 0, 255))
    assert module.qte_ring_shares(pure_red, UPPER)[0] == pytest.approx(1.0)
    pure_yellow = _paint_ring(_debt_frame(0), UPPER, (0, 255, 255))
    assert module.qte_ring_shares(pure_yellow, UPPER)[1] == pytest.approx(1.0)


def test_debt_bar_reading_is_not_trusted_during_a_screen_flash():
    """条上方四行也亮着就是整屏闪光：条上再亮也不算读满、不算涨格。"""
    full = _debt_frame(213)
    assert module.debt_bar_readable(full) and module.debt_is_full(full)
    assert not module.debt_bar_readable(np.full((720, 1280, 3), 255, np.uint8))
    assert not module.debt_is_full(np.full((720, 1280, 3), 255, np.uint8))
    warm_flash = _debt_frame(213)
    warm_flash[56:62, 76:289] = (50, 70, 180)  # 囚笼 C 区大招那一帧：56–68 行全亮
    assert not module.debt_bar_readable(warm_flash) and not module.debt_is_full(warm_flash)
    assert module.readable_debt_fill_ratio(warm_flash) is None
    scene = _debt_frame(0)  # 场地暖光：上方四行亮三成多，条本身没亮，照常读 0
    scene[58:62, 76:76 + 70] = (50, 70, 180)
    assert module.debt_bar_readable(scene) and module.readable_debt_fill_ratio(scene) == 0.0
    assert not module.debt_bar_readable(np.zeros((2, 2, 3), np.uint8))


def test_flash_frames_do_not_count_as_growth_or_full_inside_a_ball_hold():
    now = [0.0]
    watch = module._DebtWatch(lambda: now[0], stall_seconds=3.5)
    assert watch(_debt_frame(0)) is False
    now[0] = 1.0
    flash = _debt_frame(213)  # 闪光帧：条的位置整条都亮，上方四行也亮
    flash[56:62, 76:289] = (50, 70, 180)
    assert watch(flash) is False and watch.base == 0.0 and not watch.full
    assert watch(_debt_frame(53)) is False and watch.base == pytest.approx(53 / 213)
    now[0] = 4.4  # 涨格之后 3.4 s：还没到停涨时限
    assert watch(_debt_frame(53)) is False
    now[0] = 4.6  # 涨格之后 3.6 s：停涨
    assert watch(_debt_frame(53)) is True and not watch.full and watch.grew() is True


def test_lit_portraits_are_not_tapped_before_the_ball_or_after_a_stalled_hold(monkeypatch):
    """亮环不是什么时候都能点（2026-12-10 囚笼 A 区：大招后的普攻结束又点了一下，万事被换了进场）。

    开场普攻之后、条没读满就松手之后，头像亮着也不点，照常按球。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    _with_qte_nodes(role)
    _record_holds(monkeypatch, controller, clock)
    controller.image = _ring_frame((UPPER, RED))
    observations(monkeypatch, role, [{}] * 6)

    role.do_perform()  # opening attack taps
    role.do_perform()  # the ball stage with a lit portrait: not tapped, the ball is held; the bar never grows
    opening = _taps(module._SINGLE_OPENING_ATTACK_TAPS)
    assert _downs(controller) == opening + [BALL] and not controller.clicks
    assert role._single_ball_released_at is None and role._single_stage == "settle"

    role.do_perform()  # the settle attack taps, then the ball again with the same lit ring
    role.do_perform()
    assert _downs(controller) == opening + [BALL] + _taps(module._SINGLE_SETTLE_ATTACK_TAPS) + [BALL]
    assert not controller.clicks


def test_each_lit_portrait_is_tapped_once_in_the_window_after_a_full_release(monkeypatch):
    """按球读满松手之后：两个头像都亮就一拍点一个；点过之后环灭了再亮也不再点；过了窗口就不点了。"""
    role, combat, _, controller, clock = setup_role(monkeypatch)
    _with_qte_nodes(role)
    role._single_ball_released_at = clock.now
    role._single_stage = "ball"
    controller.image = _ring_frame((UPPER, RED), (LOWER, YELLOW))
    observations(monkeypatch, role, [{}])

    role.do_perform()
    role.do_perform()
    for _ in range(3):
        role.do_perform()
    assert controller.clicks == [UPPER, LOWER]

    # 亮环在 QTE 放完之后还会连亮几十秒，灭过再亮分不清是不是新的：一轮里不点第二次（2026-12-11 囚笼 B 区）。
    controller.image = _ring_frame((UPPER, WHITE), (LOWER, YELLOW))
    role.do_perform()
    controller.image = _ring_frame((UPPER, RED), (LOWER, YELLOW))
    role.do_perform()
    assert controller.clicks == [UPPER, LOWER]
    assert role._single_qte_armed == {"qte1": False, "qte2": False} and not combat.input_scope.blocked

    # 窗口过完：环还亮着、上一轮点过的也重新算数，但不点了，回头去按球。
    clock.now += module._QTE_AFTER_BALL_SECONDS + 0.1
    role._single_qte_armed = {"qte1": True, "qte2": True}
    controller.image = _ring_frame((UPPER, RED), (LOWER, YELLOW))
    clicks, downs = len(controller.clicks), len(_downs(controller))
    role.do_perform()
    assert len(controller.clicks) == clicks and len(_downs(controller)) == downs + 1


def test_lit_portraits_are_tapped_before_the_ultimate(monkeypatch):
    """按球读到满时两个头像都亮：先点两个 QTE，等演出，再按大招。读满松手不动头像的「这一轮点过没有」。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    _with_qte_nodes(role)
    _record_holds(monkeypatch, controller, clock)
    role._single_stage = "ball"
    observations(monkeypatch, role, [{}])
    state, down, screencap = {}, controller.post_touch_down, controller.post_screencap
    frames = [_debt_frame(0), _debt_frame(53), _debt_frame(106), _debt_frame(160),
              _ring_frame((UPPER, RED), (LOWER, YELLOW), lit=213)]

    def record_down(x, y, *args, **kwargs):
        if x == 975:
            state["at"] = clock.now
        return down(x, y, *args, **kwargs)

    def capture():
        if state.get("at") is not None:
            controller.image = frames[min(int((clock.now - state["at"]) / 0.55), len(frames) - 1)]
        return screencap()

    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_screencap", capture)
    skill = ("down", 1000, 650)

    role.do_perform()  # ball: held until the bar reads full
    assert _downs(controller) == [BALL] and not controller.clicks
    assert role._single_qte_armed == {"qte1": True, "qte2": True}
    released_at = role._single_ball_released_at
    assert released_at is not None and clock.now - released_at < 0.1

    role.do_perform()  # full bar: the first lit portrait, not the skill
    role.do_perform()  # the second lit portrait; still no skill
    assert controller.clicks == [UPPER, LOWER] and _downs(controller) == [BALL]
    assert role.phase == "prepare" and role._single_ball_seconds >= module._SINGLE_BALL_MIN_SECONDS

    role.do_perform()
    assert skill not in _downs(controller)

    clock.now += module._QTE_SETTLE_SECONDS
    role.do_perform()
    assert _downs(controller) == [BALL, skill]
    assert role.phase == "ultimate_finish" and context.tasker.stop_requests == 0


def test_a_second_full_release_in_the_same_round_does_not_tap_the_portraits_again(monkeypatch):
    """2026-12-11 囚笼 B 区：同一轮里第二次读满松手后又点了万事（亮环还在，红占 0.83），这次是换人，
    点了 5 下、16 秒后才换回来。现在头像一轮只点一次：中途再读满也不重新允许，条满就去按大招。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    _with_qte_nodes(role)
    _record_holds(monkeypatch, controller, clock)
    role._single_stage = "ball"
    not_full = dict(resource_appearance="unknown")
    observations(monkeypatch, role, [{}] * 3 + [not_full] * 3 + [{}] * 2)
    state, down, screencap = {}, controller.post_touch_down, controller.post_screencap
    frames = [_debt_frame(0), _debt_frame(53), _debt_frame(106), _debt_frame(160),
              _ring_frame((UPPER, RED), (LOWER, YELLOW), lit=213)]

    def record_down(x, y, *args, **kwargs):
        if x == 975:
            state["at"] = clock.now
        return down(x, y, *args, **kwargs)

    def capture():
        if state.get("at") is not None:
            controller.image = frames[min(int((clock.now - state["at"]) / 0.55), len(frames) - 1)]
        return screencap()

    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_screencap", capture)
    skill = ("down", 1000, 650)

    role.do_perform()  # ball: held until the bar reads full
    role.do_perform()  # the first lit portrait
    role.do_perform()  # the second lit portrait
    assert controller.clicks == [UPPER, LOWER] and _downs(controller) == [BALL]

    # 条读满之后有一帧读不出满（2026-12-11 B 区：QTE 之后的那一帧）：不再按球，只等大招（阶段 ult_wait）。
    clock.now += module._QTE_SETTLE_SECONDS
    del state["at"]
    controller.image = _debt_frame(0, ring=0.0)
    role.do_perform()
    assert _downs(controller) == [BALL] and role._single_stage == "ult_wait"

    # 等过 ult_wait 的时限还没等到大招：补普攻、再按球，同一轮里第二次读满松手。
    clock.now += module._SINGLE_ULT_WAIT_SECONDS + 0.1
    role.do_perform()
    role.do_perform()  # settle taps
    controller.image = _debt_frame(0)
    role.do_perform()
    assert _downs(controller) == [BALL] + [("down", 1105, 500)] * module._SINGLE_SETTLE_ATTACK_TAPS + [BALL]
    assert controller.clicks == [UPPER, LOWER]
    assert role._single_ball_released_at is not None and clock.now - role._single_ball_released_at < 0.1
    assert role._single_qte_armed == {"qte1": False, "qte2": False}

    # Both rings are still lit right after this second full release: neither is tapped again; the full bar goes to the ultimate.
    role.do_perform()
    assert controller.clicks == [UPPER, LOWER]
    assert _downs(controller) == [BALL] + [("down", 1105, 500)] * module._SINGLE_SETTLE_ATTACK_TAPS + [BALL, skill]
    assert role.phase == "ultimate_finish"


def test_after_the_ultimate_a_lit_portrait_waits_for_the_next_full_ball(monkeypatch):
    """2026-12-10 囚笼 A 区第二圈：大招后的普攻一结束，万事头像亮着就绪环，脚本点了一下把她换进了场。

    现在普攻之后亮环也不点，照常按球；读到满松手才点。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    _with_qte_nodes(role)
    intervals = _record_holds(monkeypatch, controller, clock)
    role._single_stage = "ball"
    observations(monkeypatch, role, [{}])
    state, down, screencap = {}, controller.post_touch_down, controller.post_screencap
    frames = [_debt_frame(0), _debt_frame(53), _debt_frame(106), _debt_frame(160),
              _ring_frame((UPPER, RED), (LOWER, YELLOW), lit=213)]

    def record_down(x, y, *args, **kwargs):
        if x == 975:
            state["at"] = clock.now
        return down(x, y, *args, **kwargs)

    def capture():
        if state.get("at") is not None:
            controller.image = frames[min(int((clock.now - state["at"]) / 0.55), len(frames) - 1)]
        return screencap()

    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_screencap", capture)
    skill, ball = ("down", 1000, 650), ("down", 975, 510)

    role.do_perform()  # ball: held until the bar reads full
    role.do_perform()  # the first lit portrait
    role.do_perform()  # the second lit portrait
    clock.now += module._QTE_SETTLE_SECONDS
    role.do_perform()  # the ultimate
    assert _downs(controller) == [ball, skill] and controller.clicks == [UPPER, LOWER]
    assert role.phase == "ultimate_finish"

    observations(monkeypatch, role, [dict(resource_appearance="empty")])
    role.do_perform()  # the resource reads empty: start again from the opening attacks
    assert role._single_stage == "opening" and role._single_ball_released_at is None
    assert role._single_qte_armed == {"qte1": True, "qte2": True}  # a new round: both portraits count as untapped
    del state["at"]
    for _ in range(2):  # opening attack taps, then the ball stage with both rings still lit: held, not tapped
        role.do_perform()
    assert controller.clicks == [UPPER, LOWER]
    assert _downs(controller) == [ball, skill] + _taps(module._SINGLE_OPENING_ATTACK_TAPS) + [ball]
    assert role._single_ball_released_at is not None

    role.do_perform()  # the bar read full again: the lit portraits are tapped once more
    role.do_perform()
    assert controller.clicks == [UPPER, LOWER, UPPER, LOWER]
    assert all(len(interval) == 2 for interval in intervals) and not combat.input_scope.blocked


@pytest.mark.parametrize("qte1", [
    None,
    {"action": {"param": {"target": [1162, 154], "target_offset": [0, 0, 12, 20]}}},  # 带缩放的布局偏移
    {"action": {"param": {"target": [1162]}}},
])
def test_a_lit_portrait_is_never_tapped_without_a_resolved_portrait_node(monkeypatch, qte1):
    role, _, context, controller, clock = setup_role(monkeypatch)
    if qte1 is not None:
        context.node_data["qte1"] = qte1
    context.node_data["qte2"] = {"action": {"type": "Click", "param": {"target": [1162, 265]}}}
    role._single_stage = "ball"
    role._single_ball_released_at = clock.now
    controller.image = _ring_frame((UPPER, RED), (LOWER, WHITE))
    observations(monkeypatch, role, [{}])

    role.do_perform()

    assert not controller.clicks and _downs(controller) == [("down", 975, 510)]


def test_entering_again_rearms_both_portraits(monkeypatch):
    role, _, context, _, _ = setup_role(monkeypatch)
    _with_qte_nodes(role)
    role._single_qte_armed = {"qte1": False, "qte2": False}
    role.phase = "idle"
    role.reset_state()
    assert role._single_qte_armed == {"qte1": True, "qte2": True}
    assert role._single_ball_released_at is None


# ---- 被队友顶下场之后换回来（2026-12-10 囚笼 A 区：误点把万事换了进场，逆冕在场外空等 57 s）


def _standing_setup(monkeypatch, on_field_cls="GeneralFight"):
    """单体场景：B 位的逆冕本场确认过，现在场上认出来的是 ``on_field_cls``。"""
    _, combat, context, controller, clock = setup_role(monkeypatch)
    context.recognition_map["检查闪避"] = make_hit()
    combat.team = TeamSnapshot(R="GeneralFight", B="InverseCrown", Y="Spectre", current="B")
    role = module.InverseCrown(combat, "B", "InverseCrown")
    combat.roles = {"B": role}
    field = {"inverse": True}
    monkeypatch.setattr(
        "action.combat.core.session.is_cls_on_field",
        lambda _context, _image, cls: field["inverse"] if cls == "InverseCrown" else False,
    )
    monkeypatch.setattr(
        "action.combat.core.session.detect_current_role",
        lambda *args, **kwargs: ("场上那位", on_field_cls),
    )
    assert combat.refresh_field_role(role) is False
    assert combat.field_identity == "confirmed" and combat._standing_confirmed
    field["inverse"] = False
    return role, combat, context, controller, clock, field


@pytest.mark.parametrize("on_field_cls, portrait", [("GeneralFight", UPPER), ("Spectre", LOWER)])
def test_a_switched_out_standing_role_is_tapped_back_in_and_restarts(monkeypatch, on_field_cls, portrait):
    """场上是谁决定逆冕在哪个头像位：万事在场时在上，骇影在场时在下。换回来之后从开场普攻重新起。"""
    role, combat, context, controller, clock, field = _standing_setup(monkeypatch, on_field_cls)
    _with_qte_nodes(role)
    role._single_stage = "ball"
    warnings = []
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))

    assert combat.refresh_field_role(role) is True
    assert combat._standing_replaced and combat.field_identity == "replaced"
    assert warnings == [f"逆冕被队友顶下了场（识别为 场上那位 / {on_field_cls}），点她的头像换回来"]
    assert not controller.clicks and combat.team.current == "B"

    assert combat.refresh_field_role(role) is True  # 这一下只点头像，别的输入不发
    assert controller.clicks == [portrait] and combat._standing_recovery_taps == 1
    assert not controller.touches and context.actions == []
    assert combat.refresh_field_role(role) is True  # 间隔之内不重复点
    assert controller.clicks == [portrait]

    field["inverse"] = True  # 换回来了，或者顶她的人倒下后操作权自己交回
    assert combat.refresh_field_role(role) is True
    assert not combat._standing_replaced and combat.field_identity == "confirmed"
    assert role._single_stage == "opening" and role.phase == "prepare"
    assert controller.clicks == [portrait] and len(warnings) == 1


def test_a_standing_role_back_on_the_field_by_itself_resumes_without_a_tap(monkeypatch):
    role, combat, context, controller, _, field = _standing_setup(monkeypatch)
    assert combat.refresh_field_role(role) is True
    field["inverse"] = True
    assert combat.refresh_field_role(role) is True
    assert not combat._standing_replaced and not controller.clicks and context.actions == []


def test_switch_back_taps_are_spaced_and_stop_at_the_bound(monkeypatch):
    role, combat, context, controller, clock, field = _standing_setup(monkeypatch)
    _with_qte_nodes(role)
    now = [1000.0]
    monkeypatch.setattr("action.combat.core.session.time.monotonic", lambda: now[0])
    warnings = []
    monkeypatch.setattr(combat.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    assert combat.refresh_field_role(role) is True
    assert combat.refresh_field_role(role) is True and len(controller.clicks) == 1  # 第一下不等
    for index in range(2, combat.STANDING_RECOVERY_MAX_TAPS + 1):
        assert combat.refresh_field_role(role) is True  # 距上一下不到间隔：不点
        assert len(controller.clicks) == index - 1
        now[0] += combat.STANDING_RECOVERY_TAP_INTERVAL
        assert combat.refresh_field_role(role) is True
        assert len(controller.clicks) == index
    assert len(warnings) == 1

    now[0] += 60.0
    assert combat.refresh_field_role(role) is True
    assert len(controller.clicks) == combat.STANDING_RECOVERY_MAX_TAPS
    assert combat._standing_replaced_by is None and combat._standing_replaced
    assert warnings[-1] == "逆冕换不回来（点了 16 下），本场不再输入，等战斗结束"


@pytest.mark.parametrize("teammates, on_field", [
    ({"R": "GeneralFight", "Y": "GeneralFight"}, "GeneralFight"),  # 另一个场外队友跟在场的同一个脚本
    ({"R": "Spectre", "Y": "Spectre"}, "Spectre"),
])
def test_switch_back_does_not_tap_when_the_portrait_slot_cannot_be_told(monkeypatch, teammates, on_field):
    role, combat, context, controller, _, _ = _standing_setup(monkeypatch, on_field)
    _with_qte_nodes(role)
    combat.team = TeamSnapshot(B="InverseCrown", current="B", **teammates)
    assert combat.refresh_field_role(role) is True
    assert combat._standing_replaced and combat._standing_recovery_taps == 0
    assert not controller.clicks and context.actions == []


def test_switch_back_taps_nothing_without_a_portrait_node(monkeypatch):
    role, combat, context, controller, _, _ = _standing_setup(monkeypatch)
    assert combat.refresh_field_role(role) is True
    assert combat._standing_replaced and combat._standing_recovery_taps == 0
    assert not controller.clicks and context.actions == []
