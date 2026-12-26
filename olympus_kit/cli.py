"""Command line entry point: validate, length and package.

    python -m olympus_kit.cli validate examples/good-bundle
    python -m olympus_kit.cli length examples/trajectory.sample.jsonl
    python -m olympus_kit.cli package examples/good-bundle -o build/good-bundle.zip

Every command exits 0 on success and 1 when it found a problem, so it can sit
in a pre-submission script.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .length import DEFAULT_MIN_TOKENS, measure_trajectory
from .packaging import package_bundle
from .validate import ERROR, WARNING, validate_bundle


def _cmd_validate(args) -> int:
    findings = validate_bundle(args.bundle)
    errors = [f for f in findings if f.severity == ERROR]
    warnings = [f for f in findings if f.severity == WARNING]
    if args.json:
        print(
            json.dumps(
                {
                    "bundle": str(args.bundle),
                    "errors": len(errors),
                    "warnings": len(warnings),
                    "ready": not errors,
                    "findings": [f.as_dict() for f in findings],
                },
                indent=2,
            )
        )
    else:
        for finding in findings:
            print(finding)
        print("%d error(s), %d warning(s)" % (len(errors), len(warnings)))
        print("bundle is ready to submit" if not errors else "bundle is not ready to submit")
    return 1 if errors else 0


def _cmd_length(args) -> int:
    report = measure_trajectory(args.trajectory, min_tokens=args.min_tokens, tokenizer=args.tokenizer)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
    else:
        print("trajectory: %s" % report.path)
        print("method:     %s" % report.method)
        print("threshold:  %s tokens (256k)" % format(report.threshold, ","))
        print("runs:       %d" % len(report.runs))
        for run in report.runs:
            print(
                "  run %d: %s messages, %s chars, %s tokens"
                % (run.index, format(run.messages, ","), format(run.chars, ","), format(run.tokens, ","))
            )
        print("shortest:   %s tokens" % format(report.min_run_tokens, ","))
        if report.meets_minimum:
            print("result:     PASS, every run clears the threshold by %s tokens" % format(report.margin, ","))
        elif report.meets_any:
            print(
                "result:     PARTIAL, longest run clears it, shortest is %s tokens short"
                % format(-report.margin, ",")
            )
        else:
            print("result:     FAIL, shortest run is %s tokens short" % format(-report.margin, ","))
    return 0 if report.meets_minimum else 1


def _cmd_package(args) -> int:
    result = package_bundle(
        args.bundle,
        args.output,
        validate=not args.no_validate,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(result.as_dict(), indent=2))
    else:
        print("%s %s" % ("would write" if result.dry_run else "wrote", result.output))
        for entry in result.entries:
            print("  " + entry)
        print(
            "%d files, %d bytes in the manifest"
            % (result.manifest["file_count"], result.manifest["total_bytes"])
        )
        if not result.dry_run:
            print("archive size: %d bytes" % result.size_bytes)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="olympus-task-kit",
        description="Check, measure and package a Shipd Olympus task before submitting it.",
    )
    parser.add_argument("--version", action="version", version="olympus-task-kit %s" % __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="check a bundle for the silent submission killers")
    validate.add_argument("bundle", help="path to the bundle directory")
    validate.add_argument("--json", action="store_true", help="machine-readable output")
    validate.set_defaults(func=_cmd_validate)

    length = sub.add_parser("length", help="measure a trajectory's token length")
    length.add_argument("trajectory", help="trajectory file (JSONL or JSON)")
    length.add_argument(
        "--min-tokens", type=int, default=DEFAULT_MIN_TOKENS, help="threshold, default 262144 (256k)"
    )
    length.add_argument("--tokenizer", choices=("auto", "tiktoken", "estimate"), default="auto")
    length.add_argument("--json", action="store_true", help="machine-readable output")
    length.set_defaults(func=_cmd_length)

    package = sub.add_parser("package", help="build the submission zip with a manifest")
    package.add_argument("bundle", help="path to the bundle directory")
    package.add_argument("-o", "--output", required=True, help="zip to write")
    package.add_argument("--no-validate", action="store_true", help="package even when validation fails")
    package.add_argument("--dry-run", action="store_true", help="list what would go in, write nothing")
    package.add_argument("--json", action="store_true", help="machine-readable output")
    package.set_defaults(func=_cmd_package)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
