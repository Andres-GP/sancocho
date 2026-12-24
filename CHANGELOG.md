# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-24

### Added

- `Trm`: official COP/USD exchange rate, by day (weekends included), history and day-weighted year averages, plus an `exchange_rate` MCP tool.

- MCP server (`sancocho-mcp`) with read-only tools for company profiles, statements, concept names and latest values.
- `SocrataClient`: typed client for Socrata portals with stable paging, retries and app tokens.
- `Supersociedades`: financial statements (balance, income, cash flow) and company profiles from NIIF filings since 2015.
- Accent-insensitive concept matching that survives the broken characters in the source.
- Weekly live check against datos.gov.co.
