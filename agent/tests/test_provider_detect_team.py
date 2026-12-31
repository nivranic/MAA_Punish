"""Tests for CombatCheck.detect_team entry QTE sizing."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from action.combat.core.provider import CombatCheck, ExplicitTeamEntryError
from action.combat.core.team import GENERIC_CLS_NAME, TEAM_ROSTER_NODE

from test_support.fakes import FakeContext, make_hit, make_qte_hit


@dataclass
class _FakeCombat:
    frame: bytes = b"img"
    current_role_name: str = ""


_EXPLICIT_BLUE_ROSTER = {
    "R": "Limpidity", "B": "InverseCrown", "Y": "", "current": "B",
    "role_names": {"R": "丽芙·霁梦", "B": "露西亚·逆冕", "Y": ""},
}


def _detect_team(
    monkeypatch,
    visible,
    field_cls="Oblivion",
    published=None,
    *,
    track_detect=None,
):
    check = CombatCheck()
    context = FakeContext()
    if published is not None:
        context.node_data[TEAM_ROSTER_NODE] = {"attach": published}

    detect_calls = {"n": 0}

    def fake_detect(*_args, **_kwargs):
        detect_calls["n"] += 1
        return ("终焉", field_cls)

    monkeypatch.setattr(
        "action.combat.core.provider.detect_visible_team_colors",
        lambda *_args, **_kwargs: visible,
    )
    monkeypatch.setattr(
        "action.combat.core.provider.detect_current_role",
        fake_detect,
    )
    snap = check.detect_team(context, _FakeCombat())
    if track_detect is not None:
        track_detect["n"] = detect_calls["n"]
    return snap


class TestDetectTeamByEntryQte:
    def test_no_bench_qte_is_solo_red(self, monkeypatch):
        snap = _detect_team(monkeypatch, visible=["R"])
        assert snap is not None
        assert snap.current == "R"
        assert snap.R == "Oblivion"
        assert snap.B == ""
        assert snap.Y == ""
        assert snap.is_solo() is True

    def test_one_blue_qte_is_duo(self, monkeypatch):
        snap = _detect_team(monkeypatch, visible=["B"])
        assert snap is not None
        assert snap.filled_colors() == ("R", "B")
        assert snap.B == GENERIC_CLS_NAME
        assert snap.is_solo() is False

    def test_generic_published_with_two_qte_is_trio(self, monkeypatch):
        snap = _detect_team(
            monkeypatch,
            visible=["B", "Y"],
            published={
                "R": GENERIC_CLS_NAME,
                "B": GENERIC_CLS_NAME,
                "Y": GENERIC_CLS_NAME,
            },
        )
        assert snap is not None
        assert snap.filled_colors() == ("R", "B", "Y")
        assert snap.R == "Oblivion"
        assert snap.B == GENERIC_CLS_NAME
        assert snap.Y == GENERIC_CLS_NAME

    def test_specialized_roster_skips_qte_and_uses_selection(self, monkeypatch):
        calls = {}
        snap = _detect_team(
            monkeypatch,
            visible=[],
            field_cls="Hyperreal",
            published={
                "R": "Oblivion",
                "B": "Spectre",
                "Y": "Aeternion",
            },
            track_detect=calls,
        )
        assert snap is not None
        assert snap.R == "Oblivion"
        assert snap.B == "Spectre"
        assert snap.Y == "Aeternion"
        assert calls["n"] == 0

    def test_mixed_specialized_skips_qte(self, monkeypatch):
        snap = _detect_team(
            monkeypatch,
            visible=["B"],
            published={
                "R": "InverseCrown",
                "B": GENERIC_CLS_NAME,
                "Y": GENERIC_CLS_NAME,
            },
        )
        assert snap is not None
        assert snap.R == "InverseCrown"
        assert snap.B == GENERIC_CLS_NAME
        assert snap.Y == GENERIC_CLS_NAME

    def test_empty_published_with_two_qte_uses_generic_bench(self, monkeypatch):
        snap = _detect_team(monkeypatch, visible=["Y", "B"], published=None)
        assert snap is not None
        assert snap.B == GENERIC_CLS_NAME
        assert snap.Y == GENERIC_CLS_NAME
        assert snap.current == "R"

    @pytest.mark.parametrize("red_class", [0, 1], ids=["ordinary", "ready"])
    def test_named_blue_starter_keeps_the_red_bench_slot(self, monkeypatch, red_class):
        check = CombatCheck()
        context = FakeContext(
            node_data={TEAM_ROSTER_NODE: {"attach": _EXPLICIT_BLUE_ROSTER}},
            recognition_map={"识别QTE": make_qte_hit((red_class, (100, 200, 40, 40)))},
        )
        combat = _FakeCombat()
        acquisitions = []
        recognize = context.run_recognition

        def frame(*_):
            acquisitions.append(combat.frame)
            return combat.frame

        def identify(ctx, image, *, on_tick):
            assert ctx is context and image is combat.frame and on_tick is None
            return "逆冕", "InverseCrown"

        def observe(node, image):
            assert image is combat.frame
            return recognize(node, image)

        monkeypatch.setattr(check, "_get_frame", frame)
        monkeypatch.setattr("action.combat.core.provider.detect_current_role", identify)
        monkeypatch.setattr(context, "run_recognition", observe)

        combat.team = check.detect_team(context, combat)

        assert combat.team is not None
        assert combat.team.entry_verified
        assert combat.team.current == "B"
        assert combat.team.current_cls() == "InverseCrown"
        assert combat.team.other_filled_colors() == ("R",)
        assert combat.current_role_name == "露西亚·逆冕"
        assert acquisitions == [combat.frame]
        assert not context.actions and not context.tasker.controller.clicks

        switch_colors = ["R"] if red_class == 0 else []
        assert check.detect_qte_colors(context, combat) == switch_colors

    @pytest.mark.parametrize("current,actual,bench_classes", [
        ("R", ("逆冕", "InverseCrown"), (4,)),
        ("B", ("霁梦", "InverseCrown"), (0,)),
        ("B", ("未知", GENERIC_CLS_NAME), (0,)),
        ("B", ("逆冕", "InverseCrown"), (0, 5)),
        ("B", ("逆冕", "InverseCrown"), (0, 2)),
        ("B", ("逆冕", "InverseCrown"), ()),
    ], ids=["wrong-actor", "wrong-name-with-same-class", "unknown-actor", "current-on-bench",
            "extra-bench", "missing-bench"])
    def test_explicit_starter_rejects_conflicting_or_missing_hud_evidence(
        self, monkeypatch, current, actual, bench_classes,
    ):
        check = CombatCheck()
        attach = {**_EXPLICIT_BLUE_ROSTER, "current": current}
        recognition_map = (
            {"识别QTE": make_qte_hit(*[(index, (100, 200, 40, 40)) for index in bench_classes])}
            if bench_classes else {}
        )
        context = FakeContext(
            node_data={TEAM_ROSTER_NODE: {"attach": attach}},
            recognition_map=recognition_map,
        )
        combat = _FakeCombat()

        def identify(ctx, image, *, on_tick):
            assert ctx is context and image is combat.frame and on_tick is None
            return actual

        monkeypatch.setattr("action.combat.core.provider.detect_current_role", identify)

        with pytest.raises(ExplicitTeamEntryError, match="explicit_entry_hud_unconfirmed"):
            check.detect_team(context, combat)
        assert combat.current_role_name == ""
        assert not context.actions and not context.tasker.controller.clicks

    def test_explicit_starter_checks_entry_exit_after_frame_acquisition(self, monkeypatch):
        check = CombatCheck()
        context = FakeContext(node_data={TEAM_ROSTER_NODE: {"attach": _EXPLICIT_BLUE_ROSTER}})
        combat = _FakeCombat(frame=None)
        combat._loading_entry_team = True
        exit_frame = object()

        def capture(*_):
            combat.frame = exit_frame
            return exit_frame

        def exit_on_frame():
            assert combat.frame is exit_frame
            return True

        combat._entry_exit_on_current_frame = exit_on_frame
        monkeypatch.setattr(check, "_get_frame", capture)
        monkeypatch.setattr("action.combat.core.provider.detect_current_role",
                            lambda *_, **__: pytest.fail("exit frame cannot identify the starter"))

        assert check.detect_team(context, combat) is None
        assert not context.actions and not context.tasker.controller.clicks

    @pytest.mark.parametrize("overrides", [
        {"current": "X"},
        {"current": "Y"},
        {"current": None},
        {"R": "", "B": "", "Y": ""},
        {"R": GENERIC_CLS_NAME, "B": GENERIC_CLS_NAME,
         "role_names": {"R": "薇拉·瑰丽", "B": "丽芙·流光", "Y": ""}},
        {"role_names": {}},
        {"role_names": {"R": "丽芙·霁梦", "B": "丽芙·霁梦", "Y": ""}},
        {"role_names": {"R": "", "B": "露西亚·逆冕", "Y": ""}},
    ], ids=["bad-color", "empty-slot", "null", "empty-roster", "generic-roster", "no-names",
            "wrong-name", "missing-bench-name"])
    def test_invalid_explicit_current_refuses_before_observation(self, monkeypatch, overrides):
        check = CombatCheck()
        attach = {**_EXPLICIT_BLUE_ROSTER, **overrides}
        context = FakeContext(node_data={TEAM_ROSTER_NODE: {"attach": attach}})
        monkeypatch.setattr(check, "_get_frame", lambda *_: pytest.fail("invalid entry captured a frame"))

        with pytest.raises(ExplicitTeamEntryError, match="explicit_entry_roster_invalid"):
            check.detect_team(context, _FakeCombat())
        assert not context.actions and not context.tasker.controller.clicks

    def test_cleared_current_preserves_the_legacy_red_default(self, monkeypatch):
        roster = {**_EXPLICIT_BLUE_ROSTER, "current": "", "role_names": {}}
        snap = _detect_team(monkeypatch, visible=[], published=roster)
        assert snap is not None
        assert not snap.entry_verified
        assert snap.current == "R"
        assert snap.current_cls() == "Limpidity"

    def test_r03_uses_its_existing_red_entry_and_hud_check(self, monkeypatch):
        check = CombatCheck()
        context = FakeContext(node_data={TEAM_ROSTER_NODE: {"attach": _EXPLICIT_BLUE_ROSTER}})
        combat = _FakeCombat()
        combat.roguelike3_identity_required = True
        observed = []
        monkeypatch.setattr(check, "_require_r3_hud_field_identity", lambda *args: observed.append(args))

        snap = check.detect_team(context, combat)

        assert snap is not None
        assert not snap.entry_verified
        assert snap.current == "R"
        assert snap.current_cls() == "Limpidity"
        assert observed == [(context, combat.frame, {"R": "Limpidity", "B": "InverseCrown", "Y": ""})]

    def test_qte_check_runs_after_field_role_detect(self, monkeypatch):
        order: list[str] = []

        def fake_detect(*_args, **_kwargs):
            order.append("role")
            return ("终焉", "Oblivion")

        def fake_qte(*_args, **_kwargs):
            order.append("qte")
            return ["B", "Y"]

        monkeypatch.setattr(
            "action.combat.core.provider.detect_current_role",
            fake_detect,
        )
        monkeypatch.setattr(
            "action.combat.core.provider.detect_visible_team_colors",
            fake_qte,
        )
        snap = CombatCheck().detect_team(FakeContext(), _FakeCombat())
        assert order == ["role", "qte"]
        assert snap is not None
        assert snap.filled_colors() == ("R", "B", "Y")
