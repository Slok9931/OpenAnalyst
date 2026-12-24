"""Many people at once: sign up, upload, then ask, query and look around.

    python -m demo.model                      # a stand-in model, in another terminal
    python -m scripts.load_test http://localhost:8001 --users 20 --seconds 30

Only use it on a server you own. It creates accounts (load-...@example.com) and removes their data.
Start the server with a high RATE_LIMIT_REQUESTS, because all requests come from one address.
"""

import argparse
import asyncio
import random
import statistics
import time
from collections import Counter, defaultdict
from typing import Any
from uuid import uuid4

import httpx

from demo.model import MODELS, PORT

QUESTIONS = ("Total amount by region", "Average amount by method", "How many rows are there?")
SQL = "SELECT region, SUM(amount) AS total FROM dataset GROUP BY region"


def make_csv(rows: int) -> bytes:
    pick = random.Random(1)
    lines = ["day,region,method,amount"]
    for n in range(rows):
        place, method = pick.choice(("north", "south", "east")), pick.choice(("card", "upi"))
        lines.append(
            f"2024-{n % 12 + 1:02d}-{n % 28 + 1:02d},{place},{method},{pick.random()*99:.2f}"
        )
    return "\n".join(lines).encode()


class Report:
    def __init__(self) -> None:
        self.times: dict[str, list[float]] = defaultdict(list)
        self.problems: Counter[str] = Counter()

    def show(self, seconds: float) -> None:
        print(f"{'request':<12}{'count':>7}{'per s':>8}{'median':>9}{'95%':>9}{'worst':>9}  (ms)")
        for name, times in self.times.items():
            ordered = sorted(times)
            most = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
            print(
                f"{name:<12}{len(times):>7}{len(times) / seconds:>8.1f}"
                f"{statistics.median(times):>9.0f}{most:>9.0f}{ordered[-1]:>9.0f}"
            )
        for problem, count in self.problems.most_common():
            print(f"PROBLEM {count} x {problem}")


async def person(url: str, model: str, csv: bytes, until: float, report: Report) -> None:
    async with httpx.AsyncClient(base_url=f"{url}/api/v1", timeout=120) as client:

        async def send(name: str, method: str, path: str, **options: Any) -> httpx.Response | None:
            started = time.perf_counter()
            try:
                response = await client.request(method, path, **options)
            except httpx.HTTPError as error:
                report.problems[f"{name}: {type(error).__name__}"] += 1
                return None
            report.times[name].append((time.perf_counter() - started) * 1000)
            if response.status_code >= 400:
                report.problems[f"{name}: {response.status_code} {response.text[:100]}"] += 1
                return None
            if name == "ask" and "event: done" not in response.text:
                report.problems[f"ask: {response.text[-160:]!r}"] += 1
            return response

        account = {"email": f"load-{uuid4().hex}@example.com", "password": uuid4().hex}
        joined = await send("sign up", "POST", "/auth/register", json=account)
        if joined is None:
            return
        client.headers["Authorization"] = f"Bearer {joined.json()['access_token']}"
        files = {"file": ("load.csv", csv, "text/csv")}
        added = await send("upload", "POST", "/datasets", files=files)
        if added is None:
            return
        dataset = f"/datasets/{added.json()['id']}"
        provider = {"provider": "openai_compatible", "model": MODELS[0], "api_base": model}
        while time.monotonic() < until:
            question = {"question": random.choice(QUESTIONS), "provider": provider}
            await send("ask", "POST", f"{dataset}/ask", json=question)
            await send("query", "POST", f"{dataset}/query", json={"sql": SQL})
            await send("preview", "GET", f"{dataset}/preview?limit=50")
            await send("list", "GET", "/datasets")
            await asyncio.sleep(random.random())  # People also read.
        await send("delete", "DELETE", dataset)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--users", type=int, default=20)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--model", default=f"http://localhost:{PORT}/v1")
    options = parser.parse_args()
    csv, report = make_csv(options.rows), Report()
    print(f"{options.users} people, {len(csv) / 1e6:.1f} MB each, {options.seconds} s")
    started = time.monotonic()
    people = [
        person(options.url, options.model, csv, started + options.seconds, report)
        for _ in range(options.users)
    ]
    await asyncio.gather(*people)
    report.show(time.monotonic() - started)
    raise SystemExit(1 if report.problems else 0)


if __name__ == "__main__":
    asyncio.run(main())
