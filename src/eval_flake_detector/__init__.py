"""eval-flake-detector -- find flaky LLM eval cases.

Public surface:

    from eval_flake_detector import (
        detect, detect_eval_flakes,
        FlakeReport, CaseFlakeStat,
    )

* ``detect(runs)`` -- Pythonic API. Pass either ``list[list[bool|str|float]]``
  (one inner list per case, one entry per repeat) **or** a flat list of dicts
  ``{"id": "...", "passed": True}`` / ``{"id": "...", "score": 0.7}``.
* ``detect_eval_flakes(runs)`` -- JS-compat: takes a flat list of result
  dicts and returns ``{stable: bool, flakes: [...]}`` (matches the JS sibling).

A case is flagged "flaky" when its pass rate sits in the configurable
ambiguous band (default 0.1-0.9) **and** at least ``min_runs`` repeats
exist (default 3). The exact thresholds are arguments to :func:`detect`.

Pure stdlib -- only ``statistics`` and ``dataclasses``.
"""

from .detect import (
    CaseFlakeStat,
    FlakeReport,
    detect,
    detect_eval_flakes,
)

__version__ = "0.1.0"
VERSION = __version__

__all__ = [
    "VERSION",
    "CaseFlakeStat",
    "FlakeReport",
    "detect",
    "detect_eval_flakes",
]
