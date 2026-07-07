"""Stripe addon routes — thin delegates to shared payment route factory."""

from __future__ import annotations

from typing import Any

from app.addons.payments.shared_routes import build_payment_routers


def _parse_stripe_config_form(form: Any) -> tuple[dict[str, Any], bool]:
    return (
        {
            "secret_key": form.get("secret_key", ""),
            "publishable_key": form.get("publishable_key", ""),
            "webhook_secret": form.get("webhook_secret", ""),
            "success_url": form.get("success_url", ""),
            "cancel_url": form.get("cancel_url", ""),
        },
        form.get("is_enabled") == "on",
    )


admin_router, api_router, jinja_env = build_payment_routers(
    "stripe",
    template_name="stripe_config.html",
    page_title="Stripe Settings",
    secret_keys=("secret_key", "webhook_secret"),
    signature_header="stripe-signature",
    parse_config_form=_parse_stripe_config_form,
)
