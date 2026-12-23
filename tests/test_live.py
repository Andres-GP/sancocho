"""Smoke tests against the real API. Run with ``uv run pytest -m live``."""

import pytest

from sancocho import Supersociedades

pytestmark = pytest.mark.live


def test_real_company_profile_and_balance() -> None:
    with Supersociedades() as ss:
        profile = ss.profile(830010665)
        assert profile is not None
        assert profile.name
        lines = ss.statements(830010665, "balance", year=2018)
        assert lines
        assert all(line.nit == 830010665 for line in lines)
