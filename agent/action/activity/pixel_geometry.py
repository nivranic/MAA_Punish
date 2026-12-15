"""像素嚼嚼乐（流光活动里的实时小游戏）的移动几何与目标选择。

单独成文件是为了让这些纯函数能在单测里直接跑，不需要 MaaFramework 或设备。
坐标全部用虚拟屏逻辑像素（1280×720）；HUD 里的摇杆、血量条、任务提示都是固定位置。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# 俯视像素地图里不能当目标的空间：顶部 HUD 横条、左下摇杆圆盘、底部按键条。
HUD_EXCLUSION_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (0, 0, 1280, 110),
    (110, 480, 300, 660),
    (0, 660, 1280, 720),
)


@dataclass(frozen=True)
class Point:
    x: int
    y: int


def in_rect(point: Point, rect: tuple[int, int, int, int]) -> bool:
    x, y, w, h = rect
    return x <= point.x < x + w and y <= point.y < y + h


def is_playable(point: Point, exclusions: tuple[tuple[int, int, int, int], ...] = HUD_EXCLUSION_RECTS) -> bool:
    """目标点是否落在地图可玩区（不在 HUD 覆盖范围内）。"""
    return not any(in_rect(point, rect) for rect in exclusions)


def pick_target(
    beans: list[Point],
    character: Point,
    *,
    min_distance: int = 24,
    exclusions: tuple[tuple[int, int, int, int], ...] = HUD_EXCLUSION_RECTS,
) -> Point | None:
    """在可玩区里选离角色最近的像素豆。

    距离太近的豆子不选：它可能已经踩在角色脚下，继续朝它移动会让摇杆输入抖动。
    没有候选时返回 None，交给调用方做兜底移动。
    """
    best: Point | None = None
    best_distance = float("inf")
    for bean in beans:
        if not is_playable(bean, exclusions):
            continue
        distance = math.dist((character.x, character.y), (bean.x, bean.y))
        if distance < min_distance:
            continue
        if distance < best_distance:
            best, best_distance = bean, distance
    return best


def stick_target(
    center: Point,
    radius: int,
    character: Point,
    target: Point,
    *,
    scale: float = 0.85,
) -> Point:
    """把「角色 → 目标」的方向换算成摇杆落点，长度夹到摇杆半径以内。"""
    dx = target.x - character.x
    dy = target.y - character.y
    length = math.hypot(dx, dy)
    if length == 0:
        return Point(center.x, center.y)
    reach = max(1.0, radius * scale)
    return Point(
        round(center.x + dx / length * reach),
        round(center.y + dy / length * reach),
    )


def fallback_direction(step: int) -> Point:
    """找不到豆子时按四方向轮转走一格，避免原地不动。"""
    cycle = ((1, 0), (0, 1), (-1, 0), (0, -1))
    dx, dy = cycle[step % len(cycle)]
    return Point(dx, dy)
