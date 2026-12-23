# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 战斗换人 QTE（QTE.onnx 模型）
作者:overflow65537
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from action.combat.capture import capture_frame
from action.combat.core.role_detect import is_cls_on_field, is_switch_arrived
from action.combat.core.team import GENERIC_CLS_NAME, TEAM_COLORS, TeamSnapshot
from action.combat.timing import active_delay
from action.combat.reactive_dodge import auto_dodge

if TYPE_CHECKING:
    from maa.context import Context

    from action.combat.core.session import CombatTask

logger = logging.getLogger(__name__)

# QTE.onnx 标签：
#   0 red_qte / 1 red_qte_ready   —— 换人 vs 放 QTE 技能
#   2 yellow_qte / 3 yellow_qte_ready
#   4 blue_qte / 5 blue_qte_ready
# 切人只匹配 *_qte；*_qte_ready 用于释放 QTE 技能。
COLOR_TO_SWITCH_CLASS: dict[str, int] = {
    "R": 0,
    "Y": 2,
    "B": 4,
}

COLOR_TO_SKILL_CLASS: dict[str, int] = {
    "R": 1,
    "Y": 3,
    "B": 5,
}

COLOR_TO_QTE_NODE: dict[str, str] = {
    "R": "切换红色QTE",
    "B": "切换蓝色QTE",
    "Y": "切换黄色QTE",
}

COLOR_TO_LOWCODE_NODE: dict[str, str] = {
    "R": "切换红",
    "Y": "切换黄",
    "B": "切换蓝",
}

_CLICK_QTE_MAX_LOOPS = 100
_DEFAULT_VERIFY_TIMEOUT = 12.0
_DEFAULT_VERIFY_POLL = 0.05
_QTE_CLICK_BURST = 3
CHAR_CHECK_ATTACK_COUNT = 2
# 切人前确认目标 QTE 还在：最多看几帧（每帧一次模型）。
_QTE_LOOK_TRIES = 3


def blind_attack_click(
    context: Context, *, attack_count: int = 1, combat: CombatTask | None = None
) -> None:
    """识别等待期间盲发普攻/闪避，走 Pipeline 节点（Win32 为 ClickKey）。"""
    entry = combat is not None and getattr(combat, "_loading_entry_team", False)

    def blocked() -> bool:
        stopped = combat._entry_exit_pending() if entry else context.tasker.stopping
        return stopped or (combat is not None and combat.is_observation_protected())

    if blocked():
        return
    for _ in range(max(1, attack_count)):
        if blocked():
            return
        image = capture_frame(context, combat)
        if entry and not combat._entry_hud_ready(image):
            return
        auto_dodge(context, image, combat=combat, logger=logger)
        if blocked():
            return
        if entry and combat.frame is not image:
            # A dodge attempt invalidates the observed frame even when the
            # action reports failure. Only a new safe frame authorizes attack.
            image = capture_frame(context, combat)
            if not combat._entry_hud_ready(image) or blocked():
                return
        context.run_action("攻击")


SEARCH_ATTACK_COUNT = 2


def search_action_tick(
    context: Context, *, attack_count: int = SEARCH_ATTACK_COUNT
) -> None:
    """角色搜索期间每认一条模板前的盲发：自动闪避判定 + 普攻。

    合并上游 main 时补入（2026-12-18）：``field.py`` 一直 import 这个名字，但 mine
    侧只有等价的 ``blind_attack_click``，没有这个入口；空白点在新测试 import
    ``field`` 时才暴露。行为与上游一致，只是复用 mine 的盲发实现。
    """
    blind_attack_click(context, attack_count=attack_count)


def _box_center(box: Any) -> tuple[int, int]:
    return int(box[0] + box[2] / 2), int(box[1] + box[3] / 2)


def _click_box(context: Context, box: Any) -> None:
    x, y = _box_center(box)
    context.tasker.controller.post_click(x, y).wait()


def _recognize_qte(
    context: Context, color: str, image: Any | None
) -> Any | None:
    node = COLOR_TO_QTE_NODE.get(color.upper())
    if not node:
        return None
    if image is None:
        image = capture_frame(context)
    result = context.run_recognition(node, image)
    if result and result.hit and result.best_result:
        return result
    return None


def detect_visible_team_colors(
    context: Context, image: Any | None = None, colors: list[str] | None = None
) -> list[str]:
    """
    扫描当前可见的换人 QTE，返回 R/B/Y 列表（按屏幕 y 从上到下）。

    ``colors``：只看这些色位。每看一个色位要跑一次 QTE 模型，真机上一次 0.3–1.4 秒。
    """
    if image is None:
        image = capture_frame(context)

    candidates: list[tuple[float, str]] = []
    for color in (COLOR_TO_QTE_NODE if colors is None else colors):
        node = COLOR_TO_QTE_NODE.get(color.upper())
        if not node:
            continue
        result = context.run_recognition(node, image)
        if result and result.hit and result.best_result:
            box = result.best_result.box  # type: ignore[attr-defined]
            center_y = box[1] + box[3] / 2
            candidates.append((center_y, color))

    candidates.sort(key=lambda item: item[0])
    return [color for _, color in candidates]


def click_qte_by_color(
    context: Context, color: str, image: Any | None = None, *, burst: int = 1
) -> bool:
    """按色位持续点击 QTE 换人区（QTE.onnx），默认可连点 burst 次。"""
    result = _recognize_qte(context, color, image)
    if not result:
        return False

    box = result.best_result.box  # type: ignore[attr-defined]
    for _ in range(max(1, burst)):
        _click_box(context, box)
    return True


def _generic_bench_after_switch(
    context: Context, image: Any, team: TeamSnapshot | None, target: str,
) -> set[str] | None:
    if team is None or target not in TEAM_COLORS:
        return None
    current = team.current.upper()
    if current not in TEAM_COLORS or current == target:
        return None
    if any(team.cls_at(color) != GENERIC_CLS_NAME for color in TEAM_COLORS):
        return None
    colors = set(TEAM_COLORS)
    if set(detect_visible_team_colors(context, image)) != colors - {current}:
        return None
    return colors - {target}


def attempt_switch_to_color(
    context: Context,
    color: str,
    target_cls: str,
    *,
    attacker_callback: Callable[[], Any] | None = None,
    verify_timeout: float = _DEFAULT_VERIFY_TIMEOUT,
    poll_interval: float = _DEFAULT_VERIFY_POLL,
    should_stop: Callable[[], bool] | None = None,
    combat: CombatTask | None = None,
    confirmed: bool = False,
) -> bool:
    """
    切人：首次截屏须识别到目标 QTE，之后盲发「攻击 + 换人」直到成功或超时。

    循环内沿用首次识别的触点。普通三人通用队可用切前、切后的完整场外色位确认换人。
    ``confirmed``：目标色位进战时发布过实名（预设编队），到位按严格判定——它的
    GeneralFight 是确定的通用角色，不能让场上原来的专属角色替它「补全身份」。
    """
    target = color.upper()
    # R03 publishes confirmed strategies. A dedicated attacker still on field
    # cannot satisfy a GeneralFight support target before the QTE is clicked.
    arrival_kwargs = {"strict": True} if (
        confirmed or (combat is not None and combat.roguelike3_identity_required)
    ) else {}

    def blocked() -> bool:
        return (
            context.tasker.stopping
            or (should_stop is not None and should_stop())
            or (combat is not None and combat.is_observation_protected())
        )

    deadline = time.monotonic() + verify_timeout
    logger.debug(
        "切人尝试: 色位=%s cls=%s 超时=%.1fs",
        target,
        target_cls,
        verify_timeout,
    )

    image = capture_frame(context, combat)
    if is_switch_arrived(context, image, target_cls, **arrival_kwargs):
        logger.debug("切人到位: %s (%s)", target, target_cls)
        return True

    # QTE 模型会隔几帧漏认一次（2026-12-11 囚笼 c21 真帧回放：蓝键一直在画面上，14 秒里漏了 4 段）。
    # 漏认就换一帧再看；在这里判失败会让调用方进重试 CD、当前角色照常出招一拍。
    qte_result = _recognize_qte(context, target, image)
    for _ in range(_QTE_LOOK_TRIES - 1):
        if qte_result or blocked():
            break
        time.sleep(poll_interval)
        image = capture_frame(context, combat)
        qte_result = _recognize_qte(context, target, image)
    if not qte_result:
        logger.debug("切人失败: 色位=%s 未识别到 QTE", target)
        return False

    qte_x, qte_y = _box_center(qte_result.best_result.box)  # type: ignore[attr-defined]
    logger.debug("切人 QTE 已识别: 色位=%s 坐标=(%s, %s)", target, qte_x, qte_y)
    expected_bench = None
    if target_cls == GENERIC_CLS_NAME and not arrival_kwargs and getattr(combat, "input_scope", None) is None:
        expected_bench = _generic_bench_after_switch(context, image, getattr(combat, "team", None), target)
    # 新 HUD 的专属角色 attack_template 可能已不匹配（2026-12-23 真机 7.0）：
    # 预设已实名且点击成功时，目标 QTE 消失也能证明离场。须连续两帧，
    # 避免把 QTE 自然过期的单帧漏认当成切人成功。
    qte_missing_after_click = 0

    while time.monotonic() < deadline:
        if blocked():
            return False

        if attacker_callback is not None:
            attacker_callback()
        if blocked():
            return False
        warning_image = capture_frame(context, combat)
        auto_dodge(context, warning_image, combat=combat, logger=logger)
        if blocked():
            return False
        if time.monotonic() >= deadline:
            break
        click = context.tasker.controller.post_click(qte_x, qte_y)
        click.wait()
        # Query the terminal status immediately: the agent-side controller API
        # must not be asked about a job id after later captures/recognitions.
        click_ok = click.succeeded

        image = capture_frame(context, combat)
        if is_switch_arrived(context, image, target_cls, **arrival_kwargs):
            logger.debug("切人到位: %s (%s)", target, target_cls)
            return True
        if (
            expected_bench and click_ok
            and set(detect_visible_team_colors(context, image)) == expected_bench
        ):
            if blocked() or time.monotonic() >= deadline:
                return False
            confirmation = capture_frame(context, combat)
            if (
                set(detect_visible_team_colors(context, confirmation)) == expected_bench
                and not blocked()
                and time.monotonic() < deadline
            ):
                logger.debug("切人到位: %s (%s)，连续两帧场外色位 %s", target, target_cls, sorted(expected_bench))
                return True

        if (
            confirmed and click_ok and target_cls != GENERIC_CLS_NAME
            and _recognize_qte(context, target, image) is None
        ):
            qte_missing_after_click += 1
            if qte_missing_after_click >= 2:
                logger.info(
                    "切人到位: %s (%s)，点击后目标 QTE 连续两帧消失",
                    target, target_cls,
                )
                return True
        else:
            qte_missing_after_click = 0

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(poll_interval, remaining))

    logger.debug("切人超时: 色位=%s cls=%s", target, target_cls)
    return False


def click_qte_until_done(
    context: Context,
    color: str,
    image: Any | None = None,
    *,
    tick_callback: Callable[[], Any] | None = None,
    max_loops: int = _CLICK_QTE_MAX_LOOPS,
) -> bool:
    """
    点击 QTE 并在动画期间持续跟进，直到 QTE 区消失（对齐旧 switch _click_qte）。
    """
    if not click_qte_by_color(context, color, image):
        return False

    for _ in range(max_loops):
        if tick_callback is not None:
            tick_callback()
        image = capture_frame(context)
        result = _recognize_qte(context, color, image)
        if result:
            box = result.best_result.box  # type: ignore[attr-defined]
            for _ in range(_QTE_CLICK_BURST):
                _click_box(context, box)
        else:
            return True
        if not active_delay(
            _DEFAULT_VERIFY_POLL,
            on_tick=tick_callback,
        ):
            return False

    return True
