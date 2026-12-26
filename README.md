# olympus-task-kit

Small, dependency-free helpers for preparing a Shipd Olympus task submission:
check it, measure it, package it.

Olympus judges a task on whether strong models fail it and on how long the
trajectory is (256k tokens). Both are easy to get wrong in ways the platform
does not warn about: a metadata field left blank, a test that can never fail, a
placeholder still sitting in the prompt, a host path baked into the
instruction. This toolkit catches those before you submit.

Python 3.9+, standard library only. `tiktoken` is used for exact token counts
when it happens to be installed, otherwise the length tool says so and falls
back to a characters/4 estimate.

## Install

Run it straight from a checkout:

```
git clone https://github.com/baulobaulo74/olympus-task-kit
cd olympus-task-kit
python -m olympus_kit.cli --version
```

Or install the `olympus-task-kit` command:

```
pip install -e .
```

## What a bundle looks like

```
task.json          task metadata: task_id, title, description, difficulty, category
instruction.md     the prompt the model receives
tests/             at least one Python test file
environment/       optional Dockerfile or environment notes
solution/          optional reference solution
```

`examples/good-bundle` is a complete one, `examples/broken-bundle` is the same
idea with the usual mistakes left in.

## validate: the silent submission killers

```
python -m olympus_kit.cli validate examples/good-bundle
```

```
[warning] environment: no environment/ directory; the image is left to the platform default (environment)
0 error(s), 1 warning(s)
bundle is ready to submit
```

On the broken example:

```
python -m olympus_kit.cli validate examples/broken-bundle
```

```
[error] instruction: instruction is 97 characters; under 200 the task is usually too vague to score (instruction.md)
[error] instruction: instruction still contains the placeholder 'TODO' (instruction.md)
[error] metadata: metadata field 'description' is empty (task.json)
[error] metadata: metadata field 'difficulty' is missing (task.json)
[error] paths: instruction points at the host path '/Users/', which will not exist in the image (instruction.md)
[error] tests: test test_nothing asserts True and can never fail (tests/test_nothing.py)
[warning] environment: no environment/ directory; the image is left to the platform default (environment)
6 error(s), 1 warning(s)
bundle is not ready to submit
```

The checks:

- **structure** required files present, `tests/` holds at least one non-empty test file
- **metadata** `task.json` parses, every required field is filled in, difficulty is a known value
- **instruction** long enough to be answerable, no `TODO`/`TBD`/`FIXME` placeholders
- **tests** each file parses, has at least one `test_*` function, no test that asserts `True`,
  no skip/xfail, no `exit()`, no `input()`, no network imports
- **paths** no `/Users/...` or `C:\...` paths that only exist on your machine
- **secrets** no API keys, tokens or private keys committed by accident
- **encoding** valid UTF-8, no NUL bytes, CRLF flagged
- **environment** Dockerfile has a `FROM`, avoids `sudo` and `:latest`

Exit code is 1 when there is at least one error, so it drops into a script.
`--json` gives the same findings as structured output.

## length: measure the trajectory against 256k

```
python -m olympus_kit.cli length examples/trajectory.sample.jsonl
```

```
trajectory: examples/trajectory.sample.jsonl
method:     estimate:chars/4
threshold:  262,144 tokens (256k)
runs:       1
  run 1: 4 messages, 823 chars, 207 tokens
shortest:   207 tokens
result:     FAIL, shortest run is 261,937 tokens short
```

It reads JSONL with one message per line, JSONL with one run per line
(`{"messages": [...]}`), or a JSON file holding messages or runs. Message
content can be a string or a list of parts, as both OpenAI and Anthropic
formats use.

Three outcomes: `PASS` when every run clears the bar, `PARTIAL` when only the
longest does (enough if that run is the one that solves), `FAIL` when none do.
Use `--min-tokens` for a different threshold and `--tokenizer estimate` or
`--tokenizer tiktoken` to force a counting method. The method is always printed,
so a submission note never claims a measured figure it did not measure.

## package: build the submission layout

```
python -m olympus_kit.cli package examples/good-bundle -o build/good-bundle.zip
```

```
wrote build/good-bundle.zip
  submission/instruction.md
  submission/task.json
  submission/tests/test_solution.py
  submission/manifest.json
3 files, 2016 bytes in the manifest
archive size: 1948 bytes
```

The bundle is validated first and refused if it has errors (`--no-validate`
skips that). `manifest.json` records the tool, its version, and the size and
sha256 of every file, so a reviewer can check that what was submitted is what
was built. The build is deterministic: sorted entries, fixed timestamps, no
`__pycache__`, `.git`, `.DS_Store` or `.pyc`, so the same bundle always
produces the same bytes. `--dry-run` lists the entries without writing.

## Tests

```
python -m unittest discover -s tests -v
```

```
Ran 28 tests in 0.019s

OK
```

## Layout

```
olympus_kit/validate.py    the checks
olympus_kit/length.py      trajectory token measurement
olympus_kit/packaging.py   submission zip and manifest
olympus_kit/cli.py         the three commands
tests/                     unit tests for all three
examples/                  a good bundle, a broken bundle, a sample trajectory
```

## License

MIT
