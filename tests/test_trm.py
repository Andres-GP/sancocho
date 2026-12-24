from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import httpx
import pytest
import respx

from sancocho import SourceError, Trm
from sancocho.socrata import SocrataClient
from sancocho.trm import DATASET, parse_rate

PATH = f"/resource/{DATASET}.json"


def rate(value: str, start: str, end: str | None = None) -> dict[str, str]:
    return {
        "valor": value,
        "unidad": "COP",
        "vigenciadesde": f"{start}T00:00:00.000",
        "vigenciahasta": f"{end or start}T00:00:00.000",
    }


@pytest.fixture
def trm(monkeypatch: pytest.MonkeyPatch) -> Iterator[Trm]:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with Trm(SocrataClient(page_size=1_000, max_retries=1)) as t:
        yield t


def test_parses_a_row() -> None:
    r = parse_rate(rate("4409.15", "2024-12-28", "2024-12-30"))
    assert r.value == Decimal("4409.15")
    assert r.covers(date(2024, 12, 29))
    assert not r.covers(date(2024, 12, 31))


@pytest.mark.parametrize(
    "row",
    [
        {**rate("1", "2024-01-01"), "unidad": "USD"},
        {**rate("1", "2024-01-01"), "valor": "abc"},
        {**rate("1", "2024-01-01"), "vigenciadesde": "ayer"},
        {**rate("1", "2024-01-01"), "vigenciahasta": None},
    ],
)
def test_bad_rows_fail_loudly(row: dict[str, object]) -> None:
    with pytest.raises(SourceError):
        parse_rate(row)


def test_latest(trm: Trm, mock_api: respx.MockRouter) -> None:
    route = mock_api.get(PATH).mock(
        return_value=httpx.Response(200, json=[rate("3450.9", "2026-12-24")])
    )
    assert trm.latest().value == Decimal("3450.9")
    assert route.calls.last.request.url.params["$order"] == "vigenciadesde DESC"


def test_latest_on_empty_dataset(trm: Trm, mock_api: respx.MockRouter) -> None:
    mock_api.get(PATH).mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(SourceError):
        trm.latest()


def test_on_a_weekend_uses_the_covering_rate(trm: Trm, mock_api: respx.MockRouter) -> None:
    route = mock_api.get(PATH).mock(
        return_value=httpx.Response(200, json=[rate("4000", "2024-06-01", "2024-06-03")])
    )
    assert trm.on(date(2024, 6, 2)).value == Decimal("4000")
    where = route.calls.last.request.url.params["$where"]
    assert "2024-06-02" in where


def test_on_a_day_without_rate(trm: Trm, mock_api: respx.MockRouter) -> None:
    mock_api.get(PATH).mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(SourceError):
        trm.on(date(1900, 1, 1))


def test_history_and_weighted_average(trm: Trm, mock_api: respx.MockRouter) -> None:
    # 2023-12-30 to 2024-01-02 covers Jan 1 and 2; then two single days; then the rest of the year.
    mock_api.get(PATH).mock(
        return_value=httpx.Response(
            200,
            json=[
                rate("4000", "2023-12-30", "2024-01-02"),
                rate("4100", "2024-01-03"),
                rate("4200", "2024-01-04", "2024-12-31"),
            ],
        )
    )
    # 2 days at 4000, 1 at 4100, 363 at 4200 (2024 is a leap year: 366 days).
    expected = (Decimal(4000) * 2 + Decimal(4100) + Decimal(4200) * 363) / 366
    assert trm.average(2024) == expected.quantize(Decimal("0.01"))


def test_average_skips_rates_outside_the_year(trm: Trm, mock_api: respx.MockRouter) -> None:
    mock_api.get(PATH).mock(
        return_value=httpx.Response(
            200,
            json=[rate("1", "2023-12-22", "2023-12-24"), rate("10", "2024-01-01", "2024-12-31")],
        )
    )
    assert trm.average(2024) == Decimal("10.00")


def test_average_without_rates(trm: Trm, mock_api: respx.MockRouter) -> None:
    mock_api.get(PATH).mock(return_value=httpx.Response(200, json=[]))
    with pytest.raises(SourceError):
        trm.average(1900)


def test_history_rejects_backwards_ranges(trm: Trm) -> None:
    with pytest.raises(ValueError, match="before start"):
        trm.history(date(2024, 2, 1), date(2024, 1, 1))


def test_owns_and_closes_its_client() -> None:
    with Trm() as trm:
        assert trm._owns_client
