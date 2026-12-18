"""冰队（露西亚·逆冕／布偶熊·骇影／万事·明晰梦）的轮切：开场先换逆冕，离场按录屏顺序交给下一位。

依据是用户 11-09 录屏：囚笼三场万事只站 0.7 s 就换逆冕；战区段逆冕 → 骇影 → 万事 → 逆冕，
一圈约 44 s（台账 §2.637）。2026-12-09 囚笼实战里 40–57 s 才切到逆冕，骇影一阶段从不主动离场；
同一天战区两场里逆冕离场换万事时切人 0.2 s 就「到位」、一下没点，名单还被改成「R 位是逆冕」。
"""

from unittest.mock import Mock

from action.combat.config.inverse_crown_profile import InverseCrownProfile
from action.combat.core import role_detect, session as session_module
from action.combat.core.provider import CombatCheck
from action.combat.core.role_factory import create_role
from action.combat.core.session import CombatTask
from action.combat.core.team import TeamSnapshot, publish_team_roster
from action.combat.roles import spectre as spectre_module
from action.combat.roles.spectre import Spectre
from test_support.fakes import FakeClock, FakeContext, make_hit, make_miss

NAMES = {"R": "万事·明晰梦", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}
# 没有专属脚本的通用角色名：映射到 GeneralFight，占位/实名占位用例用它当反例。
GENERIC_NAMES = {"R": "亚里莎·回音", "B": "露西亚·逆冕", "Y": "布偶熊·骇影"}


def _combat(monkeypatch, *, current="R", R="LucidDreamer", B="InverseCrown", Y="Spectre",
            profile=None, qte=("B", "Y"), names=None, on_field_since=0.0):
    context = FakeContext(recognition_map={"检查闪避": make_hit(), "自动闪避": make_miss()})
    combat = CombatTask(context, CombatCheck(), inverse_crown_profile=profile)
    combat.team = TeamSnapshot(R=R, B=B, Y=Y, current=current)
    if names:
        combat._confirmed_role_names = dict(names)
    combat.roles = {
        color: create_role(combat, color, combat.team.cls_at(color))
        for color in ("R", "B", "Y") if combat.team.cls_at(color)
    }
    combat.combat_ui_visible = True
    combat.current_field_since = on_field_since
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", lambda *_: list(qte))
    return combat


def _act_only(combat):
    """把每个角色的每拍换成记录器，测试里只看派发给了谁。"""
    acts = []
    for name, role in combat.roles.items():
        role.perform = Mock(side_effect=lambda name=name: acts.append(name))
    return acts


# ---- 开场先换逆冕


def test_opener_switches_the_starter_to_inverse_crown_before_it_acts(monkeypatch):
    combat = _combat(monkeypatch)
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()

    assert switched.call_count == 1 and switched.call_args.args[0] == "B"
    assert switched.call_args.kwargs["attacker"] is combat.roles["R"]
    assert switched.call_args.kwargs["opening"] is True
    assert acts == [] and combat._rotation_opener_done
    combat.perform()
    assert switched.call_count == 1 and acts == ["R"]  # 之后照常派发


def test_opener_does_not_wait_out_the_field_stay(monkeypatch):
    """录屏里万事只站 0.7 s：开场的定向换人不等 5 秒站场时长，别的切人照旧要等。"""
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    combat = _combat(monkeypatch, on_field_since=clock.now)  # 首发刚上场
    attempt = Mock(return_value=True)
    monkeypatch.setattr(session_module, "attempt_switch_to_color", attempt)
    monkeypatch.setattr(combat, "_correct_role_from_field", lambda *_: ("逆冕", "InverseCrown"))

    assert not combat.can_switch() and combat.can_switch(opening=True)
    assert not combat.switch_to_color("B", attacker=combat.roles["R"])  # 普通切人：站场 CD 中
    assert attempt.call_count == 0 and combat._switch_fail_streak == {}

    combat.perform()

    assert attempt.call_count == 1 and attempt.call_args.args[1] == "B"
    assert combat.team.current == "B" and combat._rotation_opener_done


def test_opener_waits_for_inverse_crown_first_then_lets_the_starter_act(monkeypatch):
    """逆冕的 QTE 还没亮：开场前几秒只等，不让首发出招；过了这段时间照旧出招、下一拍再看。

    2026-12-11 囚笼 c20（设备录像，按游戏自己的战斗计时）：HUD 出现到逆冕上场 A、C 区都是 18 秒。
    通用角色一拍 4–6 秒，两次开场检查之间就过去这么久；用户录屏里逆冕是 HUD 出现后约 1 秒上场。
    """
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    combat = _combat(monkeypatch, qte=("R",))  # 逆冕的 QTE 还没亮
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()
    clock.now += combat.ROTATION_OPENER_WAIT_SECONDS / 2
    combat.perform()
    assert switched.call_count == 0 and acts == []
    assert not combat._rotation_opener_done

    clock.now += combat.ROTATION_OPENER_WAIT_SECONDS
    combat.perform()
    assert switched.call_count == 0 and acts == ["R"]
    assert not combat._rotation_opener_done


def test_opener_picks_the_target_once(monkeypatch):
    """开场选好目标之后切人执行不再选第二次：选一次要认三个 QTE，约 0.6 秒（c20 B 区两次相隔 1.0 秒）。"""
    combat = _combat(monkeypatch)
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)
    detect = Mock(side_effect=lambda *_: ["B", "Y"])
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", detect)

    combat.perform()

    assert switched.call_count == 1 and switched.call_args.args[0] == "B"
    assert detect.call_count == 1 and acts == [] and combat._rotation_opener_done


def test_opener_asks_the_qte_model_only_about_inverse_crowns_slot(monkeypatch):
    """2026-12-11 囚笼 c21：开场把三个色位的 QTE 都看一遍要 3.2 秒，看到蓝键时已经过了两秒多。只找逆冕就只看蓝位。"""
    combat = _combat(monkeypatch)
    _act_only(combat)
    monkeypatch.setattr(combat, "switch_to_color", Mock(return_value=True))
    detect = Mock(side_effect=lambda *_: ["B"])
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", detect)

    combat.perform()

    assert detect.call_count == 1 and detect.call_args.args[2] == ["B"]
    assert combat._rotation_opener_done

    # 不限定类名时照旧三个都看
    other = _combat(monkeypatch)
    other._rotation_opener_done = True
    detect = Mock(side_effect=lambda *_: ["B", "Y"])
    monkeypatch.setattr(other.combat_check, "detect_qte_colors", detect)

    other.choose_switch_color(other.roles["R"])

    assert detect.call_args.args[2] == ["B", "Y"]


def test_opener_only_targets_inverse_crown(monkeypatch):
    """逆冕的 QTE 没亮时只让骇影亮着也不切：2026-12-11 囚笼 c18 B 区开场切到了骇影，逆冕 73 秒才上场。

    这一拍不去调 request_role_switch（选不到目标的那条路会重置首发的阶段、进重试 CD），逆冕的 QTE 亮了才切。
    """
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    visible = {"colors": ["Y"]}
    combat = _combat(monkeypatch, qte=())
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", lambda *_: list(visible["colors"]))
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)
    starter = combat.roles["R"]

    combat.perform()
    combat.perform()
    assert switched.call_count == 0 and acts == []  # 开场前几秒只等
    assert not combat._rotation_opener_done and combat.switch_retry_cooldown_remaining() == 0
    assert starter.phase == "idle"  # the starter's stage was not reset by a refused request

    clock.now += combat.ROTATION_OPENER_WAIT_SECONDS
    combat.perform()
    assert switched.call_count == 0 and acts == ["R"]  # 过了等待：首发照常出招
    assert not combat._rotation_opener_done and starter.phase == "idle"

    visible["colors"] = ["B", "Y"]
    combat.perform()

    assert switched.call_count == 1 and switched.call_args.args[0] == "B"
    assert acts == ["R"] and combat._rotation_opener_done


def test_opener_keeps_waiting_through_several_missed_checks(monkeypatch):
    """QTE 模型会隔几帧漏认一次蓝键：2026-12-11 囚笼 c21 真帧回放 14 秒里漏了 4 段，最长 3 秒。

    之前只等 3 秒，第一次没认到就把场交给通用脚本，万事的一拍 12–20 秒，逆冕等到万事阵亡才上场。
    """
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    visible = {"colors": []}
    combat = _combat(monkeypatch, qte=())
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", lambda *_: list(visible["colors"]))
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    for _ in range(4):
        combat.perform()
        clock.now += 2.0

    assert switched.call_count == 0 and acts == []  # 8 秒里看了四次，漏认就只等

    visible["colors"] = ["B"]
    combat.perform()

    assert switched.call_count == 1 and acts == [] and combat._rotation_opener_done


def test_opener_does_not_wait_for_the_pause_button_to_be_seen_again(monkeypatch):
    """暂停键是半透明的，背景一亮模板就漏：c21 开场连漏 4 拍、5 秒，主循环每拍都跳过出招。

    开场找逆冕只认当前帧上的 QTE 图标，图标在就照常切；图标不在就什么都不发，别的出招照旧等。
    """
    combat = _combat(monkeypatch)
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)
    combat.combat_ui_visible = False

    combat.perform()

    assert switched.call_count == 1 and switched.call_args.args[0] == "B" and acts == []

    delayed = _combat(monkeypatch, qte=("Y",))
    acts = _act_only(delayed)
    switched = Mock(return_value=True)
    monkeypatch.setattr(delayed, "switch_to_color", switched)
    delayed.combat_ui_visible = False

    delayed.perform()
    assert switched.call_count == 0 and acts == []

    delayed._rotation_opener_done = True
    delayed.perform()
    assert switched.call_count == 0 and acts == []


def test_only_cls_restricts_the_switch_choice_to_that_member(monkeypatch):
    combat = _combat(monkeypatch)  # 逆冕（B）和骇影（Y）的 QTE 都亮着
    roles = combat.roles

    assert combat.choose_switch_color(roles["R"]) == "B"  # the opener is not done: 逆冕 first
    assert combat.choose_switch_color(roles["R"], only_cls="Spectre") == "Y"
    assert combat.choose_switch_color(roles["R"], only_cls="InverseCrown") == "B"
    monkeypatch.setattr(combat.combat_check, "detect_qte_colors", lambda *_: ["Y"])
    assert combat.choose_switch_color(roles["R"], only_cls="InverseCrown") is None
    assert combat.choose_switch_color(roles["R"], only_cls="Effulgence") is None


def test_opener_tries_again_after_a_slow_tick_inside_the_window(monkeypatch):
    """c18 C 区：第一次失败后万事的一拍打了 9.6 秒，下一拍落在 11 秒处；窗口 20 秒，这一拍还要再试。"""
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)
    combat = _combat(monkeypatch)
    acts = _act_only(combat)
    switched = Mock(side_effect=[False, True])
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()  # the first try fails
    clock.now += 11.0
    combat.perform()

    assert switched.call_count == 2 and switched.call_args.args[0] == "B"
    assert acts == ["R"] and combat._rotation_opener_done


def test_opener_gives_up_after_its_window(monkeypatch):
    combat = _combat(monkeypatch)
    acts = _act_only(combat)
    switched = Mock(return_value=False)
    monkeypatch.setattr(combat, "switch_to_color", switched)
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(session_module.time, "monotonic", clock.monotonic)

    for _ in range(3):
        combat.perform()
    assert switched.call_count == 3 and acts == ["R"] * 3 and not combat._rotation_opener_done
    clock.now += combat.ROTATION_OPENER_WINDOW + 1

    for _ in range(2):
        combat.perform()

    assert switched.call_count == 3 and acts == ["R"] * 5 and combat._rotation_opener_done


def test_opener_is_skipped_when_inverse_crown_already_starts(monkeypatch):
    combat = _combat(monkeypatch, current="B")
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()

    assert switched.call_count == 0 and acts == ["B"] and combat._rotation_opener_done


def test_opener_is_skipped_when_switching_is_disabled(monkeypatch):
    combat = _combat(monkeypatch)
    combat.SWITCH_DISABLED = True
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()

    assert switched.call_count == 0 and acts == ["R"] and combat._rotation_opener_done


def test_opener_also_runs_in_cage_while_the_starter_is_on_field(monkeypatch):
    """囚笼的站场脚本只在逆冕在场时屏蔽切人；万事首发时开场照样先换逆冕。"""
    combat = _combat(monkeypatch, profile=InverseCrownProfile(enabled=True, scene="single"))
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()

    assert switched.call_count == 1 and acts == []


def test_other_teams_are_left_alone(monkeypatch):
    """带逆冕但不是冰队三人的队伍不介入：开场不换人，离场沿用原有选择。"""
    combat = _combat(monkeypatch, R="InverseCrown", B="GeneralFight", Y="Effulgence")
    acts = _act_only(combat)
    switched = Mock(return_value=True)
    monkeypatch.setattr(combat, "switch_to_color", switched)

    combat.perform()

    assert switched.call_count == 0 and acts == ["R"] and combat._rotation_opener_done
    assert all(combat._rotation_preferred_cls(role) is None for role in combat.roles.values())


def test_opener_and_confirmed_names_are_read_per_battle(monkeypatch):
    context = FakeContext()
    publish_team_roster(context, {"R": "LucidDreamer", "B": "InverseCrown", "Y": "Spectre"}, role_names=NAMES)

    class FixedTeamCheck(CombatCheck):
        def detect_team(self, context, combat):
            return TeamSnapshot(R="LucidDreamer", B="InverseCrown", Y="Spectre", current="R", entry_verified=True)

    combat = CombatTask(context, FixedTeamCheck())
    combat._rotation_opener_done = True
    combat._rotation_opener_since = 5.0

    assert combat.load_team() is True

    assert not combat._rotation_opener_done and combat._rotation_opener_since is None
    assert combat.slot_identity_confirmed("R") and combat.slot_identity_confirmed("B")


def test_slots_without_published_names_stay_placeholders():
    combat = CombatTask(FakeContext(), CombatCheck())
    combat.team = TeamSnapshot(R="GeneralFight", B="InverseCrown", Y="Spectre", current="R")
    assert not combat.slot_identity_confirmed("R")


class _PublishedTeamCheck(CombatCheck):
    """进战直接采用发布的三人名单（预设编队），名单没有声明实名首发。"""

    def detect_team(self, context, combat):
        return TeamSnapshot(R="LucidDreamer", B="InverseCrown", Y="Spectre", current="R")


def _load_published_team(monkeypatch, *, names=NAMES, profile=None, **options):
    context = FakeContext(recognition_map={"检查闪避": make_hit(), "自动闪避": make_miss()})
    publish_team_roster(context, {"R": "LucidDreamer", "B": "InverseCrown", "Y": "Spectre"}, role_names=names)
    combat = CombatTask(context, _PublishedTeamCheck(), inverse_crown_profile=profile, **options)
    scan = Mock(return_value=("万事·明晰梦", "LucidDreamer"))
    monkeypatch.setattr(combat, "_correct_role_from_field", scan)
    return combat, scan


def test_a_named_starter_is_not_recognized_again_at_entry(monkeypatch):
    """2026-12-11 囚笼 c21：进战后先认人花了 6.7 秒（三次盲发普攻，各带一次 OCR 和一次模型），认完才开始找逆冕。

    预设编队发布的实名色位，场上认人改不了名单（只改 GeneralFight 占位），囚笼站场和轮切都直接去找逆冕的 QTE。
    """
    for profile in (None, InverseCrownProfile(enabled=True, scene="single"),
                    InverseCrownProfile(enabled=True, scene="rotation")):
        combat, scan = _load_published_team(monkeypatch, profile=profile)

        assert combat.load_team() is True

        assert scan.call_count == 0 and combat.current_role_name == "明晰梦"
        assert combat.slot_identity_confirmed("R") and not combat._rotation_opener_done


def test_a_placeholder_starter_is_still_recognized_at_entry(monkeypatch):
    combat, scan = _load_published_team(monkeypatch, names=None)

    assert combat.load_team() is True and scan.call_count == 1
    assert not combat.slot_identity_confirmed("R") and combat.current_role_name == "万事·明晰梦"


def test_r03_and_protected_input_still_recognize_the_starter_at_entry(monkeypatch):
    combat, scan = _load_published_team(monkeypatch, roguelike3_identity_required=True)
    confirm = Mock(return_value="万事·明晰梦")
    monkeypatch.setattr(combat, "_confirm_entry_field_identity", confirm)

    assert combat.load_team() is True

    assert confirm.call_count == 1 and scan.call_count == 0

    combat, scan = _load_published_team(monkeypatch)
    monkeypatch.setattr(combat, "is_observation_protected", lambda: True)

    assert combat.load_team() is True and scan.call_count == 1


# ---- 离场交给下一位


def test_ice_team_hands_over_in_the_recorded_order(monkeypatch):
    combat = _combat(monkeypatch, qte=("R", "B", "Y"))
    combat._rotation_opener_done = True
    roles = combat.roles
    for leaving, expected in (("B", "Y"), ("Y", "R"), ("R", "B")):
        combat.team.current = leaving  # 离场的人正在场上
        assert combat.choose_switch_color(roles[leaving]) == expected


def test_rotation_prefers_the_next_member_only_when_their_qte_is_visible(monkeypatch):
    combat = _combat(monkeypatch, current="B", qte=("R",))
    combat._rotation_opener_done = True
    assert combat.choose_switch_color(combat.roles["B"]) == "R"  # 骇影没亮，按原规则选


def test_starter_own_switch_request_within_the_window_goes_to_inverse_crown(monkeypatch):
    combat = _combat(monkeypatch)
    assert combat.choose_switch_color(combat.roles["R"]) == "B"


# ---- 发布过实名的色位：切人到位与场上校验


def test_confirmed_generic_target_is_not_arrived_while_a_dedicated_member_is_on_field(monkeypatch):
    monkeypatch.setattr(role_detect, "is_cls_on_field", lambda *_: False)
    on_field = {"name": "逆冕", "cls": "InverseCrown"}
    monkeypatch.setattr(role_detect, "detect_current_role", lambda *_, **__: (on_field["name"], on_field["cls"]))

    # 没发布实名的占位名单保持旧行为：场上是专属角色也算到位。
    assert role_detect.is_switch_arrived(FakeContext(), b"img", "GeneralFight") is True
    assert role_detect.is_switch_arrived(FakeContext(), b"img", "GeneralFight", strict=True) is False

    on_field.update(name="明晰梦", cls="GeneralFight")
    assert role_detect.is_switch_arrived(FakeContext(), b"img", "GeneralFight", strict=True) is True


def test_switch_to_a_confirmed_member_asks_for_strict_arrival(monkeypatch):
    combat = _combat(monkeypatch, current="B", qte=("R",), names=NAMES)
    attempt = Mock(return_value=False)
    monkeypatch.setattr(session_module, "attempt_switch_to_color", attempt)

    combat.switch_to_color("R", attacker=combat.roles["B"])

    assert attempt.call_args.kwargs["confirmed"] is True


def test_switch_to_a_placeholder_member_keeps_the_lenient_arrival(monkeypatch):
    combat = _combat(monkeypatch, current="B", qte=("R",))
    attempt = Mock(return_value=False)
    monkeypatch.setattr(session_module, "attempt_switch_to_color", attempt)

    combat.switch_to_color("R", attacker=combat.roles["B"])

    assert attempt.call_args.kwargs["confirmed"] is False


def test_a_named_member_is_not_recognized_again_after_the_switch(monkeypatch):
    """切到位之后那次认人同样只对占位有意义：c21 里逆冕到位后又过了 2.3 秒才开始她的循环。"""
    combat = _combat(monkeypatch, names=NAMES)
    monkeypatch.setattr(session_module, "attempt_switch_to_color", Mock(return_value=True))
    scan = Mock(return_value=("露西亚·逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_correct_role_from_field", scan)

    assert combat.switch_to_color("B", attacker=combat.roles["R"], opening=True)

    assert scan.call_count == 0 and combat.team.current == "B"
    assert combat.current_role_name == "逆冕"


def test_a_placeholder_member_is_still_recognized_after_the_switch(monkeypatch):
    combat = _combat(monkeypatch)
    monkeypatch.setattr(session_module, "attempt_switch_to_color", Mock(return_value=True))
    scan = Mock(return_value=("露西亚·逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_correct_role_from_field", scan)

    assert combat.switch_to_color("B", attacker=combat.roles["R"], opening=True)

    assert scan.call_count == 1 and combat.team.current == "B"
    assert combat.current_role_name == "露西亚·逆冕"


def test_arrival_frame_still_showing_the_dedicated_member_does_not_rewrite_the_roster(monkeypatch):
    # 已发布实名的通用占位：7.0.0 后冰队第三人有了 LucidDreamer，占位场景改用通用角色名。
    combat = _combat(monkeypatch, current="B", R="GeneralFight", names=GENERIC_NAMES)
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())

    display, cls = combat._correct_role_from_field("R", "GeneralFight", b"img")

    assert combat.team.R == "GeneralFight" and combat.roles["R"].cls_name == "GeneralFight"
    assert combat.team.B == "InverseCrown"
    assert (display, cls) == ("逆冕", "GeneralFight")  # 名单保持原样


def test_placeholder_slot_is_still_completed_from_the_field(monkeypatch):
    combat = _combat(monkeypatch, current="B", R="GeneralFight")
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())

    display, cls = combat._correct_role_from_field("R", "GeneralFight", b"img")

    assert combat.team.R == "InverseCrown" and cls == "InverseCrown"


def test_field_check_moves_to_the_detected_member_instead_of_rewriting_a_confirmed_slot(monkeypatch):
    """万事阵亡后游戏自动换上逆冕：名单不改成「R 位是逆冕」，当前色位改到 B。"""
    combat = _combat(monkeypatch, R="GeneralFight", names=GENERIC_NAMES)  # 通用占位在 R 位
    inverse_crown = combat.roles["B"]
    monkeypatch.setattr(session_module, "is_dodge_button_visible", lambda *_: True)
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_: False)
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())
    combat.frame = b"img"

    assert combat.refresh_field_role(combat.roles["R"]) is True

    assert combat.team.R == "GeneralFight" and combat.team.current == "B"
    assert combat.get_current_role() is inverse_crown


def test_field_check_still_rewrites_a_placeholder_slot(monkeypatch):
    combat = _combat(monkeypatch, R="GeneralFight")  # R 位是没发布实名的 GeneralFight
    monkeypatch.setattr(session_module, "is_dodge_button_visible", lambda *_: True)
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_: False)
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())
    combat.frame = b"img"

    assert combat.refresh_field_role(combat.roles["R"]) is True

    assert combat.team.R == "InverseCrown" and combat.team.current == "R"


def test_field_check_never_rewrites_a_confirmed_roster_for_an_unlisted_class(monkeypatch):
    combat = _combat(monkeypatch, R="GeneralFight", names=GENERIC_NAMES)
    monkeypatch.setattr(session_module, "is_dodge_button_visible", lambda *_: True)
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("深红囚影", "CrimsonWeave"))
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_: False)
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())
    combat.frame = b"img"

    assert combat.refresh_field_role(combat.roles["R"]) is False

    assert (combat.team.R, combat.team.B, combat.team.Y) == ("GeneralFight", "InverseCrown", "Spectre")


# ---- 骇影：一阶段不能一直站着


def _spectre(monkeypatch, clock, *, on_field_for, team=("Spectre", "", "")):
    context = FakeContext(recognition_map={"自动闪避": make_miss()})
    combat = CombatTask(context, CombatCheck())
    combat.team = TeamSnapshot(R=team[0], B=team[1], Y=team[2], current="R")
    role = Spectre(combat, "R", "Spectre")
    combat.roles = {"R": role}
    combat.roles.update({  # 队友只用来判断是不是冰队三人
        color: create_role(combat, color, cls)
        for color, cls in zip(("B", "Y"), team[1:]) if cls
    })
    combat.current_field_since = clock.now - on_field_for
    monkeypatch.setattr(role.action, "lens_lock", Mock())
    monkeypatch.setattr(role.action, "continuous_attack", Mock())
    monkeypatch.setattr(role.action, "count_signal_balls", Mock(return_value=0))
    monkeypatch.setattr(role.action, "check_status", Mock(return_value=False))
    return role


TEAM = ("Spectre", "InverseCrown", "LucidDreamer")


def test_spectre_leaves_phase_one_after_the_stay_limit(monkeypatch):
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=spectre_module._P1_MAX_STAY_SECONDS - 0.5, team=TEAM)

    role.do_perform()
    assert role.phase != "switch" and role.action.continuous_attack.called

    clock.now += 1.0
    role.action.continuous_attack.reset_mock()
    role.do_perform()
    assert role.phase == "switch"
    assert not role.action.continuous_attack.called  # 这一拍只切人，不出招


def test_spectre_keeps_fighting_between_switch_retries(monkeypatch):
    """想切却切不了（QTE 没亮、切人失败回落到 idle）时不能站着不动。"""
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=60.0, team=TEAM)
    role.do_perform()
    assert role.phase == "switch"

    role.phase = "idle"  # on_switch_failed 的回落
    clock.now += 1.0
    role.action.continuous_attack.reset_mock()
    role.do_perform()
    assert role.phase != "switch" and role.action.continuous_attack.called

    clock.now += spectre_module._P1_SWITCH_RETRY_SECONDS
    role.do_perform()
    assert role.phase == "switch"


def test_spectre_stay_limit_does_not_interrupt_phase_two(monkeypatch):
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=60.0, team=TEAM)
    role.phase = "p2_scan"
    monkeypatch.setattr(role, "_phase_p2_scan", Mock())

    for _ in range(5):
        role.do_perform()

    assert role.phase == "p2_scan" and role._phase_p2_scan.call_count == 5


def test_spectre_in_a_solo_team_never_asks_to_switch(monkeypatch):
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=600.0)

    role.do_perform()

    assert role.phase != "switch"


def test_spectre_stay_limit_applies_to_the_ice_team_only(monkeypatch):
    """别的队伍里骇影一阶段沿用原行为：到场也不会因为这个上限主动离场。"""
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=600.0, team=("Spectre", "Effulgence", "GeneralFight"))

    role.do_perform()

    assert role.phase != "switch" and role.action.continuous_attack.called


def test_spectre_stay_clock_follows_its_own_field_time(monkeypatch):
    clock = FakeClock(now=100.0)
    monkeypatch.setattr(spectre_module.time, "monotonic", clock.monotonic)
    role = _spectre(monkeypatch, clock, on_field_for=0.0, team=TEAM)
    role.combat.current_field_since = clock.now  # 刚上场
    monkeypatch.setattr(role.action, "ball_elimination_target", Mock())
    monkeypatch.setattr(role.action, "check_Skill_energy_bar", Mock(return_value=False))

    for elapsed in (5.0, 10.0, 15.0, 19.5):
        clock.now = 100.0 + elapsed
        role.phase = "p1_clear"
        role.do_perform()
        assert role.phase == "p1_clear"

    clock.now = 100.0 + spectre_module._P1_MAX_STAY_SECONDS + 0.5
    role.do_perform()
    assert role.phase == "switch"
