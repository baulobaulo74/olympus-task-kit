"""Measure a trajectory's token length against the 256k requirement.

Olympus scores a task partly on trajectory length: a run that solves it has to
reach 256k tokens, and when nothing solves, the shortest run has to. That
number only exists after real rollouts, so this module takes a recorded
trajectory and reports where it landed.

Accepted inputs:

* JSONL, one message per line: ``{"role": "user", "content": "..."}``
* JSONL, one run per line: ``{"messages": [...]}``
* JSON with a list of messages, a list of runs, or ``{"messages": [...]}``

Counting uses ``tiktoken`` (cl100k_base) when it is installed and otherwise
falls back to one token per four characters. The report always names the
method that produced the number, so nothing claims a measured figure it did
not measure.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Tuple

DEFAULT_MIN_TOKENS = 262144  # 256k
CHARS_PER_TOKEN = 4


def _flatten(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                for key in ("text", "content", "output", "input"):
                    value = item.get(key)
                    if isinstance(value, str):
                        parts.append(value)
                        break
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    if isinstance(content, dict):
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def message_text(message) -> str:
    """All the text one message carries, whatever shape its content has."""
    if isinstance(message, str):
        return message
    if not isinstance(message, dict):
        return _flatten(message)
    for key in ("content", "text", "message"):
        if key in message:
            return _flatten(message[key])
    return json.dumps(message, ensure_ascii=False)


def _run_from_record(record) -> List[str]:
    if isinstance(record, dict) and isinstance(record.get("messages"), list):
        return [message_text(m) for m in record["messages"]]
    return [message_text(record)]


def _runs_from_json(data) -> List[List[str]]:
    if isinstance(data, dict):
        if isinstance(data.get("runs"), list):
            return [_run_from_record(run) for run in data["runs"]]
        if isinstance(data.get("messages"), list):
            return [_run_from_record(data)]
        return [[message_text(data)]]
    if isinstance(data, list):
        if data and all(isinstance(item, dict) and isinstance(item.get("messages"), list) for item in data):
            return [_run_from_record(run) for run in data]
        return [[message_text(item) for item in data]]
    return [[message_text(data)]]


def load_trajectory(path) -> List[List[str]]:
    """Return the trajectory at ``path`` as a list of runs, each a list of message texts."""
    raw = Path(path).read_text(encoding="utf-8")
    stripped = raw.strip()
    if not stripped:
        raise ValueError("trajectory file is empty")

    if stripped[0] in "{[":
        try:
            return _runs_from_json(json.loads(stripped))
        except json.JSONDecodeError:
            pass  # a JSONL file that happens to start with a brace

    runs: List[List[str]] = []
    messages: List[str] = []
    for lineno, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError("line %d is not valid JSON: %s" % (lineno, exc.msg)) from exc
        if isinstance(record, dict) and isinstance(record.get("messages"), list):
            if messages:
                runs.append(messages)
                messages = []
            runs.append([message_text(m) for m in record["messages"]])
        else:
            messages.append(message_text(record))
    if messages:
        runs.append(messages)
    if not runs:
        raise ValueError("no messages found in %s" % path)
    return runs


def _estimate(text: str) -> int:
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN)) if text else 0


def _tokenizer(method: str) -> Tuple[Callable[[str], int], str]:
    if method == "estimate":
        return _estimate, "estimate:chars/4"
    try:
        import tiktoken  # type: ignore
    except ImportError:
        if method == "tiktoken":
            raise RuntimeError("tiktoken is not installed; install it or pass --tokenizer estimate")
        return _estimate, "estimate:chars/4"
    encoder = tiktoken.get_encoding("cl100k_base")
    return (lambda text: len(encoder.encode(text)) if text else 0), "tiktoken:cl100k_base"


@dataclass
class RunStat:
    index: int
    messages: int
    chars: int
    tokens: int

    def as_dict(self) -> dict:
        return {"run": self.index, "messages": self.messages, "chars": self.chars, "tokens": self.tokens}


@dataclass
class Report:
    path: str
    method: str
    threshold: int
    runs: List[RunStat]

    @property
    def total_tokens(self) -> int:
        return sum(run.tokens for run in self.runs)

    @property
    def min_run_tokens(self) -> int:
        return min(run.tokens for run in self.runs)

    @property
    def max_run_tokens(self) -> int:
        return max(run.tokens for run in self.runs)

    @property
    def meets_minimum(self) -> bool:
        """True when every run clears the bar, the strict reading of the rule."""
        return self.min_run_tokens >= self.threshold

    @property
    def meets_any(self) -> bool:
        """True when at least one run clears the bar, which is enough if that run solves."""
        return self.max_run_tokens >= self.threshold

    @property
    def margin(self) -> int:
        return self.min_run_tokens - self.threshold

    def as_dict(self) -> dict:
        return {
            "path": self.path,
            "method": self.method,
            "threshold": self.threshold,
            "runs": [run.as_dict() for run in self.runs],
            "total_tokens": self.total_tokens,
            "min_run_tokens": self.min_run_tokens,
            "max_run_tokens": self.max_run_tokens,
            "meets_minimum": self.meets_minimum,
            "meets_any": self.meets_any,
            "margin": self.margin,
        }


def measure_trajectory(path, min_tokens: int = DEFAULT_MIN_TOKENS, tokenizer: str = "auto") -> Report:
    """Measure every run in the trajectory at ``path`` against ``min_tokens``."""
    count, method = _tokenizer(tokenizer)
    runs = load_trajectory(path)
    stats = []
    for index, messages in enumerate(runs, 1):
        chars = sum(len(text) for text in messages)
        tokens = sum(count(text) for text in messages)
        stats.append(RunStat(index=index, messages=len(messages), chars=chars, tokens=tokens))
    return Report(path=str(path), method=method, threshold=int(min_tokens), runs=stats)
