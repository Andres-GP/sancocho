"""Smoke tests against the real API. Run with ``uv run pytest -m live``."""

from datetime import date

import pytest

from sancocho import BanRep, Insolvency, PeriodKind, Rate, Supersociedades

pytestmark = pytest.mark.live


def test_real_company_profile_and_balance() -> None:
    with Supersociedades() as ss:
        profile = ss.profile(830010665)
        assert profile is not None
        assert profile.name
        lines = ss.statements(830010665, "balance", year=2018)
        assert lines
        assert all(line.nit == 830010665 for line in lines)


def test_search_and_filings() -> None:
    with Supersociedades() as ss:
        assert 860005224 in {c.nit for c in ss.search("Bavaria S.A.")}
        assert 860001743 in {c.nit for c in ss.search("paños atlas")}
        assert len(ss.search("atlas")) > 3
        assert set(range(2015, 2026)) <= {f.cutoff.year for f in ss.filings(860005224)}


def test_income_statements_of_every_period_format() -> None:
    with Supersociedades() as ss:
        lines = ss.statements(860005224, "income")
    years = {line.cutoff.year for line in lines if line.period_kind is PeriodKind.CURRENT}
    assert set(range(2015, 2026)) <= years


@pytest.mark.parametrize("rate", list(Rate))
def test_every_named_series_answers(rate: Rate) -> None:
    with BanRep() as br:
        series = br.series(rate)
    assert series.id == rate
    assert (date.today() - series.latest.day).days < 200


def test_banrep_catalogue() -> None:
    with BanRep() as br:
        assert len(br.catalogue()) > 30
        assert br.search("interes politica")


def test_insolvency_list() -> None:
    with Insolvency() as ins:
        newest = ins.latest()
    assert len(newest.cases) > 1500
    assert (date.today() - date(newest.year, newest.month, 1)).days < 120
