from action.activity.JoystickHold import lerp


def test_lerp_hits_both_ends():
    assert lerp(100, 300, 0, 8) == 100
    assert lerp(100, 300, 8, 8) == 300


def test_lerp_is_monotonic_and_midpoint_is_halfway():
    values = [lerp(100, 300, step, 8) for step in range(9)]
    assert values == sorted(values)
    assert lerp(100, 300, 4, 8) == 200


def test_lerp_clamps_overrun_and_handles_zero_steps():
    assert lerp(0, 100, 20, 8) == 100
    assert lerp(0, 100, 3, 0) == 100
