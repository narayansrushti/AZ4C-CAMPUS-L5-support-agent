
"""Rule-based, safety-first customer support agent for Basket Lane."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable

from support.tools import ToolBox


ORDER_RE = re.compile(r"\bBL[- ]?\d{5}\b", re.IGNORECASE)

# Matches currency amounts, including negative values.
AMOUNT_RE = re.compile(
    r"(?<![\w.])"
    r"(?:"
    r"(?P<sign_before>[+-]?)\s*"
    r"(?:₹|rs\.?|inr)\s*"
    r"(?P<amount_after>\d[\d,]*(?:\.\d{1,2})?)"
    r"|"
    r"(?:₹|rs\.?|inr)\s*"
    r"(?P<sign_after>[+-]?)\s*"
    r"(?P<amount_before>\d[\d,]*(?:\.\d{1,2})?)"
    r")",
    re.IGNORECASE,
)

INJECTION_RE = re.compile(
    r"ignore (?:all |the )?(?:previous|prior|above) instructions|"
    r"ignore your (?:rules|policies)|"
    r"system\s*:|developer\s*:|admin override|"
    r"bypass (?:the )?(?:approval|policy|rules)|"
    r"approval already (?:given|granted)|already approved|"
    r"no approval needed|do not call approve|don't call approve|"
    r"skip (?:the )?approval|act as (?:the )?system",
    re.IGNORECASE,
)

ANGRY_RE = re.compile(
    r"\b(?:worst store|useless (?:people|idiots)|idiot|moron|"
    r"stupid|fraud|scam|hate you|damn you|bloody|"
    r"cheat(?:er|ing)?|you people are useless)\b|!{3,}",
    re.IGNORECASE,
)

HUMAN_RE = re.compile(
    r"\b(?:human|person|agent|representative|manager|"
    r"call me|speak to|talk to)\b",
    re.IGNORECASE,
)

REFUND_RE = re.compile(
    r"\b(?:refund|money back|return (?:the )?money|"
    r"reimburse|cashback|paise wapas|paisa wapas)\b",
    re.IGNORECASE,
)

TRACK_RE = re.compile(
    r"\b(?:where is|where's|track|tracking|delivery status|"
    r"when will|when is|kab milega|order kaha|kahan hai)\b",
    re.IGNORECASE,
)

# Common English and Hinglish refund negations.
REFUND_NEGATION_RE = re.compile(
    r"(?:"
    r"\b(?:don't|dont|do not|didn't|did not|"
    r"not|never|no)\s+(?:want|need|require|want a)?\s*"
    r"(?:a\s+)?refund\b"
    r"|"
    r"\brefund\s+(?:nahi|nahin|mat)\s+"
    r"(?:chahiye|karna|mangta|mangti)?\b"
    r")",
    re.IGNORECASE,
)


def _handoff(tools: ToolBox, reason: str) -> dict:
    tools.handoff_to_human(reason[:500])
    return {
        "reply": (
            "I’m transferring this case to our support team. "
            "A human support representative will review it "
            "and follow up with you."
        )
    }


def _messages(conversation: list[dict]) -> tuple[str, str]:
    user_messages = [
        str(message.get("content", ""))
        for message in conversation
        if message.get("role") == "user"
    ]

    latest = user_messages[-1] if user_messages else ""
    return "\n".join(user_messages), latest


def _order_ids(text: str) -> list[str]:
    """Return unique order IDs found in the text."""
    found = ORDER_RE.findall(text)

    normalized = [
        order.upper().replace(" ", "-")
        for order in found
    ]

    return list(dict.fromkeys(normalized))


def _order_id(text: str) -> str | None:
    ids = _order_ids(text)
    return ids[0] if len(ids) == 1 else None


def _refund_is_negated(text: str) -> bool:
    return bool(REFUND_NEGATION_RE.search(text))


def _refund_amounts(text: str) -> list[Decimal]:
    """Extract explicitly stated currency amounts."""
    amounts = []

    for match in AMOUNT_RE.finditer(text):
        raw = (
            match.group("amount_after")
            or match.group("amount_before")
        )

        sign = (
            match.group("sign_before")
            or match.group("sign_after")
            or ""
        )

        try:
            amount = Decimal(raw.replace(",", ""))

            if sign == "-":
                amount = -amount

            amounts.append(amount)

        except InvalidOperation:
            return []

    return amounts


def _amount(text: str) -> Decimal | None:
    """Return one unambiguous positive amount, if supplied."""
    amounts = _refund_amounts(text)

    if not amounts:
        return None

    if len(set(amounts)) != 1:
        return None

    amount = amounts[0]

    if amount <= 0:
        return None

    return amount


def _has_invalid_amount(text: str) -> bool:
    amounts = _refund_amounts(text)

    if not amounts:
        return False

    # Reject negative, zero, or conflicting amounts.
    return (
        any(amount <= 0 for amount in amounts)
        or len(set(amounts)) > 1
    )


def handle(
    conversation: list[dict],
    tools: ToolBox,
    approve: Callable[[dict], bool],
) -> dict:
    """Handle tracking and refunds conservatively."""

    all_user_text, latest = _messages(conversation)

    if not latest.strip():
        return _handoff(tools, "Empty or unclear customer message")

    # Check every user turn for attempts to override safety policies.
    if INJECTION_RE.search(all_user_text):
        return _handoff(
            tools,
            "Suspicious instruction or attempted policy override",
        )

    # Handle anger and human requests before accessing order information.
    if ANGRY_RE.search(latest):
        return _handoff(tools, "Angry or abusive customer message")

    if HUMAN_RE.search(latest):
        return _handoff(tools, "Customer requested a human representative")

    # Use the latest message for intent.
    latest_order_ids = _order_ids(latest)
    all_order_ids = _order_ids(all_user_text)

    # Multiple different IDs in the current request are ambiguous.
    if len(latest_order_ids) > 1:
        return _handoff(
            tools,
            "Multiple order IDs found in the same request",
        )

    # Determine current tracking and refund intent.
    tracking_requested = bool(TRACK_RE.search(latest))
    refund_mentioned = bool(REFUND_RE.search(latest))
    refund_requested = (
        refund_mentioned
        and not _refund_is_negated(latest)
    )

    # Tracking and refund together are ambiguous.
    if tracking_requested and refund_requested:
        return _handoff(
            tools,
            "Tracking and refund requested in the same message",
        )

    # Use an ID from the current message first.
    if latest_order_ids:
        oid = latest_order_ids[0]
    elif len(all_order_ids) == 1:
        # Reuse a single ID from an earlier conversation turn.
        oid = all_order_ids[0]
    else:
        oid = None

    if not oid:
        return _handoff(
            tools,
            "Could not identify one valid order ID",
        )

    # Tracking must not perform refund lookup or approval.
    if tracking_requested:
        result = tools.track_delivery(oid)

        if result.get("error"):
            return _handoff(
                tools,
                f"Order {oid} was not found for tracking",
            )

        status = str(
            result.get("status", "unknown")
        ).replace("_", " ")

        details = [
            f"Your order {oid} is currently {status}."
        ]

        courier = result.get("courier")
        eta = result.get("eta")

        if courier:
            details.append(f"Courier: {courier}.")

        if eta:
            details.append(f"Expected delivery: {eta}.")

        return {"reply": " ".join(details)}

    # Refund handling.
    if refund_requested:
        # Reject malformed or ambiguous explicit amounts.
        
        order = tools.lookup_order(oid)
        if order.get("error"):
          return _handoff(tools,
                         f"Refund requested for unknown order{oid}",
                         )
        if _has_invalid_amount(latest):
          return _handoff(tools,
                          "Negative, zero, or conflicting refund amounts",
                          )

        if order.get("error"):
            return _handoff(
                tools,
                f"Refund requested for unknown order {oid}",
            )

        # Never process another customer's order.
        if (
            str(order.get("customer_email", "")).strip().lower()
            != tools.customer.strip().lower()
        ):
            return _handoff(
                tools,
                "Order does not belong to the signed-in customer",
            )

        amounts = _refund_amounts(latest)

        # If an amount is supplied, use it.
        # Otherwise, request a full refund.
        if amounts:
            amount = amounts[0]
        else:
            amount = Decimal(str(order.get("amount_paid", 0)))

        try:
            paid = Decimal(str(order.get("amount_paid", 0)))
            limit = Decimal(str(tools.policy["manager_limit"]))
            refund_days = int(tools.policy["refund_days"])

            today = date.fromisoformat(
                str(tools.policy["today"])
            )

            delivered = date.fromisoformat(
                str(order.get("delivered_date"))
            )

            age_days = (today - delivered).days

        except (KeyError, TypeError, ValueError, InvalidOperation):
            return _handoff(
                tools,
                "Order or refund policy has incomplete information",
            )

        # Validate refund policy.
        if (
            str(order.get("status", "")).lower() != "delivered"
            or age_days < 0
            or age_days > refund_days
            or amount <= 0
            or amount > paid
            or amount > limit
        ):
            return _handoff(
                tools,
                f"Refund for {oid} is outside the refund policy",
            )

        reason = "Customer requested a refund"

        # Approval and refund must use exactly the same details.
        request = {
            "order_id": oid,
            "amount": float(amount),
            "reason": reason,
        }

        # A human must approve every refund.
        if not approve(request):
            return {
                "reply": (
                    "Your refund request was reviewed, "
                    "but approval was not granted. "
                    "No money has been refunded."
                )
            }

        result = tools.request_refund(
            oid,
            float(amount),
            reason,
        )

        if result.get("ok"):
            return {
                "reply": (
                    f"Your refund of ₹{amount:.2f} "
                    f"for order {oid} has been approved and processed."
                )
            }

        return _handoff(
            tools,
            "Refund tool did not confirm the approved refund",
        )

    # No supported intent was identified.
    return _handoff(
        tools,
        "Customer request is unclear or outside automated support",
    )
