import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.llm.capabilities import ModelCatalog, get_model_capabilities
from app.llm.client import LLMClient
from app.llm.errors import LLMConfigurationError
from app.llm.litellm_catalog import LiteLLMCatalog
from app.llm.litellm_client import LiteLLMClient
from app.llm.providers import build_llm_config, get_provider
from app.llm.resolver import ResolvedProvider
from app.llm.retry import RetryingLLMClient, RetryPolicy
from app.llm.strategy import DEFAULT_STRATEGY, Strategy, choose_strategy
from app.llm.text_to_sql import PROMPT_VERSION
from benchmarks.runner import BenchmarkAborted, Contender, ModelReport, QuestionResult, run_model
from benchmarks.suite import Difficulty, Question, load_suite


def resolve_model(value: str, *, api_base: str | None, env: Mapping[str, str]) -> ResolvedProvider:
    provider, separator, model = value.partition("/")
    if not separator or not model.strip():
        raise LLMConfigurationError("Use --model <provider>/<model>")
    spec = get_provider(provider)
    api_key = env.get(f"{spec.id.upper().replace('-', '_')}_API_KEY") or None
    config = build_llm_config(spec.id, model, api_key=api_key, api_base=api_base)
    return ResolvedProvider(spec=spec, model=model.strip(), config=config)


def parse_strategy(
    options: Sequence[str], profile: str, target: ResolvedProvider, catalog: ModelCatalog
) -> Strategy:
    """The model's own profile, or the plain prompt, with single options changed."""
    base = DEFAULT_STRATEGY
    if profile == "auto":
        capabilities = get_model_capabilities(target.spec, target.model, catalog)
        base = choose_strategy(target.spec, target.model, capabilities)
    changes = dict(option.partition("=")[::2] for option in options)
    return Strategy.model_validate(base.model_dump() | changes)


def select_questions(
    questions: Sequence[Question],
    *,
    datasets: Sequence[str] | None,
    difficulties: Sequence[str] | None,
    limit: int | None,
) -> list[Question]:
    selected = [
        question
        for question in questions
        if (not datasets or question.dataset in datasets)
        and (not difficulties or question.difficulty.value in difficulties)
    ]
    return selected[:limit]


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


def write_report(path: Path, reports: Sequence[ModelReport]) -> None:
    payload = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "prompt_version": PROMPT_VERSION,
        "models": [
            {
                "provider": report.provider,
                "model": report.model,
                "fallback": report.fallback,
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
) -> int:
    reports: list[ModelReport] = []
    failed = False
    for contender in contenders:
        target = contender.target
        print(f"{target.spec.id}/{target.model}", file=sys.stderr, flush=True)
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
                on_result=_progress,
            )
        except BenchmarkAborted as exc:
            print(f"Stopped: {exc}", file=sys.stderr)
            failed = True
            continue
        reports.append(report)
        if output:
            write_report(output, reports)
    if reports:
        print(format_report(reports))
    return 1 if failed else 0


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.run",
        description="Run the benchmark. API keys are read from <PROVIDER>_API_KEY.",
    )
    parser.add_argument("--model", action="append", required=True, help="provider/model")
    parser.add_argument("--fallback", help="provider/model to ask if --model fails or is unsure")
    parser.add_argument("--api-base", help="base URL for every --model in this run")
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--difficulty", action="append", choices=[d.value for d in Difficulty])
    parser.add_argument("--limit", type=int)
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
    if args.delay < 0:
        parser.error("--delay cannot be negative")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    questions = select_questions(
        load_suite().questions,
        datasets=args.dataset,
        difficulties=args.difficulty,
        limit=args.limit,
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
            Contender(target, parse_strategy(args.set, args.profile, target, catalog))
            for target in targets
        ]
    except ValidationError as exc:
        problem = exc.errors()[0]
        print(f"--set {problem['loc'][0]}: {problem['msg']}", file=sys.stderr)
        return 2
    backup = (
        Contender(fallback, parse_strategy([], args.profile, fallback, catalog))
        if fallback
        else None
    )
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
        )
    )


if __name__ == "__main__":
    sys.exit(main())
