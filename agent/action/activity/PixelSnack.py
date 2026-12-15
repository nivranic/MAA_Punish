"""像素嚼嚼乐：用摇杆闭环走到最近的像素豆，按时间预算收尾。

进关流程（活动中心 → 像素嚼嚼乐 → 前往 → 关卡选择 → 开始游戏）由 Pipeline 负责；
这个 Custom 动作只处理「已经站在俯视地图里」之后的事：

1. 截一帧，先看退出节点（关卡完成 / 结算 / 返回提示）有没有命中，命中就收手；
2. 用识别节点找出角色和所有像素豆，选最近的、且不在 HUD 覆盖区的那个；
3. 把「角色 → 豆子」的方向换算成摇杆落点，`post_swipe` 从摇杆圆心推到落点，持续 `step_ms`；
4. 循环到时间预算用完或退出节点命中。

参数（Pipeline 里写在 custom_action_param）：
    character_node  角色模板识别节点名，默认「像素_角色」
    bean_node       像素豆模板识别节点名，默认「像素_豆子」
    exit_node       退出判定节点名，默认「像素_结束」
    center          摇杆圆心 [x, y]，默认 [200, 565]
    radius          摇杆半径，默认 90
    budget_ms       总时长预算，默认 90000
    step_ms         每次摇杆拖动的持续时间，默认 350
    min_distance    忽略离角色太近的豆子，默认 24
"""

from __future__ import annotations

import json
import time

from maa.context import Context
from maa.custom_action import CustomAction

from action.activity.pixel_geometry import (
    Point,
    fallback_direction,
    pick_target,
    stick_target,
)
from logger_component import LoggerComponent

logger = LoggerComponent(__name__).logger


def _center_of(box) -> Point:
    return Point(box.x + box.w // 2, box.y + box.h // 2)


def _all_centers(result) -> list[Point]:
    """识别结果里所有命中框的中心点；没有结果时返回空列表。"""
    if not result or not result.hit:
        return []
    points: list[Point] = []
    for detail in getattr(result, "all_results", None) or ():
        if detail.box is None:
            continue
        points.append(_center_of(detail.box))
    if not points and result.best_result is not None and result.best_result.box is not None:
        points.append(_center_of(result.best_result.box))
    return points


class PixelSnack(CustomAction):
    """在像素嚼嚼乐地图里自动吃豆，按预算退出。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        param = json.loads(argv.custom_action_param or "{}")
        character_node = param.get("character_node", "像素_角色")
        bean_node = param.get("bean_node", "像素_豆子")
        exit_node = param.get("exit_node", "像素_结束")
        center = Point(*param.get("center", [200, 565]))
        radius = int(param.get("radius", 90))
        budget_ms = int(param.get("budget_ms", 90000))
        step_ms = int(param.get("step_ms", 350))
        min_distance = int(param.get("min_distance", 24))

        controller = context.tasker.controller
        deadline = time.monotonic() + budget_ms / 1000.0
        step = 0
        beans_eaten = 0
        exit_reason = "budget"

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                exit_reason = "stopped"
                break

            image = controller.post_screencap().wait().get()
            if context.run_recognition(exit_node, image).hit:
                exit_reason = "exit_node"
                break

            characters = _all_centers(context.run_recognition(character_node, image))
            beans = _all_centers(context.run_recognition(bean_node, image))
            if not characters:
                exit_reason = "character_lost"
                break

            character = characters[0]
            target = pick_target(beans, character, min_distance=min_distance)
            if target is None:
                dx, dy = fallback_direction(step)
                target = Point(character.x + dx * radius, character.y + dy * radius)
            else:
                beans_eaten += 1

            end = stick_target(center, radius, character, target)
            controller.post_swipe(center.x, center.y, end.x, end.y, step_ms).wait()
            step += 1

        logger.info(
            "PixelSnack: 结束(%s) 步数=%s 吃到目标=%s 用时预算=%sms",
            exit_reason,
            step,
            beans_eaten,
            budget_ms,
        )
        return CustomAction.RunResult(success=exit_reason != "character_lost")
