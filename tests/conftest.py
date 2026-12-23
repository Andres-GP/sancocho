from collections.abc import Iterator

import pytest
import respx

from sancocho import SocrataClient, Supersociedades

BASE = "https://www.datos.gov.co"


def row(
    concept: str,
    value: str,
    *,
    period: str = "2018-dic-31",
    cutoff: str = "2018-12-31",
    entry: str = "40 NIIF Pymes - Individuales",
    nit: str = "830010665",
) -> dict[str, str]:
    return {
        "codigo_instancia": "18275",
        "nit": nit,
        "numero_radicado": f"{cutoff[:4]}-01-072472",
        "id_punto_entrada": "227",
        "punto_entrada": entry,
        "id_taxonomia": "223",
        "taxonomia": "01- Estados Financieros de Fin de Ejercicio",
        "fecha_corte": f"{cutoff}T00:00:00.000",
        "concepto": concept,
        "periodo": period,
        "valor": value,
    }


@pytest.fixture
def mock_api() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[SocrataClient]:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with SocrataClient(page_size=2, max_retries=2) as c:
        yield c


@pytest.fixture
def ss(monkeypatch: pytest.MonkeyPatch) -> Iterator[Supersociedades]:
    monkeypatch.setattr("time.sleep", lambda _s: None)
    with Supersociedades(SocrataClient(page_size=1_000, max_retries=1)) as s:
        yield s
