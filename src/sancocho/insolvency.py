"""Companies in insolvency proceedings, from the monthly list of Supersociedades.

The list is an Excel file with every open case under Ley 1116. It also has people; this
module drops them while reading and only returns companies.
"""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, timedelta
from enum import StrEnum
from html import unescape
from typing import Self
from urllib.parse import urljoin
from xml.etree import ElementTree

import httpx
from pydantic import BaseModel, ConfigDict

from sancocho._http import get, tls_context, user_agent
from sancocho.errors import SourceError

PAGE = "https://www.supersociedades.gov.co/web/procedimientos-de-insolvencia/informes"
_LINK = re.compile(
    r'href="([^"]*/Base-Soporte-Insolvencia-(20\d\d)-CORTE-([A-Z]+)\.xlsx[^"]*)"', re.IGNORECASE
)
_MONTHS = (
    "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO", "JUNIO",
    "JULIO", "AGOSTO", "SEPTIEMBRE", "OCTUBRE", "NOVIEMBRE", "DICIEMBRE",
)  # fmt: skip
_COMPANY_NIT = re.compile(r"[89]\d{8}")
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_MAX_XML = 200_000_000
"""Uncompressed bytes accepted per sheet, so a broken file cannot fill the memory."""


class Proceeding(StrEnum):
    """Stage of the case."""

    REORGANIZATION = "reorganization"
    """Negotiating with creditors to keep running."""
    AGREEMENT = "agreement"
    """The agreement was signed and is being paid."""
    LIQUIDATION = "liquidation"
    """Closing down: assets are sold to pay the debts."""


class InsolvencyCase(BaseModel):
    """An open case of one company."""

    model_config = ConfigDict(frozen=True)

    nit: int
    name: str
    proceeding: Proceeding
    opened: date | None
    """Date of the court order that admitted the case, when the list has it."""
    department: str | None
    city: str | None


class InsolvencyList(BaseModel):
    """Every company with an open case in one month."""

    model_config = ConfigDict(frozen=True)

    year: int
    month: int
    source: str
    cases: tuple[InsolvencyCase, ...]

    def find(self, nit: int) -> InsolvencyCase | None:
        """The open case of a company, or ``None``.

        ``None`` means it is not in this month's list. It may have had a case that closed.
        """
        return next((c for c in self.cases if c.nit == nit), None)


class Insolvency:
    """Monthly lists of insolvency proceedings from Supersociedades.

    >>> with Insolvency() as ins:
    ...     ins.latest().find(900123456)  # doctest: +SKIP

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
            headers={"User-Agent": user_agent()},
            timeout=timeout,
            verify=tls_context(),
            transport=transport,
            follow_redirects=True,
        )
        self._max_retries = max_retries
        self._lists: dict[tuple[int, int], InsolvencyList] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the HTTP connection pool."""
        self._client.close()

    def months(self) -> dict[tuple[int, int], str]:
        """Published lists as ``(year, month)`` to download address, newest first."""
        page = unescape(get(self._client, PAGE, max_retries=self._max_retries).text)
        found = {
            (int(year), _MONTHS.index(name.upper()) + 1): urljoin(PAGE, url)
            for url, year, name in _LINK.findall(page)
            if name.upper() in _MONTHS
        }
        if not found:
            raise SourceError("Supersociedades: no insolvency list found, the page changed")
        return dict(sorted(found.items(), reverse=True))

    def latest(self) -> InsolvencyList:
        """The newest list. Downloaded once per client."""
        if self._lists:
            return self._lists[max(self._lists)]
        (year, month), url = next(iter(self.months().items()))
        return self._load(year, month, url)

    def month(self, year: int, month: int) -> InsolvencyList:
        """The list of one month."""
        if (year, month) in self._lists:
            return self._lists[(year, month)]
        url = self.months().get((year, month))
        if url is None:
            raise SourceError(f"Supersociedades: no insolvency list for {year}-{month:02d}")
        return self._load(year, month, url)

    def _load(self, year: int, month: int, url: str) -> InsolvencyList:
        content = get(self._client, url, max_retries=self._max_retries).content
        found = InsolvencyList(year=year, month=month, source=url, cases=parse_cases(content))
        self._lists[(year, month)] = found
        return found


def parse_cases(xlsx: bytes) -> tuple[InsolvencyCase, ...]:
    """Read the companies out of a monthly list."""
    rows = _sheet(xlsx)
    header = next((i for i, row in enumerate(rows) if "NIT" in row.values()), None)
    if header is None:
        raise SourceError("Supersociedades: the insolvency list has no NIT column")
    column = {name.strip().upper(): letter for letter, name in rows[header].items()}
    missing = {"NIT", "NOMBRE", "PROCESO"} - column.keys()
    if missing:
        raise SourceError(f"Supersociedades: the insolvency list lost {sorted(missing)}")

    cases = []
    for row in rows[header + 1 :]:
        nit = row.get(column["NIT"], "").strip()
        proceeding = _proceeding(row.get(column["PROCESO"], ""))
        if not _COMPANY_NIT.fullmatch(nit) or proceeding is None:
            continue
        cases.append(
            InsolvencyCase(
                nit=int(nit),
                name=row.get(column["NOMBRE"], "").strip(),
                proceeding=proceeding,
                opened=_excel_date(row.get(column.get("FECHA AUTO ADMISION", ""), "")),
                department=row.get(column.get("DEPARTAMENTO", ""), "").strip() or None,
                city=row.get(column.get("CIUDAD", ""), "").strip() or None,
            )
        )
    if not cases:
        raise SourceError("Supersociedades: the insolvency list has no companies")
    return tuple(cases)


def _proceeding(text: str) -> Proceeding | None:
    word = text.upper()
    if "LIQUID" in word:
        return Proceeding.LIQUIDATION
    if "REORG" not in word:
        return None
    return Proceeding.AGREEMENT if "EJEC" in word else Proceeding.REORGANIZATION


def _excel_date(text: str) -> date | None:
    try:
        serial = float(text)
    except ValueError:
        return None
    # Between 2000 and 2100. Anything else is a typing mistake in the list.
    return date(1899, 12, 30) + timedelta(days=int(serial)) if 36_526 <= serial < 73_051 else None


def _sheet(xlsx: bytes) -> list[dict[str, str]]:
    """The first sheet as rows of ``{column letter: text}``. Enough for a plain table."""
    try:
        with zipfile.ZipFile(io.BytesIO(xlsx)) as book:
            shared = [
                "".join(t.text or "" for t in item.iter(f"{_NS}t"))
                for item in _xml(book, "xl/sharedStrings.xml").iter(f"{_NS}si")
            ]
            rows = []
            for row in _xml(book, "xl/worksheets/sheet1.xml").iter(f"{_NS}row"):
                cells = {}
                for cell in row.iter(f"{_NS}c"):
                    text = cell.findtext(f"{_NS}v")
                    if text is None:
                        text = "".join(t.text or "" for t in cell.iter(f"{_NS}t"))
                    elif cell.get("t") == "s":
                        text = shared[int(text)]
                    cells[re.sub(r"\d", "", cell.get("r", ""))] = text
                rows.append(cells)
            return rows
    except (zipfile.BadZipFile, KeyError, IndexError, ElementTree.ParseError) as exc:
        raise SourceError("Supersociedades: the insolvency list is not a readable xlsx") from exc


def _xml(book: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if book.getinfo(name).file_size > _MAX_XML:
        raise SourceError(f"Supersociedades: {name} is too big")
    return ElementTree.fromstring(book.read(name))
