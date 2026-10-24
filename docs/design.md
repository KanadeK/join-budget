# Design and acceptance

Users: analysts checking CSV exports before equality joins. MVP: scan two files, count
each composite key on disk, sum frequency products, evaluate declared policy, return
an aggregate JSON report and a script-friendly exit code.

The counts table holds one JSON-encoded tuple per distinct matchable key, plus left and
right frequencies. Every value is bound as a parameter. JSON arrays avoid delimiter
collisions; no key-derived SQL is executed. Products and accumulated output counts are
computed in Python to avoid SQLite integer aggregation overflow. The input rows stay on disk.

For shared key k, inner contribution is L(k)*R(k). A left join adds each unmatched left
row once; right and outer follow symmetrically. Empty keys either never match or map
to JSON null components. Uniqueness gates include unmatched matchable keys too.

Acceptance is enforced by hand-counted fixtures, randomized brute-force oracle comparisons,
CLI exit-code tests, strict CSV failures, BOM/composite/quoted-newline cases, null policies,
large-product arithmetic and scratch cleanup checks. Performance is reported only when
measured, without claims against pandas, xsv, DuckDB or qsv.

The closest public SQL-review helper also audits joins; our difference is a packaged
disk-backed workflow with budgets, not the invention of frequency-product counting.
No code is imported from it. SQLite limits, disk capacity and field-size limits still apply.
