<div align="center">

# 🍲 sancocho

**Colombian financial open data, all in one pot.**

Typed, tested Python clients for Colombia's public financial data.
Company financial statements since 2015, insolvency cases, interest rates, inflation and the exchange rate.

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
    for match in ss.search("Bavaria"):  # every candidate, never a silent pick
        print(match.nit, match.name, match.legal_form, match.city)

    company = ss.profile(830010665)
    print(company.name, company.status, company.ciiu)

    balance = ss.statements(830010665, "balance", year=2018)
    assets = latest(balance, "Total de activos")
    print(assets.value, assets.unit, assets.currency, assets.cutoff)  # thousands of COP

    df = ss.frame(830010665, "income")  # pandas DataFrame
```

Every value comes back typed (`Decimal`, `date`, enums) and validated with Pydantic.

Ratios come with the lines and filings behind them, and half-year figures never pass as yearly ones:

```python
from sancocho import ratios

with Supersociedades() as ss:
    lines = ss.statements(860005224, "balance") + ss.statements(860005224, "income")
    for year in ratios(lines):
        print(year.cutoff, year.scope, year.values.get("debt_ratio"), year.filings)
```

Is a client or a supplier insolvent? The monthly list, companies only:

```python
from sancocho import Insolvency

with Insolvency() as ins:
    case = ins.latest().find(900123456)  # None, or the stage and the date it opened
```

Interest rates and inflation, from the central bank:

```python
from datetime import date
from sancocho import BanRep, Rate

with BanRep() as br:
    br.series(Rate.POLICY).latest.value  # policy rate today
    br.series(Rate.IBR_3M).on(date(2024, 6, 30)).value  # the rate in force that day
    br.series(Rate.TES_10Y).between(date(2024, 1, 1), date(2024, 12, 31))
    br.adjust(1_000_000, date(2020, 1, 1), date(2025, 1, 1))  # pesos of 2020 in pesos of 2025
    br.search("vivienda")  # any other series in the catalogue
```

Need dollars? The official exchange rate (TRM) is in the pot too:

```python
from datetime import date
from sancocho import Trm

with Trm() as trm:
    trm.latest().value  # today's rate, COP per USD
    trm.on(date(2024, 12, 29)).value  # weekends and holidays included
    trm.average(2024)  # day-weighted, for converting a whole income statement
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
| `search_companies` | Every company that matches a name, with its NIT, so the agent never picks the wrong one |
| `company_profile` | Name, legal form, status, activity and location |
| `financial_statement` | Lines of the balance sheet, income statement or cash flow |
| `list_concepts` | Exact concept names a company reports, so the agent never guesses them |
| `latest_value` | Newest value of one concept, one per scope, with its filing id for citation |
| `company_ratios` | Liquidity, debt, margins and returns per year, with the filings behind them |
| `insolvency_status` | Whether a company has an open insolvency case, and which month the list is from |
| `economic_series` | Policy rate, IBR, DTF, TES, inflation, UVR and any other central bank series |
| `find_series` | Search the central bank's catalogue |
| `exchange_rate` | Official COP/USD rate for a day, a year average, or the latest |

Financial tools only take a NIT. Their answers carry the company name, currency, unit, period and scope (individual, separate or consolidated), and tell "did not file for that year" apart from "company not found".

Every tool is read-only, results are capped so they never flood the model's context, and the server tells the model to cite the filing behind each number.

## What's in the pot

| Source | Data | Status |
|---|---|---|
| **Supersociedades** via datos.gov.co | Balance sheet, income statement, cash flow and company profile, NIIF/IFRS, 2015 onwards | ✅ Available |
| **Any Socrata portal** | Generic `SocrataClient` with paging, retries and app tokens | ✅ Available |
| **TRM** (Superintendencia Financiera) via datos.gov.co | Daily COP/USD rate since 1991, year averages | ✅ Available |
| **Supersociedades** insolvency lists | Companies in reorganization or liquidation, monthly | ✅ Available |
| **Banco de la República** | Policy rate, IBR, DTF, TES, inflation, UVR, COLCAP and the rest of SUAMECA | ✅ Available |
| **Superintendencia Financiera** | Issuer disclosures (*información relevante*) | 🗺️ Planned |

## Design choices

- **No guessing.** Older filings label periods as *Periodo Actual* / *Periodo Anterior*. The comparative date depends on the statement and on the filing type, so `sancocho` reports it as `PeriodKind.COMPARATIVE` with `period=None` instead of inventing a date.
- **Values as reported.** No silent unit conversions. Amounts are thousands of COP, and every line says so. A few companies filed in plain pesos by mistake, and the source does not flag them.
- **Names are not ids.** Searching returns candidates with their NIT. Only the NIT reads figures.
- **Privacy by default.** Company profiles leave out e-mails, phone numbers and addresses, even though the source includes them.
- **No people.** The insolvency list also names individuals. They are dropped while reading.
- **TLS stays on.** Two of the sources forget to send an intermediate certificate. The library ships those two public certificates instead of turning verification off.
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

`sancocho` junta los datos financieros públicos de Colombia en una sola librería de Python: estados financieros de las empresas vigiladas por Supersociedades (desde 2015), los procesos de insolvencia de cada mes, las tasas de interés y la inflación del Banco de la República, y la TRM. Todo tipado, probado y verificado cada semana contra las fuentes reales.

## License

[MIT](LICENSE). Data belongs to its publishers. Supersociedades data on datos.gov.co is published under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/); cite *"Fuente: Portal de Datos Abiertos www.datos.gov.co"* when you reuse it.
