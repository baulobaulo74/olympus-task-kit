"""Pre-submission checks for a task bundle.

A bundle is a directory laid out like this::

    task.json          task metadata (required)
    instruction.md     the prompt the model receives (required)
    tests/             at least one Python test file (required)
    environment/       optional Dockerfile or environment notes
    solution/          optional reference solution

Every check targets a failure that does not raise an error on the platform:
it just rejects the task later, or accepts it and scores it badly.

    python -m olympus_kit.cli validate examples/good-bundle
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

ERROR = "error"
WARNING = "warning"

REQUIRED_FILES = ("task.json", "instruction.md")
REQUIRED_METADATA = ("task_id", "title", "description", "difficulty", "category")
ALLOWED_DIFFICULTIES = ("easy", "medium", "hard", "expert")
MIN_INSTRUCTION_CHARS = 200

PLACEHOLDERS = ("TODO", "TBD", "FIXME", "XXX", "LOREM IPSUM", "FILL IN", "<insert")
NETWORK_MODULES = ("socket", "requests", "httpx", "aiohttp", "urllib.request", "http.client")
SKIP_CALLS = ("skip", "xfail", "skipif")
JUNK_PARTS = ("__pycache__", ".git", ".mypy_cache", ".pytest_cache")

_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
_HOST_PATH_RE = re.compile(r"(/Users/|[A-Za-z]:\\|\\Users\\)")


@dataclass(frozen=True)
class Finding:
    """One thing worth fixing, with the check that raised it."""

    check: str
    severity: str
    message: str
    path: str = ""

    def as_dict(self) -> dict:
        return {
            "check": self.check,
            "severity": self.severity,
            "message": self.message,
            "path": self.path,
        }

    def __str__(self) -> str:
        where = " (%s)" % self.path if self.path else ""
        return "[%s] %s: %s%s" % (self.severity, self.check, self.message, where)


def has_errors(findings: Iterable[Finding]) -> bool:
    return any(f.severity == ERROR for f in findings)


def _rel(bundle: Path, path: Path) -> str:
    try:
        return str(path.relative_to(bundle))
    except ValueError:
        return str(path)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _iter_files(bundle: Path):
    for path in sorted(bundle.rglob("*")):
        if not path.is_file():
            continue
        if any(part in JUNK_PARTS for part in path.relative_to(bundle).parts):
            continue
        yield path


def _call_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _call_name(node.value)
        return "%s.%s" % (inner, node.attr) if inner else node.attr
    return ""


def _check_structure(bundle: Path) -> List[Finding]:
    findings = []
    for name in REQUIRED_FILES:
        if not (bundle / name).is_file():
            findings.append(Finding("structure", ERROR, "required file %s is missing" % name, name))
    tests_dir = bundle / "tests"
    if not tests_dir.is_dir():
        findings.append(Finding("structure", ERROR, "tests/ directory is missing", "tests"))
        return findings
    test_files = [p for p in tests_dir.rglob("*.py") if p.is_file()]
    if not test_files:
        findings.append(Finding("structure", ERROR, "tests/ holds no Python test file", "tests"))
    for path in test_files:
        if path.stat().st_size == 0:
            findings.append(Finding("structure", ERROR, "test file is empty", _rel(bundle, path)))
    return findings


def _check_metadata(bundle: Path) -> List[Finding]:
    path = bundle / "task.json"
    if not path.is_file():
        return []
    rel = _rel(bundle, path)
    try:
        meta = json.loads(_read(path))
    except json.JSONDecodeError as exc:
        return [Finding("metadata", ERROR, "task.json is not valid JSON: %s (line %d)" % (exc.msg, exc.lineno), rel)]
    if not isinstance(meta, dict):
        return [Finding("metadata", ERROR, "task.json must hold a JSON object", rel)]

    findings = []
    for key in REQUIRED_METADATA:
        if key not in meta:
            findings.append(Finding("metadata", ERROR, "metadata field %r is missing" % key, rel))
        elif not str(meta[key]).strip():
            findings.append(Finding("metadata", ERROR, "metadata field %r is empty" % key, rel))
    difficulty = str(meta.get("difficulty", "")).strip().lower()
    if difficulty and difficulty not in ALLOWED_DIFFICULTIES:
        findings.append(
            Finding(
                "metadata",
                ERROR,
                "difficulty %r is not one of %s" % (meta.get("difficulty"), ", ".join(ALLOWED_DIFFICULTIES)),
                rel,
            )
        )
    tags = meta.get("tags", [])
    if tags and not isinstance(tags, list):
        findings.append(Finding("metadata", WARNING, "tags should be a list", rel))
    return findings


def _check_instruction(bundle: Path) -> List[Finding]:
    path = bundle / "instruction.md"
    if not path.is_file():
        return []
    rel = _rel(bundle, path)
    text = _read(path).strip()
    findings = []
    if len(text) < MIN_INSTRUCTION_CHARS:
        findings.append(
            Finding(
                "instruction",
                ERROR,
                "instruction is %d characters; under %d the task is usually too vague to score"
                % (len(text), MIN_INSTRUCTION_CHARS),
                rel,
            )
        )
    upper = text.upper()
    for token in PLACEHOLDERS:
        if token in upper:
            findings.append(Finding("instruction", ERROR, "instruction still contains the placeholder %r" % token, rel))
    for match in _HOST_PATH_RE.finditer(text):
        findings.append(
            Finding("paths", ERROR, "instruction points at the host path %r, which will not exist in the image" % match.group(0), rel)
        )
    return findings


def _check_test_file(bundle: Path, path: Path) -> List[Finding]:
    rel = _rel(bundle, path)
    try:
        tree = ast.parse(_read(path))
    except SyntaxError as exc:
        return [Finding("tests", ERROR, "test file does not parse: %s (line %s)" % (exc.msg, exc.lineno), rel)]

    findings = []
    tests = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test")
    ]
    if not tests:
        findings.append(Finding("tests", ERROR, "no test_* function found", rel))

    for fn in tests:
        body = [
            node
            for node in fn.body
            if not (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
        ]
        if not body:
            findings.append(Finding("tests", WARNING, "test %s has no body" % fn.name, rel))
        elif (
            len(body) == 1
            and isinstance(body[0], ast.Assert)
            and isinstance(body[0].test, ast.Constant)
            and body[0].test.value is True
        ):
            findings.append(Finding("tests", ERROR, "test %s asserts True and can never fail" % fn.name, rel))

        for node in ast.walk(fn):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node.func)
            leaf = name.rsplit(".", 1)[-1]
            if leaf in SKIP_CALLS:
                findings.append(Finding("tests", ERROR, "test %s is skipped or xfailed (%s)" % (fn.name, name), rel))
            if leaf == "exit":
                findings.append(Finding("tests", ERROR, "test %s calls %s(), which can hide a failure" % (fn.name, name), rel))
            if leaf == "input":
                findings.append(Finding("tests", ERROR, "test %s waits on input(), which blocks the runner" % fn.name, rel))

    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    for module in sorted(imports):
        if any(module == blocked or module.startswith(blocked + ".") for blocked in NETWORK_MODULES):
            findings.append(
                Finding("tests", ERROR, "test imports %s; tests must not need the network" % module, rel)
            )
    return findings


def _check_environment(bundle: Path) -> List[Finding]:
    env_dir = bundle / "environment"
    if not env_dir.is_dir():
        return [Finding("environment", WARNING, "no environment/ directory; the image is left to the platform default", "environment")]
    dockerfile = env_dir / "Dockerfile"
    if not dockerfile.is_file():
        return [Finding("environment", WARNING, "environment/ has no Dockerfile", "environment")]
    text = _read(dockerfile)
    findings = []
    if "FROM" not in text.upper():
        findings.append(Finding("environment", ERROR, "Dockerfile has no FROM line", "environment/Dockerfile"))
    if "sudo" in text:
        findings.append(Finding("environment", WARNING, "Dockerfile runs sudo; containers usually have no sudo", "environment/Dockerfile"))
    if "latest" in text:
        findings.append(Finding("environment", WARNING, "Dockerfile uses a :latest tag; pin the version", "environment/Dockerfile"))
    return findings


def _check_files(bundle: Path) -> List[Finding]:
    findings = []
    for path in _iter_files(bundle):
        rel = _rel(bundle, path)
        raw = path.read_bytes()
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            findings.append(Finding("encoding", ERROR, "file is not valid UTF-8", rel))
            continue
        text = raw.decode("utf-8")
        if "\r\n" in text:
            findings.append(Finding("encoding", WARNING, "file uses CRLF line endings", rel))
        if "\x00" in text:
            findings.append(Finding("encoding", ERROR, "file contains a NUL byte", rel))
        for match in _SECRET_RE.finditer(text):
            findings.append(Finding("secrets", ERROR, "looks like a committed credential (%s...)" % match.group(0)[:6], rel))
    return findings


def _check_placeholders_anywhere(bundle: Path) -> List[Finding]:
    findings = []
    for path in _iter_files(bundle):
        rel = _rel(bundle, path)
        if rel in REQUIRED_FILES:
            continue
        text = _read(path)
        for match in _HOST_PATH_RE.finditer(text):
            findings.append(
                Finding("paths", ERROR, "hard-coded host path %r will not exist in the task image" % match.group(0), rel)
            )
    return findings


def validate_bundle(bundle_path) -> List[Finding]:
    """Run every check over the bundle at ``bundle_path`` and return the findings."""
    bundle = Path(bundle_path)
    if not bundle.is_dir():
        return [Finding("structure", ERROR, "bundle directory %s does not exist" % bundle, str(bundle))]

    findings = []
    findings.extend(_check_structure(bundle))
    findings.extend(_check_metadata(bundle))
    findings.extend(_check_instruction(bundle))
    tests_dir = bundle / "tests"
    if tests_dir.is_dir():
        for path in sorted(tests_dir.rglob("*.py")):
            if path.is_file():
                findings.extend(_check_test_file(bundle, path))
    findings.extend(_check_environment(bundle))
    findings.extend(_check_files(bundle))
    findings.extend(_check_placeholders_anywhere(bundle))
    order = {ERROR: 0, WARNING: 1}
    findings.sort(key=lambda f: (order.get(f.severity, 2), f.check, f.path))
    return findings
