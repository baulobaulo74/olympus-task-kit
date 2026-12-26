The repository in /workspace/report holds a small sales report tool. Running
`python report.py sales.csv` prints one line per sale and a final
`total=<amount>` line.

The CSV has a `region` column that the tool never reads. Extend the report so
that after the per-sale lines it prints one `region=<name> total=<amount>` line
per region, sorted by region name, and then the existing overall `total=` line.
Amounts keep two decimal places.

Constraints:

- `python report.py sales.csv` must keep working with no extra arguments.
- Rows with an empty region belong to a region called `unknown`.
- Do not change the format of the per-sale lines.
- Add tests for a normal file, a file with an empty region, and an empty file.
  The existing tests must keep passing.

When you are done, `python -m pytest -q` must pass from /workspace/report.
