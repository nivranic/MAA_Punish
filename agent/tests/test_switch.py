"""Tests for action.combat.core.switch."""

from __future__ import annotations

from itertools import chain, count, cycle, repeat
from types import SimpleNamespace

import pytest

from action.combat.core import switch
from action.combat.core.switch import (
    attempt_switch_to_color,
    blind_attack_click,
    click_qte_by_color,
    click_qte_until_done,
    detect_visible_team_colors,
)
from action.combat.core.team import TeamSnapshot
from action.combat.qte import COLOR_TO_SWITCH_CLASS, QteFrame
from action.combat.qte_release import click_any_release_qte, click_release_qte_if_ready

from test_support.fakes import FakeClock, FakeContext, FakeJob, make_hit, make_miss, make_qte_hit


def qte_view(box=None, color: str = "R") -> QteFrame:
    """只含一个（或零个）换人头像的检测帧；用于逐帧回放 QTE 模型结果。"""
    by_class = {}
    if box is not None:
        by_class[COLOR_TO_SWITCH_CLASS[color]] = SimpleNamespace(box=box)
    return QteFrame(b"img", by_class, [])


class TestBlindAttackClick:
    def test_runs_pipeline_attack_action(self):
        context = FakeContext()
        blind_attack_click(context)
        assert context.actions == ["攻击"]
        assert context.tasker.controller.clicks == []

    def test_dodges_then_attacks_when_warning_hits(self):
        context = FakeContext(recognition_map={"自动闪避": make_hit()})
        blind_attack_click(context)
        assert context.actions == ["闪避", "攻击"]
        assert context.tasker.controller.clicks == []


class TestDetectVisibleTeamColors:
    def test_sorts_by_vertical_position(self):
        context = FakeContext(
            recognition_map={
                "识别QTE": make_qte_hit(
                    (0, (0, 300, 40, 40)),
                    (4, (0, 100, 40, 40)),
                    (2, (0, 200, 40, 40)),
                ),
            }
        )
        assert detect_visible_team_colors(context, b"img") == ["B", "Y", "R"]
        assert len(context.recognition_calls) == 1

    def test_shared_detection_then_filter_the_wanted_colors(self, monkeypatch):
        """一次「识别QTE」推理覆盖所有色位，再按 colors 过滤。"""
        context = FakeContext(
            recognition_map={
                "识别QTE": make_qte_hit(
                    (0, (0, 300, 40, 40)),
                    (4, (0, 100, 40, 40)),
                    (2, (0, 200, 40, 40)),
                ),
            }
        )
        asked = []
        original = context.run_recognition
        monkeypatch.setattr(
            context, "run_recognition",
            lambda entry, *args, **kwargs: (asked.append(entry), original(entry, *args, **kwargs))[1],
        )

        assert detect_visible_team_colors(context, b"img", ["B"]) == ["B"]
        assert asked == ["识别QTE"]

    def test_ready_teammate_can_locate_but_cannot_switch(self):
        hit = make_qte_hit((5, (0, 150, 40, 40)), (2, (0, 260, 40, 40)))
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert detect_visible_team_colors(ctx, b"img") == ["Y"]
        assert not click_qte_by_color(ctx, "B", b"img")
        assert click_qte_by_color(ctx, "Y", b"img")
        assert ctx.tasker.controller.clicks == [(20, 280)]

    def test_raw_detections_cannot_override_filtered_targets(self):
        hit = make_qte_hit((4, (0, 150, 40, 40)))
        hit.all_results = [
            *hit.filtered_results,
            SimpleNamespace(cls_index=0, score=0.4, box=(0, 260, 40, 40)),
        ]
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert detect_visible_team_colors(ctx, b"img") == ["B"]
        assert not click_qte_by_color(ctx, "R", b"img")


class TestReleaseQte:
    def test_ready_only_in_requested_order_with_one_inference(self):
        hit = make_qte_hit(
            (0, (0, 100, 40, 40)),
            (3, (0, 200, 40, 40)),
            (5, (0, 300, 40, 40)),
        )
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert click_any_release_qte(ctx, b"img") == "B"
        assert len(ctx.recognition_calls) == 1
        assert ctx.tasker.controller.clicks == [(20, 320)]
        assert click_any_release_qte(ctx, b"img", ("y", "B")) == "Y"
        assert ctx.tasker.controller.clicks[-1] == (20, 220)
        assert not click_release_qte_if_ready(ctx, "R", b"img")

    @pytest.mark.parametrize("color, index", [("R", 1), ("Y", 3), ("B", 5)])
    def test_single_ready_color(self, color, index):
        hit = make_qte_hit((index, (20, 30, 80, 80)))
        ctx = FakeContext(recognition_map={"识别QTE": hit})
        assert click_release_qte_if_ready(ctx, color, b"img")
        assert ctx.tasker.controller.clicks == [(60, 70)]
        assert not detect_visible_team_colors(ctx, b"img")


class TestClickQteByColor:
    def test_clicks_when_qte_visible(self):
        context = FakeContext(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        assert click_qte_by_color(context, "R", b"img", burst=2) is True
        assert context.tasker.controller.clicks == [(120, 220), (120, 220)]

    def test_returns_false_when_qte_missing(self):
        context = FakeContext(recognition_map={"识别QTE": make_miss()})
        assert click_qte_by_color(context, "R", b"img") is False
        assert context.tasker.controller.clicks == []


class TestAttemptSwitchToColor:
    def test_already_arrived_returns_true_without_qte_click(self, monkeypatch):
        context = FakeContext()
        monkeypatch.setattr(
            switch,
            "is_switch_arrived",
            lambda _ctx, _img, cls_name: cls_name == "Spectre",
        )
        assert attempt_switch_to_color(context, "R", "Spectre") is True
        assert context.tasker.controller.clicks == []

    def test_returns_false_when_qte_not_found(self, monkeypatch):
        context = FakeContext(recognition_map={"识别QTE": make_miss()})
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)
        assert attempt_switch_to_color(context, "R", "Spectre") is False

    def test_looks_again_on_a_new_frame_when_the_qte_model_misses_once(self, monkeypatch):
        """QTE 模型会隔几帧漏认一次（2026-12-11 囚笼 c21）：换一帧再看，都漏才算没有。"""
        context = FakeContext()
        looks = iter((qte_view(), qte_view((100, 200, 40, 40), "R")))
        monkeypatch.setattr(switch, "detect_qte", lambda *_: next(looks))
        monkeypatch.setattr(switch, "capture_frame", lambda *_: b"img")
        arrived = iter((False, True))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args, **_kwargs: next(arrived))
        monkeypatch.setattr(switch, "auto_dodge", lambda *_, **__: None)
        monkeypatch.setattr(switch.time, "sleep", lambda _seconds: None)

        assert attempt_switch_to_color(context, "R", "Spectre", verify_timeout=5.0) is True
        assert context.tasker.controller.clicks == [(120, 220)]

    def test_three_missed_frames_still_mean_no_qte(self, monkeypatch):
        context = FakeContext()
        frames = []
        monkeypatch.setattr(switch, "detect_qte", lambda *_: qte_view())
        monkeypatch.setattr(switch, "capture_frame", lambda *_: frames.append(1) or b"img")
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)
        monkeypatch.setattr(switch.time, "sleep", lambda _seconds: None)

        assert attempt_switch_to_color(context, "R", "Spectre") is False

        assert len(frames) == switch._QTE_LOOK_TRIES and context.tasker.controller.clicks == []

    def test_succeeds_after_qte_click(self, monkeypatch):
        context = FakeContext(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        calls = {"n": 0}

        def fake_arrived(_ctx, _img, cls_name):
            calls["n"] += 1
            return calls["n"] >= 2 and cls_name == "Spectre"

        monkeypatch.setattr(switch, "is_switch_arrived", fake_arrived)
        monkeypatch.setattr(switch.time, "monotonic", lambda: 0.0)
        monkeypatch.setattr(switch.time, "sleep", lambda _s: None)

        assert attempt_switch_to_color(
            context,
            "R",
            "Spectre",
            verify_timeout=5.0,
            poll_interval=0.01,
        ) is True
        assert context.tasker.controller.clicks

    def test_times_out_when_never_arrives(self, monkeypatch):
        context = FakeContext(
            recognition_map={"识别QTE": make_qte_hit((0, (100, 200, 40, 40)))}
        )
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args: False)

        clock = {"t": 0.0}

        def monotonic():
            clock["t"] += 1.0
            return clock["t"]

        monkeypatch.setattr(switch.time, "monotonic", monotonic)
        monkeypatch.setattr(switch.time, "sleep", lambda _s: None)

        assert (
            attempt_switch_to_color(
                context,
                "R",
                "Spectre",
                verify_timeout=2.0,
                poll_interval=0.01,
            )
            is False
        )

    def test_confirmed_role_arrives_when_target_qte_stays_gone(self, monkeypatch):
        """真机 7.0：预设已实名、目标 QTE 点击后消失，旧 attack_template 却始终不命中。"""
        context = FakeContext()
        clock = FakeClock()
        box = (100, 200, 40, 40)
        looks = chain(
            (qte_view(box, "B"),),
            (qte_view(box, "B"), qte_view(), qte_view()),
        )
        monkeypatch.setattr(switch, "detect_qte", lambda *_: next(looks))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args, **_kwargs: False)
        monkeypatch.setattr(switch, "auto_dodge", lambda *_, **__: None)
        monkeypatch.setattr(switch.time, "monotonic", clock.monotonic)
        monkeypatch.setattr(switch.time, "sleep", clock.sleep)

        assert attempt_switch_to_color(
            context, "B", "InverseCrown", confirmed=True, verify_timeout=10.0, poll_interval=0.1,
        ) is True
        assert context.tasker.controller.clicks == [(120, 220)] * 3

    def test_confirmed_role_does_not_arrive_on_alternating_misses(self, monkeypatch):
        context = FakeContext()
        clock = FakeClock()
        box = (100, 200, 40, 40)
        looks = chain(
            (qte_view(box, "B"),),
            cycle((qte_view(), qte_view(box, "B"))),
        )
        monkeypatch.setattr(switch, "detect_qte", lambda *_: next(looks))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args, **_kwargs: False)
        monkeypatch.setattr(switch, "auto_dodge", lambda *_, **__: None)
        monkeypatch.setattr(switch.time, "monotonic", clock.monotonic)
        monkeypatch.setattr(switch.time, "sleep", clock.sleep)

        assert attempt_switch_to_color(
            context, "B", "InverseCrown", confirmed=True, verify_timeout=3.0, poll_interval=0.1,
        ) is False
        assert context.tasker.controller.clicks

    def test_unconfirmed_role_qte_disappearance_is_not_arrival(self, monkeypatch):
        context = FakeContext()
        clock = FakeClock()
        box = (100, 200, 40, 40)
        looks = chain((qte_view(box, "B"),), repeat(qte_view()))
        monkeypatch.setattr(switch, "detect_qte", lambda *_: next(looks))
        monkeypatch.setattr(switch, "is_switch_arrived", lambda *_args, **_kwargs: False)
        monkeypatch.setattr(switch, "auto_dodge", lambda *_, **__: None)
        monkeypatch.setattr(switch.time, "monotonic", clock.monotonic)
        monkeypatch.setattr(switch.time, "sleep", clock.sleep)

        assert attempt_switch_to_color(
            context, "B", "InverseCrown", verify_timeout=1.0, poll_interval=0.1,
        ) is False

    def test_selection_frame_and_cached_qte_are_reused(self, monkeypatch):
        """选人帧定位 QTE 时复用同一帧的缓存结果；到位检查仍读点击后的新帧。"""
        ctx = FakeContext(recognition_map={"识别QTE": make_miss()})
        target = SimpleNamespace(box=(100, 200, 40, 40))
        cached = QteFrame(b"selected", {COLOR_TO_SWITCH_CLASS["B"]: target}, [])
        monkeypatch.setattr(switch, "capture_frame", lambda *_: b"after")
        monkeypatch.setattr(
            switch, "is_switch_arrived", lambda _ctx, image, _cls: image == b"after",
        )
        assert attempt_switch_to_color(
            ctx, "B", "Spectre", selection_frame=b"selected", selection_qte=cached,
        ) is True
        assert ctx.tasker.controller.clicks == [(120, 220)]
        assert not [c for c in ctx.recognition_calls if c["entry"] == "识别QTE"]


@pytest.mark.parametrize(
    ("before", "after", "confirmation", "roster", "strict", "click_ok", "arrived"),
    [
        (("B", "Y"), ("R", "Y"), ("R", "Y"), "GeneralFight", False, True, True),
        (("Y",), ("R", "Y"), ("R", "Y"), "GeneralFight", False, True, False),
        (("B", "Y"), ("Y",), ("Y",), "GeneralFight", False, True, False),
        (("B", "Y"), ("B", "Y"), ("B", "Y"), "GeneralFight", False, True, False),
        (("B", "Y"), ("R", "Y"), ("B", "Y"), "GeneralFight", False, True, False),
        (("B", "Y"), ("R", "Y"), ("R", "Y"), "Spectre", False, True, False),
        (("B", "Y"), ("R", "Y"), ("R", "Y"), "GeneralFight", True, True, False),
        (("B", "Y"), ("R", "Y"), ("R", "Y"), "GeneralFight", False, False, False),
    ],
    ids=["two-fresh-frames", "missing-old-color", "partial", "unchanged", "one-frame",
         "named-team", "strict", "rejected-click"],
)
def test_generic_triplet_arrival_uses_complete_before_and_after_qte(
    monkeypatch, before, after, confirmation, roster, strict, click_ok, arrived,
):
    context = FakeContext(
        recognition_map={"识别QTE": make_qte_hit((4, (100, 200, 40, 40)))}
    )
    combat = SimpleNamespace(
        roguelike3_identity_required=strict,
        is_observation_protected=lambda: False,
        team=TeamSnapshot(roster, "GeneralFight", "GeneralFight", "R"),
    )
    frames = chain((before, before, after, confirmation), repeat(confirmation))
    clock = count(step=0.125)
    monkeypatch.setattr(switch, "capture_frame", lambda *_: next(frames))
    monkeypatch.setattr(switch, "detect_visible_team_colors", lambda _, frame: frame)
    monkeypatch.setattr(switch, "is_switch_arrived", lambda *_, **__: False)
    monkeypatch.setattr(switch, "auto_dodge", lambda *_, **__: None)
    monkeypatch.setattr(switch.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(switch.time, "sleep", lambda _: None)
    if not click_ok:
        monkeypatch.setattr(context.tasker.controller, "post_click", lambda *_: FakeJob(succeeded=False))

    assert attempt_switch_to_color(context, "B", "GeneralFight", combat=combat, verify_timeout=1) is arrived
    if arrived:
        assert context.tasker.controller.clicks == [(120, 220)]


class TestClickQteUntilDone:
    def test_returns_true_when_qte_disappears(self, monkeypatch):
        context = FakeContext()
        looks = iter((qte_view((100, 200, 40, 40), "R"), qte_view()))
        monkeypatch.setattr(switch, "detect_qte", lambda *_: next(looks))
        monkeypatch.setattr(
            switch,
            "active_delay",
            lambda *_args, **_kwargs: True,
        )
        assert click_qte_until_done(context, "R", b"img", max_loops=3) is True

    def test_returns_false_when_initial_qte_missing(self):
        context = FakeContext(recognition_map={"识别QTE": make_miss()})
        assert click_qte_until_done(context, "R", b"img") is False
