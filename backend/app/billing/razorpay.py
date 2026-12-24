"""The three Razorpay calls the app needs. https://razorpay.com/docs/api"""

import hashlib
import hmac
from typing import Any

import httpx

API = "https://api.razorpay.com/v1/"


class PaymentServiceError(Exception):
    """Razorpay could not be reached, or refused the request."""


def signature_matches(message: bytes, signature: str, secret: str) -> bool:
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode())


class Razorpay:
    def __init__(
        self, key_id: str, key_secret: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.key_id = key_id
        self._secret = key_secret
        self._http = httpx.Client(
            base_url=API, auth=(key_id, key_secret), timeout=15, transport=transport
        )

    @property
    def test_mode(self) -> bool:
        return self.key_id.startswith("rzp_test_")

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            response = self._http.request(method, path, json=body)
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as error:
            raise PaymentServiceError(f"Razorpay answered {error.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as error:
            raise PaymentServiceError(type(error).__name__) from None
        if not isinstance(data, dict):
            raise PaymentServiceError("Razorpay sent an unexpected answer")
        return data

    def create_order(self, amount: int, currency: str, receipt: str) -> str:
        body = {"amount": amount, "currency": currency, "receipt": receipt}
        order_id = self._call("POST", "orders", body).get("id")
        if not isinstance(order_id, str):
            raise PaymentServiceError("Razorpay sent no order")
        return order_id

    def captured_payment(self, order_id: str) -> dict[str, Any] | None:
        """The payment that settled an order. Money that is only authorized is collected first."""
        payments = self._call("GET", f"orders/{order_id}/payments").get("items") or []
        for payment in payments:
            if payment.get("status") == "captured":
                return dict(payment)
        for payment in payments:
            if payment.get("status") == "authorized":
                body = {"amount": payment["amount"], "currency": payment["currency"]}
                return self._call("POST", f"payments/{payment['id']}/capture", body)
        return None

    def checkout_signature_matches(self, order_id: str, payment_id: str, signature: str) -> bool:
        return signature_matches(f"{order_id}|{payment_id}".encode(), signature, self._secret)

    def close(self) -> None:
        self._http.close()
