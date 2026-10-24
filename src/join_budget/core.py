"""Exact equality-join counts; payload rows are never materialized."""

import csv
import json
import sqlite3
import tempfile
from decimal import MAX_EMAX, MIN_EMIN, Decimal, localcontext
from pathlib import Path


class InputError(ValueError):
    """An input cannot be interpreted using the requested CSV semantics."""


def _ingest(conn, path, keys, side, delimiter, nulls, null_policy):
    rows = null_rows = 0
    column = "l" if side == "left" else "r"
    sql = (
        f"INSERT INTO counts(k,{column}) VALUES (?,1) "
        f"ON CONFLICT(k) DO UPDATE SET {column}={column}+1"
    )
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter=delimiter, strict=True)
            header = next(reader, None)
            if not header or any(not h.strip() for h in header):
                raise InputError(f"{side}: missing or blank header")
            if len(header) != len(set(header)):
                raise InputError(f"{side}: duplicate header")
            if any(k not in header for k in keys):
                raise InputError(f"{side}: requested key column is absent")
            positions = [header.index(k) for k in keys]
            for row in reader:
                rows += 1
                if len(row) != len(header):
                    raise InputError(f"{side}: record {rows + 1} has the wrong field count")
                values = [row[pos] for pos in positions]
                is_null = any(value in nulls for value in values)
                null_rows += is_null
                if is_null and null_policy == "never":
                    continue
                # Array encoding prevents delimiter/sentinel collisions in composite keys.
                # In equal mode all configured null tokens share one JSON null value.
                encoded = json.dumps([None if v in nulls else v for v in values], ensure_ascii=True)
                conn.execute(sql, (encoded,))
    except (csv.Error, UnicodeError) as exc:
        raise InputError(f"{side}: invalid CSV or UTF-8 near record {rows + 1}") from exc
    distinct, duplicates, maximum = conn.execute(
        f"SELECT count(*), coalesce(sum({column}>1),0), coalesce(max({column}),0) "
        f"FROM counts WHERE {column}>0"
    ).fetchone()
    return {
        "rows": rows,
        "null_key_rows": null_rows,
        "distinct_matchable_keys": distinct,
        "duplicate_matchable_keys": duplicates,
        "max_multiplicity": maximum,
    }


def _summarize(conn, left, right):
    inner = matched_left = matched_right = many_to_many = max_product = 0
    for lcount, rcount in conn.execute("SELECT l,r FROM counts WHERE l>0 AND r>0"):
        product = lcount * rcount  # Python integers: do not overflow SQL SUM(l*r).
        inner += product
        matched_left += lcount
        matched_right += rcount
        many_to_many += lcount > 1 and rcount > 1
        max_product = max(max_product, product)
    orphan_left = left["rows"] - matched_left
    orphan_right = right["rows"] - matched_right
    return {
        "output_rows": {
            "inner": inner,
            "left": inner + orphan_left,
            "right": inner + orphan_right,
            "outer": inner + orphan_left + orphan_right,
        },
        "matched_input_rows": {"left": matched_left, "right": matched_right},
        "unmatched_input_rows": {"left": orphan_left, "right": orphan_right},
        "many_to_many_keys": many_to_many,
        "largest_key_output_rows": max_product,
    }


def audit(
    left,
    right,
    *,
    left_keys,
    right_keys=None,
    delimiter=",",
    null_values=("",),
    null_policy="never",
    relationship="many-to-many",
    how="left",
    max_rows=None,
    max_growth=None,
    require_match=None,
    scratch_dir=None,
    field_size_limit=1048576,
):
    """Audit fixed UTF-8 CSV extracts. Raise on invalid input; report failed budgets.

    Equality is exact text (no trimming or numeric conversion). Temporary disk space
    is proportional to unique keys. Inputs must remain unchanged during the scan.
    The csv field limit is process-global; concurrent API calls are unsupported.
    """
    left_keys = list(left_keys)
    right_keys = list(right_keys) if right_keys is not None else left_keys.copy()
    if not left_keys or len(left_keys) != len(right_keys):
        raise InputError("provide equally sized, nonempty key lists")
    if len(set(left_keys)) != len(left_keys) or len(set(right_keys)) != len(right_keys):
        raise InputError("key columns must not be repeated")
    if len(delimiter) != 1 or delimiter in '\r\n"\0':
        raise InputError("delimiter must be a single non-quote, non-newline character")
    if null_policy not in {"never", "equal"}:
        raise InputError("unknown null policy")
    if relationship not in {"one-to-one", "one-to-many", "many-to-one", "many-to-many"}:
        raise InputError("unknown relationship")
    if how not in {"inner", "left", "right", "outer"}:
        raise InputError("unknown join type")
    if require_match not in {None, "left", "right", "both"}:
        raise InputError("unknown coverage policy")
    if field_size_limit < 1 or (max_rows is not None and max_rows < 0):
        raise InputError("field size must be positive; row budget must be nonnegative")
    growth = Decimal(str(max_growth)) if max_growth is not None else None
    if growth is not None and (not growth.is_finite() or growth <= 0):
        raise InputError("growth budget must be finite and positive")
    nulls = set(null_values)
    old_limit = csv.field_size_limit(field_size_limit)
    try:
        with tempfile.TemporaryDirectory(prefix="join-budget-", dir=scratch_dir) as temporary:
            conn = sqlite3.connect(Path(temporary) / "counts.sqlite3")
            try:
                conn.execute("PRAGMA cache_size=-8192")
                conn.execute(
                    "CREATE TABLE counts(k TEXT PRIMARY KEY, l INTEGER NOT NULL DEFAULT 0, "
                    "r INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID"
                )
                lstat = _ingest(conn, left, left_keys, "left", delimiter, nulls, null_policy)
                rstat = _ingest(conn, right, right_keys, "right", delimiter, nulls, null_policy)
                summary = _summarize(conn, lstat, rstat)
            finally:
                conn.close()
    finally:
        csv.field_size_limit(old_limit)
    failures = []
    if relationship in {"one-to-one", "one-to-many"} and lstat["duplicate_matchable_keys"]:
        failures.append("left_keys_not_unique")
    if relationship in {"one-to-one", "many-to-one"} and rstat["duplicate_matchable_keys"]:
        failures.append("right_keys_not_unique")
    selected = summary["output_rows"][how]
    if max_rows is not None and selected > max_rows:
        failures.append("row_budget_exceeded")
    # Denominator is max(left input rows, 1), including for right/outer joins.
    if growth is not None:
        denominator = max(lstat["rows"], 1)
        with localcontext() as context:
            context.prec = max(28, len(growth.as_tuple().digits) + len(str(denominator)) + 1)
            context.Emax, context.Emin = MAX_EMAX, MIN_EMIN
            if Decimal(selected) > growth * denominator:
                failures.append("growth_budget_exceeded")
    for side in ("left", "right"):
        if require_match in {side, "both"} and summary["unmatched_input_rows"][side]:
            failures.append(f"{side}_unmatched_rows")
    return {
        "schema_version": 1,
        "ok": not failures,
        "inputs": {"left": lstat, "right": rstat},
        **summary,
        "policy": {
            "how": how,
            "relationship": relationship,
            "null_policy": null_policy,
            "max_rows": max_rows,
            "max_growth": str(growth) if growth is not None else None,
            "require_match": require_match,
        },
        "selected_output_rows": selected,
        "growth_denominator": max(lstat["rows"], 1),
        "failures": failures,
    }
