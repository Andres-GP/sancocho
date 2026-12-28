"""Interest rates, inflation and other series from Banco de la República.

The bank publishes its series on the SUAMECA portal. This client reads the same JSON the
portal reads. The bank does not document that endpoint, so it can change without notice;
the weekly live check is there to notice first.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import IntEnum
from typing import Any, Self

import httpx
from pydantic import BaseModel, ConfigDict

from sancocho._http import get, tls_context, user_agent
from sancocho.errors import SourceError

BASE_URL = "https://suameca.banrep.gov.co"
_API = "/estadisticas-economicas-back/rest/estadisticaEconomicaRestService"


class Rate(IntEnum):
    """The series people ask for most. Any other SUAMECA id works too."""

    POLICY = 59
    """Monetary policy rate, effective annual."""
    IBR_OVERNIGHT = 15324
    """IBR overnight, effective. The base of most corporate loans."""
    IBR_1M = 15325
    IBR_3M = 15326
    DTF_90D = 65
    """DTF, 90-day term deposits, weekly."""
    INTERBANK = 89
    CPI = 15000
    """Consumer price index, December 2018 = 100."""
    INFLATION = 15270
    """Yearly change of the consumer price index."""
    INFLATION_TARGET = 853
    UVR = 850
    """Pesos per UVR, the inflation-linked unit used in mortgages."""
    TES_1Y = 15272
    TES_5Y = 15273
    TES_10Y = 15274
    TES_UVR_1Y = 15275
    TES_UVR_5Y = 15276
    COLCAP = 6
    GDP_GROWTH = 15271


class Observation(BaseModel):
    """One value of a series."""

    model_config = ConfigDict(frozen=True)

    day: date
    value: Decimal


class Series(BaseModel):
    """A series with its metadata and every value, oldest first."""

    model_config = ConfigDict(frozen=True)

    id: int
    name: str
    unit: str
    frequency: str
    source: str
    observations: tuple[Observation, ...]

    @property
    def latest(self) -> Observation:
        """The newest value."""
        return self.observations[-1]

    def on(self, day: date) -> Observation:
        """The value in force on ``day``: the last one published for that day or before."""
        found = [o for o in self.observations if o.day <= day]
        if not found:
            raise SourceError(f"{self.name}: starts on {self.observations[0].day.isoformat()}")
        return found[-1]

    def between(self, start: date, end: date) -> tuple[Observation, ...]:
        """Values from ``start`` to ``end``, both included."""
        if end < start:
            raise ValueError("end must not be before start")
        return tuple(o for o in self.observations if start <= o.day <= end)


class Topic(BaseModel):
    """An entry of the portal's catalogue: a subject and the ids of its series."""

    model_config = ConfigDict(frozen=True)

    name: str
    path: str
    """Where it lives in the portal, for example ``Tasas de interés y sector financiero``."""
    series: tuple[int, ...]


def _day(milliseconds: int) -> date:
    # Midnight in Bogotá is 05:00 UTC, or 04:00 in the daylight-saving year of 1992.
    at = datetime.fromtimestamp(0, tz=UTC) + timedelta(milliseconds=milliseconds, hours=-4)
    return at.date()


def _fold(text: str) -> str:
    plain = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in plain if not unicodedata.combining(ch))


def parse_series(payload: Any, series_id: int) -> Series:
    """Turn the portal's answer into a :class:`Series`."""
    if not isinstance(payload, list) or not payload:
        raise SourceError(f"Banco de la República: no series {series_id}")
    raw = payload[0]
    try:
        observations = tuple(
            Observation(day=_day(at), value=Decimal(str(value)))
            for at, value in raw["data"]
            if value is not None
        )
        series = Series(
            id=raw["id"],
            name=raw["nombre"],
            unit=raw["unidad"],
            frequency=raw["descripcionPeriodicidad"],
            source=raw["fuente"],
            observations=tuple(sorted(observations, key=lambda o: o.day)),
        )
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise SourceError(f"Banco de la República: series {series_id} changed format") from exc
    if not series.observations:
        raise SourceError(f"Banco de la República: series {series_id} has no values")
    return series


class BanRep:
    """Series from Banco de la República, by name or by id.

    >>> with BanRep() as br:
    ...     br.series(Rate.POLICY).latest.value  # doctest: +SKIP
    Decimal('12.5')

    Args:
        timeout: Seconds to wait for each request.
        max_retries: Attempts for rate-limited or failing requests.
        transport: Optional httpx transport, useful for tests.
    """

    def __init__(
        self,
        *,
        timeout: float = 60.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=BASE_URL,
            headers={"User-Agent": user_agent(), "Accept": "application/json"},
            timeout=timeout,
            verify=tls_context(),
            transport=transport,
        )
        self._max_retries = max_retries
        self._catalogue: tuple[Topic, ...] | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()

    def series(self, series: Rate | int) -> Series:
        """A full series: metadata and every value since it starts."""
        series_id = int(series)
        payload = self._json("/consultaInformacionSerie", {"idSerie": series_id})
        return parse_series(payload, series_id)

    def search(self, text: str, *, limit: int = 20) -> list[Topic]:
        """Find topics whose name or section has every word of ``text``, accents ignored."""
        words = _fold(text).split()
        if not words:
            raise ValueError("text must not be empty")
        found = [
            t for t in self.catalogue() if all(w in _fold(f"{t.path} {t.name}") for w in words)
        ]
        return found[:limit]

    def catalogue(self) -> tuple[Topic, ...]:
        """Every topic the portal lists. Downloaded once per client."""
        if self._catalogue is None:
            tree = self._json("/consultaMenuXopcion", {"opcion": "CATALOGO_DATOS"})
            try:
                self._catalogue = tuple(_walk(tree, ()))
            except (KeyError, TypeError, ValueError) as exc:
                raise SourceError("Banco de la República: the catalogue changed format") from exc
        return self._catalogue

    def adjust(self, amount: Decimal | int | str, start: date, end: date) -> Decimal:
        """Bring pesos of one month to pesos of another with the consumer price index.

        >>> BanRep().adjust(1_000_000, date(2020, 1, 1), date(2025, 1, 1))  # doctest: +SKIP
        """
        cpi = self.series(Rate.CPI)
        before, after = (_month(cpi, day) for day in (start, end))
        return (Decimal(amount) * after / before).quantize(Decimal("0.01"))

    def _json(self, path: str, params: dict[str, str | int]) -> Any:
        response = get(self._client, _API + path, params, max_retries=self._max_retries)
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError(f"{path}: response is not JSON") from exc


def _walk(nodes: list[dict[str, Any]], path: tuple[str, ...]) -> Iterator[Topic]:
    for node in nodes:
        name = " ".join(node["nombre"].replace("_", " · ").split())
        children = node.get("menuHijos") or []
        yield from _walk(children, (*path, name))
        ids = [part.strip() for part in (node.get("enlace_pagina_externa") or "").split(",")]
        series = tuple(int(i) for i in ids if i.isdigit())
        if series:
            yield Topic(name=name, path=" > ".join(path), series=series)


def _month(cpi: Series, day: date) -> Decimal:
    for o in reversed(cpi.observations):
        if (o.day.year, o.day.month) == (day.year, day.month):
            return o.value
    raise SourceError(f"no consumer price index for {day:%Y-%m}")
