import argparse
import json
import sqlite3
import sys
from decimal import InvalidOperation

from . import __version__
from .core import audit


def main(argv=None):
    parser = argparse.ArgumentParser(description="Count equality-join outputs before merging CSVs.")
    parser.add_argument("left")
    parser.add_argument("right")
    parser.add_argument("--left-key", action="append", required=True, dest="left_keys")
    parser.add_argument("--right-key", action="append", dest="right_keys")
    parser.add_argument("--delimiter", default=",")
    parser.add_argument("--null-value", action="append", default=[])
    parser.add_argument("--null-policy", choices=["never", "equal"], default="never")
    parser.add_argument(
        "--relationship",
        choices=["one-to-one", "one-to-many", "many-to-one", "many-to-many"],
        default="many-to-many",
    )
    parser.add_argument("--how", choices=["inner", "left", "right", "outer"], default="left")
    parser.add_argument("--max-rows", type=int)
    parser.add_argument("--max-growth")
    parser.add_argument("--require-match", choices=["left", "right", "both"])
    parser.add_argument("--scratch-dir")
    parser.add_argument("--field-size-limit", type=int, default=1048576)
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--version", action="version", version=__version__)
    args = vars(parser.parse_args(argv))
    as_json = args.pop("as_json")
    args["null_values"] = ["", *args.pop("null_value")]
    try:
        report = audit(**args)
    except (OSError, ValueError, InvalidOperation, OverflowError, sqlite3.Error):
        # CSV/SQLite exceptions may contain data or key values. Do not echo them.
        report = {"schema_version": 1, "ok": False, "error": "invalid_input_or_storage"}
        if as_json:
            print(json.dumps(report, sort_keys=True))
        else:
            print(
                "Invalid input or scratch storage. Check paths, CSV structure and options.",
                file=sys.stderr,
            )
        return 2
    if as_json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        print("Output rows: " + ", ".join(f"{k}={v}" for k, v in report["output_rows"].items()))
        print("Unmatched input rows: " + str(report["unmatched_input_rows"]))
        print("PASS" if report["ok"] else "FAIL: " + ", ".join(report["failures"]))
    return 0 if report["ok"] else 1
