"""FieldTracker 阵亡防抖：非预期血量上限变化要在窗口内读到两次才确认。

mine 的 CombatTask 只把 FieldTracker 当旁路追踪器（不驱动出招），所以这里直接
用最小的战斗会话替身驱动 FieldTracker，覆盖上游 v3.14.23 合入的防抖语义。
"""

from __future__ import annotations

from types import SimpleNamespace

from action.combat.core import field as field_mod
from action.combat.core.field import FieldTracker
from action.combat.core.team import TeamSnapshot

R_CLS, B_CLS, Y_CLS = "InverseCrown", "Spectre", "Aeternion"


class _Check:
    hp: tuple[int | None, int | None] = (100, 1000)

    def read_hp_pair(self, context, combat):
        return self.hp


class _Role:
    def reset_state(self) -> None:
        pass


def _combat(snapshot: TeamSnapshot):
    combat = SimpleNamespace(
        team=snapshot,
        roles={color: _Role() for color in ("R", "B", "Y")},
        current_field_since=0.0,
        frame=None,
        context=SimpleNamespace(),
        combat_check=_Check(),
    )
    combat.field = FieldTracker(combat)
    return combat


def _snapshot(*, r=R_CLS, b=B_CLS, y=Y_CLS) -> TeamSnapshot:
    return TeamSnapshot(R=r, B=b, Y=y, current="R")


def _sample(combat, pair: tuple[int | None, int | None]) -> bool:
    combat.combat_check.hp = pair
    combat.field.sample_hp()
    return combat.field.process()


def _no_scan(monkeypatch) -> list[int]:
    calls: list[int] = []

    def fake_detect(*_args, **_kwargs):
        calls.append(1)
        return "未知", "GeneralFight"

    monkeypatch.setattr(field_mod, "detect_current_role", fake_detect)
    return calls


def _start(combat) -> FieldTracker:
    tracker = combat.field
    tracker.role = combat.roles["R"]
    tracker.display_name = "逆冕"
    return tracker


def test_transient_changes_do_not_commit_or_scan(monkeypatch):
    combat = _combat(_snapshot())
    tracker = _start(combat)
    _sample(combat, (100, 1000))
    calls = _no_scan(monkeypatch)

    for max_hp in (2000, 1000, 2000, 3000, 2000):
        assert _sample(combat, (50, max_hp)) is False
        assert combat.field.process() is False  # 同一次采样不能确认两次
        assert tracker.hp_current == 50
        assert tracker.dead_colors == set()
        assert tracker.hp_max_by_color == {"R": 1000}
        assert combat.team.current == "R"
    assert calls == []


def test_unreadable_sample_does_not_count_or_cancel(monkeypatch):
    combat = _combat(_snapshot(b=B_CLS, y=""))
    tracker = _start(combat)
    _sample(combat, (100, 1000))
    now = 10.0
    monkeypatch.setattr(field_mod.time, "monotonic", lambda: now)
    assert _sample(combat, (100, 2000)) is False
    assert _sample(combat, (None, None)) is False
    assert tracker.dead_colors == set()
    now += 3.0
    assert _sample(combat, (90, 2000)) is True
    assert tracker.dead_colors == {"R"}


def test_expired_candidate_requires_another_sample(monkeypatch):
    combat = _combat(_snapshot(b=B_CLS, y=""))
    tracker = _start(combat)
    _sample(combat, (100, 1000))
    now = 10.0
    monkeypatch.setattr(field_mod.time, "monotonic", lambda: now)
    assert _sample(combat, (100, 2000)) is False
    now += 3.1
    assert _sample(combat, (90, 2000)) is False
    assert tracker.dead_colors == set()
    assert _sample(combat, (80, 2000)) is True


def test_expected_switch_discards_pending_death():
    combat = _combat(_snapshot(b=B_CLS, y=""))
    tracker = _start(combat)
    _sample(combat, (100, 1000))
    assert _sample(combat, (100, 2000)) is False
    tracker.adopt_color("B")
    tracker.expect_switch_to("B")
    assert _sample(combat, (100, 3000)) is False
    assert tracker.hp_max_by_color == {"R": 1000, "B": 3000}
    assert _sample(combat, (100, 2000)) is False
    assert tracker.dead_colors == set()


def test_new_battle_discards_pending_death():
    combat = _combat(_snapshot(b=B_CLS, y=""))
    tracker = _start(combat)
    _sample(combat, (100, 1000))
    assert _sample(combat, (100, 2000)) is False
    tracker.reset()
    _sample(combat, (100, 1000))
    assert _sample(combat, (100, 2000)) is False
    assert tracker.dead_colors == set()
