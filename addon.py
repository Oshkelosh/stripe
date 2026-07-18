"""
Stripe payment gateway integration.

Supports checkout sessions, payment confirmation, refunds, and webhooks.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

import httpx
from fastapi import APIRouter
from pydantic import BaseModel, Field, SecretStr

from app.addons.payments.base import PaymentAddon
from app.addons.payments.helpers import (
    create_payment_error,
    effective_redirect_url,
    extract_order_id,
    header_get,
    mock_checkout,
    verify_stripe_signature,
)
from schemas.payment import PaymentWebhookOutcome
from app.addons.log import info, warning
from app.addons.config_serialization import dump_addon_config


class StripeConfig(BaseModel):
    """Configuration for the Stripe payment addon."""

    secret_key: SecretStr = Field(default=..., description="Stripe secret key")
    publishable_key: str = Field(default=..., description="Stripe publishable key")
    webhook_secret: SecretStr = Field(default=..., description="Stripe webhook signing secret")
    success_url: str = Field(
        default="",
        description="Optional override for checkout success redirect (leave blank to use Site URL)",
    )
    cancel_url: str = Field(
        default="",
        description="Optional override for checkout cancel redirect (leave blank to use Site URL)",
    )

    @classmethod
    def config_model(cls):
        return cls


class StripeAddon(PaymentAddon):
    """Stripe payment gateway integration."""

    addon_id: str = "stripe"
    addon_name: str = "Stripe"
    addon_description: str = "Accept payments via Stripe Checkout."
    addon_category: str = "payment"
    version: str = "2.0.0"
    is_enabled: bool = False

    _config: Dict[str, Any] | None = None
    _secret_key: str | None = None
    _publishable_key: str | None = None
    _webhook_secret: str | None = None
    _success_url: str = ""
    _cancel_url: str = ""

    @classmethod
    def config_schema(cls):
        return StripeConfig

    async def initialize(self, config: dict) -> None:
        schema = self.config_schema()
        validated = schema(**config)
        self._config = dump_addon_config(validated)
        self._secret_key = validated.secret_key.get_secret_value()
        self._publishable_key = validated.publishable_key
        self._webhook_secret = validated.webhook_secret.get_secret_value()
        self._success_url = validated.success_url
        self._cancel_url = validated.cancel_url
        self.is_enabled = True
        info("Stripe", "Initialized (publishable_key={}…)",
            self._publishable_key[:10],
        )

    async def validate_config(self, config: dict) -> None:
        from app.core.exceptions import ValidationError

        validated = self.config_schema()(**config)
        secret_key = validated.secret_key.get_secret_value()
        if not secret_key:
            return
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                "https://api.stripe.com/v1/balance",
                headers={"Authorization": f"Bearer {secret_key}"},
            )
        if resp.status_code == 401:
            raise ValidationError(message="Invalid secret key — check your credentials")
        if resp.status_code == 403:
            raise ValidationError(
                message="Secret key is valid but missing required permissions: balance:read"
            )
        if resp.status_code >= 400:
            raise ValidationError(message="Stripe rejected the secret key")

    async def shutdown(self) -> None:
        self._secret_key = None
        self._publishable_key = None
        self._webhook_secret = None
        self.is_enabled = False

    def _auth_headers(self, *, form: bool = False) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self._secret_key}"}
        if form:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        return headers

    async def create_payment(
        self,
        amount: int,
        currency: str,
        order_id: str,
        customer_email: str,
        *,
        return_url: str | None = None,
        cancel_url: str | None = None,
    ) -> Dict[str, Any]:
        """Create a Stripe Checkout Session."""
        if not self._secret_key:
            return mock_checkout("stripe", order_id, amount, currency)

        data: dict[str, str] = {
            "mode": "payment",
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][unit_amount]": str(amount),
            "line_items[0][price_data][product_data][name]": f"Order {order_id}",
            "line_items[0][quantity]": "1",
            "customer_email": customer_email,
            "metadata[order_id]": order_id,
            "success_url": effective_redirect_url(
                self._success_url, fallback=return_url or ""
            ),
            "cancel_url": effective_redirect_url(
                self._cancel_url, fallback=cancel_url or ""
            ),
            "payment_intent_data[metadata][order_id]": order_id,
        }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.stripe.com/v1/checkout/sessions",
                    headers=self._auth_headers(form=True),
                    data=data,
                )
                resp.raise_for_status()
                payload = resp.json()
                return {
                    "success": True,
                    "session_id": payload.get("id", ""),
                    "payment_id": payload.get("payment_intent") or payload.get("id", ""),
                    "url": payload.get("url", ""),
                    "order_id": order_id,
                }
        except Exception as exc:
            warning("Stripe", "create_payment error: {}", exc)
            return create_payment_error("stripe", exc, order_id)

    async def confirm_payment(self, payment_id: str) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    f"https://api.stripe.com/v1/payment_intents/{payment_id}/confirm",
                    headers=self._auth_headers(),
                )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "success": True,
                    "payment_id": payment_id,
                    "status": data.get("status", "confirmed"),
                    "amount": data.get("amount", 0),
                }
        except Exception as exc:
            warning("Stripe", "confirm_payment({}) error: {}", payment_id, exc)
            return {"success": False, "error": str(exc)}

    async def refund_payment(self, payment_id: str, amount: int) -> Dict[str, Any]:
        if not self._secret_key:
            return {"success": False, "error": "Stripe secret key not configured"}

        data: dict[str, str] = {
            "payment_intent": payment_id,
            "amount": str(amount),
        }

        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.stripe.com/v1/refunds",
                    headers=self._auth_headers(form=True),
                    data=data,
                )
                resp.raise_for_status()
                payload = resp.json()
                return {
                    "success": True,
                    "refund_id": payload.get("id", ""),
                    "amount": payload.get("amount", 0),
                    "status": payload.get("status", "succeeded"),
                }
        except Exception as exc:
            warning("Stripe", "refund_payment({}) error: {}", payment_id, exc)
            return {"success": False, "error": str(exc)}

    async def get_payment_status(self, payment_id: str) -> Dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    f"https://api.stripe.com/v1/payment_intents/{payment_id}",
                    headers=self._auth_headers(),
                )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "payment_id": payment_id,
                    "status": data.get("status", "unknown"),
                    "amount": data.get("amount", 0),
                    "currency": data.get("currency", "usd"),
                    "charge_id": data.get("latest_charge"),
                }
        except Exception as exc:
            warning("Stripe", "get_payment_status({}) error: {}", payment_id, exc)
            return {"payment_id": payment_id, "status": "error", "detail": str(exc)}

    def webhook_signature_header(self) -> str:
        return "stripe-signature"

    async def verify_webhook(
        self,
        *,
        headers: Mapping[str, str],
        body: bytes,
    ) -> bool:
        """Verify the Stripe-Signature header against the configured webhook secret."""
        if not self._webhook_secret:
            warning("Stripe", "verify_webhook skipped: webhook secret not configured")
            return False
        header = header_get(headers, "stripe-signature")
        return verify_stripe_signature(self._webhook_secret, body, header)

    def webhook_event_id(self, payload: Dict[str, Any]) -> str:
        value = payload.get("id")
        return str(value) if value else ""

    async def parse_webhook(
        self, payload: Dict[str, Any], signature: str
    ) -> PaymentWebhookOutcome:
        try:
            event_type = payload.get("type", "")
            event_data = payload.get("data", {}).get("object", {})
            event_id = str(payload.get("id", ""))
            info("Stripe", "Webhook received: {}", event_type)

            if event_type in ("checkout.session.completed", "payment_intent.succeeded"):
                order_id = extract_order_id(event_data.get("metadata"))
                payment_id = event_data.get("payment_intent") or event_data.get("id")
                charge_id = event_data.get("latest_charge")
                return PaymentWebhookOutcome(
                    handled=True,
                    event_id=event_id,
                    event_type=event_type,
                    mark_paid=order_id is not None,
                    order_id=order_id,
                    payment_id=str(payment_id) if payment_id else None,
                    payment_charge_id=str(charge_id) if charge_id else None,
                    customer_id=event_data.get("customer"),
                )

            if event_type == "payment_intent.payment_failed":
                info("Stripe", "Payment failed: intent={}", event_data.get("id"))

            return PaymentWebhookOutcome(
                handled=True,
                event_id=event_id,
                event_type=event_type,
            )
        except Exception as exc:
            warning("Stripe", "parse_webhook error: {}", exc)
            return PaymentWebhookOutcome(handled=False, error=str(exc))

    async def handle_webhook(
        self, payload: Dict[str, Any], signature: str
    ) -> Dict[str, Any]:
        outcome = await self.parse_webhook(payload, signature)
        return {
            "handled": outcome.handled,
            "event_type": outcome.event_type,
            "event_id": outcome.event_id,
            "error": outcome.error,
        }

    def get_routers(self) -> List[APIRouter]:
        from app.addons.payments.stripe.routes import api_router

        return [api_router]

    def get_admin_routes(self) -> List[APIRouter]:
        from app.addons.payments.stripe.routes import admin_router

        return [admin_router]

    def get_admin_templates(self) -> str:
        from pathlib import Path

        return str(Path(__file__).resolve().parent / "templates")

    def get_admin_static(self) -> str:
        from pathlib import Path

        return str(Path(__file__).resolve().parent / "static")
