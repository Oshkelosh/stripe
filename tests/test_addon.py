"""Unit tests for the Stripe payment addon."""

from app.addons.payments.stripe.addon import StripeAddon, StripeConfig


class TestStripeAddon:
    def test_stripe_addon_has_required_attrs(self):
        assert StripeAddon.addon_id == "stripe"
        assert StripeAddon.addon_category == "payment"

    def test_stripe_config_schema(self):
        config = StripeConfig(
            secret_key="sk_test_abc",
            publishable_key="pk_test_abc",
            webhook_secret="whsec_test",
        )
        assert config.secret_key.get_secret_value() == "sk_test_abc"

    def test_metadata_includes_configure_url(self):
        meta = StripeAddon().metadata()
        assert meta["configure_url"] == "/admin/payments/stripe"
        assert meta["has_admin_routes"] is True
