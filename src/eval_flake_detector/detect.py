"""Detect flaky LLM eval cases.

Two input shapes are supported:

1. **Per-case nested**: ``runs = list[list[bool | str | float]]``. Each inner
   list is one case; entries are the repeat results. Strings are treated
   case-insensitively: ``"pass"`` / ``"true"`` / ``"yes"`` / ``"1"`` count as
   a pass; everything else as a fail. Floats are scores in ``[0, 1]``.

2. **Flat dict list (JS-compat)**: ``runs = list[dict]`` where each dict has
   an ``id`` (or ``case_id`` / ``caseId``) and either ``passed: bool`` or
   ``score: float``. Items with the same id are grouped together.

Both routes produce the same per-case statistics: ``pass_rate`` (mean score),
``std_dev`` (population stddev across repeats), ``flaky``, ``severity``.

Severity bands:

* ``"stable"``  -- pass_rate is outside the ambiguous band (well-pass / well-fail)
* ``"low"``     -- in the ambiguous band, std_dev < 0.3
* ``"medium"``  -- in the ambiguous band, 0.3 <= std_dev < 0.45
* ``"high"``    -- in the ambiguous band, std_dev >= 0.45
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, List, Mapping, Optional, Sequence, Union


Result = Union[bool, str, int, float]
PerCaseRuns = Sequence[Sequence[Result]]
FlatRuns = Sequence[Mapping[str, Any]]


# ---- Result dataclasses ----------------------------------------------------


@dataclass(frozen=True)
class CaseFlakeStat:
    """Per-case statistics produced by :func:`detect`."""

    case_id: str
    runs: int
    pass_rate: float        # mean of [0..1] scores across repeats
    std_dev: float          # population stddev of the score series
    flaky: bool             # True iff in ambiguous band & >= min_runs
    severity: str           # "stable" | "low" | "medium" | "high"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class FlakeReport:
    """Full :func:`detect` report.

    ``flakes`` is the subset of ``cases`` with ``flaky=True`` -- handy when
    you only want to alert on the bad ones.
    """

    cases: List[CaseFlakeStat] = field(default_factory=list)
    flakes: List[CaseFlakeStat] = field(default_factory=list)

    @property
    def stable(self) -> bool:
        """True iff every case is non-flaky (mirrors the JS sibling's flag)."""
        return not self.flakes

    def to_dict(self) -> dict:
        return {
            "stable": self.stable,
            "cases": [c.to_dict() for c in self.cases],
            "flakes": [c.to_dict() for c in self.flakes],
        }


# ---- Coercion helpers ------------------------------------------------------


_TRUTHY = {"pass", "passed", "true", "yes", "y", "1", "ok", "success"}


def _coerce_score(v: Result) -> float:
    """Map a single repeat result to a numeric score in ``[0, 1]``."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, (int, float)):
        # Clip to [0, 1] so out-of-range custom scorers can't poison stats.
        return max(0.0, min(1.0, float(v)))
    if isinstance(v, str):
        return 1.0 if v.strip().lower() in _TRUTHY else 0.0
    raise TypeError(f"unsupported result type: {type(v).__name__}")


def _severity(pass_rate: float, std_dev: float, low: float, high: float) -> str:
    if pass_rate <= low or pass_rate >= high:
        return "stable"
    if std_dev < 0.3:
        return "low"
    if std_dev < 0.45:
        return "medium"
    return "high"


def _stat_for_case(
    case_id: str,
    scores: Sequence[float],
    *,
    low: float,
    high: float,
    min_runs: int,
) -> CaseFlakeStat:
    n = len(scores)
    if n == 0:
        return CaseFlakeStat(case_id, 0, 0.0, 0.0, False, "stable")
    pass_rate = sum(scores) / n
    # Population stddev -- matches the JS sibling, which divides by N (not N-1).
    if n > 1:
        std_dev = statistics.pstdev(scores)
    else:
        std_dev = 0.0
    in_band = low < pass_rate < high
    flaky = in_band and n >= min_runs
    severity = _severity(pass_rate, std_dev, low, high) if flaky else (
        "stable" if not in_band else "low"
    )
    return CaseFlakeStat(
        case_id=case_id,
        runs=n,
        pass_rate=round(pass_rate, 4),
        std_dev=round(std_dev, 4),
        flaky=flaky,
        severity=severity,
    )


# ---- Public API ------------------------------------------------------------


def detect(
    runs: Union[PerCaseRuns, FlatRuns],
    *,
    flaky_low: float = 0.1,
    flaky_high: float = 0.9,
    min_runs: int = 3,
    case_ids: Optional[Sequence[str]] = None,
) -> FlakeReport:
    """Compute a :class:`FlakeReport` over repeated eval results.

    Args:
        runs: Either nested per-case results (``list[list[bool|str|float]]``)
            or a flat list of dicts (see module docstring).
        flaky_low: Lower edge of the ambiguous band. ``pass_rate <= flaky_low``
            counts as "stable fail".
        flaky_high: Upper edge. ``pass_rate >= flaky_high`` counts as "stable pass".
        min_runs: Minimum repeats needed before a case can be flagged flaky.
        case_ids: Optional labels for the per-case nested form. Falls back to
            ``"case-0"``, ``"case-1"``, ...

    Returns:
        :class:`FlakeReport` with the full per-case breakdown plus the
        flagged subset.
    """
    if not (0.0 <= flaky_low < flaky_high <= 1.0):
        raise ValueError("require 0 <= flaky_low < flaky_high <= 1")

    grouped = _group(runs, case_ids=case_ids)

    cases: List[CaseFlakeStat] = []
    for cid, scores in grouped:
        cases.append(
            _stat_for_case(
                cid,
                scores,
                low=flaky_low,
                high=flaky_high,
                min_runs=min_runs,
            )
        )

    return FlakeReport(cases=cases, flakes=[c for c in cases if c.flaky])


def detect_eval_flakes(
    runs: FlatRuns,
    *,
    max_stddev: float = 0.2,
) -> dict:
    """JS-compatible wrapper. Mirrors @mukundakatta/eval-flake-detector exactly.

    Returns ``{"stable": bool, "flakes": [{"id", "count", "stddev"}]}``.

    Threshold rule (kept identical to JS): a case is flagged when its score
    series exceeds ``max_stddev`` (population stddev), regardless of mean.
    """
    grouped = _group(runs, case_ids=None)
    flakes: List[dict] = []
    for cid, scores in grouped:
        if len(scores) < 2:
            continue
        sd = statistics.pstdev(scores)
        if sd > max_stddev:
            flakes.append(
                {"id": cid, "count": len(scores), "stddev": round(sd, 4)}
            )
    return {"stable": not flakes, "flakes": flakes}


# ---- Grouping --------------------------------------------------------------


def _group(
    runs: Iterable[Any],
    *,
    case_ids: Optional[Sequence[str]],
) -> List[tuple]:
    """Return ``[(case_id, [scores...]), ...]`` from either input shape.

    Order is preserved (insertion order for flat input, positional for nested).
    """
    runs_list = list(runs)
    if not runs_list:
        return []

    first = runs_list[0]

    # Per-case nested form.
    if isinstance(first, (list, tuple)):
        out: List[tuple] = []
        for i, case_runs in enumerate(runs_list):
            cid = (case_ids[i] if case_ids and i < len(case_ids) else f"case-{i}")
            out.append((cid, [_coerce_score(v) for v in case_runs]))
        return out

    # Flat dict form.
    if isinstance(first, Mapping):
        groups: dict = {}
        order: List[str] = []
        for item in runs_list:
            cid = item.get("id") or item.get("case_id") or item.get("caseId")
            if cid is None:
                raise ValueError("flat-dict runs must have an 'id' / 'case_id' field")
            cid = str(cid)
            if "score" in item and item["score"] is not None:
                score = _coerce_score(item["score"])
            elif "passed" in item:
                score = _coerce_score(bool(item["passed"]))
            elif "pass" in item:
                score = _coerce_score(bool(item["pass"]))
            else:
                # Mirror JS: missing fields coerce to 0 (Number(false)).
                score = 0.0
            if cid not in groups:
                groups[cid] = []
                order.append(cid)
            groups[cid].append(score)
        return [(cid, groups[cid]) for cid in order]

    raise TypeError(
        "runs must be either list[list[result]] or list[dict] -- got "
        f"{type(first).__name__}"
    )
