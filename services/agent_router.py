"""Keyword-based router selecting which agent profile handles a turn.

Returns 'design' if the user message contains any of the design vocabulary;
'planning' otherwise (default). Korean + English keywords supported.

For the v1 router we use simple substring matching: predictable, fast,
zero cost. If false-positive / false-negative rates become a problem we
can upgrade to a small LLM classification call (Haiku 4.5 at ~$0.0001/turn).
"""

_DESIGN_KEYWORDS = (
    "figma",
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
)


def classify(user_text: str) -> str:
    """Return 'design' or 'planning' for the given user message.

    Args:
        user_text: The Slack user's raw message text.

    Returns:
        'design' if any design keyword is present (case-insensitive
        substring match), 'planning' otherwise.
    """
    if not user_text:
        return "planning"
    text_lower = user_text.lower()
    for kw in _DESIGN_KEYWORDS:
        if kw in text_lower:
            return "design"
    return "planning"
