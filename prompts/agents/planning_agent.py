"""Planning-agent profile.

Wraps the existing kimbiseo SYSTEM_PROMPT_KR + NOTION_TOOLS so that the
router can hand a turn to the planning flow without any behavior change.
"""

from prompts.system_kr import SYSTEM_PROMPT_KR
from prompts.tools import NOTION_TOOLS

PLANNING_AGENT_PROFILE = {
    "name": "planning",
    "system_prompt": SYSTEM_PROMPT_KR,
    "tools": NOTION_TOOLS,
}
