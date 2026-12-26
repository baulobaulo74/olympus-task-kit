"""Example test file for the example bundle.

Real tests would import the project under /workspace/report; these keep the
example self-contained so the bundle validates without a checkout.
"""

import json
from pathlib import Path

BUNDLE = Path(__file__).resolve().parents[1]


def test_metadata_names_the_task():
    meta = json.loads((BUNDLE / "task.json").read_text(encoding="utf-8"))
    assert meta["task_id"] == "sales-csv-region-totals"
    assert meta["difficulty"] == "hard"


def test_region_totals_add_up():
    rows = [{"region": "north", "amount": "12.50"}, {"region": "north", "amount": "45.00"}]
    totals = {}
    for row in rows:
        totals[row["region"]] = totals.get(row["region"], 0.0) + float(row["amount"])
    assert totals == {"north": 57.5}
