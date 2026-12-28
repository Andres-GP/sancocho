"""Colombian financial open data in one pot.

Typed, tested clients for Colombia's public financial data sources.

>>> from sancocho import Supersociedades
>>> ss = Supersociedades()
>>> lines = ss.statements(nit=830010665, statement="balance", year=2018)
"""

from importlib.metadata import PackageNotFoundError, version

from sancocho.banrep import BanRep, Observation, Rate, Series, Topic
from sancocho.errors import SancochoError, SourceError
from sancocho.insolvency import Insolvency, InsolvencyCase, InsolvencyList, Proceeding
from sancocho.ratios import YearRatios, ratios
from sancocho.socrata import SocrataClient
from sancocho.supersociedades import (
    CompanyMatch,
    CompanyProfile,
    Filing,
    FinancialLine,
    Framework,
    PeriodKind,
    Scope,
    Statement,
    Supersociedades,
    latest,
)
from sancocho.trm import ExchangeRate, Trm

try:
    __version__ = version("sancocho")
except PackageNotFoundError:  # pragma: no cover - only when running from a raw checkout
    __version__ = "0.0.0"

__all__ = [
    "BanRep",
    "CompanyMatch",
    "CompanyProfile",
    "ExchangeRate",
    "Filing",
    "FinancialLine",
    "Framework",
    "Insolvency",
    "InsolvencyCase",
    "InsolvencyList",
    "Observation",
    "PeriodKind",
    "Proceeding",
    "Rate",
    "SancochoError",
    "Scope",
    "Series",
    "SocrataClient",
    "SourceError",
    "Statement",
    "Supersociedades",
    "Topic",
    "Trm",
    "YearRatios",
    "__version__",
    "latest",
    "ratios",
]
