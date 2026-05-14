import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "llm: marks tests that require a live OPENAI_API_KEY"
    )
