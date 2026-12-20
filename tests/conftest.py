"""Shared test setup."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request):
    """Let HA load custom_components/velaflame in the HA tests."""
    if "hass" in request.fixturenames:
        request.getfixturevalue("enable_custom_integrations")
    yield
