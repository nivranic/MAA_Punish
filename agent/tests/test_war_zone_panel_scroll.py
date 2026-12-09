"""The war-zone task panel: claim what is on screen, scroll, claim again, at most three swipes (resource contract;
device acceptance is separate).

Why (2026-12-09): `领取战区奖励` only covers the four rows on screen and nothing scrolled the panel, so the rows
under the fold were never claimed or even seen (台账 §2.636). One swipe was not enough either: the swipe that
follows the tap on 任务 by half a second is ignored by the panel (two device runs the same day), so the scroll node
repeats and the claim list runs after every swipe. The claim lists hang on the nodes themselves: a node without next
ends the task instead of returning to the list it was found in (real-engine replay, same day).
"""

from pathlib import Path

import jsonc

ROOT = Path(__file__).resolve().parents[2]
PIPELINE = ROOT / "resource/base/pipeline"
ENTRY = "首通已完成"
SCROLL = "战区任务面板_下滑"
CLAIM = "[JumpBack]领取战区奖励"
CLOSE = "[JumpBack]关闭奖励"
DONE = "战区奖励已领取"


def _pipeline():
    return jsonc.loads((PIPELINE / "War_Zone.jsonc").read_text(encoding="utf-8"))


def test_entry_claims_the_rows_on_screen_before_the_first_swipe():
    # 第一滑万一就生效，上面几行还没认领就被卷出画面。
    assert _pipeline()[ENTRY]["next"] == [CLAIM, CLOSE, SCROLL]


def test_scroll_node_swipes_up_at_most_three_times():
    scroll = _pipeline()[SCROLL]
    assert scroll["recognition"] == "DirectHit"
    assert scroll["max_hit"] == 3
    assert scroll["action"]["type"] == "Swipe"
    begin, end = (scroll["action"]["param"][key] for key in ("begin", "end"))
    assert begin[0] == end[0] and begin[1] > end[1]
    assert scroll["next"] == [CLAIM, CLOSE, SCROLL, DONE, "[JumpBack]破纪录"]


def test_every_swipe_is_followed_by_the_claim_list():
    # 认领排在再滑的前面，中间的行不会跳过；收尾判断排在最后，滑满三次才轮到它。
    order = _pipeline()[SCROLL]["next"]
    assert order.index(CLAIM) < order.index(SCROLL) < order.index(DONE)
    assert order.index(CLOSE) < order.index(SCROLL)


def test_boxes_cover_the_rows_in_both_panel_positions():
    # 2026-12-09 真机日志（1280×720）：面板到底以后第 7 行的按钮在 y 616-642；第一行的按钮在顶部时
    # y 175-206，到底以后从 y 199 起、高约 30。
    pipeline = _pipeline()
    scroll = pipeline[SCROLL]
    roi = pipeline["领取战区奖励"]["recognition"]["param"]["roi"]
    assert roi[1] + roi[3] >= 642
    # The gesture starts on the reward icons, not on the button column.
    assert scroll["action"]["param"]["begin"][0] < roi[0]
    done = pipeline[DONE]["recognition"]["param"]["roi"]
    assert done[1] <= 175 and done[1] + done[3] >= 199 + 30
    # 够不到第二行的按钮（面板在顶部时从 y 312 起）。
    assert done[1] + done[3] <= 312
