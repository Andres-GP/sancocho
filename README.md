<div align="center">

# 🍲 sancocho

**Colombian financial open data, all in one pot.**

Typed, tested Python clients for Colombia's public financial data.
Start with the audited financial statements of every company Supersociedades supervises, since 2015.

[![CI](https://github.com/Andres-GP/sancocho/actions/workflows/ci.yml/badge.svg)](https://github.com/Andres-GP/sancocho/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/sancocho)](https://pypi.org/project/sancocho/)
[![Python](https://img.shields.io/pypi/pyversions/sancocho)](https://pypi.org/project/sancocho/)
[![License: MIT](https://img.shields.io/badge/license-MIT-black)](LICENSE)

[Docs](https://andres-gp.github.io/sancocho) · [Report a bug](https://github.com/Andres-GP/sancocho/issues/new/choose) · [En español](#en-español)

</div>

## Why

Colombia publishes a lot of financial data, and almost none of it is easy to use.

- Company financial statements sit on datos.gov.co as **tens of millions of long-format rows**, with two date conventions, fourteen filing types and broken accents in the labels.
- Every analyst, student and journalist ends up writing the same fragile scraper.
- The only ready-made options are paid.

`sancocho` does that work once, tests it, and checks the real sources every week so you hear about format changes before your analysis breaks.

## Install

```bash
pip install sancocho            # or: uv add sancocho
pip install "sancocho[pandas]"  # adds DataFrame output
pip install "sancocho[mcp]"     # adds the MCP server for AI agents
```

## Quick start

```python
from sancocho import Supersociedades, latest

with Supersociedades() as ss:
    company = ss.profile(830010665)
    print(company.name, company.status, company.ciiu)

    balance = ss.statements(830010665, "balance", year=2018)
    assets = latest(balance, "Total de activos")
    print(assets.value, assets.cutoff)

    df = ss.frame(830010665, "income")  # pandas DataFrame
```

Every value comes back typed (`Decimal`, `date`, enums) and validated with Pydantic.

Need dollars? The official exchange rate (TRM) is in the pot too:

```python
from datetime import date
from sancocho import Trm

with Trm() as trm:
    trm.latest().value                # today's rate, COP per USD
    trm.on(date(2024, 12, 29)).value  # weekends and holidays included
    trm.average(2024)                 # day-weighted, for converting a whole income statement
```

## Use it from any AI agent (MCP)

`sancocho` ships an [MCP](https://modelcontextprotocol.io) server, so Claude, Cursor or any MCP client can look up Colombian companies directly.

```bash
pip install "sancocho[mcp]"
```

```json
{
  "mcpServers": {
    "sancocho": { "command": "sancocho-mcp" }
  }
}
```

| Tool | What it does |
|---|---|
| `company_profile` | Name, legal form, status, activity and location |
| `financial_statement` | Lines of the balance sheet, income statement or cash flow |
| `list_concepts` | Exact concept names a company reports, so the agent never guesses them |
| `latest_value` | Newest reported value of one concept, with its filing id for citation |
| `exchange_rate` | Official COP/USD rate for a day, a year average, or the latest |

Every tool is read-only, results are capped so they never flood the model's context, and the server tells the model to cite the filing behind each number.

## What's in the pot

| Source | Data | Status |
|---|---|---|
| **Supersociedades** via datos.gov.co | Balance sheet, income statement, cash flow and company profile, NIIF/IFRS, 2015 onwards | ✅ Available |
| **Any Socrata portal** | Generic `SocrataClient` with paging, retries and app tokens | ✅ Available |
| **TRM** (Superintendencia Financiera) via datos.gov.co | Daily COP/USD rate since 1991, year averages | ✅ Available |
| **Banco de la República** | Policy rate, IBR, TES curve | 🛠️ Next |
| **Superintendencia Financiera** | Issuer disclosures (*información relevante*) | 🗺️ Planned |

## Design choices

- **No guessing.** Older filings label periods as *Periodo Actual* / *Periodo Anterior*. The comparative date depends on the statement and on the filing type, so `sancocho` reports it as `PeriodKind.COMPARATIVE` with `period=None` instead of inventing a date.
- **Values as reported.** No silent unit conversions.
- **Privacy by default.** Company profiles leave out e-mails, phone numbers and addresses, even though the source includes them.
- **Fails loudly.** An unknown format raises `SourceError` with the offending value instead of returning wrong numbers.
- **Polite client.** Stable paging, exponential backoff on rate limits, and an optional [Socrata app token](https://dev.socrata.com/docs/app-tokens.html) through `SANCOCHO_SOCRATA_APP_TOKEN`.

## Quality

- `mypy --strict`, Ruff lint and format, 100% branch coverage, Python 3.11 to 3.14.
- A weekly CI job runs the test suite against the real APIs.
- Releases publish to PyPI through trusted publishing, so no API token is stored anywhere.

## Built on top of sancocho

- **[DueDiligente](https://github.com/Andres-GP/duediligente)**: ask whether a Colombian company is healthy, with every number cited to its filing.
- **[Trifecta](https://github.com/Andres-GP/trifecta)**: compare listed companies across Colombia, Chile and Peru.

## Contributing

Contributions are welcome, especially new data sources. Read [CONTRIBUTING.md](CONTRIBUTING.md) to get set up in two minutes.

## En español

`sancocho` junta los datos financieros públicos de Colombia en una sola librería de Python: estados financieros de las empresas vigiladas por Supersociedades (desde 2015), y pronto las series del Banco de la República y la información relevante de la Superintendencia Financiera. Todo tipado, probado y verificado cada semana contra las fuentes reales.

## License

[MIT](LICENSE). Data belongs to its publishers. Supersociedades data on datos.gov.co is published under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); cite *"Fuente: Portal de Datos Abiertos www.datos.gov.co"* when you reuse it.
