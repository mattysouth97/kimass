"""Keyword-based router selecting which agent profile handles a turn.

Returns one of three profiles for a user message:
  - 'design'     — any design/visual vocabulary present
  - 'competitor' — any competitor/market-research vocabulary present
  - 'planning'   — default (RFP drafting, Notion, g2b, general)

Checked design → competitor → planning: design keywords name a concrete
visual deliverable, so they win when a message mixes vocabularies (e.g.
"경쟁사 발표자료" is a presentation). Korean + English keywords supported.

For the v1 router we use simple substring matching: predictable, fast,
zero cost. If false-positive / false-negative rates become a problem we
can upgrade to a small LLM classification call (Haiku 4.5 at ~$0.0001/turn).
"""

_DESIGN_KEYWORDS = (
    # Figma — English + Korean transliteration
    "figma",
    "피그마",
    # Generic design vocabulary
    "design",
    "디자인",
    "로고",
    "포스터",
    "ui",
    "ux",
    "와이어프레임",
    "wireframe",
    "목업",
    "mockup",
    "시안",
    "design system",
    "디자인 시스템",
    "design guideline",
    "디자인 가이드",
    # Presentation deliverables (visual, not document drafts)
    "ppt",
    "pptx",
    "슬라이드",
    "프레젠테이션",
    "presentation",
    "발표자료",
    # Visual / graphic deliverables
    "인포그래픽",
    "infographic",
    "그래픽",
    "graphic",
    "일러스트",
    "일러스트레이션",
    "illustration",
    "배너",
    "banner",
    "썸네일",
    "thumbnail",
    "브로슈어",
    "brochure",
    "리플렛",
)

_COMPETITOR_KEYWORDS = (
    # Competitor-specific vocabulary
    "경쟁사",
    "경쟁업체",
    "경쟁 분석",
    "경쟁분석",
    "경쟁 구도",
    "경쟁 현황",
    "competitor",
    "competitive analysis",
    "competitive landscape",
    # Benchmarking
    "벤치마킹",
    "benchmark",
    # Standalone company research
    "기업 조사",
    "회사 조사",
    "기업 분석",
    # Bid-competition framing
    "입찰 경쟁",
    "낙찰 이력",
)


def classify(user_text: str) -> str:
    """Return 'design', 'competitor', or 'planning' for the given user message.

    Args:
        user_text: The Slack user's raw message text.

    Returns:
        'design' if any design keyword is present, else 'competitor' if any
        competitor keyword is present, else 'planning' (default). Matching is
        case-insensitive substring matching, checked in that order.
    """
    if not user_text:
        return "planning"
    text_lower = user_text.lower()
    for kw in _DESIGN_KEYWORDS:
        if kw in text_lower:
            return "design"
    for kw in _COMPETITOR_KEYWORDS:
        if kw in text_lower:
            return "competitor"
    return "planning"
