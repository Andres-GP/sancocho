from datetime import date
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult

from sancocho import (
    BanRep,
    Insolvency,
    InsolvencyCase,
    InsolvencyList,
    Observation,
    Proceeding,
    Series,
    Statement,
    Supersociedades,
    Topic,
)
from sancocho.mcp_server import MAX_LINES, create_server

from .conftest import row

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


async def call(ss: Supersociedades, tool: str, args: dict[str, Any]) -> Any:
    result = await create_server(ss).call_tool(tool, args)
    assert isinstance(result, CallToolResult)
    assert not result.is_error, result
    assert result.structured_content is not None
    content = result.structured_content
    # Optional returns are wrapped as {"result": ...}; plain objects come as they are.
    return content["result"] if set(content) == {"result"} else content


async def test_lists_read_only_tools(ss: Supersociedades) -> None:
    tools = await create_server(ss).list_tools()
    names = {t.name for t in tools}
    assert names == {
        "company_profile",
        "financial_statement",
        "list_concepts",
        "latest_value",
        "exchange_rate",
        "company_ratios",
        "insolvency_status",
        "economic_series",
        "find_series",
    }
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)


async def test_company_profile(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Razón social de la sociedad", "ACME S.A.S.")])
    )
    profile = await call(ss, "company_profile", {"nit": 1})
    assert profile["name"] == "ACME S.A.S."


async def test_unknown_company_returns_null(
    ss: Supersociedades, mock_api: respx.MockRouter
) -> None:
    mock_api.get(f"/resource/{Statement.COVER.value}.json").mock(
        return_value=httpx.Response(200, json=[])
    )
    assert await call(ss, "company_profile", {"nit": 1}) is None


async def test_statement_is_capped(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    rows = [row(f"Concepto {i}", str(i)) for i in range(MAX_LINES + 5)]
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(200, json=rows)
    )
    out = await call(ss, "financial_statement", {"nit": 1, "year": 2018})
    assert out["total"] == MAX_LINES + 5
    assert out["truncated"] is True
    assert len(out["lines"]) == MAX_LINES


async def test_latest_value(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.INCOME.value}.json").mock(
        return_value=httpx.Response(200, json=[row("Ingresos", "10", period="Periodo Actual")])
    )
    out = await call(ss, "latest_value", {"nit": 1, "concept": "ingresos", "statement": "income"})
    assert out["value"] == "10"
    assert (
        await call(ss, "latest_value", {"nit": 1, "concept": "nada", "statement": "income"}) is None
    )


async def test_list_concepts(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(200, json=[row("B", "1"), row("A", "2"), row("B", "3")])
    )
    assert await call(ss, "list_concepts", {"nit": 1}) == ["A", "B"]


def test_default_source_is_created() -> None:
    assert create_server().name == "sancocho"


def _rate(value: str, start: str, end: str) -> dict[str, str]:
    return {
        "valor": value,
        "unidad": "COP",
        "vigenciadesde": f"{start}T00:00:00.000",
        "vigenciahasta": f"{end}T00:00:00.000",
    }


@pytest.mark.parametrize(
    ("args", "key", "expected"),
    [
        ({}, "value", "4000"),
        ({"day": "2024-06-02"}, "value", "4000"),
        ({"year_average": 2024}, "average", "4000.00"),
    ],
)
async def test_exchange_rate(
    ss: Supersociedades,
    mock_api: respx.MockRouter,
    args: dict[str, Any],
    key: str,
    expected: str,
) -> None:
    from sancocho import SocrataClient, Trm
    from sancocho.trm import DATASET

    mock_api.get(f"/resource/{DATASET}.json").mock(
        return_value=httpx.Response(200, json=[_rate("4000", "2023-12-30", "2024-12-31")])
    )
    trm = Trm(SocrataClient(page_size=1_000, max_retries=1))
    result = await create_server(ss, trm).call_tool("exchange_rate", args)
    assert isinstance(result, CallToolResult)
    assert not result.is_error, result
    assert result.structured_content is not None
    assert str(result.structured_content[key]) == expected


async def test_company_ratios(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(
            200, json=[row("Total de activos", "10"), row("Total pasivos", "4")]
        )
    )
    mock_api.get(f"/resource/{Statement.INCOME.value}.json").mock(
        return_value=httpx.Response(200, json=[])
    )
    [year] = await call(ss, "company_ratios", {"nit": 1})
    assert year["values"] == {"debt_ratio": "0.4000"}


async def test_insolvency_status(ss: Supersociedades, monkeypatch: pytest.MonkeyPatch) -> None:
    case = InsolvencyCase(
        nit=900000001,
        name="UNO",
        proceeding=Proceeding.LIQUIDATION,
        opened=None,
        department=None,
        city=None,
    )
    newest = InsolvencyList(year=2026, month=3, source="url", cases=(case,))
    lists = Insolvency()
    monkeypatch.setattr(lists, "latest", lambda: newest)
    server = create_server(ss, insolvency=lists)
    for nit, found in ((900000001, True), (900000002, False)):
        out = await server.call_tool("insolvency_status", {"nit": nit})
        assert isinstance(out, CallToolResult)
        assert out.structured_content is not None
        assert out.structured_content["found"] is found
        assert out.structured_content["list_month"] == "2026-03"


async def test_economic_series(ss: Supersociedades, monkeypatch: pytest.MonkeyPatch) -> None:
    days = tuple(Observation(day=date(2024, 1, d), value=Decimal(d)) for d in (1, 2, 3))
    asked: list[int] = []

    def fake(series: int) -> Series:
        asked.append(int(series))
        return Series(id=59, name="n", unit="%", frequency="d", source="s", observations=days)

    bank = BanRep()
    monkeypatch.setattr(bank, "series", fake)
    monkeypatch.setattr(bank, "search", lambda _t: [Topic(name="IBR", path="", series=(241,))])
    server = create_server(ss, banrep=bank)

    async def values(**args: str) -> int:
        out = await server.call_tool("economic_series", args)
        assert isinstance(out, CallToolResult)
        assert out.structured_content is not None
        return int(out.structured_content["total"])

    assert await values(series="IBR overnight") == 3
    assert await values(series="59", start="2024-01-02") == 2
    assert await values(series="tes_10y", end="2024-01-01") == 1
    assert asked == [15324, 59, 15274]
    with pytest.raises(ToolError, match="find_series"):
        await server.call_tool("economic_series", {"series": "bitcoin"})
    found = await server.call_tool("find_series", {"text": "ibr"})
    assert isinstance(found, CallToolResult)
    assert found.structured_content == {"result": [{"name": "IBR", "path": "", "series": [241]}]}
