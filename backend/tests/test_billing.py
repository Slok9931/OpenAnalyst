import gzip
import hashlib
import hmac
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlalchemy import select

from app.api.v1.billing import get_razorpay
from app.billing.plans import as_utc
from app.billing.razorpay import Razorpay
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.main import app
from app.models import Payment, User
from tests.test_ask_endpoint import sign_up, upload

BILLING = "/api/v1/billing"
SECRET, HOOK_SECRET = "made-up-secret", "made-up-hook-secret"


class FakeRazorpay:
    """Answers like Razorpay's API, from orders and payments held here."""

    def __init__(self) -> None:
        self.orders: list[dict[str, Any]] = []
        self.payments: dict[str, dict[str, Any]] = {}
        self.down = False

    def pay(self, order_id: str, status: str = "captured", **changes: Any) -> dict[str, Any]:
        order = next(order for order in self.orders if order["id"] == order_id)
        entity = {
            "id": f"pay_{order_id}",
            "order_id": order_id,
            "amount": order["amount"],
            "currency": order["currency"],
            "status": status,
            "captured": status == "captured",
            "amount_refunded": 0,
            **changes,
        }
        self.payments[order_id] = entity
        return entity

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down")
        assert request.headers["authorization"].startswith("Basic ")
        path = request.url.path.removeprefix("/v1/").split("/")
        if path == ["orders"]:
            order = {"id": f"order_{len(self.orders)}", **json.loads(request.content)}
            self.orders.append(order)
            return httpx.Response(200, json=order)
        if path[0] == "orders":
            found = self.payments.get(path[1])
            return httpx.Response(200, json={"items": [found] if found else []})
        payment = next(p for p in self.payments.values() if p["id"] == path[1])
        assert path[2] == "capture" and json.loads(request.content)["amount"] == payment["amount"]
        payment.update(status="captured", captured=True)
        return httpx.Response(200, json=payment)


def use_settings(**values: Any) -> None:
    settings = Settings(
        _env_file=None,
        **{
            "razorpay_key_id": "rzp_test_x",
            "razorpay_key_secret": SECRET,
            "razorpay_webhook_secret": HOOK_SECRET,
            **values,
        },
    )
    app.dependency_overrides[get_settings] = lambda: settings


@pytest.fixture
def razorpay(client: TestClient) -> Iterator[FakeRazorpay]:
    fake = FakeRazorpay()
    use_settings()
    app.dependency_overrides[get_razorpay] = lambda: Razorpay(
        "rzp_test_x", SECRET, httpx.MockTransport(fake)
    )
    yield fake


def sign(message: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def order(client: TestClient, headers: dict[str, str], period: str = "monthly") -> str:
    response = client.post(f"{BILLING}/orders", headers=headers, json={"period": period})
    assert response.status_code == 201, response.text
    return response.json()["order_id"]


def verify(client: TestClient, headers: dict[str, str], order_id: str, secret: str = SECRET):  # type: ignore[no-untyped-def]
    payment_id = f"pay_{order_id}"
    signature = sign(f"{order_id}|{payment_id}".encode(), secret)
    body = {"order_id": order_id, "payment_id": payment_id, "signature": signature}
    return client.post(f"{BILLING}/verify", headers=headers, json=body)


def hook(client: TestClient, entity: dict[str, Any], secret: str = HOOK_SECRET) -> int:
    body = json.dumps({"event": "x", "payload": {"payment": {"entity": entity}}}).encode()
    headers = {"X-Razorpay-Signature": sign(body, secret)}
    return client.post(f"{BILLING}/webhook", content=body, headers=headers).status_code


def billing(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    return client.get(BILLING, headers=headers).json()


def days_left(client: TestClient, headers: dict[str, str]) -> int:
    until = datetime.fromisoformat(billing(client, headers)["pro_until"])
    return round((as_utc(until) - datetime.now(UTC)).total_seconds() / 86400)


def session():  # type: ignore[no-untyped-def]
    return next(app.dependency_overrides[get_db]())


def test_without_keys_everything_is_included(client: TestClient) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    headers = sign_up(client, "a@example.com")
    body = billing(client, headers)
    assert (body["enabled"], body["plan"], body["prices"]) == (False, "pro", [])
    for _ in range(6):
        upload(client, headers)
    assert (
        client.post(f"{BILLING}/orders", headers=headers, json={"period": "monthly"}).status_code
        == 404
    )
    assert (
        client.post(f"{BILLING}/webhook", headers={"X-Razorpay-Signature": "x"}).status_code == 404
    )


def test_paying_starts_pro_once(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    assert billing(client, headers)["plan"] == "free"
    order_id = order(client, headers)
    assert razorpay.orders[0]["amount"] == 49900
    assert len(razorpay.orders[0]["receipt"]) <= 40
    entity = razorpay.pay(order_id)

    assert verify(client, headers, order_id).json()["plan"] == "pro"
    # The same payment again, from every side.
    assert verify(client, headers, order_id).status_code == 200
    assert hook(client, entity) == 204
    assert client.post(f"{BILLING}/check", headers=headers).status_code == 200

    assert days_left(client, headers) == 30
    [payment] = billing(client, headers)["payments"]
    assert (payment["status"], payment["amount"]) == ("paid", 49900)


def test_paying_early_adds_to_the_time_left(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    for period in ("monthly", "yearly"):
        order_id = order(client, headers, period)
        razorpay.pay(order_id)
        verify(client, headers, order_id)
    assert days_left(client, headers) == 395


def test_a_forged_or_unpaid_checkout_gives_nothing(
    client: TestClient, razorpay: FakeRazorpay
) -> None:
    headers = sign_up(client, "a@example.com")
    order_id = order(client, headers)
    # A right signature without money, then money with a wrong signature.
    assert verify(client, headers, order_id).json()["plan"] == "free"
    entity = razorpay.pay(order_id)
    assert verify(client, headers, order_id, "guess").status_code == 400
    assert hook(client, entity, "guess") == 400
    # A browser cannot choose the price.
    response = client.post(
        f"{BILLING}/orders", headers=headers, json={"period": "monthly", "amount": 1}
    )
    assert response.status_code == 422
    assert billing(client, headers)["plan"] == "free"


@pytest.mark.parametrize(
    "changes",
    [{"amount": 100}, {"currency": "USD"}, {"status": "failed", "captured": False}],
)
def test_a_payment_must_match_its_order(
    client: TestClient, razorpay: FakeRazorpay, changes: dict[str, Any]
) -> None:
    headers = sign_up(client, "a@example.com")
    entity = {**razorpay.pay(order(client, headers)), **changes}
    assert hook(client, entity) == 204
    assert billing(client, headers)["plan"] == "free"


def test_nobody_can_use_the_order_of_someone_else(
    client: TestClient, razorpay: FakeRazorpay
) -> None:
    owner, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    order_id = order(client, owner)
    razorpay.pay(order_id)
    assert verify(client, other, order_id).status_code == 404
    assert billing(client, other)["plan"] == "free"


def test_an_open_order_is_used_again(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    assert order(client, headers) == order(client, headers)
    assert order(client, headers, "yearly") != order(client, headers)
    assert len(razorpay.orders) == 2


def test_a_closed_tab_does_not_lose_the_payment(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    razorpay.pay(order(client, headers), "authorized")
    assert billing(client, headers)["has_open_payment"] is True

    body = client.post(f"{BILLING}/check", headers=headers).json()

    assert (body["plan"], body["has_open_payment"]) == ("pro", False)


def test_a_full_refund_takes_the_days_back(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    entity = razorpay.pay(order(client, headers))
    hook(client, entity)

    assert hook(client, {**entity, "amount_refunded": 100}) == 204
    assert billing(client, headers)["plan"] == "pro"
    for _ in range(2):
        hook(client, {**entity, "status": "refunded", "amount_refunded": entity["amount"]})
    # An old message that arrives late changes nothing.
    hook(client, entity)

    body = billing(client, headers)
    assert (body["plan"], body["payments"][0]["status"]) == ("free", "refunded")


def test_unknown_events_and_orders_are_accepted(client: TestClient, razorpay: FakeRazorpay) -> None:
    assert hook(client, {"order_id": "order_of_another_shop", "status": "captured"}) == 204
    for body in (b"{}", b"[]", b"not json", b'{"payload": {"payment": {"entity": null}}}'):
        headers = {"X-Razorpay-Signature": sign(body, HOOK_SECRET)}
        assert client.post(f"{BILLING}/webhook", content=body, headers=headers).status_code == 204


def test_razorpay_being_down_is_explained(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    razorpay.down = True
    response = client.post(f"{BILLING}/orders", headers=headers, json={"period": "monthly"})
    assert response.status_code == 502
    assert SECRET not in response.text
    assert session().scalar(select(Payment)) is None


def test_free_limits_and_what_pro_opens(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")

    def refused(response: httpx.Response) -> bool:
        if response.status_code != 402:
            return False
        return response.json()["error"]["code"] == "upgrade_required"

    datasets = [upload(client, headers) for _ in range(5)]
    boards = [
        client.post("/api/v1/dashboards", headers=headers, json={"name": "x"}) for _ in range(4)
    ]
    share = f"/api/v1/dashboards/{boards[0].json()['id']}/shares"
    attempts = {
        "dataset": lambda: client.post(
            "/api/v1/datasets", headers=headers, files={"file": ("a.csv", b"a\n1\n", "text/csv")}
        ),
        "sheet": lambda: client.post(
            "/api/v1/connectors/google-sheets/import", headers=headers, json={"url": "x"}
        ),
        "share": lambda: client.post(share, headers=headers, json={"expires_in_days": 1}),
        "compare": lambda: client.post(
            f"/api/v1/datasets/{datasets[0]}/compare", headers=headers, json={}
        ),
        "database": lambda: client.post(
            "/api/v1/connectors/database/tables", headers=headers, json={}
        ),
    }
    assert [board.status_code for board in boards] == [201, 201, 201, 402]
    # Requests with a wrong body may be refused for that first.
    assert refused(attempts["dataset"]()) and refused(attempts["share"]())

    hook(client, razorpay.pay(order(client, headers)))
    for name, attempt in attempts.items():
        assert not refused(attempt()), name

    # When Pro ends, what was made stays, and nothing can be added.
    db = session()
    user = db.scalar(select(User))
    user.pro_until = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert client.get("/api/v1/datasets", headers=headers).json()["total"] == 6
    assert refused(attempts["dataset"]())


def test_pro_only_tools(client: TestClient, razorpay: FakeRazorpay) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    provider = {"provider": "openai", "model": "gpt-4o-mini", "api_key": "sk-made-up"}
    connection = {"kind": "postgresql", "host": "h", "database": "d", "user": "u", "password": "p"}
    for path, body in (
        (f"datasets/{dataset}/compare", {"question": "q", "providers": [provider, provider]}),
        ("connectors/database/tables", connection),
        (
            "connectors/database/import",
            {"connection": connection, "schema_name": "s", "table": "t"},
        ),
    ):
        assert client.post(f"/api/v1/{path}", headers=headers, json=body).status_code == 402, path


@pytest.mark.parametrize("compressed", [False, True])
def test_free_file_size(
    client: TestClient, razorpay: FakeRazorpay, monkeypatch: pytest.MonkeyPatch, compressed: bool
) -> None:
    from app.api.v1.datasets import get_max_upload_bytes

    app.dependency_overrides[get_max_upload_bytes] = lambda: 50 * 1024 * 1024
    headers = sign_up(client, "a@example.com")
    big = b"a\n" + b"1\n" * (5 * 1024 * 1024)
    upload = (
        ("a.csv.gz", gzip.compress(big), "application/gzip")
        if compressed
        else ("a.csv", big, "text/csv")
    )
    response = client.post("/api/v1/datasets", headers=headers, files={"file": upload})
    assert response.status_code == 402
    assert "10 MB" in response.json()["error"]["message"]


def test_listed_accounts_always_have_pro(client: TestClient, razorpay: FakeRazorpay) -> None:
    use_settings(pro_emails=" Owner@example.com ,")
    assert billing(client, sign_up(client, "owner@example.com"))["plan"] == "pro"
    assert billing(client, sign_up(client, "b@example.com"))["plan"] == "free"


def test_half_a_setup_is_refused() -> None:
    for values in ({"razorpay_key_id": "x"}, {"razorpay_key_secret": SecretStr("x")}):
        with pytest.raises(ValidationError, match="RAZORPAY"):
            Settings(_env_file=None, **values)
    # Docker passes unset values as empty text.
    assert not Settings(
        _env_file=None, razorpay_key_id="", razorpay_key_secret="", razorpay_webhook_secret=""
    ).billing_enabled
