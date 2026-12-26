# Contributing

Bug reports, ideas and questions are as welcome as code.
[Open an issue](https://github.com/Slok9931/OpenAnalyst/issues/new/choose) and pick the form that fits.
Report security problems [privately](SECURITY.md).

## Before you write code

For a small fix, open a pull request. For anything larger, open an issue first, so that nobody spends a
weekend on something that does not fit. [PLAN.md](PLAN.md) shows what is done and what is next.

## Set up

You need Python 3.11 or newer and Node.js 22.12 or newer. The [quickstart](docs/quickstart.md) starts the app.
Then add the tools for development:

```bash
cd backend
pip install -e ".[dev]"
pre-commit install
```

You need no API key. `python -m demo.model` runs a stand-in model, and the
[README](README.md#look-around-with-demo-data) shows how to fill an account with sample data.

## Check your change

```bash
# In backend/
pre-commit run --all-files
pytest tests/test_dashboards.py     # the part you changed
pytest                              # everything, a few minutes

# In frontend/
npm run lint && npm test -- --run
npm run e2e                         # in a browser, about a minute
```

Tests that need Docker are skipped when it is not running. GitHub runs everything again on your pull request.

| If you change | Also do this |
| --- | --- |
| A route or its schema | Run `npm run api:generate` in `frontend/`, and commit the result |
| A database model | Add a migration in `backend/migrations/versions/` |
| A route that needs no sign-in | Add it to `PUBLIC_API_PATHS` and to the list in `tests/test_attacks.py` |
| A prompt | Run the [benchmark](docs/benchmarks.md) before and after, and put both results in the pull request |
| A setting | Add it to `backend/.env.example` and to the table in the README |

## Rules that keep answers trustworthy

- **Code computes the numbers.** A model writes queries and words. It never supplies a figure.
- **A model's SQL is untrusted.** It goes through `app/data/sql_validator.py`, and Python only runs in the
  [sandbox](docs/decisions/0002-sandbox.md).
- **Keys never reach a log, an error message or the database in plain text.**
- **Every query for data checks its owner.**

## Pull requests

- Branch from `dev` and open the pull request against `dev`.
- One topic for each pull request, with a test that fails without your change.
- Start the title with `feat:`, `fix:`, `docs:`, `test:` or `ci:`, like the existing commits.

By contributing you agree that your work is published under the [MIT License](LICENSE).
