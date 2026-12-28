"""MCP server that lets any AI agent query Colombian company financials.

Run it with ``sancocho-mcp`` (stdio) and register it in Claude Desktop, Claude Code,
Cursor or any other MCP client. Needs the ``mcp`` extra: ``pip install "sancocho[mcp]"``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from sancocho.banrep import BanRep, Rate
from sancocho.insolvency import Insolvency
from sancocho.ratios import ratios
from sancocho.supersociedades import (
    FinancialLine,
    Scope,
    StatementName,
    Supersociedades,
    latest,
)
from sancocho.trm import Trm

MAX_LINES = 400
"""Cap per tool call, so a single answer never floods the model's context."""

INSTRUCTIONS = """\
Financial statements of Colombian companies supervised by Supersociedades (NIIF/IFRS, 2015+).
- Every company tool takes a NIT, without the verification digit. With only a name, call
  search_companies first. If several candidates fit, ask the user: never pick by name alone.
- Check that the company name in each answer is the one the user asked about.
- Amounts are thousands of COP: value 1500 is COP 1,500,000. A few companies filed in plain
  pesos by mistake, so doubt a figure that is about 1,000 times too big for the company.
- Read "status" before the figures. "no_filing_for_year" means the company exists but has no
  filing for that year. "company_not_found" means Supersociedades has nothing on that NIT.
- Compare two companies only with the same scope and the same period.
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


MAX_CANDIDATES = 20
"""Most companies per search."""

_NOT_SUPERVISED = (
    "The company may still exist: only companies that report to Supersociedades are here."
)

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
    def search_companies(name: str, limit: int = 8) -> dict[str, Any]:
        """Find the NIT of a company by name. Call this first when you only have a name.

        Returns candidates, not an answer: different companies share almost the same name.
        If more than one fits, ask the user which NIT they mean. Even a single candidate can
        be the wrong one, because most listed companies report to another regulator.
        """
        limit = min(max(limit, 1), MAX_CANDIDATES)
        try:
            found = ss.search(name, limit=limit + 1)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        out: dict[str, Any] = {
            "status": "ok" if found else "company_not_found",
            "candidates": [c.model_dump(mode="json") for c in found[:limit]],
            "more": len(found) > limit,
        }
        if not found:
            out["message"] = f"No company matches {name!r}. Try fewer words. {_NOT_SUPERVISED}"
        elif len(found) > 1:
            out["message"] = "Several companies match. Confirm the NIT before reading figures."
        return out

    @server.tool(annotations=_READ_ONLY)
    def company_profile(nit: int) -> dict[str, Any]:
        """Public profile of a company (name, legal form, status, activity, location)."""
        profile = ss.profile(nit)
        if profile is None:
            return _not_found(nit)
        return {"status": "ok", **profile.model_dump(mode="json")}

    @server.tool(annotations=_READ_ONLY)
    def financial_statement(
        nit: int,
        statement: StatementName = "balance",
        year: int | None = None,
        scope: Scope | None = None,
    ) -> dict[str, Any]:
        """Lines of one financial statement. Filter by year to keep the answer small.

        Each line has its period, cutoff and scope. The same year can have separate and
        consolidated lines: filter by scope to compare two companies.
        """
        lines = ss.statements(nit, statement, year=year, scope=scope)
        return {
            **_context(ss, nit, lines, statement, year, scope),
            "lines": [
                line.model_dump(mode="json", exclude={"nit", "statement", "currency", "unit"})
                for line in lines[:MAX_LINES]
            ],
            "total": len(lines),
            "truncated": len(lines) > MAX_LINES,
        }

    @server.tool(annotations=_READ_ONLY)
    def list_concepts(nit: int, statement: StatementName = "balance") -> dict[str, Any]:
        """Exact concept names a company reports.

        Call this before latest_value instead of guessing names.
        """
        lines = ss.statements(nit, statement)
        return {
            **_context(ss, nit, lines, statement),
            "concepts": sorted({line.concept for line in lines}),
        }

    @server.tool(annotations=_READ_ONLY)
    def latest_value(
        nit: int, concept: str, statement: StatementName = "balance"
    ) -> dict[str, Any]:
        """Most recent reported value of one concept, e.g. "Total de activos".

        Gives one value per scope (individual, separate, consolidated), because they are
        different figures. Matching is accent-insensitive.
        """
        lines = ss.statements(nit, statement)
        newest = [latest([x for x in lines if x.scope is scope], concept) for scope in Scope]
        values = [
            line.model_dump(mode="json", exclude={"nit", "statement", "currency", "unit"})
            for line in newest
            if line
        ]
        out = {**_context(ss, nit, lines, statement), "values": values}
        if lines and not values:
            out["status"] = "concept_not_found"
            out["message"] = f"{concept!r} is not in this statement. Use list_concepts."
        return out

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
    def company_ratios(nit: int) -> dict[str, Any]:
        """Liquidity, debt, margins and returns per year and scope.

        "inputs" are the reported lines behind each ratio, in thousands of COP.
        """
        lines = [*ss.statements(nit, "balance"), *ss.statements(nit, "income")]
        years = [r.model_dump(mode="json", exclude={"currency", "unit"}) for r in ratios(lines)]
        return {**_context(ss, nit, lines), "years": years}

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


def _not_found(nit: int) -> dict[str, Any]:
    return {
        "status": "company_not_found",
        "nit": nit,
        "message": f"No filings under NIT {nit}. Check it has no verification digit, or use "
        f"search_companies. {_NOT_SUPERVISED}",
    }


def _context(
    ss: Supersociedades,
    nit: int,
    lines: Sequence[FinancialLine],
    statement: StatementName | None = None,
    year: int | None = None,
    scope: Scope | None = None,
) -> dict[str, Any]:
    """What every financial answer carries: whose figures, in what unit, and why if none."""
    filings = ss.filings(nit)
    if not filings and not lines:
        return _not_found(nit)
    years = sorted({f.cutoff.year for f in filings})
    out: dict[str, Any] = {
        "status": "ok",
        "nit": nit,
        "name": filings[-1].name if filings else None,
        "currency": "COP",
        "unit": "thousands",
        "scopes": sorted({line.scope.value for line in lines}),
        "years_with_filings": years,
    }
    if statement:
        out["statement"] = statement
    if lines:
        return out
    if year is not None and year not in years:
        out["status"] = "no_filing_for_year"
        out["message"] = f"The company exists, but there is no filing with a {year} cutoff." + (
            f" The {year + 1} filing carries comparative figures." if year + 1 in years else ""
        )
    else:
        out["status"] = "no_lines"
        filed = sorted({f.scope.value for f in filings if year in (None, f.cutoff.year)})
        out["message"] = "The company filed, but not this statement" + (
            f" with scope {scope.value}. Scopes filed: {', '.join(filed)}." if scope else "."
        )
    return out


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
