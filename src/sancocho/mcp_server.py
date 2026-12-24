"""MCP server that lets any AI agent query Colombian company financials.

Run it with ``sancocho-mcp`` (stdio) and register it in Claude Desktop, Claude Code,
Cursor or any other MCP client. Needs the ``mcp`` extra: ``pip install "sancocho[mcp]"``.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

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
- period_kind "comparative" values belong to the previous period of that filing.
"""

_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)


def create_server(source: Supersociedades | None = None, trm: Trm | None = None) -> MCPServer:
    """Build the server. Pass ``source`` or ``trm`` to reuse configured clients (or mocks)."""
    ss = source or Supersociedades()
    rates = trm or Trm()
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

    return server


def main() -> None:  # pragma: no cover - thin CLI wrapper
    """Run the server over stdio."""
    create_server().run()
