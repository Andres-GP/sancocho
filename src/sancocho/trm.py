"""Official COP/USD exchange rate (TRM) from the Superintendencia Financiera.

The TRM (Tasa Representativa del Mercado) is the reference rate used for
contracts, taxes and accounting in Colombia. The Superintendencia Financiera
certifies one value per day and publishes the full history on datos.gov.co.
Each row covers a validity range; weekends and holidays reuse Friday's rate.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Self

from pydantic import BaseModel, ConfigDict

from sancocho.errors import SourceError
from sancocho.socrata import Row, SocrataClient

DATASET = "32sa-8pi3"


class ExchangeRate(BaseModel):
    """One certified TRM value: pesos per US dollar, valid from one date to another."""

    model_config = ConfigDict(frozen=True)

    value: Decimal
    valid_from: date
    valid_to: date

    def covers(self, day: date) -> bool:
        """Whether this rate applies on ``day``."""
        return self.valid_from <= day <= self.valid_to


def _day(text: object) -> date:
    if not isinstance(text, str):
        raise SourceError(f"TRM: expected a date string, got {text!r}")
    try:
        return datetime.fromisoformat(text).date()
    except ValueError as exc:
        raise SourceError(f"TRM: bad date {text!r}") from exc


def parse_rate(row: Row) -> ExchangeRate:
    """Turn one dataset row into an :class:`ExchangeRate`."""
    unit = row.get("unidad", "COP")
    if unit != "COP":
        raise SourceError(f"TRM: unexpected unit {unit!r}")
    try:
        value = Decimal(str(row["valor"]))
    except (KeyError, InvalidOperation) as exc:
        raise SourceError(f"TRM: bad value in {row!r}") from exc
    return ExchangeRate(
        value=value,
        valid_from=_day(row.get("vigenciadesde")),
        valid_to=_day(row.get("vigenciahasta")),
    )


class Trm:
    """Daily COP/USD rate certified by the Superintendencia Financiera.

    >>> with Trm() as trm:
    ...     trm.on(date(2024, 12, 31)).value  # doctest: +SKIP
    Decimal('4409.15')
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

    def latest(self) -> ExchangeRate:
        """The most recent certified rate."""
        rows = self._client.query(DATASET, {"$order": "vigenciadesde DESC", "$limit": 1})
        if not rows:
            raise SourceError("TRM: the dataset is empty")
        return parse_rate(rows[0])

    def on(self, day: date) -> ExchangeRate:
        """The rate that applied on ``day``, including weekends and holidays."""
        at = f"'{day.isoformat()}T00:00:00'"
        rows = self._client.query(
            DATASET,
            {
                "$where": f"vigenciadesde <= {at} AND vigenciahasta >= {at}",
                "$order": "vigenciadesde DESC",
                "$limit": 1,
            },
        )
        if not rows:
            raise SourceError(f"TRM: no certified rate covers {day.isoformat()}")
        return parse_rate(rows[0])

    def history(self, start: date, end: date) -> list[ExchangeRate]:
        """Every rate whose validity starts between ``start`` and ``end``, oldest first."""
        if end < start:
            raise ValueError("end must not be before start")
        where = (
            f"vigenciadesde >= '{start.isoformat()}T00:00:00' AND "
            f"vigenciadesde <= '{end.isoformat()}T00:00:00'"
        )
        rows = self._client.iter_rows(DATASET, {"$where": where, "$order": "vigenciadesde"})
        return [parse_rate(r) for r in rows]

    def average(self, year: int) -> Decimal:
        """Average of the daily rates of a year, weighted by the days each one was valid.

        Useful to convert an income statement, which covers the whole year.
        """
        start, end = date(year, 1, 1), date(year, 12, 31)
        rates = self.history(start - timedelta(days=10), end)
        total = Decimal(0)
        days = 0
        for r in rates:
            lo, hi = max(r.valid_from, start), min(r.valid_to, end)
            if hi < lo:
                continue
            n = (hi - lo).days + 1
            total += r.value * n
            days += n
        if days == 0:
            raise SourceError(f"TRM: no rates for {year}")
        return (total / days).quantize(Decimal("0.01"))
