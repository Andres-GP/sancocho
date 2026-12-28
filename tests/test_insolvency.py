import io
import zipfile
from collections.abc import Iterator
from datetime import date
from typing import Any
from xml.sax.saxutils import escape

import httpx
import pytest
import respx

from sancocho import Insolvency, Proceeding, SourceError
from sancocho.insolvency import PAGE, parse_cases

HEADER = ["Nro", "NIT", "NOMBRE", "DEPARTAMENTO", "CIUDAD", "PROCESO", "FECHA AUTO ADMISION"]
SITE = "https://www.supersociedades.gov.co"


def xlsx(rows: list[list[Any]]) -> bytes:
    """A small workbook: text goes to the shared strings, except inline ``=text``."""
    shared: list[str] = []
    body = ""
    for n, cells in enumerate(rows, 1):
        body += "<row>"
        for letter, value in zip("ABCDEFGH", cells, strict=False):
            ref = f'r="{letter}{n}"'
            if value is None:
                body += f"<c {ref}/>"
            elif isinstance(value, str) and value.startswith("="):
                body += f'<c {ref} t="inlineStr"><is><t>{escape(value[1:])}</t></is></c>'
            elif isinstance(value, str):
                shared.append(value)
                body += f'<c {ref} t="s"><v>{len(shared) - 1}</v></c>'
            else:
                body += f"<c {ref}><v>{value}</v></c>"
        body += "</row>"
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    strings = "".join(f"<si><t>{escape(s)}</t></si>" for s in shared)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as book:
        book.writestr("xl/sharedStrings.xml", f"<sst {ns}>{strings}</sst>")
        book.writestr("xl/worksheets/sheet1.xml", f"<worksheet {ns}>{body}</worksheet>")
    return out.getvalue()


LIST = xlsx(
    [
        HEADER,
        [1, 900000001, "UNO S.A.S.", "ANTIOQUIA", "MEDELLÍN", "REORGANIZACIÓN EN TRAMITE", 45_000],
        [2, 900000002, "=DOS & CIA", None, None, "REORGANIZACIÓN EJECUCION", "sin fecha"],
        [3, 800000003, "TRES", " ", "CALI", "LIQUIDACIÓN JUDICIAL EN TRAMITE", 9],
        [4, 52000004, "UNA PERSONA", "META", "X", "REORGANIZACIÓN EN TRAMITE", 45_000],
        [5, 900000005, "CORRIDA", "META", "X", "COMERCIO", 45_000],
    ]
)


def link(year: int, month: str) -> str:
    return (
        f'<a href="/documents/1/Base-Soporte-Insolvencia-{year}-CORTE-{month}.xlsx/x?v=1&amp;t=2">'
    )


@pytest.fixture
def site() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=SITE, assert_all_called=False) as router:
        router.get("/web/procedimientos-de-insolvencia/informes").mock(
            return_value=httpx.Response(
                200, text=link(2025, "DICIEMBRE") + link(2026, "ENERO") + link(2026, "OTRO")
            )
        )
        router.get(url__regex=r".*/documents/.*").mock(
            return_value=httpx.Response(200, content=LIST)
        )
        yield router


@pytest.fixture
def ins(monkeypatch: pytest.MonkeyPatch) -> Iterator[Insolvency]:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with Insolvency(max_retries=0) as client:
        yield client


def test_reads_companies_and_never_people() -> None:
    cases = parse_cases(LIST)
    assert [(c.nit, c.name, c.proceeding) for c in cases] == [
        (900000001, "UNO S.A.S.", Proceeding.REORGANIZATION),
        (900000002, "DOS & CIA", Proceeding.AGREEMENT),
        (800000003, "TRES", Proceeding.LIQUIDATION),
    ]
    assert [c.opened for c in cases] == [date(2023, 3, 15), None, None]
    assert (cases[0].department, cases[1].department, cases[2].department) == (
        "ANTIOQUIA",
        None,
        None,
    )


def test_latest_list_is_downloaded_once(ins: Insolvency, site: respx.MockRouter) -> None:
    newest = ins.latest()
    assert (newest.year, newest.month) == (2026, 1)
    assert newest.source.endswith("?v=1&t=2")
    found = newest.find(900000002)
    assert found is not None
    assert found.name == "DOS & CIA"
    assert newest.find(1) is None
    assert ins.latest() is newest
    assert site.calls.call_count == 2


def test_one_month(ins: Insolvency, site: respx.MockRouter) -> None:
    december = ins.month(2025, 12)
    assert december.month == 12
    assert ins.month(2025, 12) is december
    with pytest.raises(SourceError, match="2020-01"):
        ins.month(2020, 1)


def test_page_without_lists(ins: Insolvency) -> None:
    with respx.mock:
        respx.get(PAGE).mock(return_value=httpx.Response(200, text="<html/>"))
        with pytest.raises(SourceError, match="page changed"):
            ins.latest()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"not a zip", "not a readable xlsx"),
        (xlsx([["a", "b"]]), "no NIT column"),
        (xlsx([["NIT", "OTRA"]]), "lost"),
        (xlsx([HEADER]), "no companies"),
    ],
)
def test_changed_files_fail_loudly(content: bytes, message: str) -> None:
    with pytest.raises(SourceError, match=message):
        parse_cases(content)


def test_huge_sheet_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sancocho.insolvency._MAX_XML", 10)
    with pytest.raises(SourceError, match="too big"):
        parse_cases(LIST)
