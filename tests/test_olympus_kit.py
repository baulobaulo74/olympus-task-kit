"""Unit tests for olympus_kit.

    python -m unittest discover -s tests -t .
"""

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from olympus_kit import __version__
from olympus_kit.length import DEFAULT_MIN_TOKENS, load_trajectory, measure_trajectory
from olympus_kit.packaging import collect_files, package_bundle
from olympus_kit.validate import ERROR, has_errors, validate_bundle

GOOD_INSTRUCTION = (
    "The nightly report script in /workspace/report builds the totals from the CSV but ignores "
    "the region column. Add a per-region total to the output without changing the existing "
    "overall total line, and keep the command line interface identical. Run the tests when you "
    "are done and leave the working tree clean."
)

GOOD_TEST = """\
import json
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[1]


def test_metadata_is_complete():
    meta = json.loads((BUNDLE / "task.json").read_text(encoding="utf-8"))
    assert meta["task_id"]
    assert meta["difficulty"] == "hard"
"""


def write_bundle(root, metadata=None, drop=(), instruction=GOOD_INSTRUCTION, tests=GOOD_TEST):
    root = Path(root)
    (root / "tests").mkdir(parents=True, exist_ok=True)
    meta = {
        "task_id": "example-1",
        "title": "Add per-region totals",
        "description": "The report ignores the region column.",
        "difficulty": "hard",
        "category": "feature",
    }
    if metadata:
        meta.update(metadata)
    for key in drop:
        meta.pop(key, None)
    (root / "task.json").write_text(json.dumps(meta), encoding="utf-8")
    (root / "instruction.md").write_text(instruction, encoding="utf-8")
    (root / "tests" / "test_task.py").write_text(tests, encoding="utf-8")
    return root


def messages_of(*bodies):
    return [{"role": "assistant" if i % 2 else "user", "content": body} for i, body in enumerate(bodies)]


class ValidateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def checks(self, findings):
        return {finding.check for finding in findings if finding.severity == ERROR}

    def test_good_bundle_has_no_errors(self):
        bundle = write_bundle(self.tmp / "good")
        findings = validate_bundle(bundle)
        self.assertFalse(has_errors(findings), [str(f) for f in findings])

    def test_missing_instruction_is_an_error(self):
        bundle = write_bundle(self.tmp / "b")
        (bundle / "instruction.md").unlink()
        self.assertIn("structure", self.checks(validate_bundle(bundle)))

    def test_missing_tests_directory_is_an_error(self):
        bundle = write_bundle(self.tmp / "b")
        (bundle / "tests" / "test_task.py").unlink()
        (bundle / "tests").rmdir()
        self.assertIn("structure", self.checks(validate_bundle(bundle)))

    def test_invalid_metadata_json_is_an_error(self):
        bundle = write_bundle(self.tmp / "b")
        (bundle / "task.json").write_text("{not json", encoding="utf-8")
        self.assertIn("metadata", self.checks(validate_bundle(bundle)))

    def test_empty_metadata_field_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", metadata={"description": "   "})
        self.assertIn("metadata", self.checks(validate_bundle(bundle)))

    def test_missing_metadata_field_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", drop=("difficulty",))
        self.assertIn("metadata", self.checks(validate_bundle(bundle)))

    def test_unknown_difficulty_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", metadata={"difficulty": "nightmare"})
        self.assertIn("metadata", self.checks(validate_bundle(bundle)))

    def test_placeholder_in_instruction_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", instruction=GOOD_INSTRUCTION + "\nTODO: describe the repo.")
        self.assertIn("instruction", self.checks(validate_bundle(bundle)))

    def test_short_instruction_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", instruction="Fix the bug.")
        self.assertIn("instruction", self.checks(validate_bundle(bundle)))

    def test_host_path_in_instruction_is_an_error(self):
        bundle = write_bundle(
            self.tmp / "b", instruction=GOOD_INSTRUCTION + "\nIt lives in /Users/mohamed/tasks/report."
        )
        self.assertIn("paths", self.checks(validate_bundle(bundle)))

    def test_test_that_can_never_fail_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", tests="def test_nothing():\n    assert True\n")
        self.assertIn("tests", self.checks(validate_bundle(bundle)))

    def test_network_import_in_tests_is_an_error(self):
        tests = "import requests\n\n\ndef test_fetch():\n    assert requests.get('http://x').ok\n"
        bundle = write_bundle(self.tmp / "b", tests=tests)
        self.assertIn("tests", self.checks(validate_bundle(bundle)))

    def test_skipped_test_is_an_error(self):
        tests = "import pytest\n\n\n@pytest.mark.skip(reason='later')\ndef test_later():\n    assert 1 == 1\n"
        bundle = write_bundle(self.tmp / "b", tests=tests)
        self.assertIn("tests", self.checks(validate_bundle(bundle)))

    def test_committed_secret_is_an_error(self):
        bundle = write_bundle(self.tmp / "b", instruction=GOOD_INSTRUCTION + "\nUse ghp_" + "a" * 30 + " to push.")
        self.assertIn("secrets", self.checks(validate_bundle(bundle)))

    def test_missing_bundle_is_an_error(self):
        findings = validate_bundle(self.tmp / "nope")
        self.assertTrue(has_errors(findings))


class LengthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write_jsonl(self, name, runs):
        path = self.tmp / name
        lines = []
        for run in runs:
            lines.append(json.dumps({"messages": messages_of(*run)}))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_counts_messages_and_runs(self):
        path = self.write_jsonl("t.jsonl", [("a" * 400, "b" * 400), ("c" * 800,)])
        runs = load_trajectory(path)
        self.assertEqual([len(run) for run in runs], [2, 1])
        report = measure_trajectory(path, min_tokens=1, tokenizer="estimate")
        self.assertEqual(len(report.runs), 2)
        self.assertEqual(report.runs[0].chars, 800)
        self.assertEqual(report.runs[0].tokens, 200)

    def test_shortfall_is_reported(self):
        path = self.write_jsonl("t.jsonl", [("x" * 400,)])
        report = measure_trajectory(path, tokenizer="estimate")
        self.assertEqual(report.threshold, DEFAULT_MIN_TOKENS)
        self.assertFalse(report.meets_minimum)
        self.assertEqual(report.margin, 100 - DEFAULT_MIN_TOKENS)

    def test_threshold_pass(self):
        path = self.write_jsonl("t.jsonl", [("x" * 4000,)])
        report = measure_trajectory(path, min_tokens=500, tokenizer="estimate")
        self.assertTrue(report.meets_minimum)
        self.assertTrue(report.meets_any)
        self.assertEqual(report.margin, 500)

    def test_multi_run_shortest_decides(self):
        path = self.write_jsonl("t.jsonl", [("x" * 4000,), ("y" * 400,)])
        report = measure_trajectory(path, min_tokens=500, tokenizer="estimate")
        self.assertFalse(report.meets_minimum)
        self.assertTrue(report.meets_any)
        self.assertEqual(report.min_run_tokens, 100)
        self.assertEqual(report.max_run_tokens, 1000)

    def test_plain_json_messages_file(self):
        path = self.tmp / "t.json"
        path.write_text(json.dumps({"messages": messages_of("hello world")}), encoding="utf-8")
        runs = load_trajectory(path)
        self.assertEqual(runs, [["hello world"]])

    def test_content_parts_are_flattened(self):
        path = self.tmp / "t.json"
        payload = {"messages": [{"role": "user", "content": [{"type": "text", "text": "part one"}]}]}
        path.write_text(json.dumps(payload), encoding="utf-8")
        self.assertEqual(load_trajectory(path), [["part one"]])

    def test_bad_json_line_names_the_line(self):
        path = self.tmp / "t.jsonl"
        path.write_text('{"role": "user", "content": "ok"}\nnot json\n', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_trajectory(path)


class PackagingTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_layout_and_manifest(self):
        bundle = write_bundle(self.tmp / "b")
        result = package_bundle(bundle, self.tmp / "out.zip")
        with zipfile.ZipFile(result.output) as archive:
            names = archive.namelist()
            manifest = json.loads(archive.read("submission/manifest.json"))
        self.assertIn("submission/task.json", names)
        self.assertIn("submission/instruction.md", names)
        self.assertIn("submission/tests/test_task.py", names)
        self.assertEqual(manifest["tool"], "olympus-task-kit")
        self.assertEqual(manifest["version"], __version__)
        self.assertEqual(manifest["file_count"], 3)
        self.assertEqual(
            {record["path"] for record in manifest["files"]},
            {"task.json", "instruction.md", "tests/test_task.py"},
        )
        self.assertTrue(all(len(record["sha256"]) == 64 for record in manifest["files"]))

    def test_build_is_deterministic(self):
        bundle = write_bundle(self.tmp / "b")
        first = package_bundle(bundle, self.tmp / "one.zip")
        second = package_bundle(bundle, self.tmp / "two.zip")
        self.assertEqual(first.output.read_bytes(), second.output.read_bytes())

    def test_junk_is_skipped(self):
        bundle = write_bundle(self.tmp / "b")
        (bundle / "__pycache__").mkdir()
        (bundle / "__pycache__" / "junk.pyc").write_bytes(b"\x00\x01")
        (bundle / ".DS_Store").write_bytes(b"\x00")
        names = [path.name for path in collect_files(bundle)]
        self.assertNotIn("junk.pyc", names)
        self.assertNotIn(".DS_Store", names)

    def test_broken_bundle_is_refused(self):
        bundle = write_bundle(self.tmp / "b", drop=("difficulty",))
        with self.assertRaises(ValueError):
            package_bundle(bundle, self.tmp / "out.zip")
        self.assertFalse((self.tmp / "out.zip").exists())

    def test_no_validate_flag_packages_anyway(self):
        bundle = write_bundle(self.tmp / "b", drop=("difficulty",))
        result = package_bundle(bundle, self.tmp / "out.zip", validate=False)
        self.assertTrue(result.output.exists())

    def test_dry_run_writes_nothing(self):
        bundle = write_bundle(self.tmp / "b")
        result = package_bundle(bundle, self.tmp / "out.zip", dry_run=True)
        self.assertFalse(result.output.exists())
        self.assertIn("submission/task.json", result.entries)


if __name__ == "__main__":
    unittest.main()
