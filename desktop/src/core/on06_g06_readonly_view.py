"""ON-06 G-06 只读状态 view model（shared Core projection；非 WinUI 真窗）。

This is a pure, read-only projection of the common nf-on06-state-view/1 payload.
It is deliberately NOT a WinUI control/window and it does not use UIA.  The
slice's ui-probe consumes this module so that a future real NF Studio read-only
G-06 surface can share the same label/eligibility/trace projection.  It has no
write path, no clock and no gate logic of its own: state and eligibility are
taken verbatim from the common read model.
"""
from __future__ import annotations

from typing import Any

STATE_LABELS = {
    "PASS": "PASS／仅本切片谓词成立",
    "FAIL": "FAIL／阻断",
    "WARN": "WARN／警告",
    "ERROR": "ERROR／错误",
    "UNKNOWN": "UNKNOWN／未知",
    "STALE": "STALE／主体已变",
    "CONFLICT": "CONFLICT／冲突",
}

ELIGIBILITY_LABELS = {
    "eligible": "eligible（仅具名发布责任人可决定 rehearsal released）",
    "blocked": "不可放行（阻断）",
    "incomplete": "不可放行（依据不足）",
    "stale": "不可放行（旧主体结论不适用）",
}

RELEASE_HINTS = {
    "eligible": "仅具名发布责任人可追加 isolated rehearsal 的 released 决定",
    "blocked": "仅可 withheld；不得 released",
    "incomplete": "仅可 withheld；不得 released",
    "stale": "仅可 withheld；不得 released",
}


def project(view: dict, view_digest: str) -> dict:
    """Project one common view into a read-only UI view model.

    Missing/unknown state or eligibility is mapped to a blocking placeholder,
    never to an eligible one.
    """
    if not isinstance(view, dict):
        view = {}
    state = str(view.get("state") or "<missing>")
    eligibility = str(view.get("eligibility_now") or "<missing>")
    label = STATE_LABELS.get(state, "CONFLICT／未知状态")
    known_state = state in STATE_LABELS
    known_elig = eligibility in ELIGIBILITY_LABELS
    eligible = bool(known_state and known_elig and state == "PASS" and eligibility == "eligible")
    prefix = view.get("prefix") if isinstance(view.get("prefix"), dict) else {}
    return {
        "surface": "shared-core-view-model/non-window",
        "readonly": True,
        "can_write": False,
        "state": state,
        "known_state": known_state,
        "primary_label": label,
        "eligibility_now": eligibility,
        "known_eligibility": known_elig,
        "eligibility_label": ELIGIBILITY_LABELS.get(eligibility, "不可放行（未知资格）"),
        "blocked": not eligible,
        "release_decision_hint": RELEASE_HINTS.get(eligibility, "仅可 withheld；不得 released"),
        "trace": {
            "gate_ref": view.get("gate_ref"),
            "subject": view.get("subject"),
            "ledger_seq": prefix.get("seq"),
            "head_digest": prefix.get("head_digest"),
            "ledger_digest": prefix.get("ledger_digest"),
            "authority_digest": view.get("authority_digest"),
            "view_digest": view_digest,
        },
    }
