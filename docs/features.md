# Feature guide

How the product features behave, and where their limits are.

## Answers

An answer starts with the direct reply and its key figure. When the result supports it, up to three points follow about what stands out, and then questions to ask next. Click one to ask it.

- The server works out the figures that need arithmetic (highest, lowest, totals, shares and changes over time) and gives them to the model, which is told not to calculate anything itself.
- A total or a share appears only if the rows cover everything the query reads. Averages, distinct counts and "top 10" lists get none, and a total of rounded values is marked "about".
- Every number written in digits is checked against the result, those figures, the question and the query. If one has no source, the model tries once more. After that you see the server's own figures instead. The check does not notice a real number next to the wrong label, so look at the table for important decisions.
- The model is told not to give reasons, because the data shows what happened and not why.

### Vague questions

"Which region is best?" has no single answer, so the app asks what "best" means before it writes a query, and offers measures from your data to pick from. It asks once. If you reply in your own words, or write "you decide", it goes on with that.

Fixed rules find these questions, not the model, so it works the same with small models. They look for judging words, such as "best", "fair" or "should we", in a question that names no measure. Later questions in a chat are not checked, because they can refer to what came before.

### Combining datasets

Press **Combine** below the question and choose up to three more datasets. The open one stays the main table. The app compares columns that could link the files, checks how many of their values match, and tells the model which ones to use. The query, the chart, a pin and an export all remember the files they came from.

- Below the answer you can read whether the join leaves out rows that have no match.
- Look at the query when a value repeats in both files, such as a city in a list of customers and in a list of goals. A wrong join there counts rows twice.
- Datasets with [hidden personal data](#hiding-personal-data) cannot be combined yet. Python analysis and model comparison use one dataset.

## Insights

The **Insights** tab is calculated from the full dataset without a model. It looks for groups that differ, trends, unusual values, columns that move together and data problems. If few of these exist, it adds cards marked **Overview** that describe the main columns.

Dates stored as text are read even if a column mixes formats, but only when the column shows which part is the day. Otherwise those dates are left out and counted. To turn such a column into real dates for questions and forecasts too, apply the fix in the **Prepare** tab. If the day and month could be either way round, it offers both readings and leaves the choice to you. A dataset needs at least 10 rows.

## Dashboards

Press **Pin** under an answer, an insight or a compared model. A pin stores the query, and the server runs it itself, so a chart always comes from the data. Drag the handle to move a chart, or focus it and use Space and the arrow keys.

**Refresh** runs every query again. If one fails, for example because a column was removed, the last result stays and the reason is shown. Notes are removed when the numbers change, because they described the old ones. A dashboard holds up to 30 charts.

### Sharing

A link gives read access to one dashboard until it expires (1 to 90 days in the app, up to 365 through the API) or is revoked. Visitors see titles, notes, charts and the rows behind them, including later changes. They do not see SQL, files, chats or your account. The link is shown once: the server only keeps a hash of it.

### Reports

**Export** makes one HTML file that works offline, or opens the print dialog, where you can save a PDF. Reports include the queries, unlike shared links. Tables show the first 100 rows. Charts drawn by Python analysis appear only in the app.

## Importing data

| Source | What you need | What is copied |
|---|---|---|
| PostgreSQL, MySQL, MariaDB | Host, database, user and password of a user who may read | One table or view, without binary columns |
| Google Sheets | A link that "Anyone with the link" can view | The tab that is open in the link |

- The data is copied once. Import again to get newer rows.
- Database sessions are read-only, and the password is used once and never saved. A user with read-only rights is still the safest choice.
- "Refuse an unencrypted connection" requires encryption, but does not check the server's certificate.
- Imports have the same size limit as uploads (`MAX_UPLOAD_MB`). For a larger table, create a view with fewer rows or columns.
- The server opens the connection. On a server shared with people you do not trust, set `DATABASE_CONNECTORS_ENABLED=false`, or they could probe your internal network.

## Metrics

A metric is a name and a formula over columns, such as `revenue` = `SUM(price × quantity)`. It is used for every dataset that has all its columns, whatever their upper and lower case. The **Definitions** tab of a dataset lists which metrics it uses, and why others do not fit. The model is told the formula, but it writes the query, so check the SQL for important numbers.

## Comparing models

**Compare models** asks two to four saved models the same question. "Same result" means the queries returned the same rows, in any order. It does not mean that the answer is right. Every model is billed as usual, and local models run one after the other to save memory.

## Hiding personal data

Turn it on per dataset in the **Privacy** tab. Columns that look like names, emails or phone numbers are selected for you, and you can pick others. Before a request leaves the server, their values become stand-ins such as `PERSON_1`. The server puts the real values back in the SQL, code and answer.

What is hidden:

- every value of the selected columns, in samples, results and database errors
- emails and phone numbers anywhere, including free text
- values of the selected columns that you type in a question: full names in any case, single names if they start with a capital

What is not hidden:

- names inside free text of columns you did not select
- single names typed in lower case
- column names, column descriptions and metric names
- phone numbers in unusual formats, or stored as plain digits in a column that is not selected

This lowers the risk but does not make data anonymous. For data that must not leave your machine, [run a local model](local-models.md).
