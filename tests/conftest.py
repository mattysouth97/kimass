"""Pytest fixtures and environment defaults for the kimbiseo test suite."""

import os

# Ensure tests have a non-empty NOTION_PROJECTS_DB_ID so functions like
# _projects_db_id() don't raise during mocked tests. The real Notion client
# is patched away in tests, so this placeholder is never actually used to
# hit the API.
os.environ.setdefault("NOTION_PROJECTS_DB_ID", "test-projects-db-id-placeholder")
