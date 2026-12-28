# Supersociedades

Financial statements filed under NIIF (IFRS) by every company Supersociedades supervises, from 2015 onwards.

!!! note "Periods"
    Each filing carries the reported period and a comparative one. Newer filings state the date
    (`2018-dic-31`). Older ones only say *Periodo Actual* or *Periodo Anterior*: the current period
    ends at the filing's `cutoff`, and the comparative date is left as `None` on purpose.

!!! note "Units"
    Values are returned exactly as reported, with no unit conversion: thousands of Colombian
    pesos. A few companies filed in plain pesos by mistake, and the source does not flag them.

!!! note "No lines?"
    `statements` returns an empty list both when the company did not file and when it is not in
    Supersociedades. `filings` tells the two apart. Listed companies mostly report to the
    Superintendencia Financiera, so they may be missing.

::: sancocho.supersociedades
