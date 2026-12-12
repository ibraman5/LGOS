"""Payment gateway adapter.

Only a SIMULATED gateway ships with the demo: it marks the payment paid immediately and issues a receipt
number, so the full flow can be exercised without moving money. A real gateway (e.g. a national payment
switch or card acquirer) is added by implementing `PaymentGateway` and selecting it with LGOS_PAYMENT_PROVIDER;
the rest of the system only sees Payment rows change from pending to paid.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from decimal import Decimal

from app.config import get_settings


@dataclass
class ChargeResult:
    ok: bool
    provider_ref: str
    receipt_no: str | None
    message: str = ""


class PaymentGateway:
    name = "base"

    def charge(self, amount: Decimal, reference: str, description: str) -> ChargeResult:  # pragma: no cover
        raise NotImplementedError


class SimulatedGateway(PaymentGateway):
    name = "simulated"

    def charge(self, amount: Decimal, reference: str, description: str) -> ChargeResult:
        return ChargeResult(ok=True, provider_ref=f"SIM-{secrets.token_hex(6)}", receipt_no=f"R-{secrets.token_hex(4).upper()}",
                            message="Simulated payment - no money was moved.")


def gateway() -> PaymentGateway:
    return {"simulated": SimulatedGateway}[get_settings().payment_provider]()
