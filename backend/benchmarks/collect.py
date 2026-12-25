"""Put the parts of one or more benchmark runs together.

`python -m benchmarks.collect <folder>` reads every JSON report in the folder, joins the parts of
the same run, and prints one line for each model and setup. The Benchmark workflow keeps its
reports as an artifact: `gh run download <run id> -D <folder>`. Add `--json` for the numbers of
`results.json`, with one score for each run.
"""

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from benchmarks.failures import Cause, compare_queries
from benchmarks.run import format_runs
from benchmarks.runner import ModelReport, QuestionResult
from benchmarks.suite import SUITES, load_suite

_KNOWN_WITHOUT_SQL = {
    Cause.DID_NOT_ASK,
    Cause.ASKED_NEEDLESSLY,
    Cause.PROVIDER_ERROR,
    Cause.REFUSED,
    Cause.QUERY_FAILED,
}


def _sorted_again(result: QuestionResult, references: dict[str, str]) -> QuestionResult:
    """Name the cause by today's rules, so that older reports can be compared with new ones."""
    expected = references.get(result.id)
    if result.cause is None or result.cause in _KNOWN_WITHOUT_SQL or not (expected and result.sql):
        return result
    return result.model_copy(update={"cause": compare_queries(expected, result.sql)})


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
    references = {
        q.id: q.sql for path in SUITES.values() for q in load_suite(path).questions if q.sql
    }
    for (setup, *_), group in parts.items():
        results = [_sorted_again(r, references) for report in group for r in report.results]
        if len({result.id for result in results}) != len(results):
            raise ValueError(f"{setup}: the same question was counted twice")
        setups[setup].append(group[0].model_copy(update={"results": results}))
    return dict(setups)


def scores(setups: dict[str, list[ModelReport]]) -> list[dict[str, object]]:
    """What `results.json` keeps: every run on its own, so that the spread stays visible."""
    rows: list[dict[str, object]] = []
    for setup, reports in sorted(setups.items()):
        for name in sorted({f"{report.provider}/{report.model}" for report in reports}):
            runs = [r for r in reports if f"{r.provider}/{r.model}" == name]
            runs.sort(key=lambda report: report.run)
            causes = sum((Counter(report.causes()) for report in runs), Counter[str]())
            rows.append(
                {
                    "setup": setup,
                    "model": name,
                    "correct": [report.score(vague=False)[0] for report in runs],
                    "questions": runs[0].score(vague=False)[1],
                    "vague_asked": [report.score(vague=True)[0] for report in runs],
                    "vague_questions": runs[0].score(vague=True)[1],
                    "causes": dict(causes.most_common()),
                    "retries": [report.retries for report in runs],
                    "total_tokens": [report.total_tokens for report in runs],
                }
            )
    return rows


if __name__ == "__main__":
    found = collect(Path(sys.argv[1]))
    if "--json" in sys.argv:
        print(json.dumps(scores(found), indent=2))
    else:
        for name, reports in found.items():
            print(f"\n## {name}\n\n{format_runs(reports)}")
