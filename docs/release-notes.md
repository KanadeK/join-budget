# v0.1.0

Initial usable release: exact inner/left/right/outer output counts from two CSVs, composite
keys, explicit null policies, relationship and match coverage gates, row and decimal growth
budgets, aggregate JSON and an installable CLI. No runtime third-party dependencies.

Validation: 12 unittest methods including 150 seeded brute-force oracle cases; malformed CSV,
UTF-8/BOM, quoted newlines, cleanup, privacy, CLI exit codes and large-product arithmetic.
Fresh wheel install in a separate environment passed tests, pip check and both README flows.
A generated 100,000-row-per-side fixture produced the independently expected 10,000,000
inner rows. Ruff lint/format and sdist/wheel builds passed on Windows with Python 3.13.
The release is created only after the repository CI matrix succeeds.

Limits: fixed UTF-8 CSV extracts and exact text equality only; scratch files contain key text;
no actual joins, SQL expression parsing or prediction of another tool's memory use. See README.
