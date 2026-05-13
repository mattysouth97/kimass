"""Per-agent profiles (system prompt + tool list) for the router.

Each module exports a single PROFILE dict with keys:
- name: str  -- profile identifier used by the router
- system_prompt: str  -- assembled SYSTEM_PROMPT for this agent
- tools: list[dict]  -- Anthropic tool schemas this agent may call
"""
