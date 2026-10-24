# join-budget

Count the exact rows a CSV equality join would produce **before** building the joined dataset.
Catch duplicated lookup keys, unmatched records and output explosions in a local command or CI gate.
Python 3.11+, no runtime dependencies, no network or telemetry.

## Install and try

```sh
git clone https://github.com/KanadeK/join-budget.git
cd join-budget
python -m venv .venv
# POSIX:
.venv/bin/python -m pip install .
.venv/bin/join-budget examples/orders.csv examples/customers.csv --left-key customer_id --left-key region --right-key id --right-key region --relationship many-to-one --require-match left --max-rows 4
```

Windows PowerShell: use `.venv\Scripts\python.exe -m pip install .` and
`.venv\Scripts\join-budget.exe` with the same arguments. With an activated environment,
`python -m join_budget` is equivalent to `join-budget`.

Expected: `inner=4, left=4, right=4, outer=4`, zero unmatched rows, `PASS`, exit `0`.
Replace `customers.csv` with `examples/duplicate-customers.csv`: the left join would
produce **6** rows, and the relationship/row budget fails with exit `1`.
All examples are synthetic.

## Why another CSV tool?

[pandas validate](https://pandas.pydata.org/docs/user_guide/merging.html#merge-key-uniqueness)
already checks uniqueness. [csvkit](https://github.com/wireservice/csvkit),
[xsv](https://github.com/BurntSushi/xsv), and SQL can perform the join or grouped counts.
Use those when you need the joined data. join-budget focuses on a standalone preflight:
disk-backed key counts, exact counts for four join types, explicit null semantics,
composite keys, coverage gates and output budgets. It does not materialize payload rows.
See [design and acceptance](docs/design.md) for scope and alternatives.

## Options

Repeat `--left-key` for composite keys and `--right-key` for corresponding names.
If right keys are omitted, left names are used on both sides.

| Option | Meaning |
|---|---|
| `--relationship` | `one-to-one`, `one-to-many`, `many-to-one`, `many-to-many` (default: no uniqueness gate) |
| `--how` | `inner`, `left` (default), `right`, `outer`; selects the budgeted output count |
| `--max-rows N` | Nonnegative maximum selected output rows |
| `--max-growth X` | Positive finite decimal ratio, output / max(left input rows, 1) |
| `--require-match left/right/both` | Fail if any input rows on the selected side lack a match |
| `--null-policy never/equal` | Default `never`: keys containing any null token do not match |
| `--null-value TOKEN` | Add an exact null token; the empty string is always a null token |
| `--delimiter CHAR` | One character, default comma; quote/newline/NUL rejected |
| `--field-size-limit N` | Maximum characters per field; default 1 MiB |
| `--scratch-dir DIR` | Existing directory for temporary SQLite key counts |
| `--json` | Versioned aggregate report on stdout, including failures |

Exit codes: `0` gates pass, `1` a gate fails, `2` invalid input/options or storage failure.
An ungated run reports counts; many-to-many relationships are allowed unless a budget is supplied.
For CI, set explicit relationship and/or budgets.

```sh
join-budget left.csv right.csv --left-key id --how outer --max-rows 1000000 --max-growth 2.5 --json
```

## Equality, privacy and limits

Inputs must be stable UTF-8 CSV files (optional BOM) with a nonempty, unique header
and equal field counts per record. Quoted newlines are supported; blank records fail.
Keys compare as exact text: `001` differs from `1`; whitespace and case are preserved.
No type inference, collation, trimming, regex joins or approximate matching is performed.
In `equal` mode configured null tokens become the same null component; other composite
components still participate. In `never` mode null rows are excluded from uniqueness checks.

Reports contain aggregate counts and policy only: no raw keys, row payloads, input paths
or header names. The SQLite scratch database **does contain key text** and uses disk
proportional to unique key bytes, with a small SQLite page cache. It is removed on normal
success/error exit; force kill/power failure may leave it behind. Use a private encrypted
scratch volume for sensitive keys. Cleanup is not secure erasure. Processing is single-threaded;
the Python API temporarily changes csv's process-global field limit.

Counts apply to the supplied extracts and documented semantics only. They do not prove
metric correctness or full-source cardinality and do not predict RAM usage of another engine.
Empty inputs with a header are valid. Arithmetic uses Python integers for join products.

## Test, uninstall and clean up

See [CONTRIBUTING.md](CONTRIBUTING.md) for test, lint and build commands.
`python -m pip uninstall join-budget` removes an installed package; deleting the dedicated
`.venv` removes the isolated install. The tool never modifies input files. After an interrupted
run, remove only its `join-budget-*` scratch directory after verifying no process is using it.

MIT. [Security reporting](SECURITY.md) · [Third-party licenses](THIRD_PARTY.md).

## 中文说明

在真正合并两个 CSV 之前，计算内连接、左连接、右连接和全外连接的准确输出行数。
可检查复合键唯一性、未匹配记录和最大行数/增长倍数，适合阻止重复维表键导致的数据膨胀。
安装和示例见上文；默认空键不匹配，所有键按原始文本比较，保留前导零、空格和大小写。
退出码 0 表示通过，1 表示超出约束，2 表示输入或存储错误。临时 SQLite 文件含键值，
请为敏感数据指定安全的 `--scratch-dir`；报告只输出汇总数字。当前版本不执行实际合并。
