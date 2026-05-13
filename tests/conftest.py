"""Pytest fixtures and environment defaults for the kimbiseo test suite."""

import os

import pytest

# Ensure tests have a non-empty NOTION_PROJECTS_DB_ID so functions like
# _projects_db_id() don't raise during mocked tests. The real Notion client
# is patched away in tests, so this placeholder is never actually used to
# hit the API.
os.environ.setdefault("NOTION_PROJECTS_DB_ID", "test-projects-db-id-placeholder")


@pytest.fixture(autouse=True)
def _reset_notion_data_source_cache():
    """Reset the module-level data_source_id cache between tests so each test's
    mock of databases.retrieve is honored."""
    import services.notion
    services.notion._PROJECTS_DATA_SOURCE_ID = None
    yield
    services.notion._PROJECTS_DATA_SOURCE_ID = None
