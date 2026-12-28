from decimal import Decimal

import httpx
import respx

from sancocho import Scope, Statement, Supersociedades, ratios

from .conftest import row


def test_ratios_by_year_and_scope(ss: Supersociedades, mock_api: respx.MockRouter) -> None:
    separate = "20 NIIF Plenas - Separados"
    first = row("Total pasivos", "999", period="Periodo Actual")
    corrected = row("Total pasivos", "60", period="Periodo Actual")
    corrected["numero_radicado"] = "2019-99-000001"
    late = row("Total pasivos", "777", period="Periodo Actual")
    late["numero_radicado"] = "2018-00-000001"
    mock_api.get(f"/resource/{Statement.BALANCE.value}.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                row("Total de activos", "100", period="Periodo Actual"),
                row("Total de activos", "80", period="Periodo Anterior"),
                first,
                corrected,
                late,
                row("Patrimonio total", "-5", period="Periodo Actual"),
                row("Activos corrientes totales", "", period="Periodo Actual"),
                row("Otra cosa", "1", period="Periodo Actual"),
                row("Total de activos", "50", period="Periodo Actual", entry=separate),
            ],
        )
    )
    mock_api.get(f"/resource/{Statement.INCOME.value}.json").mock(
        return_value=httpx.Response(
            200,
            json=[
                row("Ganancia (p\ufffdrdida)", "12", period="2018"),
                # Half a year must not pass as a year.
                row("Ingresos de actividades ordinarias", "40", period="2018-S2"),
            ],
        )
    )
    lines = [*ss.statements(1, "balance"), *ss.statements(1, "income")]
    individual, sep = ratios(lines)
    assert individual.scope is Scope.INDIVIDUAL
    assert individual.values == {
        "debt_ratio": Decimal("0.6000"),
        "return_on_assets": Decimal("0.1200"),
    }
    assert individual.inputs["liabilities"] == 60
    assert "2019-99-000001" in individual.filings
    assert sep.scope is Scope.SEPARATE
    assert sep.values == {}
