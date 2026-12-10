"""2026-12-10：单体路径照用户 11-09 录屏改之后的阶段输入、顺延与大招收尾。

背景见台账 §2.637／§2.638。2026-12-09 囚笼 A、C 区：脚本在一帧决策过期之后被准备预算判成卡住，
放弃本场输入、站桩到结束；大招门槛的两条像素判据在实战帧上认不出「满／亮」，C 区厄债满了六拍没按。
这里的行为：先普攻攒球、再一下一下按红／蓝球到厄债条满、按住大招到蓄力满；帧过期只顺延，没有任何计时器会放弃本场。
合成帧按 12-09 设备录像量到的数值画，不是真帧（真实取证截图不进测试夹具）。
"""

import pytest
import numpy as np

from action.combat.input_control import CombatInputError
from action.combat.roles import inverse_crown as module
from test_inverse_crown_single import _downs, setup_role
from test_inverse_crown_stationary import YES, observations
from test_inverse_crown_visual import appearance_frame
from test_support.fakes import TimedFakeJob


def test_a_failed_release_during_a_stage_hold_is_not_hidden(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    scope = combat.input_scope
    observations(monkeypatch, role, [{}])
    controller.up_success = False

    with pytest.raises(CombatInputError, match="release_unconfirmed"):
        role.do_perform()
    assert controller.posts[:3] == ["capture", "capture", ("down", 1105, 500)]
    assert controller.posts[-1] == "up" and controller.posts.count("up") == 1
    assert role.phase == "recover" and scope.blocked and context.tasker.stop_requests == 1
    assert scope.release_pending and scope.owned_contact == 0


@pytest.mark.parametrize("boundary", ["target", "controller", "ultimate_target"])
def test_a_start_that_would_cross_its_deadline_is_never_posted(monkeypatch, boundary):
    """准备预算只剩 0.05 s，而按下前最后一次同步调用要花 0.075 s：不发 Down。

    原先这里断言抛开始期限超时并封掉作用域。Down 没有下发，顺延到下一拍即可；阶段不变。
    """
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    ultimate = boundary == "ultimate_target"
    observations(monkeypatch, role, [dict(ultimate_ready=YES) if ultimate else {}, {}])
    if not ultimate:
        role.do_perform()  # the opening attack completes first; the ball hold is next
    role._single_prepare()
    clock.now = role._stationary_deadline - 0.05
    touches = len(controller.touches)

    if boundary == "controller":
        acquire = scope.controller_for_jobs

        def slow():
            if not scope.capture_in_flight:
                clock.now += 0.075
            return acquire()

        monkeypatch.setattr(scope, "controller_for_jobs", slow)
    else:
        resolve = context.get_node_data
        node = "技能" if ultimate else "长按1号球"

        def slow(name, *args, **kwargs):
            if name == node:
                clock.now += 0.075
            return resolve(name, *args, **kwargs)

        monkeypatch.setattr(context, "get_node_data", slow)

    role.do_perform()
    assert len(controller.touches) == touches and controller.posts.count("up") == (0 if ultimate else 1)
    assert scope.owned_contact is None and not scope.release_pending
    assert role.phase == "prepare" and not scope.blocked and context.tasker.stop_requests == 0
    assert role._stationary_deadline > clock.now
    assert role._single_stage == ("opening" if ultimate else "ball")


@pytest.mark.parametrize("ultimate, stage, ticks", [
    (True, "ultimate", 1), (False, "opening", 1), (False, "ball", 2), (False, "settle", 4),
])
def test_single_hold_dwell_starts_after_down_ack(monkeypatch, ultimate, stage, ticks):
    """每次长按的时长从 Down 被确认起算：大招 5.5 s、开场普攻 3 s、第一下按球 1.5 s 多一点、补普攻 2 s。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [dict(ultimate_ready=YES) if ultimate else {}] * ticks)
    resolve, down, up = context.get_node_data, controller.post_touch_down, controller.post_touch_up
    node = {"ultimate": "技能", "opening": "攻击", "ball": "长按1号球", "settle": "攻击"}[stage]
    intervals = []
    ack_delay = 0.045

    def slow_resolve(name, *args, **kwargs):
        if name == node:
            clock.now += 0.45
        return resolve(name, *args, **kwargs)

    def record_down(*args, **kwargs):
        down(*args, **kwargs)
        ack_at = clock.now + ack_delay
        intervals.append([ack_at])
        return TimedFakeJob(clock, finish_at=ack_at)

    def record_up(*args, **kwargs):
        intervals[-1].append(clock.now)
        return up(*args, **kwargs)

    monkeypatch.setattr(context, "get_node_data", slow_resolve)
    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_touch_up", record_up)
    for _ in range(ticks):
        role.do_perform()
    # 补普攻那一档前面有一拍只观察（按完球松手后看条），不发 Down。
    downs = {"ultimate": 1, "opening": 1, "ball": 2, "settle": 3}[stage]
    assert len(intervals) == downs and combat.input_scope.owned_contact is None
    dwell = intervals[-1][1] - intervals[-1][0]
    if stage == "ball":
        # 条一直读不出满：从按下后的第一帧起按满这一档的时长再松手（节点解析慢不算在内）。
        seconds = module._SINGLE_BALL_HOLDS[0]
        assert seconds <= dwell < seconds + 0.3
    else:
        seconds = {
            "ultimate": module._SINGLE_SKILL_HOLD_SECONDS,
            "opening": module._SINGLE_OPENING_ATTACK_SECONDS,
            "settle": module._SINGLE_SETTLE_ATTACK_SECONDS,
        }[stage]
        assert seconds <= dwell <= seconds + 0.03
    assert role.phase == ("ultimate_finish" if ultimate else "prepare")


@pytest.mark.parametrize("step", [1, 2])
def test_longer_ball_holds_dwell_their_own_length(monkeypatch, step):
    """这一下按球没让厄债条涨，下一下按得更长：3 s 或 8 s，条读不出满就按满再松手。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    role._single_stage, role._single_ball_step = "ball", step
    down, up = controller.post_touch_down, controller.post_touch_up
    intervals = []

    def record_down(*args, **kwargs):
        down(*args, **kwargs)
        intervals.append([clock.now])
        return TimedFakeJob(clock, finish_at=clock.now)

    def record_up(*args, **kwargs):
        intervals[-1].append(clock.now)
        return up(*args, **kwargs)

    monkeypatch.setattr(controller, "post_touch_down", record_down)
    monkeypatch.setattr(controller, "post_touch_up", record_up)
    role.do_perform()
    seconds = module._SINGLE_BALL_HOLDS[step]
    assert seconds <= intervals[-1][1] - intervals[-1][0] < seconds + 0.3
    assert role._single_stage == "ball_wait" and role._single_ball_step == step
    assert combat.input_scope.owned_contact is None and _downs(controller) == [("down", 975, 510)]


def test_slow_node_resolution_never_posts_a_stale_ball_hold(monkeypatch):
    """解析「长按1号球」节点花了 3.1 s：这一帧已经太旧，不按；下一拍用新帧按。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    scope = combat.input_scope
    observations(monkeypatch, role, [{}, {}])
    resolve = context.get_node_data
    delays = []

    def slow(name, *args, **kwargs):
        if name == "长按1号球" and not delays:
            delays.append(name)
            clock.now += 3.1
        return resolve(name, *args, **kwargs)

    monkeypatch.setattr(context, "get_node_data", slow)
    role.do_perform()  # opening attack resolves only its own node
    role.do_perform()
    assert delays == ["长按1号球"]
    assert _downs(controller) == [("down", 1105, 500)] and controller.posts.count("up") == 1
    assert scope.owned_contact is None and not scope.release_pending
    assert role.phase == "prepare" and not scope.blocked and context.tasker.stop_requests == 0

    role.do_perform()
    assert _downs(controller) == [("down", 1105, 500), ("down", 975, 510)]
    assert controller.posts[-1] == "up" and controller.posts.count("up") == 2
    assert scope.owned_contact is None and not scope.release_pending


@pytest.mark.parametrize("stage, expected", [
    ("opening", [("down", 1105, 500)]),
    ("ball", [("down", 1105, 500), ("down", 975, 510)]),
])
def test_external_stop_inside_a_stage_hold_releases_it_and_starts_nothing_else(monkeypatch, stage, expected):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    if stage == "ball":
        role.do_perform()  # opening attack completes first
    stop_at = clock.now + 0.1
    clock.on_sleep = lambda now: setattr(context.tasker, "stopping", now >= stop_at)
    with pytest.raises(CombatInputError):
        role.do_perform()
    assert _downs(controller) == expected
    assert controller.posts[-1] == "up" and controller.posts.count("up") == len(expected)
    assert combat.input_scope.owned_contact is None and not combat.input_scope.release_pending
    assert role.phase == "recover" and not context.actions


@pytest.mark.parametrize("stop_at", [0.2, 3.0])
def test_external_stop_inside_the_ultimate_hold_releases_it(monkeypatch, stop_at):
    role, combat, context, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [dict(ultimate_ready=YES)])
    clock.on_sleep = lambda now: setattr(context.tasker, "stopping", now >= stop_at)
    with pytest.raises(CombatInputError):
        role.do_perform()
    assert _downs(controller) == [("down", 1000, 650)]
    assert controller.posts[-1] == "up" and controller.posts.count("up") == 1
    assert combat.input_scope.owned_contact is None and not combat.input_scope.release_pending
    assert role.phase == "recover" and not context.actions


def test_a_failed_stage_hold_blocks_the_next_cycle(monkeypatch):
    role, combat, context, controller, _ = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}])
    holds = []

    def hold(node, seconds, **_timing):
        holds.append(node)
        raise CombatInputError("hold failed")

    monkeypatch.setattr(role, "_single_hold", hold)
    with pytest.raises(CombatInputError, match="hold failed"):
        role.do_perform()
    assert holds == ["攻击"]
    assert role.phase == "recover" and combat.input_scope.blocked
    with pytest.raises(CombatInputError):
        role.do_perform()
    assert not controller.touches and not context.actions


def test_every_completed_stage_restarts_the_prepare_budget(monkeypatch):
    """每完成一个阶段（包括按完球松手后只观察的那一拍）都重新进准备阶段（新的 30 s 预算），打满一整轮也不会把预算耗完。"""
    role, _, _, controller, clock = setup_role(monkeypatch)
    observations(monkeypatch, role, [{}] * 5)
    for _ in range(4):  # 普攻 3 s → 按球 1.5 s → 空一拍 → 补普攻 2 s
        role.do_perform()
        assert role._stationary_deadline == pytest.approx(clock.now + module._SINGLE_PREPARE_TIMEOUT)
        assert not role.combat.input_scope.blocked
    assert len(_downs(controller)) == 3


def test_unconfirmed_ultimate_consumption_has_a_finite_exit(monkeypatch):
    """大招收尾等过 45 s：回准备阶段重新判断，不再因为等待超时放弃本场。"""
    role, combat, _, controller, clock = setup_role(monkeypatch)
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    observations(monkeypatch, role, [dict(ultimate_ready=YES)])
    role.do_perform()
    assert role.phase == "ultimate_finish"
    before = len(controller.posts)
    clock.now = role._stationary_deadline

    role.do_perform()

    assert controller.posts[before:] == ["capture"]
    assert not combat.input_scope.blocked and combat.input_scope.owned_contact is None
    assert role.phase == "prepare" and role._single_stage == "opening"
    assert len(warnings) == 1
    assert warnings[0].startswith("inverse_crown_single ultimate_finish_wait_bounded")


def test_ultimate_finish_bar_still_full_resumes_at_the_bound(monkeypatch):
    """按完大招条还一直读满（按键没生效）：等到 45 s 上限就回准备阶段重来，不放弃本场。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    observations(monkeypatch, role, [dict(ultimate_ready=YES)] + [dict(resource_appearance="full")] * 3)
    role.do_perform()
    released = clock.now
    clock.now = released + module._SINGLE_FINISH_RESUME_SECONDS + 1
    role.do_perform()
    assert role.phase == "ultimate_finish" and not warnings

    clock.now = role._stationary_deadline
    role.do_perform()
    assert role.phase == "prepare" and role._single_finish_started is None
    assert warnings == ["inverse_crown_single ultimate_finish_wait_timeout resource=full"]
    assert not combat.input_scope.blocked and context.tasker.stop_requests == 0

    role.do_perform()
    assert _downs(controller) == [("down", 1000, 650), ("down", 1105, 500)]


def test_ultimate_wait_with_hidden_hp_outlives_the_deadline_and_still_ends(monkeypatch):
    """演出里 HUD 一直读不到：超过 45 s 也不抛错；HUD 回来后照常回准备阶段。"""
    role, combat, context, controller, clock = setup_role(monkeypatch)
    warnings = []
    monkeypatch.setattr(role.action.logger, "warning", lambda fmt, *args: warnings.append(fmt % args))
    observations(monkeypatch, role, [dict(ultimate_ready=YES)])
    role.do_perform()
    hp = context.recognition_map["检查血量"]
    context.recognition_map["检查血量"] = None
    before, touches = len(controller.posts), len(controller.touches)
    clock.now = role._stationary_deadline + 10
    role.do_perform()
    assert role.phase == "ultimate_finish" and not combat.input_scope.blocked
    assert len(controller.touches) == touches and not warnings

    context.recognition_map["检查血量"] = hp
    role.do_perform()
    assert role.phase == "prepare"
    assert len(warnings) == 1 and warnings[0].startswith("inverse_crown_single ultimate_finish_wait_bounded")
    assert all(post == "capture" for post in controller.posts[before:])
    assert len(controller.touches) == touches


# ---- 厄债条与大招键的像素判据（数值来自 2026-12-09 囚笼 A 区设备录像的标定） ----


@pytest.mark.parametrize("lit, color, expected", [
    (213, (50, 70, 180), 1.0),          # 红条全亮
    (180, (50, 70, 180), 180 / 213),    # 270 厄债
    (106, (50, 70, 180), 106 / 213),    # 半条
    (4, (50, 70, 180), 4 / 213),
    (0, (50, 70, 180), 0.0),
])
def test_debt_fill_ratio_counts_only_the_lit_part_of_the_bar(lit, color, expected):
    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    frame[62:65, 76:76 + lit] = color
    assert module.debt_fill_ratio(frame) == pytest.approx(expected)
    assert module.debt_is_full(frame) is (expected >= module._DEBT_FULL_RATIO)


def test_debt_fill_ratio_ignores_a_blue_energy_bar_and_other_layouts():
    blue = np.zeros((720, 1280, 3), dtype=np.uint8)
    blue[62:65, 76:289] = (255, 150, 0)  # 必杀能量条：万事在场时整条是蓝的
    assert module.debt_fill_ratio(blue) == pytest.approx(0.0)
    assert not module.debt_is_full(blue)
    assert module.debt_fill_ratio(np.zeros((2, 2, 3), dtype=np.uint8)) is None
    assert not module.debt_is_full(np.zeros((1080, 2376, 3), dtype=np.uint8))


def _highlighted_full_bar(white_columns, *, transition=None):
    geometry = module._StationaryVisualGeometry(
        (1280, 720), (76, 62, 213, 3), (942, 594, 124, 126), (1004, 657),
    )
    frame = appearance_frame(geometry, blue=False)
    if white_columns:
        frame[62:65, 76:76 + white_columns] = (235, 235, 245)
    if transition is not None:
        x = 76 + white_columns
        frame[62:65, x:x + len(transition)] = transition
    return frame, geometry


def test_full_bar_with_a_white_highlight_inside_still_reads_full():
    """实战满条左段是白色高光（C 区 13:56 那帧左侧 58 列），右段红到橙，过渡处几列偏粉。

    原规则要求整条都是红色填充，这种满条一直读成 unknown。
    """
    frame, geometry = _highlighted_full_bar(58, transition=[(205, 160, 235)] * 3 + [(170, 110, 215)] * 3)
    assert module._stationary_resource_appearance(frame, geometry) == "full"
    assert module.debt_is_full(frame)
    frame, geometry = _highlighted_full_bar(5)
    assert module._stationary_resource_appearance(frame, geometry) == "full"


@pytest.mark.parametrize("case, appearance", [
    ("white_flash", "unknown"), ("dark_gap", "unknown"),
    ("half_red_rest_dark", "unknown"), ("dark_endpoint", "unknown"),
])
def test_lenient_full_rule_still_rejects_flash_gaps_and_half_bars(case, appearance):
    """宽松规则只容忍条内 3% 以内（约 6 列）不亮——留给白高光到红色之间偏粉的过渡列。"""
    frame, geometry = _highlighted_full_bar(0)
    if case == "white_flash":
        frame[:] = 255
    elif case == "dark_gap":
        frame[62:65, 175:183] = (20, 20, 20)
    elif case == "half_red_rest_dark":
        frame[62:65, 190:289] = (60, 60, 80)
        frame[62:65, 289] = (60, 60, 80)
    else:
        frame[62:65, 288] = (60, 60, 80)
    assert module._stationary_resource_appearance(frame, geometry) == appearance
    if case in {"white_flash", "half_red_rest_dark"}:
        assert not module.debt_is_full(frame)


@pytest.mark.parametrize("case, expected", [
    ("white_flash", False),        # C 区 115–117 s：点亮冲到 1.00、红色只有 0–0.28
    ("half_red_rest_white", True),  # 已知局限：红色过半、其余被白色特效盖住时分不清白高光
])
def test_debt_is_full_needs_red_on_at_least_half_the_bar(case, expected):
    frame, _ = _highlighted_full_bar(0)
    if case == "white_flash":
        frame[:] = 255
    else:
        frame[62:65, 183:289] = (235, 235, 245)
    assert module.debt_is_full(frame) is expected


def _skill_button(*, ring, disc=(131, 135, 145)):
    geometry = module._StationaryVisualGeometry(
        (1280, 720), (76, 62, 213, 3), (942, 594, 124, 126), (1004, 657),
    )
    frame = appearance_frame(geometry, resource="empty", blue=False)
    x, y, width, height = geometry.skill_roi
    cx, cy = geometry.skill_center
    yy, xx = np.ogrid[y:y + height, x:x + width]
    radius = np.hypot(xx - cx, yy - cy)
    size = min(width, height)
    patch = frame[y:y + height, x:x + width]
    patch[radius <= 0.52 * size] = disc
    if ring is not None:
        patch[(radius >= 0.42 * size) & (radius <= 0.48 * size)] = ring
    return frame, geometry


def test_illuminated_skill_button_is_a_bright_thin_ring_not_saturated_cyan():
    """实战键亮是一圈发白的细环加淡灰蓝盘面（A 区 96.7–111.1 s、C 区 13:56 整帧），没有饱和青色。"""
    lit, geometry = _skill_button(ring=(225, 225, 230))
    assert module._stationary_skill_blue_ring(lit, geometry) is YES
    dim, _ = _skill_button(ring=(150, 150, 160))
    assert module._stationary_skill_blue_ring(dim, geometry) is not YES
    plain, _ = _skill_button(ring=None)
    assert module._stationary_skill_blue_ring(plain, geometry) is not YES
    flash = np.full((720, 1280, 3), 255, dtype=np.uint8)  # 整屏白闪：亮环不比环外亮
    assert module._stationary_skill_blue_ring(flash, geometry) is not YES
