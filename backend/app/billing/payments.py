"""Turn Razorpay payments into Pro time, exactly once for each payment.

The browser, a webhook and a later check can all report the same payment, at the same time and in
any order. Changing the status is what decides who adds the days: only one of them can do it.
"""

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from app.billing.plans import as_utc
from app.billing.razorpay import Razorpay
from app.models import Payment, User

logger = logging.getLogger(__name__)

# Razorpay gives money that was never collected back after three days.
OPEN_FOR = timedelta(days=4)
MAX_CHECKED = 5


def _change_status(db: Session, payment: Payment, before: str, values: dict[str, Any]) -> bool:
    result = db.execute(
        update(Payment).where(Payment.id == payment.id, Payment.status == before).values(**values)
    )
    return isinstance(result, CursorResult) and result.rowcount == 1


def _add_days(db: Session, payment: Payment, days: int) -> None:
    if payment.owner_id is None:
        return
    user = db.get(User, payment.owner_id, with_for_update=True, populate_existing=True)
    if user is None:
        return
    now = datetime.now(UTC)
    start = as_utc(user.pro_until) if user.pro_until else now
    # Paying early adds to the time that is left. A refund only takes back what it paid for.
    user.pro_until = (max(start, now) if days > 0 else start) + timedelta(days=days)


def record(db: Session, payment: Payment, entity: Mapping[str, Any]) -> None:
    """Apply what Razorpay says about a payment for this order. `entity` must be authentic."""
    if entity.get("captured") is not True and entity.get("status") != "captured":
        return
    amount = entity.get("amount")
    if amount != payment.amount or entity.get("currency") != payment.currency:
        logger.error("Payment does not match its order", extra={"order_id": payment.order_id})
        return
    payment_id = str(entity.get("id"))
    now = datetime.now(UTC)
    if (entity.get("amount_refunded") or 0) >= payment.amount:
        values = {"status": "refunded", "payment_id": payment_id}
        # In this order, so that a payment recorded in between still loses its days.
        if not _change_status(db, payment, "created", values) and _change_status(
            db, payment, "paid", values
        ):
            _add_days(db, payment, -payment.days)
    elif _change_status(
        db, payment, "created", {"status": "paid", "payment_id": payment_id, "paid_at": now}
    ):
        _add_days(db, payment, payment.days)
    db.commit()
    db.refresh(payment)


def open_payments(db: Session, user: User) -> list[Payment]:
    """Orders that were started recently, and may have been paid since."""
    return list(
        db.scalars(
            select(Payment)
            .where(
                Payment.owner_id == user.id,
                Payment.status == "created",
                Payment.created_at > datetime.now(UTC) - OPEN_FOR,
            )
            .order_by(Payment.created_at.desc())
            .limit(MAX_CHECKED)
        )
    )


def check(db: Session, payment: Payment, razorpay: Razorpay) -> None:
    """Ask Razorpay whether an order was paid."""
    entity = razorpay.captured_payment(payment.order_id)
    if entity is not None:
        record(db, payment, entity)
