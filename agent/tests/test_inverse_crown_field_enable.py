"""名单是占位、进战后才认出逆冕：这一场也按循环打（用户 2026-12-11：逆冕的旧打法全部换成新的）。

2026-12-11 映射 mp4：带淘汰成员的一轮没有切预设，任务发布的是占位名单，入口按名单启用不了；
两场都走了原状态机（「长按特殊球打连段」「蓄力横扫」）。名单里没有逆冕的战斗照旧不读布局校验。
"""

from unittest.mock import Mock

import pytest

from action.combat.config.inverse_crown_profile import InverseCrownProfile, InverseCrownUnavailable
from action.combat.core import session as session_module
from action.combat.core.provider import CombatCheck
from action.combat.core.role_factory import create_role
from action.combat.core.session import CombatTask
from action.combat.core.team import TeamSnapshot
from action.combat.entry import runner
from test_support.fakes import FakeContext, make_hit, make_miss


def _placeholder_team(monkeypatch, *, node_data=None, **options):
    context = FakeContext(
        recognition_map={"检查闪避": make_hit(), "自动闪避": make_miss()}, node_data=node_data,
    )
    combat = CombatTask(context, CombatCheck(), **options)
    combat.team = TeamSnapshot(R="GeneralFight", B="GeneralFight", Y="GeneralFight", current="R")
    combat.roles = {color: create_role(combat, color, "GeneralFight") for color in ("R", "B", "Y")}
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())
    return combat


def _layout_ok(monkeypatch):
    return monkeypatch.setattr(runner, "require_inverse_crown_layout", lambda _context: None)


def test_inverse_crown_recognized_at_entry_turns_on_the_loop(monkeypatch, capsys):
    _layout_ok(monkeypatch)
    combat = _placeholder_team(monkeypatch)

    display, cls = combat._correct_role_from_field("R", "GeneralFight", b"img")

    assert (display, cls) == ("逆冕", "InverseCrown") and combat.team.R == "InverseCrown"
    profile = combat.inverse_crown_profile
    assert profile.enabled and profile.scene == "rotation" and profile.loop_active
    assert combat.roles["R"].inverse_crown_profile is profile
    assert combat.input_scope is not None and not combat.input_scope.give_up_battle
    assert "进战后才认出逆冕，在场按循环打，大招后交给下一位" in capsys.readouterr().out


def test_layout_failure_keeps_the_ordinary_state_machine(monkeypatch, capsys):
    """校验不过不算这一场失败：她照原状态机打，不开输入作用域。"""
    def reject(_context):
        raise InverseCrownUnavailable("layout_calibration_required")

    monkeypatch.setattr(runner, "require_inverse_crown_layout", reject)
    combat = _placeholder_team(monkeypatch)

    combat._correct_role_from_field("R", "GeneralFight", b"img")

    assert combat.team.R == "InverseCrown" and type(combat.roles["R"]).__name__ == "InverseCrown"
    assert combat.inverse_crown_profile == InverseCrownProfile()
    assert combat.roles["R"].inverse_crown_profile.enabled is False
    assert combat.input_scope is None
    assert "逆冕新打法未启用: inverse_crown:layout_calibration_required" in capsys.readouterr().out


def test_cage_turns_on_the_standing_loop(monkeypatch):
    _layout_ok(monkeypatch)
    combat = _placeholder_team(
        monkeypatch, node_data={"选择角色程序": {"attach": {"cage": True}}},
    )

    combat._rebind_role_at("R", "InverseCrown")

    assert combat.inverse_crown_profile.scene == "single"
    assert combat.input_scope is not None and combat.input_scope.give_up_battle


def test_r03_never_enables_the_loop(monkeypatch):
    monkeypatch.setattr(runner, "require_inverse_crown_layout", lambda _ctx: pytest.fail("R03 keeps its own policy"))
    combat = _placeholder_team(monkeypatch, roguelike3_identity_required=True)

    combat._rebind_role_at("R", "InverseCrown")

    assert combat.inverse_crown_profile == InverseCrownProfile() and combat.input_scope is None


def test_an_enabled_profile_is_left_alone(monkeypatch):
    monkeypatch.setattr(runner, "require_inverse_crown_layout", lambda _ctx: pytest.fail("already enabled"))
    combat = _placeholder_team(monkeypatch, inverse_crown_profile=InverseCrownProfile(enabled=True, scene="single"))
    scope = combat.input_scope

    combat._rebind_role_at("R", "InverseCrown")

    assert combat.inverse_crown_profile is combat.roles["R"].inverse_crown_profile
    assert combat.inverse_crown_profile.scene == "single" and combat.input_scope is scope


def test_other_classes_do_not_read_the_layout(monkeypatch):
    """名单里没有逆冕、场上也不是她：照旧不读布局校准。"""
    monkeypatch.setattr(runner, "require_inverse_crown_layout", lambda _ctx: pytest.fail("no Inverse Crown: no calibration read"))
    combat = _placeholder_team(monkeypatch)

    combat._rebind_role_at("R", "Spectre")

    assert combat.team.R == "Spectre" and combat.inverse_crown_profile == InverseCrownProfile()
    assert combat.input_scope is None


def test_mid_battle_handover_to_inverse_crown_turns_on_the_loop_too(monkeypatch):
    """首发是别人、阵亡后游戏把逆冕换上场（2026-12-11 囚笼 c21 第一场）：认出她的那一拍就按循环接管。"""
    _layout_ok(monkeypatch)
    context = FakeContext(recognition_map={"检查闪避": make_hit(), "自动闪避": make_miss()})
    combat = CombatTask(context, CombatCheck())
    combat.team = TeamSnapshot(R="GeneralFight", B="GeneralFight", Y="GeneralFight", current="R")
    combat.roles = {color: create_role(combat, color, "GeneralFight") for color in ("R", "B", "Y")}
    monkeypatch.setattr(session_module, "is_dodge_button_visible", lambda *_: True)
    monkeypatch.setattr(session_module, "is_cls_on_field", lambda *_: False)
    monkeypatch.setattr(session_module, "detect_current_role", lambda *_a, **_k: ("逆冕", "InverseCrown"))
    monkeypatch.setattr(combat, "_blind_attack_tick", Mock())
    combat.frame = b"img"

    assert combat.refresh_field_role(combat.roles["R"]) is True

    assert combat.inverse_crown_profile.enabled and combat.inverse_crown_profile.scene == "rotation"
    assert combat.roles["R"].inverse_crown_profile.enabled
