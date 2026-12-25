import argparse
import asyncio
import json
import os
import statistics
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from itertools import product
from pathlib import Path

from pydantic import ValidationError

from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.errors import LLMConfigurationError
from app.llm.litellm_catalog import LiteLLMCatalog
from app.llm.litellm_client import LiteLLMClient
from app.llm.providers import build_llm_config, get_provider
from app.llm.resolver import ResolvedProvider
from app.llm.retry import RetryingLLMClient, RetryPolicy
from app.llm.strategy import DEFAULT_STRATEGY, Strategy, choose_strategy
from app.llm.text_to_sql import PROMPT_VERSION
from benchmarks.fingerprint import prompt_fingerprint
from benchmarks.runner import (
    BenchmarkAborted,
    Contender,
    ModelReport,
    QuestionResult,
    Status,
    run_model,
)
from benchmarks.suite import SUITES, Difficulty, Question, load_suite

MAX_NOTICE_CHARS = 4000  # GitHub cuts notices off at 4096.


def resolve_model(value: str, *, api_base: str | None, env: Mapping[str, str]) -> ResolvedProvider:
    provider, separator, model = value.partition("/")
    if not separator or not model.strip():
        raise LLMConfigurationError("Use --model <provider>/<model>")
    spec = get_provider(provider)
    api_key = env.get(f"{spec.id.upper().replace('-', '_')}_API_KEY") or None
    config = build_llm_config(spec.id, model, api_key=api_key, api_base=api_base)
    return ResolvedProvider(spec=spec, model=model.strip(), config=config)


def parse_strategy(options: Sequence[str], profile: str, target: ResolvedProvider) -> Strategy:
    """The model's own profile, or the plain prompt, with single options changed."""
    base = DEFAULT_STRATEGY
    if profile == "auto":
        base = choose_strategy(target.spec, target.model)
    changes = dict(option.partition("=")[::2] for option in options)
    return Strategy.model_validate(base.model_dump() | changes)


def select_questions(
    questions: Sequence[Question],
    *,
    datasets: Sequence[str] | None,
    difficulties: Sequence[str] | None,
    limit: int | None,
    shard: tuple[int, int] = (1, 1),
) -> list[Question]:
    selected = [
        question
        for question in questions
        if (not datasets or question.dataset in datasets)
        and (not difficulties or question.difficulty.value in difficulties)
    ]
    part, parts = shard
    return selected[:limit][part - 1 :: parts]


def parse_shard(value: str) -> tuple[int, int]:
    part, _, parts = value.partition("/")
    if not (part.isdigit() and parts.isdigit() and 1 <= int(part) <= int(parts)):
        raise argparse.ArgumentTypeError("use PART/PARTS, such as 1/3")
    return int(part), int(parts)


def format_annotation(report: ModelReport, label: str) -> str:
    """A GitHub Actions notice, so the numbers can be read without downloading anything."""
    missed = {
        r.id: [r.status.value, (r.error or "")[:80], (r.sql or "")[:120]]
        for r in report.results
        if r.status is not Status.CORRECT
    }
    summary = {"label": label, "fingerprint": prompt_fingerprint(), **report.summary()}
    text = json.dumps(summary | {"missed": missed}, separators=(",", ":"))
    while missed and len(text) > MAX_NOTICE_CHARS:
        missed.popitem()
        text = json.dumps(summary | {"missed": missed}, separators=(",", ":"))
    escaped = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return f"::notice title=Benchmark::{escaped}"


def format_report(reports: Sequence[ModelReport]) -> str:
    lines = [
        "| Model | Accuracy | Correct | Errors | Retries | Median latency | Tokens | Cost |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for report in reports:
        cost = "unknown" if report.cost_usd is None else f"${report.cost_usd:.4f}"
        lines.append(
            f"| {report.provider}/{report.model} | {report.accuracy:.1%} "
            f"| {report.correct}/{len(report.results)} | {report.errors} | {report.retries} "
            f"| {report.median_latency_seconds:.2f}s | {report.total_tokens} | {cost} |"
        )
    levels = [level for level in Difficulty if any(level in r.by_difficulty() for r in reports)]
    lines += [
        "",
        "| Model | " + " | ".join(level.value for level in levels) + " |",
        "|---" * (len(levels) + 1) + "|",
    ]
    for report in reports:
        scores = report.by_difficulty()
        cells = [f"{scores[v][0]}/{scores[v][1]}" if v in scores else "-" for v in levels]
        lines.append(f"| {report.provider}/{report.model} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _spread(scores: Sequence[tuple[int, int]]) -> str:
    passed = [score[0] for score in scores]
    if not scores or not scores[0][1]:
        return "-"
    mean = statistics.mean(passed)
    text = f"{mean:.1f}/{scores[0][1]} ({mean / scores[0][1]:.0%})"
    return text if len(passed) == 1 else f"{text}, {min(passed)} to {max(passed)}"


def format_runs(reports: Sequence[ModelReport]) -> str:
    """One row for each model and setup, with the mean and the range over its repeats."""
    groups: dict[str, list[ModelReport]] = {}
    for report in reports:
        groups.setdefault(f"{report.provider}/{report.model}", []).append(report)
    lines = [
        "| Model | Runs | Correct answers | Vague questions | Why it failed |",
        "|---|---|---|---|---|",
    ]
    for name, group in groups.items():
        causes: Counter[str] = Counter()
        for report in group:
            causes.update(report.causes())
        why = ", ".join(f"{cause} {count}" for cause, count in causes.most_common()) or "-"
        answers = _spread([report.score(vague=False) for report in group])
        vague = _spread([report.score(vague=True) for report in group])
        lines.append(f"| {name} | {len(group)} | {answers} | {vague} | {why} |")
    return "\n".join(lines)


def write_report(path: Path, reports: Sequence[ModelReport]) -> None:
    payload = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt_version": PROMPT_VERSION,
        "prompt_fingerprint": prompt_fingerprint(),
        "models": [
            {
                "provider": report.provider,
                "model": report.model,
                "fallback": report.fallback,
                "run": report.run,
                "strategy": report.strategy.model_dump(mode="json"),
                "summary": report.summary(),
                "results": [result.model_dump(mode="json") for result in report.results],
            }
            for report in reports
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _progress(result: QuestionResult) -> None:
    print(
        f"  {result.id}: {result.status.value} ({result.latency_seconds:.2f}s)",
        file=sys.stderr,
        flush=True,
    )


async def run_benchmark(
    client: LLMClient,
    catalog: ModelCatalog,
    contenders: Sequence[Contender],
    questions: Sequence[Question],
    *,
    delay_seconds: float,
    output: Path | None,
    fallback: Contender | None = None,
    explain: bool = True,
    min_accuracy: float = 0.0,
    annotate: str | None = None,
    repeat: int = 1,
    first_run: int = 1,
) -> int:
    reports: list[ModelReport] = []
    failed = False
    stopped: set[int] = set()
    # Every model runs once before the next repeat, so a slow hour does not hit only one of them.
    for number, (index, contender) in product(
        range(first_run, first_run + repeat), enumerate(contenders)
    ):
        if index in stopped:
            continue
        target = contender.target
        print(f"{target.spec.id}/{target.model} run {number}", file=sys.stderr, flush=True)
        try:
            report = await run_model(
                client,
                target,
                catalog,
                questions,
                strategy=contender.strategy,
                fallback=fallback,
                explain=explain,
                delay_seconds=delay_seconds,
                run=number,
                on_result=_progress,
            )
        except BenchmarkAborted as exc:
            print(f"Stopped: {exc}", file=sys.stderr)
            stopped.add(index)
            failed = True
            continue
        reports.append(report)
        if output:
            write_report(output, reports)
    if reports:
        print(format_report(reports))
        print("\n" + format_runs(reports))
    for report in reports:
        if annotate:
            print(format_annotation(report, annotate))
        if report.accuracy < min_accuracy:
            print(f"Accuracy {report.accuracy:.1%} is below {min_accuracy:.1%}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.run",
        description="Run the benchmark. API keys are read from <PROVIDER>_API_KEY.",
    )
    parser.add_argument("--model", action="append", required=True, help="provider/model")
    parser.add_argument("--fallback", help="provider/model to ask if --model fails or is unsure")
    parser.add_argument("--api-base", help="base URL for every --model in this run")
    parser.add_argument("--suite", choices=list(SUITES), default="standard")
    parser.add_argument("--repeat", type=int, default=1, help="run everything this many times")
    parser.add_argument("--first-run", type=int, default=1, help="number of the first repeat")
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--difficulty", action="append", choices=[d.value for d in Difficulty])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--shard", type=parse_shard, default=(1, 1), help="run one part, as 1/3")
    parser.add_argument("--min-accuracy", type=float, default=0.0, help="fail below this, 0 to 1")
    parser.add_argument("--annotate", metavar="LABEL", help="print a GitHub Actions notice")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between questions")
    parser.add_argument(
        "--profile",
        choices=["auto", "plain"],
        default="auto",
        help="auto: what the app uses for this model. plain: one unconstrained prompt",
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="OPTION=VALUE",
        help="change one strategy option, such as examples=3",
    )
    parser.add_argument(
        "--skip-explanations",
        action="store_true",
        help="do not ask for the written answer, which is not scored",
    )
    parser.add_argument("--output", type=Path, help="write the full results as JSON")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.delay < 0:
        parser.error("--delay cannot be negative")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    questions = select_questions(
        load_suite(SUITES[args.suite]).questions,
        datasets=args.dataset,
        difficulties=args.difficulty,
        limit=args.limit,
        shard=args.shard,
    )
    if not questions:
        print("No questions match those filters", file=sys.stderr)
        return 2
    try:
        targets = [
            resolve_model(value, api_base=args.api_base, env=os.environ) for value in args.model
        ]
        fallback = (
            resolve_model(args.fallback, api_base=args.api_base, env=os.environ)
            if args.fallback
            else None
        )
    except LLMConfigurationError as exc:
        print(exc.message, file=sys.stderr)
        return 2
    catalog = LiteLLMCatalog()
    try:
        contenders = [
            Contender(target, parse_strategy(args.set, args.profile, target)) for target in targets
        ]
    except ValidationError as exc:
        problem = exc.errors()[0]
        print(f"--set {problem['loc'][0]}: {problem['msg']}", file=sys.stderr)
        return 2
    backup = Contender(fallback, parse_strategy([], args.profile, fallback)) if fallback else None
    client = RetryingLLMClient(LiteLLMClient(), RetryPolicy())
    return asyncio.run(
        run_benchmark(
            client,
            catalog,
            contenders,
            questions,
            delay_seconds=args.delay,
            output=args.output,
            fallback=backup,
            explain=not args.skip_explanations,
            min_accuracy=args.min_accuracy,
            annotate=args.annotate,
            repeat=args.repeat,
            first_run=args.first_run,
        )
    )


if __name__ == "__main__":
    sys.exit(main())
