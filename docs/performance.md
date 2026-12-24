# Performance

Measured on an 8 GB Apple laptop with one API process and SQLite, in December 2026. Use the numbers
to compare changes, not as a promise for your server.

## Many people at once

`python -m scripts.load_test <address>` lets people sign up, upload 50,000 rows each, and then ask,
query and look around. The answers come from the stand-in model, which waits about as long as a fast
real one. Nothing failed in either run.

| People at once | Answers per second | Median answer | 95% within | Median edited query | API memory |
|---|---|---|---|---|---|
| 20 | 5.5 | 1.9 s | 4.9 s | 50 ms | 305 MB |
| 40 | 9.7 | 2.0 s | 3.5 s | 73 ms | 421 MB |

The first run found that a chat kept its database connection while the model worked. The sixteenth
person made the server stop for 30 seconds. A connection is now given back before every model call,
and `test_connections.py` checks it.

## One large dataset

500,000 rows and 10 columns, 28 MB as CSV:

| What | Before | First time | Again |
|---|---|---|---|
| Upload and profile | 1.7 s | 1.7 s | |
| Prepare tab | 4.3 s | 0.7 s | 2 ms |
| Insights | 0.8 s | 0.9 s | 2 ms |
| Preview, charts, a query | under 50 ms | | |

Insights and cleaning suggestions are remembered until the data changes. Everything else that is
slow to compute, such as the profile, is stored with the dataset.

## Limits that protect the server

At most 4 queries run at a time, each for 10 seconds with 512 MB. Two Python analyses run at a time,
each for 30 seconds with 512 MB. Others wait up to 10 seconds and are then told the server is busy.
