# Socrata portals

`SocrataClient` works with any dataset on datos.gov.co, or any other Socrata portal.

```python
from sancocho import SocrataClient

with SocrataClient() as client:
    for row in client.iter_rows("pfdp-zks5", {"$where": "nit = 830010665"}):
        ...
```

::: sancocho.socrata
