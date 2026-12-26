"""Buy Pro for a month or a year. Nothing renews by itself, so there is nothing to cancel."""

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import select

from app.api.v1.limits import CurrentUser, Database, count_owned, not_in_demo
from app.billing.payments import check, open_payments, record
from app.billing.plans import free_limits, is_pro, pro_limits
from app.billing.razorpay import PaymentServiceError, Razorpay, signature_matches
from app.core.config import Settings, get_settings
from app.models import Dashboard, Dataset, Payment
from app.schemas.billing import (
    BillingResponse,
    OrderCreate,
    OrderResponse,
    PaymentItem,
    PaymentVerify,
    PlanUsage,
    Price,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])
AppSettings = Annotated[Settings, Depends(get_settings)]

CURRENCY = "INR"
# Opening checkout twice uses the same order, which Razorpay lets nobody pay twice.
REUSE_ORDER_FOR = timedelta(hours=12)


def get_razorpay(settings: AppSettings) -> Iterator[Razorpay]:
    if not settings.billing_enabled or settings.razorpay_key_secret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This server sells no plans")
    client = Razorpay(settings.razorpay_key_id, settings.razorpay_key_secret.get_secret_value())
    try:
        yield client
    finally:
        client.close()


PaymentService = Annotated[Razorpay, Depends(get_razorpay)]


def unavailable(error: PaymentServiceError) -> HTTPException:
    logger.error("Payment service failed: %s", error)
    return HTTPException(502, detail="The payment service is not available. Try again shortly.")


def price_list(settings: Settings) -> list[Price]:
    return [
        Price(period="monthly", days=30, amount=settings.pro_monthly_inr * 100, currency=CURRENCY),
        Price(period="yearly", days=365, amount=settings.pro_yearly_inr * 100, currency=CURRENCY),
    ]


@router.get("", response_model=BillingResponse)
def get_billing(db: Database, user: CurrentUser, settings: AppSettings) -> BillingResponse:
    payments = db.scalars(
        select(Payment)
        .where(Payment.owner_id == user.id, Payment.status != "created")
        .order_by(Payment.created_at.desc())
    )
    return BillingResponse(
        enabled=settings.billing_enabled,
        test_mode=settings.razorpay_key_id.startswith("rzp_test_"),
        plan="pro" if is_pro(user, settings) else "free",
        pro_until=user.pro_until,
        free=free_limits(settings),
        pro=pro_limits(settings),
        usage=PlanUsage(
            datasets=count_owned(db, user, Dataset), dashboards=count_owned(db, user, Dashboard)
        ),
        prices=price_list(settings) if settings.billing_enabled else [],
        payments=[PaymentItem.model_validate(payment) for payment in payments],
        has_open_payment=settings.billing_enabled and bool(open_payments(db, user)),
    )


@router.post(
    "/orders",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(not_in_demo)],
)
def create_order(
    body: OrderCreate,
    db: Database,
    user: CurrentUser,
    settings: AppSettings,
    razorpay: PaymentService,
) -> OrderResponse:
    """Start a payment. The price comes from the server, never from the browser."""
    price = next(price for price in price_list(settings) if price.period == body.period)
    payment = db.scalar(
        select(Payment)
        .where(
            Payment.owner_id == user.id,
            Payment.status == "created",
            Payment.period == price.period,
            Payment.amount == price.amount,
            Payment.created_at > datetime.now(UTC) - REUSE_ORDER_FOR,
        )
        .order_by(Payment.created_at.desc())
        .limit(1)
    )
    if payment is None:
        payment_row_id = uuid4()
        try:
            order_id = razorpay.create_order(price.amount, price.currency, payment_row_id.hex)
        except PaymentServiceError as error:
            raise unavailable(error) from None
        payment = Payment(
            id=payment_row_id,
            owner_id=user.id,
            period=price.period,
            days=price.days,
            amount=price.amount,
            currency=price.currency,
            order_id=order_id,
        )
        db.add(payment)
        db.commit()
    return OrderResponse(
        order_id=payment.order_id,
        key_id=razorpay.key_id,
        amount=payment.amount,
        currency=payment.currency,
    )


@router.post("/verify", response_model=BillingResponse)
def verify_payment(
    body: PaymentVerify,
    db: Database,
    user: CurrentUser,
    settings: AppSettings,
    razorpay: PaymentService,
) -> BillingResponse:
    """Called by the browser after paying. Pro starts once Razorpay confirms the money."""
    payment = db.scalar(
        select(Payment).where(Payment.order_id == body.order_id, Payment.owner_id == user.id)
    )
    if payment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Order not found")
    if not razorpay.checkout_signature_matches(payment.order_id, body.payment_id, body.signature):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="The payment could not be verified")
    try:
        check(db, payment, razorpay)
    except PaymentServiceError as error:
        raise unavailable(error) from None
    return get_billing(db, user, settings)


@router.post("/check", response_model=BillingResponse)
def check_payments(
    db: Database, user: CurrentUser, settings: AppSettings, razorpay: PaymentService
) -> BillingResponse:
    """Find payments the browser never reported, for example because its tab was closed."""
    try:
        for payment in open_payments(db, user):
            check(db, payment, razorpay)
    except PaymentServiceError as error:
        raise unavailable(error) from None
    return get_billing(db, user, settings)


async def raw_body(request: Request) -> bytes:
    return await request.body()


@router.post("/webhook", status_code=status.HTTP_204_NO_CONTENT)
def webhook(
    db: Database,
    settings: AppSettings,
    body: Annotated[bytes, Depends(raw_body)],
    signature: Annotated[str, Header(alias="X-Razorpay-Signature", max_length=256)],
) -> Response:
    """Called by Razorpay itself, for payments and refunds. The signature is its sign-in."""
    secret = settings.razorpay_webhook_secret
    if not settings.billing_enabled or secret is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Webhooks are not set up")
    if not signature_matches(body, signature, secret.get_secret_value()):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Wrong signature")
    try:
        event: dict[str, Any] = json.loads(body)
        entity: dict[str, Any] = event["payload"]["payment"]["entity"]
        order_id = entity.get("order_id")
    except (ValueError, KeyError, TypeError, AttributeError):
        order_id = None  # Some other event.
    if isinstance(order_id, str):
        payment = db.scalar(select(Payment).where(Payment.order_id == order_id))
        # The Razorpay account may sell other things too.
        if payment is not None:
            record(db, payment, entity)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
