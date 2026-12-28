# sancocho

**Colombian financial open data, all in one pot.**

```bash
pip install "sancocho[pandas]"
```

```python
from sancocho import Supersociedades, latest

with Supersociedades() as ss:
    balance = ss.statements(830010665, "balance", year=2018)
    print(latest(balance, "Total de activos").value)
```

- [Supersociedades](supersociedades.md): financial statements of Colombian companies since 2015.
- [Insolvency](insolvency.md): companies in reorganization or liquidation, month by month.
- [Ratios](ratios.md): liquidity, debt and returns with their sources.
- [Banco de la República](banrep.md): interest rates, inflation, UVR and more.
- [Socrata portals](socrata.md): the generic client underneath, usable with any dataset on datos.gov.co.
