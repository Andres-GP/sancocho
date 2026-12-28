"""Financial statements of Colombian companies supervised by Supersociedades.

Supersociedades publishes every NIIF (IFRS) filing since 2015 on datos.gov.co as four
long-format datasets: one row per company, filing, period and accounting concept.
This module turns those rows into typed records.

Values are returned exactly as reported, without unit conversion.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Self

from pydantic import BaseModel, ConfigDict

from sancocho.errors import SourceError
from sancocho.socrata import Row, SocrataClient

if TYPE_CHECKING:  # pragma: no cover
    import pandas as pd


class Statement(StrEnum):
    """Financial statement, mapped to its datos.gov.co dataset id."""

    BALANCE = "pfdp-zks5"
    INCOME = "prwj-nzxa"
    CASH_FLOW = "ctcp-462n"
    COVER = "6hqw-m3dm"


StatementName = Literal["balance", "income", "cash_flow"]
_STATEMENTS: dict[str, Statement] = {
    "balance": Statement.BALANCE,
    "income": Statement.INCOME,
    "cash_flow": Statement.CASH_FLOW,
}


class PeriodKind(StrEnum):
    """Whether a value belongs to the reported period or to the comparative one."""

    CURRENT = "current"
    COMPARATIVE = "comparative"
    UNKNOWN = "unknown"
    """The source wrote something else in the period column, such as a tax id."""


class Framework(StrEnum):
    """Accounting framework the filing was prepared under."""

    FULL_IFRS = "full_ifrs"
    IFRS_FOR_SMES = "ifrs_for_smes"


class Scope(StrEnum):
    """Which entity the statements describe."""

    INDIVIDUAL = "individual"
    SEPARATE = "separate"
    CONSOLIDATED = "consolidated"
    COMBINED = "combined"


_SCOPES = {
    "individual": Scope.INDIVIDUAL,
    "separado": Scope.SEPARATE,
    "consolidado": Scope.CONSOLIDATED,
    "combinado": Scope.COMBINED,
}
_ENTRY_POINT = re.compile(r"NIIF\s+(?P<fw>Plenas|Pymes)\s*-\s*(?P<scope>[A-Za-z]+)", re.IGNORECASE)
_MONTHS = {
    # A few filings use English names.
    "jan": 1, "apr": 4, "aug": 8, "dec": 12,
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12,
}  # fmt: skip


class FinancialLine(BaseModel):
    """One accounting concept of one filing, for one period."""

    model_config = ConfigDict(frozen=True)

    nit: int
    filing_id: str
    statement: Statement
    framework: Framework
    scope: Scope
    cutoff: date
    """Closing date of the filing (``fecha_corte``)."""
    period_kind: PeriodKind
    """Filings carry the reported period and a comparative one."""
    period: date | None
    """Date the value refers to, when the source states it.

    Older filings label periods only as ``Periodo Actual`` / ``Periodo Anterior``. The
    current one ends at ``cutoff``; the comparative date is left as ``None`` because it
    depends on the statement and on the filing type, and guessing it would be wrong
    for part of the data.
    """
    months: int | None
    """Months the value covers, when the source states it: 12 for ``2016``, 6 for ``2016-S2``.

    Before 2018 some companies closed their books twice a year, so a half-year figure must
    not be read as a yearly one. ``None`` for balances and for newer filings.
    """
    concept: str
    value: Decimal | None


class CompanyProfile(BaseModel):
    """Public identity of a company, from the cover page of its latest filing.

    Contact details (e-mail, phone, address) are left out on purpose.
    """

    model_config = ConfigDict(frozen=True)

    nit: int
    name: str | None
    legal_form: str | None
    status: str | None
    activity: str | None
    ciiu: str | None
    department: str | None
    city: str | None
    founded: date | None
    auditor_opinion: str | None
    last_cutoff: date


def concept_key(text: str) -> str:
    """Return a comparable key for a concept name.

    The source data sometimes ships accented letters as the replacement character
    (``Raz\ufffdn social``). Dropping every non-ASCII character on both sides makes
    ``"Razón social"`` and ``"Raz\ufffdn social"`` compare equal.
    """
    ascii_only = "".join(ch for ch in text.lower() if ch.isascii())
    return " ".join(ascii_only.split())


def parse_entry_point(text: str) -> tuple[Framework, Scope]:
    """Read framework and scope from ``punto_entrada``, e.g. ``40 NIIF Pymes - Individuales``."""
    match = _ENTRY_POINT.search(text)
    if not match:
        raise SourceError(f"unknown entry point: {text!r}")
    framework = Framework.FULL_IFRS if match["fw"].lower() == "plenas" else Framework.IFRS_FOR_SMES
    word = match["scope"].lower()
    for prefix, scope in _SCOPES.items():
        if word.startswith(prefix):
            return framework, scope
    raise SourceError(f"unknown scope in entry point: {text!r}")


_RELATIVE_PERIODS = {
    "periodo actual": PeriodKind.CURRENT,
    "periodo anterior": PeriodKind.COMPARATIVE,
}


def parse_period(text: str, cutoff: date) -> tuple[PeriodKind, date | None, int | None]:
    """Read a period label into its kind, its last day and the months it covers.

    The source has used many: ``Periodo Actual``, ``2015-dic-31``, ``2016``, ``2016-S2``,
    ``2016-Q4``, ``2016-Q1Q2Q3``, ``2016-dic``, ``2016-ene-01 / 2016-oct-31`` and
    ``2015-2016``.
    """
    label = " ".join(text.lower().split())
    relative = _RELATIVE_PERIODS.get(label)
    if relative is PeriodKind.CURRENT:
        return relative, cutoff, None
    if relative is PeriodKind.COMPARATIVE:
        return relative, None, None
    two_years = re.fullmatch(r"\d{4}-(\d{4})", label)
    if two_years:
        # The exact days are not stated, only the year it ends in.
        current = int(two_years[1]) == cutoff.year
        return (PeriodKind.CURRENT if current else PeriodKind.COMPARATIVE), None, None
    try:
        end, months = _parse_date_label(label)
    except (ValueError, KeyError):
        return PeriodKind.UNKNOWN, None, None
    return (PeriodKind.CURRENT if end == cutoff else PeriodKind.COMPARATIVE), end, months


def _parse_date_label(label: str) -> tuple[date, int | None]:
    if " / " in label:
        start, end = (_day(part) for part in label.split(" / "))
        return end, max(round((end - start).days / 30.4), 1)
    year, _, rest = label.partition("-")
    if not re.fullmatch(r"20\d\d", year):
        raise ValueError(label)
    if not rest:
        return _month_end(int(year), 12), 12
    if re.fullmatch(r"s[12]", rest):
        return _month_end(int(year), int(rest[1]) * 6), 6
    if re.fullmatch(r"(q[1-4])+", rest):
        return _month_end(int(year), int(rest[-1]) * 3), len(rest) // 2 * 3
    if "-" in rest:
        return _day(label), None
    return _month_end(int(year), _MONTHS[rest]), 1


def _day(text: str) -> date:
    year, month, day = text.split("-")
    return date(int(year), _MONTHS[month], int(day))


def _month_end(year: int, month: int) -> date:
    return date(year, month, monthrange(year, month)[1])


def _parse_value(text: str | None) -> Decimal | None:
    if text is None or not text.strip():
        return None
    try:
        return Decimal(text.strip().replace(",", ""))
    except InvalidOperation as exc:
        raise SourceError(f"unreadable value: {text!r}") from exc


def _parse_timestamp(text: str) -> date:
    return datetime.fromisoformat(text).date()


def _line(row: Row, statement: Statement) -> FinancialLine:
    framework, scope = parse_entry_point(row["punto_entrada"])
    cutoff = _parse_timestamp(row["fecha_corte"])
    period_kind, period, months = parse_period(row.get("periodo", ""), cutoff)
    return FinancialLine(
        nit=int(row["nit"]),
        filing_id=row["numero_radicado"],
        statement=statement,
        framework=framework,
        scope=scope,
        cutoff=cutoff,
        period_kind=period_kind,
        period=period,
        months=months,
        concept=row["concepto"],
        value=_parse_value(row.get("valor")),
    )


_PROFILE_FIELDS = {
    "name": "Razón social de la sociedad",
    "legal_form": "Tipo societario",
    "status": "Estado actual",
    "activity": "Objeto social principal",
    "ciiu": "Clasificación Industrial Internacional Uniforme Versión 4 A.C",
    "department": "Departamento de la dirección del domicilio",
    "city": "Ciudad de la dirección del domicilio",
    "founded": "Fecha de constitución (Aaaa-Mm-Dd)",
    "auditor_opinion": "Concepto del Revisor fiscal en su informe",
}
_PROFILE_KEYS = {concept_key(label): field for field, label in _PROFILE_FIELDS.items()}


class Supersociedades:
    """Financial statements and company profiles from Supersociedades.

    Args:
        client: A configured :class:`SocrataClient`. One is created for datos.gov.co
            when omitted, and closed together with this object.
    """

    def __init__(self, client: SocrataClient | None = None) -> None:
        self._owns_client = client is None
        self._client = client or SocrataClient()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP client if this object created it."""
        if self._owns_client:
            self._client.close()

    def statements(
        self,
        nit: int,
        statement: StatementName = "balance",
        *,
        year: int | None = None,
        scope: Scope | None = None,
    ) -> list[FinancialLine]:
        """Return every line of one statement for a company.

        Args:
            nit: Company tax id, without the verification digit.
            statement: ``"balance"``, ``"income"`` or ``"cash_flow"``.
            year: Only filings whose cutoff date falls in this year.
            scope: Only individual, separate, consolidated or combined statements.
        """
        if statement not in _STATEMENTS:
            raise ValueError(f"statement must be one of {sorted(_STATEMENTS)}")
        target = _STATEMENTS[statement]
        lines = (_line(row, target) for row in self._rows(target, nit, year))
        return [line for line in lines if scope is None or line.scope is scope]

    def profile(self, nit: int) -> CompanyProfile | None:
        """Return the public profile from the latest cover page, or ``None`` if it never filed."""
        rows = list(self._rows(Statement.COVER, nit, None))
        if not rows:
            return None
        last = max(_parse_timestamp(row["fecha_corte"]) for row in rows)
        found: dict[str, Any] = {}
        for row in rows:
            if _parse_timestamp(row["fecha_corte"]) != last:
                continue
            field = _PROFILE_KEYS.get(concept_key(row["concepto"]))
            if field and row.get("valor"):
                found[field] = row["valor"].strip()
        if "founded" in found:
            try:
                found["founded"] = date.fromisoformat(found["founded"])
            except ValueError:
                found["founded"] = None
        return CompanyProfile(
            nit=nit, last_cutoff=last, **{f: found.get(f) for f in _PROFILE_FIELDS}
        )

    def frame(
        self,
        nit: int,
        statement: StatementName = "balance",
        *,
        year: int | None = None,
        scope: Scope | None = None,
    ) -> pd.DataFrame:
        """Return :meth:`statements` as a pandas DataFrame. Needs ``sancocho[pandas]``."""
        try:
            import pandas as pd
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ImportError("install the pandas extra: pip install 'sancocho[pandas]'") from exc
        lines = self.statements(nit, statement, year=year, scope=scope)
        return pd.DataFrame([line.model_dump() for line in lines])

    def _rows(self, statement: Statement, nit: int, year: int | None) -> Iterator[Row]:
        where = [f"nit = {int(nit)}"]
        if year is not None:
            year = int(year)
            where.append(f"fecha_corte between '{year}-01-01T00:00:00' and '{year}-12-31T23:59:59'")
        return self._client.iter_rows(statement.value, {"$where": " and ".join(where)})


def latest(lines: Iterable[FinancialLine], concept: str) -> FinancialLine | None:
    """Return the current-period line of the newest filing for ``concept``, or ``None``.

    Matching is accent-insensitive. Comparative values are skipped, because the newest
    filing always restates them.
    """
    key = concept_key(concept)
    matches = [
        line
        for line in lines
        if line.period_kind is PeriodKind.CURRENT and concept_key(line.concept) == key
    ]
    return max(matches, key=lambda line: line.cutoff, default=None)
