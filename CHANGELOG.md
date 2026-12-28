# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2026-12-27

### Added

- `Supersociedades.search` and the MCP tool `search_companies`: every company that matches a name, with NIT, legal form, status and city. It never picks one. Works with old names, missing accents and the letters the source has broken.
- `Supersociedades.filings`: which years and scopes a company filed.
- `currency` and `unit` on every `FinancialLine` and `YearRatios`. The source publishes thousands of COP.
- MCP answers say why there are no figures: `company_not_found`, `no_filing_for_year`, `no_lines` or `concept_not_found`, with the years that do have filings.
- Every financial MCP answer has the company name, currency, unit and scopes.

### Changed

- The MCP tools `company_profile`, `latest_value`, `list_concepts` and `company_ratios` now return an object with a `status`, instead of a bare list or null.
- `latest_value` returns one value per scope. Before, it could take the separate or the consolidated one without saying so.

## [0.2.0] - 2026-12-27

### Added

- `BanRep`: interest rates (policy, IBR, DTF, TES), inflation, UVR, COLCAP and any other series of Banco de la República, by name or id, with a searchable catalogue and `adjust` to bring pesos from one month to another.
- `Insolvency`: companies with an open insolvency case, from the monthly lists of Supersociedades. People in the list are dropped while reading.
- `ratios`: liquidity, debt, margins, returns and interest coverage per year and scope, with the reported lines and filings behind each one.
- MCP tools `company_ratios`, `insolvency_status`, `economic_series` and `find_series`.
- `FinancialLine.months`: how many months a figure covers, when the source states it.

### Changed

- `parse_period` also returns the months covered, and labels it cannot read become `PeriodKind.UNKNOWN` instead of an error. One bad row no longer hides a whole company.

### Fixed

- Income statements and cash flows filed for 2015 to 2017 raised `SourceError`, because the source labels those periods as `2016`, `2016-S2`, `2016-Q4` and other ways. All of them are read now.

## [0.1.0] - 2026-12-24

### Added

- `Trm`: official COP/USD exchange rate, by day (weekends included), history and day-weighted year averages, plus an `exchange_rate` MCP tool.

- MCP server (`sancocho-mcp`) with read-only tools for company profiles, statements, concept names and latest values.
- `SocrataClient`: typed client for Socrata portals with stable paging, retries and app tokens.
- `Supersociedades`: financial statements (balance, income, cash flow) and company profiles from NIIF filings since 2015.
- Accent-insensitive concept matching that survives the broken characters in the source.
- Weekly live check against datos.gov.co.
