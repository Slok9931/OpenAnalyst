# Questions and answers

## Does my data leave my computer?

Your files stay on the server that runs the app, which is your own computer if you started it there.
What a model gets is your question, the names and types of the columns, a few statistics and sample
values, and up to 50 rows of the result, so that it can describe it. With a
[local model](local-models.md) that stays with you too. To hide names, emails and phone numbers from a
model, turn on [Privacy](features.md#hiding-personal-data) for the dataset.

## What does it cost?

The app is free to run. A provider bills you for each question at its own price, usually well under a
cent with a small model. **Usage** shows an estimate. Local models cost nothing. A hosted copy can
[sell a Pro plan](payments.md), which is off unless its owner turns it on.

## Can I trust the answers?

The figures come from a database, not from the model, and numbers in the text are checked against the
result. What can go wrong is the query: a model can misread the question. The app lists what it assumed,
and shows the SQL. Look at both before an important decision. Our [benchmarks](benchmarks.md) show how
often each model gets it right.

## Which model should I use?

Start with a small, cheap one. The app is built for them, and a larger one can be set as a backup that
is asked only when the first fails.

## How large can a file be?

200 MB by default, 50 MB with Docker, and 50 million rows. Change it with `MAX_UPLOAD_MB`. A result shows
at most 1,000 rows, and the answer says when it was cut off.

## Can it change or delete my data?

Not by asking. Only queries that read are allowed. The **Prepare** tab makes changes that you approve one
by one, and you can undo each of them, because the original is kept.

## Why can I not use Ollama with Docker?

The Docker setup is made for servers that strangers can reach, where nobody should make the server call
an address they choose. On your own computer, start it [without Docker](quickstart.md#1-start-the-app).

## I forgot my password

No mail is sent, so there is no reset link. If you run the app yourself, set a new one with
`python -m app.reset_password you@example.com` in `backend/`, or with
`docker compose exec backend python -m app.reset_password you@example.com`.

## How do I delete my account?

**Settings → Account → Delete account**. [What happens to the data](data.md#deleting-an-account).
