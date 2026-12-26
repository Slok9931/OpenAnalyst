import asyncio
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from app.llm.errors import LLMAuthenticationError, LLMTimeoutError
from app.llm.strategy import Strategy
from app.llm.types import CompletionRequest, CompletionResponse, Usage
from benchmarks import run, runner
from benchmarks.collect import collect, scores
from benchmarks.failures import Cause, compare_queries
from benchmarks.runner import BenchmarkAborted, Contender, ModelReport, Status, run_model
from benchmarks.suite import SUITES, Question, load_suite, result_matches

SUITE = load_suite()
HARD = load_suite(SUITES["hard"])
TABLES = load_suite(SUITES["tables"])
COUNT = next(q for q in SUITE.questions if q.id == "orders-01")
TARGET = run.resolve_model("ollama/test-model", api_base=None, env={})


class NoCatalog:
    def find(self, catalog_provider: str, model: str) -> None:
        return None

    def chat_models(self, catalog_provider: str) -> dict:
        return {}


class FakeClient:
    def __init__(self, reply: Callable[[str, str], str]) -> None:
        self.reply = reply

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        system = request.messages[0].content
        prompt = next((m.content for m in request.messages[1:] if "<schema>" in m.content), "")
        if system.startswith("Choose how"):
            content = self.reply("route", prompt)
        elif system.startswith("You translate"):
            content = self.reply("sql", prompt)
        else:
            content = "Done."
        usage = Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        return CompletionResponse(content=content, model="test-model", usage=usage)


def perfect(kind: str, prompt: str) -> str:
    asked = prompt.rsplit("Question: ", 1)[1]
    question = next(
        q for q in (*SUITE.questions, *HARD.questions, *TABLES.questions) if q.question == asked
    )
    if question.expects_clarification:
        return "CLARIFY: What do you mean?" if kind == "route" else "CANNOT_ANSWER: unclear"
    return "SQL" if kind == "route" else f"```sql\n{question.sql}\n```"


def run_suite(client: FakeClient, questions: list[Question]) -> ModelReport:
    return asyncio.run(run_model(client, TARGET, NoCatalog(), questions))


def run_one(client: FakeClient) -> ModelReport:
    return run_suite(client, [COUNT])


def test_a_model_that_writes_the_reference_sql_scores_full_marks() -> None:
    report = run_suite(FakeClient(perfect), SUITE.questions)

    assert [(r.id, r.error) for r in report.results if r.status is not Status.CORRECT] == []
    assert report.accuracy == 1.0
    assert report.retries == 0
    assert report.cost_usd == 0.0
    assert report.total_tokens > 0


def test_the_hard_suite_can_be_answered_in_full() -> None:
    report = run_suite(FakeClient(perfect), HARD.questions)

    assert [(r.id, r.error) for r in report.results if r.status is not Status.CORRECT] == []
    assert report.score(vague=False) == (26, 26)
    assert report.score(vague=True) == (12, 12)


def test_questions_over_several_files_can_be_answered_in_full() -> None:
    prompts: list[str] = []

    def reply(kind: str, prompt: str) -> str:
        prompts.append(prompt)
        return perfect(kind, prompt)

    report = run_suite(FakeClient(reply), TABLES.questions)

    assert [(r.id, r.error) for r in report.results if r.status is not Status.CORRECT] == []
    assert all("Joins:" in prompt for prompt in prompts)


def test_a_different_query_with_a_different_result_is_wrong() -> None:
    client = FakeClient(
        lambda kind, _: "SQL" if kind == "route" else "SELECT COUNT(*) FROM dataset"
    )

    report = run_one(client)

    assert report.results[0].status is Status.WRONG
    assert report.accuracy == 0.0


def test_repairs_are_counted_as_retries() -> None:
    replies = iter(['SELECT "nope" FROM dataset', COUNT.sql])
    client = FakeClient(lambda kind, _: "SQL" if kind == "route" else next(replies))

    report = run_one(client)

    assert report.results[0].status is Status.CORRECT
    assert report.retries == 1


def test_a_model_that_never_writes_usable_sql_is_wrong_not_a_crash() -> None:
    client = FakeClient(lambda kind, _: "SQL" if kind == "route" else "no idea")

    result = (run_one(client)).results[0]

    assert result.status is Status.WRONG
    assert result.error
    assert result.retries == 2


def test_a_provider_failure_on_one_question_is_reported_as_an_error() -> None:
    def fail(kind: str, prompt: str) -> str:
        raise LLMTimeoutError("slow")

    report = run_one(FakeClient(fail))

    assert report.errors == 1
    assert report.results[0].error


def test_a_bad_key_stops_the_run() -> None:
    def fail(kind: str, prompt: str) -> str:
        raise LLMAuthenticationError("bad key")

    with pytest.raises(BenchmarkAborted):
        run_one(FakeClient(fail))


def test_extra_and_reordered_columns_are_accepted_within_limits() -> None:
    assert result_matches([["a", 1]], [[1, "a", 9]], ordered=True)
    assert result_matches([["2025-01-01"]], [["2025-01-01T00:00:00"]], ordered=True)
    assert not result_matches([["a", 1]], [["a"]], ordered=True)
    assert not result_matches([[1]], [[1, 2, 3, 4]], ordered=True)
    assert not result_matches([["a", 1], ["b", 2]], [["a", 2], ["b", 1]], ordered=False)


def test_model_names_and_keys_are_resolved_from_the_environment() -> None:
    target = run.resolve_model(
        "openrouter/vendor/model", api_base=None, env={"OPENROUTER_API_KEY": "secret"}
    )

    assert (target.spec.id, target.model) == ("openrouter", "vendor/model")
    assert target.config.api_key is not None
    assert target.config.api_key.get_secret_value() == "secret"


@pytest.mark.parametrize("value", ["gpt", "nobody/model", "openai/"])
def test_a_bad_model_argument_exits_cleanly(value: str, capsys: pytest.CaptureFixture) -> None:
    assert run.main(["--model", value]) == 2
    assert capsys.readouterr().err


def test_the_json_report_has_results_and_no_key(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    target = run.resolve_model(
        "openai/test-model", api_base=None, env={"OPENAI_API_KEY": "sk-very-secret"}
    )
    output = tmp_path / "report.json"

    code = asyncio.run(
        run.run_benchmark(
            FakeClient(perfect),
            NoCatalog(),
            [Contender(target)],
            [COUNT],
            delay_seconds=0,
            output=output,
        )
    )

    text = output.read_text(encoding="utf-8")
    summary = json.loads(text)["models"][0]["summary"]
    assert code == 0
    assert summary["accuracy"] == 1.0
    assert summary["cost_usd"] is None
    assert "sk-very-secret" not in text + "".join(capsys.readouterr())
    assert COUNT.id in text


def test_the_fallback_model_is_used_and_reported() -> None:
    client = FakeClient(lambda kind, _: "SQL" if kind == "route" else "no idea")

    class Fallback(FakeClient):
        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            chosen = perfect if "big" in request.config.model else client.reply
            return await FakeClient(chosen).complete(request)

    big = Contender(run.resolve_model("ollama/big", api_base=None, env={}))
    report = asyncio.run(
        run_model(Fallback(perfect), TARGET, NoCatalog(), [COUNT], fallback=big, explain=False)
    )

    assert report.accuracy == 1.0
    assert report.fallback == "ollama/big"
    assert report.summary()["escalated"] == 1


@pytest.mark.parametrize("option", ["nonsense=1", "samples=99", "mode=magic"])
def test_a_bad_strategy_option_exits_cleanly(option: str, capsys: pytest.CaptureFixture) -> None:
    assert run.main(["--model", "ollama/m", "--set", option]) == 2
    assert option.split("=")[0] in capsys.readouterr().err


def test_the_profile_is_the_starting_point_for_single_options() -> None:
    auto = run.parse_strategy(["examples=1"], "auto", TARGET)
    plain = run.parse_strategy(["examples=1"], "plain", TARGET)

    assert auto.examples == plain.examples == 1
    assert plain == Strategy(examples=1)
    assert auto.disable_thinking


def test_shards_cover_every_question_once() -> None:
    parts = [
        run.select_questions(
            SUITE.questions, datasets=None, difficulties=None, limit=None, shard=(part, 3)
        )
        for part in (1, 2, 3)
    ]

    ids = [question.id for part in parts for question in part]
    assert sorted(ids) == sorted(question.id for question in SUITE.questions)


def test_a_run_below_the_required_accuracy_fails(capsys: pytest.CaptureFixture) -> None:
    client = FakeClient(lambda kind, _: "SQL" if kind == "route" else "no idea")

    code = asyncio.run(
        run.run_benchmark(
            client,
            NoCatalog(),
            [Contender(TARGET)],
            [COUNT],
            delay_seconds=0,
            output=None,
            min_accuracy=0.5,
            annotate="small",
        )
    )

    printed = capsys.readouterr()
    assert code == 1 and "below 50.0%" in printed.err
    notice = next(line for line in printed.out.splitlines() if line.startswith("::notice"))
    assert json.loads(notice.split("::", 2)[2])["missed"][COUNT.id][0] == "wrong"


def test_a_notice_fits_the_limit_when_every_question_is_missed() -> None:
    client = FakeClient(lambda kind, _: "SQL" if kind == "route" else "SELECT 1 -- " + "x" * 300)
    report = run_suite(client, SUITE.questions)

    notice = run.format_annotation(report, "bad").split("::", 2)[2]

    assert len(notice) <= run.MAX_NOTICE_CHARS
    assert json.loads(notice)["questions"] == len(SUITE.questions)


REFERENCE = "SELECT region, SUM(amount) FROM dataset WHERE status = 'paid' GROUP BY region"


@pytest.mark.parametrize(
    ("sql", "cause"),
    [
        ("SELECT region, SUM(amount) FROM dataset GROUP BY region", Cause.FILTER),
        (
            "SELECT region, SUM(amount) FROM dataset WHERE status = 'open' GROUP BY region",
            Cause.FILTER,
        ),
        ("SELECT SUM(amount) FROM dataset WHERE status = 'paid'", Cause.GROUPING),
        (
            "SELECT city AS region, SUM(amount) FROM dataset WHERE status = 'paid' GROUP BY 1",
            Cause.GROUPING,
        ),
        (
            "SELECT region, SUM(price) FROM dataset WHERE status = 'paid' GROUP BY region",
            Cause.COLUMN,
        ),
        (
            "SELECT region, AVG(amount) FROM dataset WHERE status = 'paid' GROUP BY 1",
            Cause.CALCULATION,
        ),
        (
            "SELECT region, SUM(amount) FROM dataset WHERE status = 'paid' AND amount > 5 GROUP BY 1",
            Cause.FILTER,
        ),
        (REFERENCE, Cause.OTHER),
        ("not sql at all (", Cause.OTHER),
    ],
)
def test_the_first_difference_from_the_reference_names_the_cause(sql: str, cause: Cause) -> None:
    assert compare_queries(REFERENCE, sql) is cause


def test_a_missing_limit_is_found_but_the_apps_own_limit_is_not() -> None:
    top = "SELECT id FROM dataset ORDER BY price DESC LIMIT 3"

    assert compare_queries(top, top.replace("3", "1000")) is Cause.ORDER
    assert compare_queries("SELECT id FROM dataset", "SELECT id FROM dataset LIMIT 1000") is (
        Cause.OTHER
    )


@pytest.mark.parametrize(
    ("expected", "actual", "cause"),
    [
        (
            "SELECT COUNT(*) FROM dataset WHERE LOWER(TRIM(dept)) = 'icu'",
            "SELECT COUNT(*) FROM dataset WHERE LOWER(dept) = 'icu'",
            Cause.MESSY_VALUES,
        ),
        (
            "SELECT SUM(CAST(REPLACE(fee, '$', '') AS DOUBLE)) FROM dataset",
            "SELECT SUM(TRY_CAST(fee AS DOUBLE)) FROM dataset",
            Cause.MESSY_VALUES,
        ),
        (
            "SELECT COUNT(DISTINCT site) FROM dataset",
            "SELECT COUNT(site) FROM dataset",
            Cause.CALCULATION,
        ),
        (
            "SELECT ROUND(AVG(price), 1) FROM dataset",
            "SELECT ROUND(AVG(price)) FROM dataset",
            Cause.CALCULATION,
        ),
    ],
)
def test_uncleaned_values_and_other_numbers_have_their_own_cause(
    expected: str, actual: str, cause: Cause
) -> None:
    assert compare_queries(expected, actual) is cause


def test_causes_tell_a_needless_question_from_a_missing_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner, "find_vague", lambda *_: None)
    vague = next(q for q in SUITE.questions if q.expects_clarification)
    asks = FakeClient(lambda kind, _: "CLARIFY: Which one?")
    never = FakeClient(lambda kind, _: "SQL" if kind == "route" else COUNT.sql)
    refuses = FakeClient(lambda kind, _: "SQL" if kind == "route" else "CANNOT_ANSWER: no")

    assert run_one(asks).results[0].cause is Cause.ASKED_NEEDLESSLY
    assert run_suite(never, [vague]).results[0].cause is Cause.DID_NOT_ASK
    assert run_one(refuses).causes() == {"refused": 1}


def test_repeats_and_parts_are_joined_into_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    questions = [q for q in SUITE.questions if q.dataset == "orders"]
    for part in (1, 2):
        chosen = questions[part - 1 :: 2]
        output = tmp_path / f"standard auto--{part}.json"
        asyncio.run(
            run.run_benchmark(
                FakeClient(perfect),
                NoCatalog(),
                [Contender(TARGET)],
                chosen,
                delay_seconds=0,
                output=output,
                repeat=2,
            )
        )

    setups = collect(tmp_path)

    assert list(setups) == ["standard auto"]
    assert [(r.run, len(r.results)) for r in setups["standard auto"]] == [(1, 12), (2, 12)]
    line = run.format_runs(setups["standard auto"]).splitlines()[-1]
    assert "| 2 | 10.0/10 (100%), 10 to 10 | 2.0/2 (100%), 2 to 2 | - |" in line
    [row] = scores(setups)
    assert (row["correct"], row["questions"]) == ([10, 10], 10)
    assert (row["vague_asked"], row["vague_questions"]) == ([2, 2], 2)
    assert row["causes"] == {}
