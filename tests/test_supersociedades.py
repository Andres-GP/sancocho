from datetime import date
from decimal import Decimal

import httpx
import pandas as pd
import pytest
import respx

from sancocho import (
    Framework,
    PeriodKind,
    Scope,
    SourceError,
    Statement,
    Supersociedades,
    latest,
)
from sancocho.supersociedades import concept_key, parse_entry_point, parse_period

from .conftest import row


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10 NIIF Plenas - Individuales", (Framework.FULL_IFRS, Scope.INDIVIDUAL)),
        ("40 NIIF Pymes - Individual Grupo 2", (Framework.IFRS_FOR_SMES, Scope.INDIVIDUAL)),
        ("20 NIIF Plenas - Separado Grupo 1", (Framework.FULL_IFRS, Scope.SEPARATE)),
        ("60 NIIF Pymes - Consolidados", (Framework.IFRS_FOR_SMES, Scope.CONSOLIDATED)),
        ("35 NIIF Plenas - Combinado Grupo 1", (Framework.FULL_IFRS, Scope.COMBINED)),
    ],
)
def test_reads_every_entry_point(text: str, expected: tuple[Framework, Scope]) -> None:
    assert parse_entry_point(text) == expected


@pytest.mark.parametrize("text", ["Otro formato", "NIIF Plenas - Desconocido"])
def test_unknown_entry_points_fail_loudly(text: str) -> None:
    with pytest.raises(SourceError):
        parse_entry_point(text)


CUTOFF = date(2015, 12, 31)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2015-dic-31", (PeriodKind.CURRENT, date(2015, 12, 31))),
        ("2015-ene-01", (PeriodKind.COMPARATIVE, date(2015, 1, 1))),
        ("2014-sept-30", (PeriodKind.COMPARATIVE, date(2014, 9, 30))),
        ("Periodo Actual", (PeriodKind.CURRENT, CUTOFF)),
        ("periodo  anterior", (PeriodKind.COMPARATIVE, None)),
    ],
)
def test_reads_dated_and_relative_periods(
    text: str, expected: tuple[PeriodKind, date | None]
) -> None:
    assert parse_period(text, CUTOFF) == expected


@pytest.mark.parametrize("text", ["2015-xyz-31", "2015/12/31", "dic-31", "Periodo Futuro"])
def test_rejects_bad_periods(text: str) -> None:
    with pytest.raises(SourceError):
        parse_period(text, CUTOFF)


def test_concept_key_matches_broken_accents() -> None:
    assert concept_key("Raz\ufffdn  social") == concept_key("Razón social")


def test_statements_are_typed(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    route = mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Total de activos", "1500.5")])
    )
    [line] = ss.statements(830010665, "balance", year=2018)
    assert line.value == Decimal("1500.5")
    assert line.period == date(2018, 12, 31)
    assert line.period_kind is PeriodKind.CURRENT
    assert line.scope is Scope.INDIVIDUAL
    where = route.calls.last.request.url.params["$where"]
    assert "nit = 830010665" in where
    assert "2018-01-01" in where


def test_filters_by_scope_and_keeps_empty_values(
    ss: Supersociedades, mock_api: respx.MockRouter
) -> None:
    mock_api.get(f"/resource/{Statement.INCOME.value}.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                row("Ingresos", "", entry="30 NIIF Plenas - Consolidados"),
                row("Ingresos", "10"),
            ],
        )
    )
    [line] = ss.statements(1, "income", scope=Scope.CONSOLIDATED)
    assert line.value is None


def test_bad_values_raise(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.CASH_FLOW.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Efectivo", "n/a")])
    )
    with pytest.raises(SourceError, match="value"):
        ss.statements(1, "cash_flow")


def test_unknown_statement_is_rejected(ss: Supersociedades) -> None:
    with pytest.raises(ValueError, match="statement"):
        ss.statements(1, "cover")  # type: ignore[arg-type]


def test_profile_uses_latest_cover_and_drops_contacts(
    ss: Supersociedades, mock_api: respx.MockRouter
) -> None:
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                row("Raz\ufffdn social de la sociedad", "VIEJA S.A.S.", cutoff="2017-12-31"),
                row("Raz\ufffdn social de la sociedad", "SECOLINSA S.A.S."),
                row("Estado actual", "ACTIVA"),
                row("Fecha de constituci\ufffdn (Aaaa-Mm-Dd)", "1995-11-01"),
                row("E-mail de la sociedad", "someone@example.com"),
            ],
        )
    )
    profile = ss.profile(830010665)
    assert profile is not None
    assert profile.name == "SECOLINSA S.A.S."
    assert profile.status == "ACTIVA"
    assert profile.founded == date(1995, 11, 1)
    assert profile.last_cutoff == date(2018, 12, 31)
    assert "example.com" not in profile.model_dump_json()


def test_profile_handles_bad_founding_date(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Fecha de constitución (Aaaa-Mm-Dd)", "??")])
    )
    profile = ss.profile(1)
    assert profile is not None
    assert profile.founded is None


def test_profile_of_unknown_company(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(200, json=[])
    )
    assert ss.profile(1) is None


def test_frame_and_latest(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                row("Total de activos", "90", period="2017-dic-31"),
                row("Total de activos", "100", period="Periodo Actual", cutoff="2017-12-31"),
                row("Total de activos", "120", period="Periodo Actual"),
                row("Pasivos totales", "50"),
            ],
        )
    )
    frame = ss.frame(1)
    assert isinstance(frame, pd.DataFrame)
    assert len(frame) == 4
    newest = latest(ss.statements(1), "total DE ACTIVOS")
    assert newest is not None
    assert newest.value == Decimal(120)
    assert latest([], "x") is None


def test_owned_client_is_closed() -> None:
    with Supersociedades() as ss:
        assert ss is not None
