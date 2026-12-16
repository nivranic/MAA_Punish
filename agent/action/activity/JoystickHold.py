"""流光开场走位关：长按摇杆往目标方向持续推。

2026-12-16 实测：44-2「缓缓进军」不是战斗关，场景里没有技能按钮，只有左下摇杆
（圆心约 `[220,540]`）和右上 `TIME` 计时；用 `Swipe` 从摇杆推到正上方 4000ms
角色纹丝不动，说明它不吃一次性滑动，要按下后持续拖住。

参数：
    center       摇杆圆心 [x, y]，默认 [220, 540]
    dx, dy       推动方向（右正、下正），默认 (0, -1) 即往上
    distance     拖动距离（像素），默认 220
    steps        分几次 move 推过去，默认 8
    hold_ms      推到位置后保持多久，默认 3000
    repeat       做几轮，默认 1
"""

from __future__ import annotations

import json
import time

from maa.context import Context
from maa.custom_action import CustomAction

from logger_component import LoggerComponent

logger = LoggerComponent(__name__).logger


def lerp(start: int, end: int, step: int, steps: int) -> int:
    """把 start→end 按 step/steps 切分，step=steps 时正好到 end。"""
    if steps <= 0:
        return end
    ratio = min(step, steps) / steps
    return round(start + (end - start) * ratio)


class JoystickHold(CustomAction):
    """按住摇杆拖到指定方向并保持，再松开。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        param = json.loads(argv.custom_action_param or "{}")
        cx, cy = param.get("center", [220, 540])
        dx, dy = param.get("dx", 0), param.get("dy", -1)
        distance = int(param.get("distance", 220))
        steps = int(param.get("steps", 8))
        hold_ms = int(param.get("hold_ms", 3000))
        repeat = int(param.get("repeat", 1))

        # 方向归一化后乘距离
        length = (dx * dx + dy * dy) ** 0.5 or 1.0
        ex = round(cx + dx / length * distance)
        ey = round(cy + dy / length * distance)

        controller = context.tasker.controller
        for _ in range(max(1, repeat)):
            controller.post_touch_down(cx, cy, 0, 1).wait()
            for step in range(1, steps + 1):
                controller.post_touch_move(
                    lerp(cx, ex, step, steps), lerp(cy, ey, step, steps), 0, 1
                ).wait()
                time.sleep(0.05)
            time.sleep(hold_ms / 1000.0)
            controller.post_touch_up(0).wait()
            time.sleep(0.5)

        logger.info("JoystickHold: 推向 (%s,%s) 距离 %s 保持 %sms", dx, dy, distance, hold_ms)
        return CustomAction.RunResult(success=True)
