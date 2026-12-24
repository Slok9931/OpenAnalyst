# Model benchmarks

How well small local models answer questions about a dataset, and which prompt options help them.

Measured on 2026-12-23 on GitHub-hosted runners (CPU only) with Ollama. [Full run](https://github.com/Slok9931/OpenAnalyst/actions/runs/51339729000) · [raw numbers](https://github.com/Slok9931/OpenAnalyst/blob/main/backend/benchmarks/results.json)

## Before and after

| Model | Plain prompt | Automatic profile | SQL retries |
|---|---|---|---|
| `qwen2.5-coder:1.5b` | 16/48 (33%) | 33/48 (69%) | 22 → 14 |
| `qwen2.5-coder:3b` | 23/48 (48%) | 37/48 (77%) | 31 → 8 |
| `qwen2.5-coder:7b` | 36/48 (75%) | 38/48 (79%) | 10 → 10 |
| `llama3.1:8b` | 27/48 (56%) | 36/48 (75%) | 14 → 7 |

Scores count the 48 questions that have one correct answer. A question passes if the **executed result** matches the known rows, whatever the SQL looks like.

- **Plain prompt** is one unconstrained request with the provider's default temperature.
- **Automatic profile** adds three similar worked examples and sets the temperature to 0. This table was measured before voting was turned on for models of up to 4B parameters, so it does not include voting.

## Which options help

Each row adds one option to the profile, on `qwen2.5-coder:3b`.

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

- **Vague questions are not solved.** Ten more questions, such as "Who is our best employee?", pass only if the model asks what is meant. With the automatic profile, three of the four models passed none of them and `qwen2.5-coder:7b` passed 3.
- **Small differences are noise.** Each setup ran once, and one question is about 2 points. The gain for `qwen2.5-coder:7b` is within that noise.
- **No hosted models yet.** They need an API key. Until then, their profile is based on the local results.
- **Not measured on their own:** the improved schema context, which is in every row above, and the backup model.
- **Latency is not listed**, because shared runners vary too much.

## Run it

From `backend/`:

```bash
python -m benchmarks.run --model ollama/qwen2.5-coder:3b                      # what the app uses
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --profile plain      # the baseline
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --set samples=1      # change one option
python -m benchmarks.run --model ollama/qwen2.5-coder:3b --fallback openai/<model>
```

A 7B model needs about 16 GB of RAM to run comfortably next to other apps. On a smaller machine, use the Benchmark workflow in GitHub Actions.

## When you change a prompt

1. A backend test fails, because the prompts no longer match the ones that were measured.
2. Start the **Benchmark** workflow from the Actions tab, on your branch. It runs every model and option.
3. Update `benchmarks/results.json` and this page with the new numbers. `python -m benchmarks.fingerprint` prints the new `prompt_fingerprint`.

The prompt that words the answer is not part of this. It runs after the rows are judged, so it cannot change a score.

Pull requests that touch the prompts also run `qwen2.5-coder:3b` and fail if any part of the run scores below 40%, counting vague questions. The same check runs every Monday.
