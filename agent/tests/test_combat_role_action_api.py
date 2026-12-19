"""角色脚本只能调用 CombatActions 上真实存在的方法。

2026-12-20 真机取证：霁梦在潜梦态里抛 AttributeError，战斗循环直接以
``exit_reason=exception`` 收场。原因是归一化改造把
``plan_signal_ball_elimination()`` 换成了 ``BattleSnapshot.to_plan()``，
但霁梦/启明/超刻三个角色脚本没跟着改，``self.action.plan_signal_ball_elimination``
在运行时才发现不存在。这类错误只有进了对应角色的战斗才会炸，单元测试不跑角色
就永远看不到，所以这里用静态扫描守一道。
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from action.combat.actions.CombatActions import CombatActions
from action.combat.actions.battle_snapshot import BattleSnapshot
from action.combat.actions.signal_ball_strategy import EliminationPlan

ROLE_DIR = Path(__file__).resolve().parents[1] / "action" / "combat" / "roles"

# CombatActions 在 __init__ 里挂到实例上的属性，不在类属性里
_INSTANCE_ATTRS = {"logger", "context", "assist_tracker"}


def _called_action_attrs(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        inner = node.value
        if (
            isinstance(inner, ast.Attribute)
            and inner.attr == "action"
            and isinstance(inner.value, ast.Name)
            and inner.value.id == "self"
        ):
            names.add(node.attr)
    return names


def test_role_modules_only_call_existing_action_methods():
    available = {name for name in dir(CombatActions) if not name.startswith("__")}
    missing: dict[str, list[str]] = {}
    for path in sorted(ROLE_DIR.glob("*.py")):
        unknown = _called_action_attrs(path) - available - _INSTANCE_ATTRS
        if unknown:
            missing[path.name] = sorted(unknown)
    assert not missing, f"角色脚本调用了 CombatActions 上不存在的方法: {missing}"


@pytest.mark.parametrize("style", ["balanced", "target_first"])
def test_plan_elimination_treats_ignored_slots_as_empty(style):
    actions = CombatActions.__new__(CombatActions)
    # 槽 0 是镜刃球图标（会被 HSV 读成蓝球），真正的蓝三消在槽 1~3
    snapshot = BattleSnapshot(ball_sequence=("blue", "blue", "blue", "blue", "red"))

    without_ignore = actions.plan_elimination(snapshot, "blue", style=style)
    assert isinstance(without_ignore, EliminationPlan)
    assert without_ignore.target == 1

    with_ignore = actions.plan_elimination(
        snapshot, "blue", style=style, ignore_slots=(0,)
    )
    assert with_ignore.target == 2


def test_plan_elimination_passes_through_without_ignored_slots():
    actions = CombatActions.__new__(CombatActions)
    snapshot = BattleSnapshot(ball_sequence=("red", "red", "red"))

    assert actions.plan_elimination(snapshot) == snapshot.to_plan()
