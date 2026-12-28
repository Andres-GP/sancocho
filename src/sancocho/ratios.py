"""Financial ratios computed from filings, each with the numbers behind it."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from sancocho.supersociedades import FinancialLine, PeriodKind, Scope, concept_key

_LINES = {
    "assets": "Total de activos",
    "current_assets": "Activos corrientes totales",
    "liabilities": "Total pasivos",
    "current_liabilities": "Pasivos corrientes totales",
    "equity": "Patrimonio total",
    "revenue": "Ingresos de actividades ordinarias",
    "net_income": "Ganancia (pérdida)",
    "operating_income": "Ganancia (pérdida) por actividades de operación",
    "finance_costs": "Costos financieros",
}
_KEYS = {concept_key(label): name for name, label in _LINES.items()} | {
    # The labels of the 2017 filings.
    "activos": "assets",
    "activos corrientes": "current_assets",
    "pasivos corrientes": "current_liabilities",
    "pasivos": "liabilities",
    "patrimonio": "equity",
}

_RATIOS: dict[str, tuple[str, str]] = {
    "current_ratio": ("current_assets", "current_liabilities"),
    "debt_ratio": ("liabilities", "assets"),
    "net_margin": ("net_income", "revenue"),
    "operating_margin": ("operating_income", "revenue"),
    "return_on_equity": ("net_income", "equity"),
    "return_on_assets": ("net_income", "assets"),
    "interest_coverage": ("operating_income", "finance_costs"),
}


class YearRatios(BaseModel):
    """Ratios of one fiscal year, from one kind of statements."""

    model_config = ConfigDict(frozen=True)

    cutoff: date
    scope: Scope
    values: dict[str, Decimal]
    """Plain fractions: ``0.12`` is 12%. A ratio is missing when it cannot be computed."""
    inputs: dict[str, Decimal]
    """The reported lines, as filed: thousands of pesos."""
    currency: Literal["COP"] = "COP"
    unit: Literal["thousands"] = "thousands"
    """Unit of ``inputs``."""
    filings: tuple[str, ...]


def ratios(lines: Iterable[FinancialLine]) -> list[YearRatios]:
    """Compute the ratios of every year in ``lines``, oldest first.

    Pass balance and income lines together. Individual, separate and consolidated statements
    never mix: each scope gets its own row. Figures
    that cover less than a year are left out. A ratio needs a positive denominator, because
    dividing by negative equity gives a number that reads backwards.
    """
    groups: dict[tuple[date, Scope], dict[str, FinancialLine]] = {}
    for line in lines:
        name = _KEYS.get(concept_key(line.concept))
        if name is None or line.value is None or line.period_kind is not PeriodKind.CURRENT:
            continue
        if line.months not in (None, 12):
            continue
        group = groups.setdefault((line.cutoff, line.scope), {})
        # A corrected filing has a higher number and replaces the first one.
        if name not in group or line.filing_id > group[name].filing_id:
            group[name] = line

    out = []
    for (cutoff, scope), group in sorted(groups.items()):
        inputs = {name: line.value for name, line in group.items() if line.value is not None}
        values = {
            ratio: (inputs[top] / inputs[bottom]).quantize(Decimal("0.0001"))
            for ratio, (top, bottom) in _RATIOS.items()
            if top in inputs and inputs.get(bottom, Decimal(0)) > 0
        }
        filings = tuple(sorted({line.filing_id for line in group.values()}))
        out.append(
            YearRatios(cutoff=cutoff, scope=scope, values=values, inputs=inputs, filings=filings)
        )
    return out
