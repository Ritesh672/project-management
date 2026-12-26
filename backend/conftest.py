"""Loaded by pytest before tests/conftest.py imports the app.

Tests never read a developer's backend/.env: their own LLM key or settings must not change what
the tests see.
"""

import os

os.environ["TASKFLOW_ENV_FILE"] = ""
