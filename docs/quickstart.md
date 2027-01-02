# Quickstart

About 15 minutes, most of it downloads.

## 1. Start the app

=== "Docker"

    You need [Docker](https://docs.docker.com/get-docker/) and Git.

    ```bash
    git clone https://github.com/Slok9931/OpenAnalyst.git
    cd OpenAnalyst
    ./deploy/init-env.sh
    docker compose up -d --build
    ```

    Open <http://localhost>. This runs the app the way a public server does, so models on your own
    computer, database imports and Python analysis are off. Use the other tab for those.

=== "Without Docker"

    You need Python 3.11 or newer, Node.js 22.12 or newer, and Git.

    ```bash
    git clone https://github.com/Slok9931/OpenAnalyst.git
    cd OpenAnalyst/backend
    python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -e .
    cp .env.example .env
    alembic upgrade head
    uvicorn app.main:app --port 8000
    ```

    In a second terminal, from the `OpenAnalyst` folder:

    ```bash
    cd frontend
    npm install
    cp .env.example .env
    npm run dev
    ```

    Open <http://localhost:5173>.

## 2. Create an account

It exists only in your copy of the app. Any email works, because no mail is sent. If you forget the password, [reset it from the terminal](faq.md#i-forgot-my-password).

## 3. Add data

Open **Datasets** and drop a CSV, TSV, Excel, JSON or Parquet file on the page. No file at hand? Use one from
the `sample_data` folder, such as `store_orders.csv`.

You can also upload a gzip-compressed CSV directly. For example, `store_orders.csv.gz` creates
the dataset `store_orders`. Both the compressed file and the unpacked CSV must fit the upload limit.

The **Data**, **Profile**, **Insights** and **Analyse** tabs work right away, without a model.

## 4. Connect a model

Open **Settings → Model providers**, choose a provider, paste your key, type a model name and press
**Test connection**. Then save it. [Where to get a key](providers.md#get-a-key).

No key? [Use a local model](local-models.md), which is free.

## 5. Ask

Open the dataset and ask, for example with `store_orders.csv`:

> Which region brings in the most revenue?

Under the answer, switch between **Chart**, **Table** and **SQL**. Press **Pin** to keep the chart on a
dashboard, or **Export** for a notebook, a script or a report.

## If something does not work

| You see | Do this |
|---|---|
| "Cannot reach the server" | Check that the first terminal still runs, and that `NEXT_PUBLIC_API_URL` in `frontend/.env` is `http://localhost:8000` |
| "Port is already allocated" | Another program uses port 80. Set `HTTP_PORT=8088` in `.env`, run `docker compose up -d` again, and open <http://localhost:8088> |
| An error under the question | [What each error means](providers.md#error-codes) |
| Anything else | [Ask for help](https://github.com/Slok9931/OpenAnalyst/issues/new/choose) |
