"""Turn a task bundle into the submission layout.

The archive holds::

    submission/task.json
    submission/instruction.md
    submission/tests/...
    submission/manifest.json

The manifest lists every file with its size and sha256, plus the tool and its
version, so a reviewer can check that what was submitted is what was built.

The build is deterministic: entries are sorted, timestamps are fixed and junk
is skipped, so packaging the same bundle twice gives the same bytes.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from . import __version__
from .validate import validate_bundle

SKIP_DIRS = {"__pycache__", ".git", ".github", ".mypy_cache", ".pytest_cache", ".venv", "node_modules"}
SKIP_NAMES = {".DS_Store", "Thumbs.db"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".zip", ".swp"}
ROOT = "submission"
FIXED_TIME = (1980, 1, 1, 0, 0, 0)


def collect_files(bundle) -> List[Path]:
    """Every file that belongs in the submission, in a stable order."""
    bundle = Path(bundle)
    files = []
    for path in sorted(bundle.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(bundle)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if path.name in SKIP_NAMES or path.suffix in SKIP_SUFFIXES:
            continue
        files.append(path)
    return files


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class PackageResult:
    output: Path
    entries: List[str]
    manifest: dict
    dry_run: bool = False

    @property
    def size_bytes(self) -> int:
        return self.output.stat().st_size if self.output.exists() else 0

    def as_dict(self) -> dict:
        return {
            "output": str(self.output),
            "dry_run": self.dry_run,
            "entries": self.entries,
            "size_bytes": self.size_bytes,
            "manifest": self.manifest,
        }


def _manifest(bundle: Path, files: List[Path]) -> dict:
    records = []
    for path in files:
        data = path.read_bytes()
        records.append(
            {
                "path": path.relative_to(bundle).as_posix(),
                "bytes": len(data),
                "sha256": sha256_of(data),
            }
        )
    return {
        "tool": "olympus-task-kit",
        "version": __version__,
        "root": ROOT,
        "file_count": len(records),
        "total_bytes": sum(record["bytes"] for record in records),
        "files": records,
    }


def package_bundle(bundle, output, validate: bool = True, dry_run: bool = False) -> PackageResult:
    """Package ``bundle`` into the zip at ``output``.

    With ``validate`` the bundle is checked first and a bundle with errors is
    refused, because packaging is the last moment to catch them.
    """
    bundle = Path(bundle)
    output = Path(output)
    if not bundle.is_dir():
        raise ValueError("bundle directory %s does not exist" % bundle)

    if validate:
        errors = [f for f in validate_bundle(bundle) if f.severity == "error"]
        if errors:
            lines = "\n".join("  " + str(f) for f in errors)
            raise ValueError("bundle has %d error(s); fix them or pass --no-validate\n%s" % (len(errors), lines))

    files = collect_files(bundle)
    if not files:
        raise ValueError("bundle %s holds no files to package" % bundle)

    manifest = _manifest(bundle, files)
    entries = ["%s/%s" % (ROOT, path.relative_to(bundle).as_posix()) for path in files]
    entries.append("%s/manifest.json" % ROOT)

    if dry_run:
        return PackageResult(output=output, entries=entries, manifest=manifest, dry_run=True)

    payload: List[Tuple[str, bytes]] = [
        ("%s/%s" % (ROOT, path.relative_to(bundle).as_posix()), path.read_bytes()) for path in files
    ]
    payload.append(
        ("%s/manifest.json" % ROOT, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    )

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in payload:
            info = zipfile.ZipInfo(name, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)

    return PackageResult(output=output, entries=entries, manifest=manifest)
