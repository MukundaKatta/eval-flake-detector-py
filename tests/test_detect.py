"""Tests for ``eval_flake_detector.detect`` and the JS-compat wrapper."""

from __future__ import annotations

import pytest

from eval_flake_detector import (
    CaseFlakeStat,
    FlakeReport,
    detect,
    detect_eval_flakes,
)


def test_all_passing_case_is_stable_not_flaky():
    report = detect([[True, True, True, True]])
    assert isinstance(report, FlakeReport)
    assert report.stable is True
    assert report.cases[0].pass_rate == 1.0
    assert report.cases[0].flaky is False
    assert report.cases[0].severity == "stable"


def test_all_failing_case_is_stable_not_flaky():
    report = detect([[False, False, False]])
    assert report.stable is True
    assert report.cases[0].pass_rate == 0.0
    assert report.cases[0].flaky is False


def test_50_50_case_with_enough_runs_is_flaky_high_severity():
    # 4 passes, 4 fails -> pass_rate=0.5, std_dev=0.5 -> high
    report = detect([[True, False, True, False, True, False, True, False]])
    case = report.cases[0]
    assert case.flaky is True
    assert case.pass_rate == 0.5
    assert case.severity == "high"
    assert report.stable is False


def test_below_min_runs_never_flagged_even_if_in_band():
    # 1/2 -> in band, but only 2 runs (< default min_runs=3) -> not flaky
    report = detect([[True, False]])
    assert report.cases[0].flaky is False


def test_string_results_are_parsed_case_insensitive():
    report = detect([["PASS", "fail", "Pass", "FAIL", "pass", "fail"]])
    assert 0.4 < report.cases[0].pass_rate < 0.6


def test_float_score_results_clipped_to_unit_interval():
    # Scores 0.7 each; out-of-range 1.5 / -0.2 clipped to 1.0 / 0.0.
    report = detect([[0.7, 0.7, 0.7, 1.5, -0.2]])
    case = report.cases[0]
    assert 0 <= case.pass_rate <= 1
    assert case.runs == 5


def test_flat_dict_runs_grouped_by_id():
    runs = [
        {"id": "math-1", "passed": True},
        {"id": "math-1", "passed": False},
        {"id": "math-1", "passed": True},
        {"id": "math-1", "passed": False},
        {"id": "math-1", "passed": True},
        {"id": "lookup-2", "passed": True},
        {"id": "lookup-2", "passed": True},
        {"id": "lookup-2", "passed": True},
    ]
    report = detect(runs)
    by_id = {c.case_id: c for c in report.cases}
    assert by_id["math-1"].flaky is True
    assert by_id["lookup-2"].flaky is False


def test_thresholds_are_configurable():
    # Default band 0.1-0.9: 0.95 is "stable pass". Tighten to 0.99 -> flaky.
    runs = [[True, True, True, True, True, True, True, True, True, False]]
    default = detect(runs)
    tightened = detect(runs, flaky_high=0.99)
    assert default.cases[0].flaky is False
    assert tightened.cases[0].flaky is True


def test_invalid_thresholds_rejected():
    with pytest.raises(ValueError):
        detect([[True]], flaky_low=0.5, flaky_high=0.4)
    with pytest.raises(ValueError):
        detect([[True]], flaky_low=-0.1)


def test_case_ids_label_overrides_default_indices():
    report = detect(
        [[True, False, True], [True, True, True]],
        case_ids=["alpha", "beta"],
    )
    ids = [c.case_id for c in report.cases]
    assert ids == ["alpha", "beta"]


def test_detect_eval_flakes_js_compat_shape():
    runs = [
        {"id": "a", "score": 0.0},
        {"id": "a", "score": 1.0},
        {"id": "a", "score": 0.0},
        {"id": "a", "score": 1.0},
        {"id": "b", "score": 0.95},
        {"id": "b", "score": 1.0},
        {"id": "b", "score": 0.97},
    ]
    out = detect_eval_flakes(runs, max_stddev=0.2)
    assert isinstance(out, dict)
    assert "stable" in out and "flakes" in out
    flake_ids = {f["id"] for f in out["flakes"]}
    assert "a" in flake_ids
    assert "b" not in flake_ids
    assert out["stable"] is False


def test_case_flake_stat_to_dict_roundtrip():
    report = detect([[True, False, True, False]])
    d = report.cases[0].to_dict()
    assert d["case_id"] == "case-0"
    assert "pass_rate" in d
    assert "std_dev" in d
    assert "severity" in d
