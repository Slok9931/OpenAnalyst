# Model benchmarks

How well language models answer questions about a dataset, where they fail, and which prompt options help them.

Measured on 2026-12-25 and 26. The local models ran with Ollama on GitHub-hosted runners (CPU only). Every setup ran **three times**, unless a table says otherwise; the tables show the mean and the lowest and highest run. [Raw numbers](https://github.com/Slok9931/OpenAnalyst/blob/main/backend/benchmarks/results.json), runs: [now](https://github.com/Slok9931/OpenAnalyst/actions/runs/51730751860), [before the vague check](https://github.com/Slok9931/OpenAnalyst/actions/runs/51730401392), [joins](https://github.com/Slok9931/OpenAnalyst/actions/runs/51732205180).

## Scores

| Model | Tidy data (48) | Messy data (26) | Joins (14) | Vague questions (22) |
|---|---|---|---|---|
| `qwen2.5-coder:1.5b` | 74% (34 to 36) | 23% (6 to 6) | 45% (6 to 7) | 22/22 |
| `qwen2.5-coder:3b` | 80% (36 to 40) | 44% (11 to 12) | 45% (6 to 7) | 22/22 |
| `qwen2.5-coder:7b` | 81% (38 to 39) | 53% (13 to 14) | 79% (11 to 11) | 22/22 |
| `llama3.1:8b` | 76% (36 to 37) | 44% (11 to 12) | 55% (7 to 8) | 22/22 |

A question passes if the **executed result** matches the known rows, whatever the SQL looks like. A vague question passes if the app asks what is meant.

- **Tidy data**: five clean tables, such as orders and employees.
- **Messy data**: a clinic, a truck fleet, a factory and a charity, made to look like real exports: cryptic column names, codes, `$` signs and stray spaces in values, `-999` for missing, a total row among the data, a month in each column.
- **Joins**: questions that need two or more files of one club.

Good scores on tidy data say little about real files: the same models lose 28 to 51 points on the messy ones.

## Hosted models

On the messy data only, because Groq's free plan allows 100 requests a day for each model and one run takes about 55.

| Model on Groq | Runs | Messy data (26) | Vague questions (12) | List price of one run |
|---|---|---|---|---|
| `qwen3.8-27b` | 2 | 85% (22 to 22) | 12/12 | $0.03 |
| `gpt-oss-120b` | 3 | 81% (21 to 21) | 12/12 | $0.02 |
| `gpt-oss-20b` | 3 | 77% (20 to 20) | 12/12 | $0.01 |

The best local model reaches 53% here. The gaps between the three are one question each, which is too little to rank them.

- **What they miss:** the same few questions every time. 23 of the 41 failures are values that were not cleaned, such as department names with stray spaces, and 12 are filters.
- **Rate limits:** Groq refused one request in the second Qwen run, which counts as wrong. Two more Qwen runs lost four and [three](https://github.com/Slok9931/OpenAnalyst/actions/runs/51931670673) questions that way (each scored 20 of 26) and are left out. Every question that Qwen did answer had the same result in all four runs.
- **Runs:** [1](https://github.com/Slok9931/OpenAnalyst/actions/runs/51734240584), [2](https://github.com/Slok9931/OpenAnalyst/actions/runs/51735862955), [3](https://github.com/Slok9931/OpenAnalyst/actions/runs/51756915368), [4](https://github.com/Slok9931/OpenAnalyst/actions/runs/51844092911), [5](https://github.com/Slok9931/OpenAnalyst/actions/runs/51886168443)

## Why answers fail

These are the local models.

The first difference between the model's query and the reference query, counted over all three runs. It is a lead for a person, not a proof.

| Messy data | 1.5b | 3b | 7b | llama 8b | All |
|---|---|---|---|---|---|
| Wrong or missing filter | 17 | 24 | 9 | 18 | 68 |
| Values not cleaned (spaces, case, symbols) | 12 | 15 | 6 | 9 | 42 |
| No query that runs | 27 | 0 | 6 | 6 | 39 |
| Wrong calculation | 3 | 3 | 10 | 11 | 27 |
| Wrong column or grouping | 1 | 2 | 0 | 0 | 3 |
| Other | 0 | 0 | 6 | 0 | 6 |

On tidy data the filter also leads (46 of the 130 failures), followed by the grouping and the calculation (22 each). For joins, most failures are queries that never ran (44 of 74).

## Vague questions, before and after

"Who is our best employee?" has no answer until someone says what "best" means. Models guess. The app now looks for such questions itself, before a model is asked, and offers the columns that could be meant.

| Model | Before | After | Clear questions before | after |
|---|---|---|---|---|
| `qwen2.5-coder:1.5b` | 0/22 | 22/22 | 40.7/74 | 41.3/74 |
| `qwen2.5-coder:3b` | 0/22 | 22/22 | 50.7/74 | 49.7/74 |
| `qwen2.5-coder:7b` | 6.7/22 | 22/22 | 50.3/74 | 52.3/74 |
| `llama3.1:8b` | 0/22 | 22/22 | 48.0/74 | 47.7/74 |

Read the 22/22 with care. It is a rule in code, so every model and every run gets the same result, and ten of the questions were known while it was written. The other twelve were not: on the first try it caught all twelve, but also asked about one clear question of 26 ("best June output", for a column named `Jun`), which was then fixed. Real users will find wordings that it misses.

## Which options help

Measured on 2026-12-23 with older prompts, on tidy data and in **single runs**, so differences of a few points mean little. Each row adds one option to the profile, on `qwen2.5-coder:3b`. A plain prompt without the profile scored 23/48 (48%) there. [Run](https://github.com/Slok9931/OpenAnalyst/actions/runs/51339729000)

| Setup | Correct | Tokens |
|---|---|---|
| Profile without voting (3 examples, temperature 0) | 37/48 (77%) | 71,249 |
| + voting on 3 results (`samples=3`) | 41/48 (85%) | 103,869 |
| + repeated column names (`list_columns=true`) | 35/48 (73%) | 75,604 |
| + planning step (`plan=true`) | 32/48 (67%) | 83,036 |
| + JSON-schema output (`output=json_schema`) | 23/48 (48%) | 70,476 |
| + query-spec mode (`mode=spec`) | 10/48 (21%) | 113,884 |

- **Voting** gave the best score. The app uses it for models of up to 4B parameters, on hard questions only. It was measured on the 3B model; using it for the 1.5B model is an assumption.
- **JSON-schema output** made the model write simpler and more often wrong queries.
- **Query-spec mode** is the opposite of what we expected. The forms compile correctly, but the models leave filters and groupings empty. With `qwen2.5-coder:1.5b` it scored 2/48 (4%).

Options that lowered the score stay available for experiments and are off by default. See [strategy.py](https://github.com/Slok9931/OpenAnalyst/blob/main/backend/app/llm/strategy.py).

## Known limits

- **The messy tables are made up.** They copy problems of real exports, but no list of problems is complete.
- **Hosted models were only measured on messy data**, and from one provider.
- **Small differences are noise.** Runs of the same setup differ by up to 4 questions.
- **Not measured on their own:** the improved schema context, which is in every row above, and the backup model.
- **Latency is not listed**, because shared runners vary too much.

## Run it

From `backend/`:

```bash
python -m benchmarks.run --model ollama/qwen2.5-coder:3b                      # what the app uses
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --profile plain      # the baseline
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --set samples=1      # change one option
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --suite hard         # messy data; "tables" for joins
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --repeat 3           # mean and range
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --fallback openai/<model>
```

To run hosted models from GitHub, store the key as a secret such as `GROQ_API_KEY` and start the **Benchmark** workflow with, for example, `groq/openai/gpt-oss-20b` under `hosted`.

A 7B model needs about 16 GB of RAM to run comfortably next to other apps. On a smaller machine, use the Benchmark workflow in GitHub Actions.

## When you change a prompt

1. A backend test fails, because the prompts no longer match the ones that were measured.
2. Start the **Benchmark** workflow from the Actions tab, on your branch, with the suites `standard hard tables`. It runs each model three times.
3. Download the reports with `gh run download <run id> -D <folder>`. `python -m benchmarks.collect <folder>` prints the tables, and `--json` the numbers to record.
4. Update `benchmarks/results.json` and this page with the new numbers. `python -m benchmarks.fingerprint` prints the new `prompt_fingerprint`.

The prompt that words the answer is not part of this. It runs after the rows are judged, so it cannot change a score.

Pull requests that touch the prompts also run `qwen2.5-coder:3b` and fail if any part of the run scores below 40%, counting vague questions. The same check runs every Monday.
