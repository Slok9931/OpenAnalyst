"""Put the parts of one or more benchmark runs together.

`python -m benchmarks.collect <folder>` reads every JSON report in the folder, joins the parts of
the same run, and prints one line for each model and setup. The Benchmark workflow keeps its
reports as an artifact: `gh run download <run id> -D <folder>`.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

from benchmarks.run import format_runs
from benchmarks.runner import ModelReport


def collect(folder: Path) -> dict[str, list[ModelReport]]:
    """The joined reports for each setup. A report file is named `<setup>--<part>.json`."""
    parts: dict[tuple[str, str, str, int], list[ModelReport]] = defaultdict(list)
    for path in sorted(folder.rglob("*.json")):
        setup = path.stem.rsplit("--", 1)[0]
        for item in json.loads(path.read_text(encoding="utf-8"))["models"]:
            fields = {key: value for key, value in item.items() if key != "summary"}
            report = ModelReport.model_validate(fields)
            parts[setup, report.provider, report.model, report.run].append(report)
    setups: dict[str, list[ModelReport]] = defaultdict(list)
    for (setup, *_), group in parts.items():
        results = [result for report in group for result in report.results]
        if len({result.id for result in results}) != len(results):
            raise ValueError(f"{setup}: the same question was counted twice")
        setups[setup].append(group[0].model_copy(update={"results": results}))
    return dict(setups)


if __name__ == "__main__":
    for name, reports in collect(Path(sys.argv[1])).items():
        print(f"\n## {name}\n\n{format_runs(reports)}")
