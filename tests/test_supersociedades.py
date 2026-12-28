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


C, P, U = PeriodKind.CURRENT, PeriodKind.COMPARATIVE, PeriodKind.UNKNOWN


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2015-dic-31", (C, date(2015, 12, 31), None)),
        ("2015-Dec-31", (C, date(2015, 12, 31), None)),
        ("2014-sept-30", (P, date(2014, 9, 30), None)),
        ("Periodo Actual", (C, CUTOFF, None)),
        (" periodo  anterior ", (P, None, None)),
        ("2015", (C, date(2015, 12, 31), 12)),
        ("2014", (P, date(2014, 12, 31), 12)),
        ("2015-S2", (C, date(2015, 12, 31), 6)),
        ("2015-S1", (P, date(2015, 6, 30), 6)),
        ("2015-Q4", (C, date(2015, 12, 31), 3)),
        ("2015-Q1Q2Q3", (P, date(2015, 9, 30), 9)),
        ("2015-dic", (C, date(2015, 12, 31), 1)),
        ("2015-ene-01 / 2015-oct-31", (P, date(2015, 10, 31), 10)),
        ("2015-dic-16 / 2015-dic-20", (P, date(2015, 12, 20), 1)),
        ("2014-2015", (C, None, None)),
        ("2013-2014", (P, None, None)),
        # The source has tax ids and other slips in the period column.
        ("900193739", (U, None, None)),
        ("2015+D001", (U, None, None)),
        ("2015-xyz-31", (U, None, None)),
        ("", (U, None, None)),
    ],
)
def test_reads_every_period_label(
    text: str, expected: tuple[PeriodKind, date | None, int | None]
) -> None:
    assert parse_period(text, CUTOFF) == expected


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


NAME = "Raz\ufffdn social de la sociedad"


def cover(mock_api: respx.MockRouter, *rows: dict[str, str]) -> respx.Route:
    return mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(200, json=list(rows))
    )


def test_search_returns_every_candidate_best_first(
    ss: Supersociedades, mock_api: respx.MockRouter
) -> None:
    route = cover(
        mock_api,
        row(NAME, "GRUPO INVERSIONES ATLAS SAS", nit="4"),
        row(NAME, "INVERSIONES ATLAS DEL SUR SAS", nit="3"),
        row(NAME, "Inversiones Atlas Ltda.", nit="2"),
        row(NAME, "INVERSIONES ATLAS S.A.S.", nit="1"),
        row(NAME, "INVERSIONES ATLXS SAS", nit="5"),
        row(NAME, "INVERSIONES ATLAS " + "x" * 200, nit="6"),
        row(NAME, "ATLAS E INVERSIONES SAS", nit="1", cutoff="2016-12-31"),
        row("Tipo societario", "03. SOCIEDAD LIMITADA", nit="2"),
    )
    found = ss.search("inversiones atlas ltda")
    assert [c.nit for c in found] == [2, 1, 3, 4]
    assert found[0].legal_form == "03. SOCIEDAD LIMITADA"
    assert len(ss.search("Inversiones Atlas", limit=2)) == 2
    # The wildcards stand for letters the source may have broken.
    assert "'%_TL_S%'" in route.calls[0].request.url.params["$where"]


@pytest.mark.parametrize("text", ["paños atlas", "PANOS ATLAS", "Pa\ufffdos Atlas S.A."])
def test_search_ignores_accents_and_broken_letters(
    ss: Supersociedades, mock_api: respx.MockRouter, text: str
) -> None:
    cover(mock_api, row(NAME, "PA\ufffdOS ATLAS SA"))
    assert [c.nit for c in ss.search(text)] == [830010665]


def test_search_follows_a_renamed_company(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    old = row(NAME, "BAVARIA S.A.", cutoff="2017-12-31")
    new = row(NAME, "CERVECERIA & CIA S.C.A", cutoff="2024-12-31")
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        side_effect=[httpx.Response(200, json=[old]), httpx.Response(200, json=[old, new, old])]
    )
    [found] = ss.search("bavaria")
    assert (found.name, found.matched_name) == ("CERVECERIA & CIA S.C.A", "BAVARIA S.A.")
    assert found.last_cutoff == date(2024, 12, 31)


@pytest.mark.parametrize("text", ["860005224", "860.005.224-6", " 860005224 - 6 "])
def test_search_accepts_a_nit(ss: Supersociedades, mock_api: respx.MockRouter, text: str) -> None:
    route = cover(mock_api, row(NAME, "BAVARIA", nit="860005224"))
    assert [c.nit for c in ss.search(text)] == [860005224]
    assert "nit = 860005224" in route.calls[0].request.url.params["$where"]


def test_search_without_results(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    cover(mock_api)
    assert ss.search("nadie") == []
    assert ss.search("999999999") == []
    # Listed by name, but gone from the second answer.
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        side_effect=[httpx.Response(200, json=[row(NAME, "UNO")]), httpx.Response(200, json=[])]
    )
    assert ss.search("uno") == []


def test_search_rejects_bad_input(ss: Supersociedades) -> None:
    with pytest.raises(ValueError, match="two letters"):
        ss.search("%'")
    with pytest.raises(ValueError, match="limit"):
        ss.search("atlas", limit=0)


def test_filings(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    newest = row(NAME, "ACME", cutoff="2022-12-31")
    cover(mock_api, newest, newest, row(NAME, "", entry="30 NIIF Plenas - Consolidados"))
    first, last = ss.filings(1)
    assert (first.cutoff.year, first.scope, first.name) == (2018, Scope.CONSOLIDATED, None)
    assert (last.cutoff.year, last.name) == (2022, "ACME")


def test_figures_carry_their_unit(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Total de activos", "1")])
    )
    [line] = ss.statements(1)
    assert (line.currency, line.unit) == ("COP", "thousands")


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
