from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.billing.plans import Limits

Period = Literal["monthly", "yearly"]


class Price(BaseModel):
    period: Period
    days: int
    # In paise, as Razorpay wants it.
    amount: int
    currency: str


class PaymentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    period: str
    amount: int
    currency: str
    status: str
    payment_id: str | None
    paid_at: datetime | None


class PlanUsage(BaseModel):
    datasets: int
    dashboards: int


class BillingResponse(BaseModel):
    # False when the server sells nothing. Everyone then has every feature.
    enabled: bool
    test_mode: bool
    plan: Literal["free", "pro"]
    pro_until: datetime | None
    free: Limits
    pro: Limits
    usage: PlanUsage
    prices: list[Price]
    payments: list[PaymentItem]
    # An order was started and may have been paid. POST /billing/check finds out.
    has_open_payment: bool


class OrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: Period


class OrderResponse(BaseModel):
    order_id: str
    key_id: str
    amount: int
    currency: str


class PaymentVerify(BaseModel):
    """What Razorpay Checkout hands to the browser after a payment."""

    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(min_length=1, max_length=64)
    payment_id: str = Field(min_length=1, max_length=64)
    signature: str = Field(min_length=1, max_length=256)
