from action.activity.pixel_geometry import (
    HUD_EXCLUSION_RECTS,
    Point,
    fallback_direction,
    in_rect,
    is_playable,
    pick_target,
    stick_target,
)

CENTER = Point(200, 565)
RADIUS = 90


def test_in_rect_is_half_open():
    assert in_rect(Point(0, 0), (0, 0, 10, 10))
    assert in_rect(Point(9, 9), (0, 0, 10, 10))
    assert not in_rect(Point(10, 5), (0, 0, 10, 10))
    assert not in_rect(Point(5, 10), (0, 0, 10, 10))


def test_is_playable_excludes_hud_and_joystick():
    assert is_playable(Point(640, 360))
    # 顶部 HUD 横条
    assert not is_playable(Point(640, 60))
    # 左下摇杆圆盘
    assert not is_playable(Point(200, 565))
    # 底部按键条
    assert not is_playable(Point(640, 700))


def test_pick_target_returns_nearest_playable_bean():
    character = Point(640, 400)
    beans = [Point(900, 400), Point(700, 420), Point(640, 60)]
    # 640,60 在 HUD 里，900,400 更远 → 选中 700,420
    assert pick_target(beans, character) == Point(700, 420)


def test_pick_target_skips_beans_underfoot():
    character = Point(640, 400)
    beans = [Point(645, 402), Point(760, 400)]
    assert pick_target(beans, character) == Point(760, 400)


def test_pick_target_returns_none_without_playable_beans():
    character = Point(640, 400)
    assert pick_target([Point(640, 60), Point(200, 565)], character) is None
    assert pick_target([], character) is None


def test_stick_target_points_toward_target_and_stays_inside_radius():
    # 目标在角色正右方 → 摇杆落点也在正右方，长度 = radius * scale
    end = stick_target(CENTER, RADIUS, Point(600, 300), Point(900, 300))
    assert end.y == CENTER.y
    assert end.x == CENTER.x + round(RADIUS * 0.85)

    # 斜向目标不超出摇杆半径
    end = stick_target(CENTER, RADIUS, Point(600, 300), Point(600, 700))
    distance = ((end.x - CENTER.x) ** 2 + (end.y - CENTER.y) ** 2) ** 0.5
    assert distance <= RADIUS


def test_stick_target_same_position_returns_center():
    assert stick_target(CENTER, RADIUS, Point(700, 400), Point(700, 400)) == CENTER


def test_fallback_direction_cycles_four_ways():
    seen = [fallback_direction(i) for i in range(6)]
    assert seen[:4] == [Point(1, 0), Point(0, 1), Point(-1, 0), Point(0, -1)]
    assert seen[4] == seen[0]


def test_hud_exclusions_do_not_cover_middle_of_map():
    # 地图中段（避开左上摇杆圆盘与顶部/底部 HUD）应当完全可玩
    middle = (350, 150, 600, 300)
    for rect in HUD_EXCLUSION_RECTS:
        x, y, w, h = rect
        overlap_w = min(x + w, middle[0] + middle[2]) - max(x, middle[0])
        overlap_h = min(y + h, middle[1] + middle[3]) - max(y, middle[1])
        assert overlap_w <= 0 or overlap_h <= 0
