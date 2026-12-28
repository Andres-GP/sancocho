"""MCP server that lets any AI agent query Colombian company financials.

Run it with ``sancocho-mcp`` (stdio) and register it in Claude Desktop, Claude Code,
Cursor or any other MCP client. Needs the ``mcp`` extra: ``pip install "sancocho[mcp]"``.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from sancocho.banrep import BanRep, Rate
from sancocho.insolvency import Insolvency
from sancocho.ratios import ratios
from sancocho.supersociedades import Supersociedades, latest
from sancocho.trm import Trm

MAX_LINES = 400
"""Cap per tool call, so a single answer never floods the model's context."""

INSTRUCTIONS = """\
Financial statements of Colombian companies supervised by Supersociedades (NIIF/IFRS, 2015+).
- Identify companies by NIT, without the verification digit.
- Values are returned exactly as reported. Do not convert units unless the user asks.
- Use list_concepts to find exact concept names before asking for a value.
- Always cite the filing_id and cutoff date of every number you use.
- exchange_rate gives the official COP/USD rate (TRM) for converting values to dollars.
- insolvency_status only knows open cases in the newest monthly list. "Not found" does not
  prove the company is healthy: say which month the list is from.
- company_ratios returns fractions: 0.12 is 12%. Do not compare different scopes with each other.
- economic_series gives interest rates and inflation from Banco de la República.
- period_kind "comparative" values belong to the previous period of that filing.
"""

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)


MAX_VALUES = 120
"""Most values of a series per answer: ten years of a monthly one."""


def create_server(
    source: Supersociedades | None = None,
    trm: Trm | None = None,
    banrep: BanRep | None = None,
    insolvency: Insolvency | None = None,
) -> MCPServer:
    """Build the server. Pass any client to reuse a configured one (or a mock)."""
    ss = source or Supersociedades()
    rates = trm or Trm()
    bank = banrep or BanRep()
    lists = insolvency or Insolvency()
    server = MCPServer(name="sancocho", instructions=INSTRUCTIONS)

    @server.tool(annotations=_READ_ONLY)
    def company_profile(nit: int) -> dict[str, Any] | None:
        """Public profile of a company (name, legal form, status, activity, location).

        Returns null when the company has never filed with Supersociedades.
        """
        profile = ss.profile(nit)
        return profile.model_dump(mode="json") if profile else None

    @server.tool(annotations=_READ_ONLY)
    def financial_statement(
        nit: int,
        statement: Literal["balance", "income", "cash_flow"] = "balance",
        year: int | None = None,
    ) -> dict[str, Any]:
        """Lines of one financial statement. Filter by year to keep the answer small."""
        lines = ss.statements(nit, statement, year=year)
        return {
            "lines": [line.model_dump(mode="json") for line in lines[:MAX_LINES]],
            "total": len(lines),
            "truncated": len(lines) > MAX_LINES,
        }

    @server.tool(annotations=_READ_ONLY)
    def list_concepts(
        nit: int,
        statement: Literal["balance", "income", "cash_flow"] = "balance",
    ) -> list[str]:
        """Exact concept names a company reports.

        Call this before latest_value instead of guessing names.
        """
        return sorted({line.concept for line in ss.statements(nit, statement)})

    @server.tool(annotations=_READ_ONLY)
    def latest_value(
        nit: int,
        concept: str,
        statement: Literal["balance", "income", "cash_flow"] = "balance",
    ) -> dict[str, Any] | None:
        """Most recent reported value of one concept, e.g. "Total de activos".

        Matching is accent-insensitive.
        """
        line = latest(ss.statements(nit, statement), concept)
        return line.model_dump(mode="json") if line else None

    @server.tool(annotations=_READ_ONLY)
    def exchange_rate(day: str | None = None, year_average: int | None = None) -> dict[str, Any]:
        """Official COP per USD rate (TRM).

        Pass a day (YYYY-MM-DD), a year for its average, or nothing for the latest.
        Use the year average for an income statement and the year-end rate for a balance.
        """
        if year_average is not None:
            return {"year": year_average, "average": str(rates.average(year_average))}
        r = rates.on(date.fromisoformat(day)) if day else rates.latest()
        return r.model_dump(mode="json")

    @server.tool(annotations=_READ_ONLY)
    def company_ratios(nit: int) -> list[dict[str, Any]]:
        """Liquidity, debt, margins and returns per year, with the lines behind each one."""
        lines = [*ss.statements(nit, "balance"), *ss.statements(nit, "income")]
        return [r.model_dump(mode="json") for r in ratios(lines)]

    @server.tool(annotations=_READ_ONLY)
    def insolvency_status(nit: int) -> dict[str, Any]:
        """Whether a company has an open insolvency case in the newest monthly list."""
        newest = lists.latest()
        case = newest.find(nit)
        return {
            "list_month": f"{newest.year}-{newest.month:02d}",
            "found": case is not None,
            "case": case.model_dump(mode="json") if case else None,
            "source": newest.source,
        }

    @server.tool(annotations=_READ_ONLY)
    def economic_series(
        series: str, start: str | None = None, end: str | None = None
    ) -> dict[str, Any]:
        """Interest rates, inflation, UVR, TES and more from Banco de la República.

        ``series`` is a name (policy, ibr_overnight, dtf_90d, inflation, cpi, uvr, tes_10y,
        colcap...) or an id from find_series. Without dates it returns the newest values.
        """
        found = bank.series(_series_id(series))
        values = found.observations
        if start or end:
            values = found.between(
                date.fromisoformat(start) if start else values[0].day,
                date.fromisoformat(end) if end else values[-1].day,
            )
        return {
            "id": found.id,
            "name": found.name,
            "unit": found.unit,
            "frequency": found.frequency,
            "source": found.source,
            "total": len(values),
            "values": [o.model_dump(mode="json") for o in values[-MAX_VALUES:]],
        }

    @server.tool(annotations=_READ_ONLY)
    def find_series(text: str) -> list[dict[str, Any]]:
        """Search Banco de la República's catalogue by words, in Spanish."""
        return [t.model_dump(mode="json") for t in bank.search(text)]

    return server


def _series_id(name: str) -> int:
    if name.strip().isdigit():
        return int(name)
    key = re.sub(r"\W+", "_", name.strip()).upper()
    if key not in Rate.__members__:
        known = ", ".join(r.lower() for r in Rate.__members__)
        raise ToolError(f"unknown series {name!r}. Use find_series, or one of: {known}")
    return int(Rate[key])


def main() -> None:  # pragma: no cover - thin CLI wrapper
    """Run the server over stdio."""
    create_server().run()
