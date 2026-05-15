"""RunContext dataclass — shared across the agent loop and pipeline.

Lives in its own module to break the agent <-> propose_pipeline circular
import that would otherwise occur (agent.py imports propose_pipeline at
the dispatch lambda; propose_pipeline imports RunContext for type hints).
"""

from dataclasses import dataclass

from services.run_budget import RunBudget


@dataclass(frozen=True)
class RunContext:
    """Per-call context for the agent loop and tool dispatch.

    Replaces the prior magic-keys ctx dict. Channel-aware tools should
    check `channel_id is None` before being wired into the dispatch.

    Fields:
        thread_ts: Slack thread timestamp. Always present.
        channel_id: Slack channel ID. None when called outside a channel.
        slack_client: slack_sdk.WebClient (typed as object for import-lightness).
        budget: RunBudget for phase-gated wall-clock enforcement.
        user_id: Slack user ID of the message author. Empty string when unknown.
    """
    thread_ts: str
    channel_id: str | None
    slack_client: object | None
    budget: RunBudget
    user_id: str = ""
