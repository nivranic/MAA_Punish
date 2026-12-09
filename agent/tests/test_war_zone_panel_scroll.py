"""The war-zone task panel is scrolled once before its rows are read (resource contract; device acceptance is separate).

Why (2026-12-09): `领取战区奖励` only covers the first four of the panel's seven rows and nothing scrolled the
panel, so the three rows under the fold were never claimed or even seen (台账 §2.636). The scroll node owns the
claim list because a node without next ends the task instead of returning to the list it was found in (real-engine
replay, same day).
"""

from pathlib import Path

import jsonc

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource/base/pipeline"
SCROLL = "战区任务面板_下滑"
CLAIM = "[JumpBack]领取战区奖励"
CLOSE = "[JumpBack]关闭奖励"
DONE = "战区奖励已领取"


def _nodes():
    pipeline = jsonc.loads((PIPELINE / "War_Zone.jsonc").read_text(encoding="utf-8"))
    return pipeline["首通已完成"], pipeline[SCROLL], pipeline["领取战区奖励"]


def test_done_check_hands_over_to_the_scroll_node():
    first, _, _ = _nodes()
    # It is the only entry: the scroll always hits, anything after it would be dead.
    assert first["next"] == [SCROLL]


def test_scroll_node_swipes_up_once_and_owns_the_claim_list():
    _, scroll, _ = _nodes()
    assert scroll["recognition"] == "DirectHit"
    assert scroll["max_hit"] == 1
    assert scroll["action"]["type"] == "Swipe"
    begin, end = (scroll["action"]["param"][key] for key in ("begin", "end"))
    assert begin[0] == end[0] and begin[1] > end[1]
    assert scroll["next"] == [CLAIM, CLOSE, DONE, "[JumpBack]破纪录"]


def test_claimable_rows_are_read_before_the_done_check():
    # After the swipe the done node reads the fourth row's 已领取; checked first it would end the list
    # while rows below it still say 领取.
    _, scroll, _ = _nodes()
    order = scroll["next"]
    assert order.index(CLAIM) < order.index(DONE)
    assert order.index(CLOSE) < order.index(DONE)


def test_one_swipe_brings_the_last_row_inside_the_claim_box():
    # 2026-12-09 recording (1280x720): after one swipe the seventh row's button sits at y 607-639.
    _, scroll, claim = _nodes()
    roi = claim["recognition"]["param"]["roi"]
    assert roi[1] + roi[3] >= 660
    # The gesture starts on the reward icons, not on the button column.
    assert scroll["action"]["param"]["begin"][0] < roi[0]
