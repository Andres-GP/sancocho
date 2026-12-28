from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx

from sancocho import BanRep, Rate, SourceError

API = "https://suameca.banrep.gov.co/estadisticas-economicas-back/rest/estadisticaEconomicaRestService"


def at(year: int, month: int, day: int, hour: int = 5) -> int:
    return int(datetime(year, month, day, hour, tzinfo=UTC).timestamp() * 1000)


def payload(data: list[list[Any]], **over: Any) -> list[dict[str, Any]]:
    base = {
        "id": 59,
        "nombre": "Tasa de política monetaria",
        "unidad": "%",
        "descripcionPeriodicidad": "Diaria",
        "fuente": "Banco de la República",
        "data": data,
    }
    return [base | over]


@pytest.fixture
def api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=API, assert_all_called=False) as router:
        yield router


@pytest.fixture
def br(monkeypatch: pytest.MonkeyPatch) -> Iterator[BanRep]:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with BanRep(max_retries=1) as client:
        yield client


def series(api: respx.MockRouter, body: Any) -> respx.Route:
    return api.get("/consultaInformacionSerie").mock(return_value=httpx.Response(200, json=body))


def test_series_is_typed_sorted_and_dated_in_bogota(br: BanRep, api: respx.MockRouter) -> None:
    route = series(
        api,
        payload(
            [[at(2024, 2, 1), 13.0], [at(2024, 1, 31), 12.75], [at(2024, 3, 1), None]],
        ),
    )
    s = br.series(Rate.POLICY)
    assert [(o.day, o.value) for o in s.observations] == [
        (date(2024, 1, 31), Decimal("12.75")),
        (date(2024, 2, 1), Decimal("13.0")),
    ]
    assert s.latest.value == Decimal("13.0")
    assert route.calls.last.request.url.params["idSerie"] == "59"


def test_daylight_saving_year_keeps_its_day(br: BanRep, api: respx.MockRouter) -> None:
    series(api, payload([[at(1992, 7, 1, hour=4), 1]]))
    assert br.series(1).latest.day == date(1992, 7, 1)


def test_value_in_force_and_ranges(br: BanRep, api: respx.MockRouter) -> None:
    series(api, payload([[at(2024, 1, 1), 1], [at(2024, 1, 10), 2]]))
    s = br.series(59)
    assert s.on(date(2024, 1, 9)).value == 1
    assert s.on(date(2030, 1, 1)).value == 2
    assert len(s.between(date(2024, 1, 2), date(2024, 1, 10))) == 1
    with pytest.raises(SourceError, match="starts on 2024-01-01"):
        s.on(date(2023, 1, 1))
    with pytest.raises(ValueError, match="before start"):
        s.between(date(2024, 2, 1), date(2024, 1, 1))


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ([], "no series"),
        ([{"id": 1}], "changed format"),
        (payload([]), "no values"),
        (payload([[1, "x"]]), "changed format"),
    ],
)
def test_unexpected_answers_fail_loudly(
    br: BanRep, api: respx.MockRouter, body: Any, message: str
) -> None:
    series(api, body)
    with pytest.raises(SourceError, match=message):
        br.series(1)


def test_html_instead_of_json(br: BanRep, api: respx.MockRouter) -> None:
    api.get("/consultaInformacionSerie").mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(SourceError, match="not JSON"):
        br.series(1)


def test_catalogue_search(br: BanRep, api: respx.MockRouter) -> None:
    tree = [
        {
            "nombre": "Tasas de interés",
            "menuHijos": [
                {"nombre": "IBR_Indicador", "enlace_pagina_externa": "241, 242"},
                {"nombre": "Solo un enlace", "enlace_pagina_externa": " "},
            ],
        }
    ]
    route = api.get("/consultaMenuXopcion").mock(return_value=httpx.Response(200, json=tree))
    [topic] = br.search("INTERES ibr")
    assert (topic.name, topic.path, topic.series) == (
        "IBR · Indicador",
        "Tasas de interés",
        (241, 242),
    )
    assert br.search("café") == []
    assert route.call_count == 1
    with pytest.raises(ValueError, match="empty"):
        br.search("  ")


def test_catalogue_with_another_shape(br: BanRep, api: respx.MockRouter) -> None:
    api.get("/consultaMenuXopcion").mock(return_value=httpx.Response(200, json=[{"x": 1}]))
    with pytest.raises(SourceError, match="catalogue changed"):
        br.catalogue()


def test_adjust_for_inflation(br: BanRep, api: respx.MockRouter) -> None:
    series(api, payload([[at(2020, 1, 31), 100], [at(2021, 1, 31), 110]]))
    assert br.adjust(1000, date(2020, 1, 5), date(2021, 1, 20)) == Decimal("1100.00")
    with pytest.raises(SourceError, match="2022-01"):
        br.adjust(1000, date(2020, 1, 5), date(2022, 1, 1))
