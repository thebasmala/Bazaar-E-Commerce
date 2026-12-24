from decimal import Decimal

from app.models.order import Order


class PaymentProviderError(Exception):
    """Simulated payment provider declined the charge."""


class PaymentChargeResult:
    def __init__(self, *, provider_reference: str, amount: Decimal, currency: str = "USD"):
        self.provider_reference = provider_reference
        self.amount = amount
        self.currency = currency


async def charge_order(
    order: Order,
    *,
    amount: Decimal,
    simulate_failure: bool = False,
) -> PaymentChargeResult:
    """Mock payment provider (stand-in for Stripe/etc.)."""
    if simulate_failure:
        raise PaymentProviderError("Payment declined by provider")

    return PaymentChargeResult(
        provider_reference=f"mock_pi_{order.id}_{int(amount * 100)}",
        amount=amount,
    )
