# Stripe (`stripe`)

Accept payments via Stripe Checkout.

## Overview

| | |
|---|---|
| Addon ID | `stripe` |
| Category | payment |
| Version | 2.0.0 |
| Category guide | [../README.md](../README.md) |

Only **one** payment addon can be active at a time.

## Enable and configure

1. Install this package under `app/addons/payments/stripe/`
2. Open **Admin → Payments → Stripe** at `/admin/payments/stripe`
3. Enter credentials and enable **Enable this payment processor**

## Configuration schema

| Field | Type | Description |
|-------|------|-------------|
| `secret_key` | secret | Stripe secret key |
| `publishable_key` | string | Stripe publishable key |
| `webhook_secret` | secret | Stripe webhook signing secret |
| `success_url` | string | Redirect after successful payment |
| `cancel_url` | string | Redirect when checkout is cancelled |

Secrets are stored in `addon_configs`, not in `.env`.

## Routes

### Public API

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/v1/payments/stripe/checkout` | Start checkout (optional; prefer generic order checkout) |
| POST | `/api/v1/payments/stripe/webhook` | PSP webhook endpoint |

### Admin

| Method | Path | Description |
|--------|------|-------------|
| GET | `/admin/payments/stripe` | Config form |
| POST | `/admin/payments/stripe/save` | Save config |

## Core integration

- **Storefront checkout:** `POST /api/v1/orders/{order_id}/checkout` → `PaymentAddon.create_payment()` → redirect URL
- **Webhook:** `POST /api/v1/payments/stripe/webhook` → `parse_webhook()` → core `process_payment_webhook()`
- **Amounts:** smallest currency unit (cents)

## Provider setup

Register webhook URL (replace `{PUBLIC_APP_URL}` with your public base URL):

```
{PUBLIC_APP_URL}/api/v1/payments/stripe/webhook
```

Webhook signature header: **`stripe-signature`**

1. Create a Stripe account and obtain API keys from the Stripe Dashboard.
2. Register webhook endpoint in **Developers → Webhooks** pointing to your Oshkelosh webhook URL.
3. Subscribe to `checkout.session.completed` (and related payment events as needed).
4. Copy the webhook signing secret into admin config.

## Package layout

```
stripe/
├── README.md
├── addon.py
├── routes.py
└── templates/
```

## See also

- [Payment addon development](../README.md)
- [Oshkelosh addon guide](../../README.md)
