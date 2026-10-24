import csv
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from join_budget.core import InputError, _summarize, audit


class JoinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.left = self.root / "left.csv"
        self.right = self.root / "right.csv"

    def write(self, path, rows, header=("id",), delimiter=","):
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file, delimiter=delimiter)
            writer.writerow(header)
            writer.writerows(rows)

    def run_audit(self, **kwargs):
        return audit(self.left, self.right, left_keys=["id"], **kwargs)

    def test_counts_and_gates(self):
        self.write(self.left, [["a"], ["a"], ["b"], ["c"], [""]])
        self.write(self.right, [["a"], ["a"], ["a"], ["b"], ["d"], [""]])
        report = self.run_audit(
            relationship="many-to-one", max_rows=8, max_growth="1.5", require_match="both"
        )
        self.assertEqual(report["output_rows"], {"inner": 7, "left": 9, "right": 9, "outer": 11})
        self.assertEqual(report["many_to_many_keys"], 1)
        self.assertEqual(report["largest_key_output_rows"], 6)
        self.assertEqual(report["unmatched_input_rows"], {"left": 2, "right": 2})
        self.assertEqual(
            report["failures"],
            [
                "right_keys_not_unique",
                "row_budget_exceeded",
                "growth_budget_exceeded",
                "left_unmatched_rows",
                "right_unmatched_rows",
            ],
        )

    def test_exact_text_and_composite_tuple(self):
        rows = [["001", "a,b"], ["1", "x"], [" 1", "x"], ["a,b", "c"], ["a", "b,c"]]
        self.write(self.left, rows, ("id", "part"))
        self.write(self.right, [["001", "a,b"], ["a", "b,c"]], ("other", "part"))
        report = audit(
            self.left, self.right, left_keys=["id", "part"], right_keys=["other", "part"]
        )
        self.assertEqual(report["output_rows"]["inner"], 2)
        self.assertEqual(report["output_rows"]["outer"], 5)

    def test_equal_null_components(self):
        self.write(self.left, [["", "x"], ["NULL", "x"], ["", "y"]], ("id", "p"))
        self.write(self.right, [["NULL", "x"]], ("id", "p"))
        report = audit(
            self.left,
            self.right,
            left_keys=["id", "p"],
            null_values=["", "NULL"],
            null_policy="equal",
        )
        self.assertEqual(report["output_rows"]["inner"], 2)
        self.assertEqual(report["inputs"]["left"]["duplicate_matchable_keys"], 1)

    def test_never_null_uniqueness_and_empty_inputs(self):
        self.write(self.left, [[""], [""]])
        self.write(self.right, [])
        report = self.run_audit(relationship="one-to-one", how="outer", max_rows=2)
        self.assertTrue(report["ok"])
        self.assertEqual(report["output_rows"], {"inner": 0, "left": 2, "right": 0, "outer": 2})
        self.write(self.left, [])
        self.assertEqual(self.run_audit()["output_rows"]["outer"], 0)

    def test_bom_delimiter_and_quoted_newline(self):
        self.left.write_text('\ufeffid;value\r\n"a\nb";1\r\n', encoding="utf-8", newline="")
        self.right.write_text('id;value\n"a\nb";2\n', encoding="utf-8", newline="")
        self.assertEqual(self.run_audit(delimiter=";")["output_rows"]["inner"], 1)

    def test_bad_csv_variants(self):
        self.write(self.right, [["a"]])
        for bad in (
            "",
            "id,id\na,b\n",
            "id,\na,b\n",
            "x\na\n",
            "id\na,b\n",
            'id\n"unfinished\n',
            "id\n\n",
        ):
            with self.subTest(bad=bad):
                self.left.write_text(bad, encoding="utf-8")
                with self.assertRaises(InputError):
                    self.run_audit()
        self.left.write_bytes(b"id\n\xff\n")
        with self.assertRaises(InputError):
            self.run_audit()

    def test_invalid_options(self):
        self.write(self.left, [["a"]])
        self.write(self.right, [["a"]])
        for option in (
            {"max_rows": -1},
            {"max_growth": "NaN"},
            {"max_growth": 0},
            {"delimiter": "::"},
            {"delimiter": '"'},
            {"field_size_limit": 0},
            {"relationship": "oops"},
            {"how": "cross"},
            {"null_policy": "maybe"},
            {"require_match": "neither"},
            {"right_keys": ["id", "id"]},
        ):
            with self.subTest(option=option), self.assertRaises(InputError):
                self.run_audit(**option)
        with self.assertRaises(InputError):
            audit(self.left, self.right, left_keys=["id", "id"])

    def test_scratch_cleanup_on_success_and_failure(self):
        scratch = self.root / "scratch"
        scratch.mkdir()
        self.write(self.left, [["abcdef"]])
        self.write(self.right, [["abcdef"]])
        self.run_audit(scratch_dir=scratch)
        self.assertEqual(list(scratch.iterdir()), [])
        previous = csv.field_size_limit()
        with self.assertRaises(InputError):
            self.run_audit(scratch_dir=scratch, field_size_limit=3)
        self.assertEqual(list(scratch.iterdir()), [])
        self.assertEqual(csv.field_size_limit(), previous)

    def test_arbitrary_precision_product(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.execute("CREATE TABLE counts(l INTEGER,r INTEGER)")
        n = 10**12
        conn.execute("INSERT INTO counts VALUES (?,?)", (n, n))
        report = _summarize(conn, {"rows": n}, {"rows": n})
        self.assertEqual(report["output_rows"]["inner"], n * n)

    def test_randomized_independent_join_oracle(self):
        rng = random.Random(82734)
        for case in range(150):
            left = [
                (rng.choice(["", "NULL", "a", "b", "001", "1"]), rng.choice(["x", "y"]))
                for _ in range(rng.randrange(18))
            ]
            right = [
                (rng.choice(["", "NULL", "a", "b", "001", "1"]), rng.choice(["x", "y"]))
                for _ in range(rng.randrange(18))
            ]
            policy = "equal" if case % 2 else "never"

            def matches(a, b, policy=policy):
                if policy == "never" and any(v in {"", "NULL"} for v in a + b):
                    return False
                # Independent pairwise comparison, without frequency counting.
                return all(
                    (x in {"", "NULL"} and y in {"", "NULL"}) or x == y
                    for x, y in zip(a, b, strict=True)
                )

            inner = sum(matches(a, b) for a in left for b in right)
            lu = sum(not any(matches(a, b) for b in right) for a in left)
            ru = sum(not any(matches(a, b) for a in left) for b in right)
            self.write(self.left, left, ("id", "p"))
            self.write(self.right, right, ("id", "p"))
            result = audit(
                self.left,
                self.right,
                left_keys=["id", "p"],
                null_values=["", "NULL"],
                null_policy=policy,
            )
            self.assertEqual(
                result["output_rows"],
                {"inner": inner, "left": inner + lu, "right": inner + ru, "outer": inner + lu + ru},
            )

    def test_cli_privacy_and_exit_codes(self):
        self.write(self.left, [["private-value"], ["private-value"]])
        self.write(self.right, [["private-value"], ["private-value"]])
        command = [
            sys.executable,
            "-m",
            "join_budget",
            str(self.left),
            str(self.right),
            "--left-key",
            "id",
            "--json",
        ]
        for args, expected in (([], 0), (["--max-rows", "1"], 1), (["--max-growth", "NaN"], 2)):
            result = subprocess.run(command + args, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, expected, result.stderr)
            self.assertNotIn("private-value", result.stdout + result.stderr)
            self.assertNotIn(str(self.root), result.stdout)
            self.assertIn("ok", json.loads(result.stdout))
        self.assertFalse(any(p.name.startswith("join-budget-") for p in self.root.iterdir()))

    def test_input_files_unmodified(self):
        self.write(self.left, [["a"]])
        self.write(self.right, [["a"]])
        before = [(p.read_bytes(), os.stat(p).st_mtime_ns) for p in (self.left, self.right)]
        self.run_audit()
        self.assertEqual(
            before, [(p.read_bytes(), os.stat(p).st_mtime_ns) for p in (self.left, self.right)]
        )


if __name__ == "__main__":
    unittest.main()
