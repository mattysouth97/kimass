"""Workstream A — finalize the citation-tracked internal draft for delivery.

The draft produced by ``_expand_draft`` (propose_pipeline step 6) carries
inline ``[src: ...]`` citation tokens and ``(... · TBD)`` markers — internal
metadata for the citation linter and the analyst. Those must NOT reach the
발주처 평가위원.

This module turns that internal draft into a client-facing proposal:
  - ``strip_citation_tokens``     — remove every ``[src: ...]`` token
  - ``strip_analyst_fill_blocks`` — unwrap ``> **ANALYST FILL:** ...`` blockquotes
  - ``convert_tbd_markers``       — rewrite ``(... · TBD)`` as natural Korean
  - ``classify_tbd_priority`` / ``assert_no_p0_tbd`` — hard-gate on P0 TBDs
    (those touching 예산/가격/규모) so a budget guess never ships
  - ``finalize`` — the orchestrated pipeline used by propose_pipeline

The citation-lint system itself is untouched — it still runs on the internal
draft for quality tracking (roadmap §6.1). This only blocks *external* exposure.

See .omc/plans/proposal-quality-upgrade.md Phase 1.
"""

import re

from services.dr_gates import GateResult

# [src: deck#slide-12], [src: intake], [src: reference#p-34], [src:tender#line-5]
_CITATION_RE = re.compile(r"\[src:[^\]]*\]")

# (현장 조사 후 확정 예정 · TBD), (수치 확정 후 보완 · TBD) — any parenthetical
# containing "TBD". The draft prompt (skills/propose/references/draft-prompt.md
# rule 4) emits "(<korean desc> · TBD)".
_TBD_PAREN_RE = re.compile(r"\(([^()]*?TBD[^()]*?)\)")

# Roadmap §2.1 conversion table — specific internal phrasing → 발주처 본문 표현.
# Matched as substrings of the marker's description text.
_TBD_CONVERSIONS = {
    "현장 조사 후 확정 예정": "현장 실사 결과를 반영하여 최종 산정 예정",
    "SCADA 제조사/버전 확정 후 보완": "기존 시스템 사양 확인 후 세부 연동방안 확정",
    "단가 협의 필요": "발주처 협의를 통해 결정",
}
_TBD_GENERIC = "세부 사항은 발주처 협의를 통해 확정"

# A TBD is P0 (build-blocking) when its paragraph touches budget/price/scale —
# a guess there can disqualify the bid (roadmap §2.1, draft-prompt.md §47).
_P0_KEYWORDS = ("예산", "가격", "단가", "계약금액", "규모", "비용")

# Space-before-punctuation cleanup after a mid-text token is removed.
_SPACE_BEFORE_PUNCT_RE = re.compile(r"[ \t]+([.,)\]])")
_MULTISPACE_RE = re.compile(r"[ \t]{2,}")

# `> **ANALYST FILL:** <plan text>` — internal analyst-instruction blockquote
# (draft-prompt.md rule 4; the citation linter's _is_structural() recognises it).
# Unwrapped to plain prose by strip_analyst_fill_blocks — the `>` scaffolding
# and the label go, the inner plan text (real content) stays.
_ANALYST_FILL_RE = re.compile(r"\*\*ANALYST FILL:\*\*\s*")
_BLOCKQUOTE_PREFIX_RE = re.compile(r"^\s*>\s?")


class ProposalFinalizeError(RuntimeError):
    """Raised when the internal draft cannot be finalized for 발주처 delivery.

    Two blocking conditions, both requiring human resolution before submission:
      - an unresolved **P0 TBD** (a TBD in a 예산/가격/규모 paragraph), or
      - a **TBD in a format the converter does not recognize** (e.g. a bare
        ``TBD`` not wrapped as ``(... · TBD)``) — fail loud, never ship "TBD".

    Attributes:
        blocking_items: human-readable strings describing each blocker.
    """

    def __init__(self, blocking_items: list):
        self.blocking_items = list(blocking_items)
        joined = "; ".join(self.blocking_items)
        super().__init__(
            f"제안서 최종화 실패 — 발주처 제출 차단 TBD "
            f"{len(self.blocking_items)}건: {joined}"
        )


def strip_citation_tokens(md: str) -> str:
    """Remove every ``[src: ...]`` token and tidy the whitespace it leaves.

    Collapses the double spaces and " ." artifacts a mid-sentence token
    leaves behind. Leading-line whitespace is left alone — markdown list
    indentation must survive.
    """
    out = _CITATION_RE.sub("", md)
    out = _MULTISPACE_RE.sub(" ", out)
    out = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", out)
    return out


def strip_analyst_fill_blocks(md: str) -> str:
    """Unwrap ``> **ANALYST FILL:** <plan text>`` blockquotes to plain prose.

    draft-prompt.md rule 4 wraps capability-gap plan text in an
    ``> **ANALYST FILL:** <plan text>`` blockquote — an internal instruction
    for the analyst. The blockquote scaffolding and the "ANALYST FILL:" label
    must not reach the 발주처, but the inner plan text is real proposal content
    — so we *unwrap* rather than delete: strip the ``>`` prefix and the label,
    keep the text. An ordinary blockquote (no ANALYST FILL) is left verbatim.
    """
    lines = md.split("\n")
    out: list = []
    i, n = 0, len(lines)
    while i < n:
        if _BLOCKQUOTE_PREFIX_RE.match(lines[i]):
            # gather the contiguous blockquote block
            j = i
            while j < n and _BLOCKQUOTE_PREFIX_RE.match(lines[j]):
                j += 1
            block = lines[i:j]
            if any("ANALYST FILL" in ln for ln in block):
                for ln in block:
                    unwrapped = _BLOCKQUOTE_PREFIX_RE.sub("", ln)
                    out.append(_ANALYST_FILL_RE.sub("", unwrapped))
            else:
                out.extend(block)  # ordinary blockquote — keep verbatim
            i = j
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def convert_tbd_markers(md: str) -> str:
    """Rewrite ``(... · TBD)`` markers as natural Korean (roadmap §2.1 table).

    Specific internal phrasings map via ``_TBD_CONVERSIONS``; anything else
    falls back to a neutral "발주처 협의를 통해 확정" phrasing. A bare ``TBD``
    not wrapped in parentheses is left untouched — ``finalize`` flags it.
    """

    def _replace(m: "re.Match") -> str:
        desc = m.group(1)
        for key, repl in _TBD_CONVERSIONS.items():
            if key in desc:
                return repl
        return _TBD_GENERIC

    return _TBD_PAREN_RE.sub(_replace, md)


def _paragraph_around(md: str, start: int, end: int) -> str:
    """Return the blank-line-delimited paragraph spanning [start, end)."""
    para_start = md.rfind("\n\n", 0, start)
    para_start = 0 if para_start == -1 else para_start + 2
    para_end = md.find("\n\n", end)
    para_end = len(md) if para_end == -1 else para_end
    return md[para_start:para_end]


def classify_tbd_priority(md: str) -> list:
    """Return the P0 (build-blocking) TBD markers found in *md*.

    P0 = the marker's paragraph mentions a budget/price/scale keyword. P1/P2
    TBDs are not returned — only P0 blocks the build.

    Each entry: ``{"marker": str, "context": str}``.
    """
    results = []
    for m in _TBD_PAREN_RE.finditer(md):
        para = _paragraph_around(md, m.start(), m.end())
        if any(kw in para for kw in _P0_KEYWORDS):
            results.append(
                {"marker": m.group(0), "context": " ".join(para.split())[:200]}
            )
    return results


def assert_no_p0_tbd(md: str) -> None:
    """Raise ``ProposalFinalizeError`` if any P0 TBD remains unresolved."""
    p0 = classify_tbd_priority(md)
    if p0:
        raise ProposalFinalizeError([e["context"] for e in p0])


def finalize(md: str) -> str:
    """Internal draft → 발주처 제출용 proposal markdown.

    Order is load-bearing: ``strip_analyst_fill_blocks`` runs first to unwrap
    internal blockquotes into prose; then ``assert_no_p0_tbd`` gates **before**
    ``convert_tbd_markers`` erases the ``· TBD`` markers — gating afterwards
    would silently pass a budget guess.

    Raises:
        ProposalFinalizeError: an unresolved P0 TBD, or a leftover ``TBD`` in
            an unrecognized format (fail loud — never ship "TBD" to a client).
    """
    md = strip_analyst_fill_blocks(md)
    assert_no_p0_tbd(md)
    md = convert_tbd_markers(md)
    md = strip_citation_tokens(md)
    leftover = re.findall(r"[^\n]*TBD[^\n]*", md)
    if leftover:
        raise ProposalFinalizeError(
            [f"미인식 TBD 표현: {ln.strip()}" for ln in leftover]
        )
    return md


# ---------------------------------------------------------------------------
# L3 Consistency Gate (Phase D — W1 L0–L4, Task T4)
# ---------------------------------------------------------------------------


def consistency_gate(draft_md: str) -> GateResult:
    """L3 Consistency Gate.

    Runs `finalize()` on the draft and reports any blocking items (P0 TBDs
    or leftover bare `TBD`) as a `GateResult`. The gate REPORTS — it does
    not perform the cleanup itself. T7's orchestrator calls `finalize()`
    separately when this gate passes.

    Mirrors the convention in services.dr_gates:
      - Evidence finding (unresolved P0 TBD, leftover TBD)
            → passed=False, failures=[...]
      - Infra failure (unexpected exception, not an evidence finding)
            → passed=True, error="..." (advisory pass — don't block on a
              programming-level bug)
    """
    try:
        finalize(draft_md)
        return GateResult(name="consistency", passed=True, failures=[])
    except ProposalFinalizeError as e:
        return GateResult(
            name="consistency",
            passed=False,
            failures=list(e.blocking_items),
        )
    except Exception as e:
        return GateResult(name="consistency", passed=True, failures=[], error=str(e))
    return md
