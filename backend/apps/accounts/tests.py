from decimal import Decimal
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.models import (
    AccountCredential,
    Broker,
    BrokerServer,
    TradingAccount,
)
from apps.accounts.services import create_demo_account
from apps.gateway.exceptions import GatewayUnavailable
from apps.trading.models import RiskProfile


User = get_user_model()


class DemoAccountServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="demo-user",
            password="test-password",
        )

    def test_demo_account_is_created_with_deterministic_data(self):
        account, created = create_demo_account(self.user)

        self.assertTrue(created)
        self.assertEqual(account.environment, TradingAccount.Environment.DEMO)
        self.assertEqual(account.currency, "USD")
        self.assertEqual(account.snapshots.first().balance, Decimal("10000.00"))
        self.assertEqual(account.quotes.count(), 3)
        self.assertTrue(account.risk_profile.trading_enabled)
        self.assertEqual(account.positions.count(), 2)
        self.assertEqual(account.orders.count(), 1)
        self.assertEqual(account.deals.count(), 2)

    def test_provisioning_is_idempotent(self):
        first, first_created = create_demo_account(self.user)
        second, second_created = create_demo_account(self.user)

        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 1)


class AccountApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="api-user",
            password="test-password",
        )
        self.other_user = User.objects.create_user(
            username="other-user",
            password="test-password",
        )
        self.client = APIClient()

    def test_accounts_require_authentication(self):
        response = self.client.get("/api/v1/accounts/")

        self.assertIn(response.status_code, (401, 403))


    def test_terminal_preferences_are_saved_and_restored_from_api(self):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)
        url = f"/api/v1/accounts/{account.pk}/preferences/"

        initial = self.client.get(url)
        self.assertEqual(initial.status_code, 200)
        self.assertIsNone(initial.data["active_symbols"])

        saved = self.client.patch(
            url,
            {"active_symbols": ["EURUSD", "GBPUSD"]},
            format="json",
        )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data["active_symbols"], ["EURUSD", "GBPUSD"])

        restored = self.client.get(url)
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.data["active_symbols"], ["EURUSD", "GBPUSD"])

    def test_terminal_preferences_allow_an_explicit_empty_watchlist(self):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)
        url = f"/api/v1/accounts/{account.pk}/preferences/"

        response = self.client.patch(
            url,
            {"active_symbols": []},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["active_symbols"], [])

    def test_terminal_preferences_reject_unknown_symbols(self):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)

        response = self.client.patch(
            f"/api/v1/accounts/{account.pk}/preferences/",
            {"active_symbols": ["NOT-A-BROKER-SYMBOL"]},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("active_symbols", response.data)

    def test_terminal_preferences_reject_duplicates(self):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)

        response = self.client.patch(
            f"/api/v1/accounts/{account.pk}/preferences/",
            {"active_symbols": ["EURUSD", "EURUSD"]},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_user_cannot_read_or_change_another_users_terminal_preferences(self):
        account, _ = create_demo_account(self.other_user)
        self.client.force_authenticate(self.user)
        url = f"/api/v1/accounts/{account.pk}/preferences/"

        read_response = self.client.get(url)
        write_response = self.client.patch(
            url,
            {"active_symbols": ["EURUSD"]},
            format="json",
        )

        self.assertEqual(read_response.status_code, 404)
        self.assertEqual(write_response.status_code, 404)

    def test_create_demo_account_and_list_gateway_data(self):
        self.client.force_authenticate(self.user)

        response = self.client.post("/api/v1/accounts/demo/", {}, format="json")

        self.assertEqual(response.status_code, 201)
        account_id = response.data["id"]
        self.assertEqual(response.data["broker"]["slug"], "demo")
        self.assertEqual(response.data["connection_status"], "connected")
        self.assertEqual(response.data["snapshot"]["balance"], "10000.00000000")

        quotes = self.client.get(
            f"/api/v1/accounts/{account_id}/quotes/"
        )
        positions = self.client.get(
            f"/api/v1/accounts/{account_id}/positions/"
        )
        orders = self.client.get(
            f"/api/v1/accounts/{account_id}/orders/"
        )
        deals = self.client.get(
            f"/api/v1/accounts/{account_id}/deals/"
        )
        instruments = self.client.get(
            f"/api/v1/accounts/{account_id}/instruments/"
        )

        self.assertEqual(quotes.status_code, 200)
        self.assertEqual(quotes.data["source"], "demo-gateway")
        self.assertEqual(len(quotes.data["results"]), 3)
        self.assertEqual(quotes.data["results"][0]["bid"], "1.0842100000")

        filtered_quotes = self.client.get(
            f"/api/v1/accounts/{account_id}/quotes/?symbols=EURUSD"
        )
        self.assertEqual(filtered_quotes.status_code, 200)
        self.assertEqual(len(filtered_quotes.data["results"]), 1)
        self.assertEqual(filtered_quotes.data["results"][0]["symbol"], "EURUSD")
        self.assertEqual(len(positions.data["results"]), 2)
        self.assertEqual(len(orders.data["results"]), 1)
        self.assertEqual(len(deals.data["results"]), 2)
        self.assertEqual(len(instruments.data["results"]), 3)

    def test_demo_account_creation_is_idempotent(self):
        self.client.force_authenticate(self.user)

        first = self.client.post("/api/v1/accounts/demo/", {}, format="json")
        second = self.client.post("/api/v1/accounts/demo/", {}, format="json")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.data["id"], second.data["id"])

    def test_user_cannot_read_another_users_account(self):
        other_account, _ = create_demo_account(self.other_user)
        self.client.force_authenticate(self.user)

        response = self.client.get(
            f"/api/v1/accounts/{other_account.pk}/"
        )

        self.assertEqual(response.status_code, 404)


    def test_owner_can_delete_account_and_local_data(self):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)

        response = self.client.delete(f"/api/v1/accounts/{account.pk}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(TradingAccount.objects.filter(pk=account.pk).exists())
        self.assertEqual(
            self.client.get(f"/api/v1/accounts/{account.pk}/").status_code,
            404,
        )

    def test_user_cannot_delete_another_users_account(self):
        account, _ = create_demo_account(self.other_user)
        self.client.force_authenticate(self.user)

        response = self.client.delete(f"/api/v1/accounts/{account.pk}/")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(TradingAccount.objects.filter(pk=account.pk).exists())

    def test_connection_check_updates_account_state(self):
        self.client.force_authenticate(self.user)
        created = self.client.post("/api/v1/accounts/demo/", {}, format="json")
        account_id = created.data["id"]

        response = self.client.post(
            f"/api/v1/accounts/{account_id}/test-connection/",
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "connected")

    def test_unknown_gateway_returns_service_unavailable(self):
        account, _ = create_demo_account(self.user)
        account.broker.adapter_key = "missing-adapter"
        account.broker.save(update_fields=("adapter_key",))
        self.client.force_authenticate(self.user)

        response = self.client.get(f"/api/v1/accounts/{account.pk}/positions/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"],
            "No gateway is registered for adapter 'missing-adapter'.",
        )


    @patch("apps.accounts.views.get_gateway")
    def test_account_gateway_returns_underlying_safe_diagnostic(
        self, get_gateway
    ):
        account, _ = create_demo_account(self.user)
        get_gateway.side_effect = GatewayUnavailable(
            "MT5 TLS Server Name is not configured."
        )
        self.client.force_authenticate(self.user)

        response = self.client.get(f"/api/v1/accounts/{account.pk}/quotes/")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.data["detail"],
            "MT5 TLS Server Name is not configured.",
        )


    def test_demo_gateway_rejects_real_environment_accounts(self):
        account, _ = create_demo_account(self.user)
        account.environment = TradingAccount.Environment.REAL
        account.save(update_fields=("environment",))
        self.client.force_authenticate(self.user)

        response = self.client.get(f"/api/v1/accounts/{account.pk}/quotes/")

        self.assertEqual(response.status_code, 503)

    def test_account_list_does_not_include_other_users_accounts(self):
        create_demo_account(self.other_user)
        self.client.force_authenticate(self.user)

        response = self.client.get("/api/v1/accounts/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])

    def test_demo_gateway_advertises_demo_trading(self):
        self.client.force_authenticate(self.user)
        self.client.post("/api/v1/accounts/demo/", {}, format="json")

        response = self.client.get("/api/v1/brokers/")

        self.assertEqual(response.status_code, 200)
        demo_broker = next(item for item in response.data if item["slug"] == "demo")
        self.assertTrue(demo_broker["capabilities"]["trading"])

    def test_broker_list_exposes_active_server_names_only(self):
        broker = Broker.objects.get(slug="alfa-forex")
        server, _ = BrokerServer.objects.update_or_create(
            broker=broker,
            name="AlfaForexRU-Real",
            defaults={
                "ws_host": "trade.alfaforex.ru",
                "tls_server_name": "trade.alfaforex.ru",
                "is_demo": False,
                "is_default": True,
                "is_active": True,
            },
        )
        BrokerServer.objects.create(
            broker=broker,
            name="Retired-Server",
            is_active=False,
        )
        self.client.force_authenticate(self.user)

        response = self.client.get("/api/v1/brokers/")

        alfa = next(item for item in response.data if item["slug"] == "alfa-forex")
        self.assertEqual(
            alfa["servers"],
            [
                {
                    "id": str(server.pk),
                    "name": "AlfaForexRU-Real",
                    "is_demo": False,
                    "is_default": True,
                    "tls_configured": True,
                }
            ],
        )
        self.assertNotIn("ws_host", alfa["servers"][0])
        self.assertNotIn("tls_server_name", alfa["servers"][0])

    @override_settings(
        MT5_CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii")
    )
    def test_create_mt5_account_uses_selected_broker_server(self):
        broker = Broker.objects.get(slug="alfa-forex")
        server, _ = BrokerServer.objects.update_or_create(
            broker=broker,
            name="AlfaForexRU-Real",
            defaults={
                "tls_server_name": "trade.alfaforex.ru",
                "is_demo": False,
                "is_active": True,
            },
        )
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/v1/accounts/",
            {
                "broker_id": str(broker.pk),
                "server_id": str(server.pk),
                "credentials": {
                    "login": "2000095620",
                    "password": "broker-secret",
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        account = TradingAccount.objects.get(pk=response.data["id"])
        self.assertEqual(account.broker, broker)
        self.assertEqual(account.server, server.name)
        self.assertEqual(account.environment, TradingAccount.Environment.REAL)
        self.assertEqual(account.name, "Alfa Forex 2000095620")
        self.assertTrue(response.data["credentials_configured"])
        self.assertNotIn("password", response.data)
        self.assertTrue(response.data["broker"]["servers"][0]["tls_configured"])

    def test_create_mt5_account_rejects_server_without_tls_sni(self):
        broker = Broker.objects.get(slug="alfa-forex")
        server, _ = BrokerServer.objects.update_or_create(
            broker=broker,
            name="AlfaForexRU-Real",
            defaults={"tls_server_name": "", "is_demo": False, "is_active": True},
        )
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/v1/accounts/",
            {
                "broker_id": str(broker.pk),
                "server_id": str(server.pk),
                "credentials": {"login": "2000095621", "password": "secret"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("server_id", response.data)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 0)
        self.assertEqual(AccountCredential.objects.count(), 0)

    def test_create_mt5_account_rejects_server_from_another_broker(self):
        broker = Broker.objects.get(slug="alfa-forex")
        other_broker = Broker.objects.create(
            slug="other-mt5-broker",
            name="Other Broker",
            adapter_key="mt5",
            capabilities={},
            is_active=True,
        )
        other_server = BrokerServer.objects.create(
            broker=other_broker,
            name="Other-Real",
            tls_server_name="trade.other.example",
            is_demo=False,
        )
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/v1/accounts/",
            {
                "broker_id": str(broker.pk),
                "server_id": str(other_server.pk),
                "credentials": {"login": "2000095622", "password": "secret"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("server_id", response.data)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 0)

    def test_create_mt5_account_encrypts_password_and_never_returns_it(self):
        from apps.accounts.credentials import decrypt_password

        encryption_key = Fernet.generate_key().decode("ascii")
        self.client.force_authenticate(self.user)
        with override_settings(MT5_CREDENTIAL_ENCRYPTION_KEY=encryption_key):
            response = self.client.post(
                "/api/v1/accounts/",
                {
                    "broker_id": str(Broker.objects.get(slug="alfa-forex").pk),
                    "name": "Alfa demo",
                    "environment": "demo",
                    "server": "AlfaForex-Demo",
                    "credentials": {
                        "login": "2000095616",
                        "password": "broker-secret",
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.data["credentials_configured"])
        self.assertNotIn("password", response.data)
        account = TradingAccount.objects.get(pk=response.data["id"])
        credential = AccountCredential.objects.get(account=account)
        self.assertNotEqual(credential.password_encrypted, "broker-secret")
        with override_settings(MT5_CREDENTIAL_ENCRYPTION_KEY=encryption_key):
            self.assertEqual(
                decrypt_password(credential.password_encrypted),
                "broker-secret",
            )

    def test_mt5_account_creation_requires_encryption_key(self):
        self.client.force_authenticate(self.user)
        with override_settings(MT5_CREDENTIAL_ENCRYPTION_KEY=""):
            response = self.client.post(
                "/api/v1/accounts/",
                {
                    "broker_id": str(Broker.objects.get(slug="alfa-forex").pk),
                    "name": "Alfa demo",
                    "environment": "demo",
                    "server": "AlfaForex-Demo",
                    "credentials": {
                        "login": "2000095616",
                        "password": "broker-secret",
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 0)

    @override_settings(
        MT5_ADAPTER_URL="http://mt5-adapter:8081",
        MT5_ADAPTER_API_TOKEN="test-internal-token",
        MT5_CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
    )
    @patch("apps.accounts.broker_discovery.MT5AdapterClient.get")
    def test_web_terminal_url_discovers_broker_server_and_encrypts_master_password(
        self,
        adapter_get,
    ):
        from apps.accounts.credentials import decrypt_password

        adapter_get.return_value = {
            "results": [
                {
                    "company": "Gerchik",
                    "servers": [
                        {
                            "name": "Gerchik-Real",
                            "site": "gerchik.co",
                            "is_demo": False,
                        }
                    ],
                }
            ]
        }
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/v1/accounts/",
            {
                "web_terminal_url": "https://gerchik.co/ru/mt5web",
                "credentials": {
                    "login": "880012345",
                    "password": "main-trading-password",
                },
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.data)
        account = TradingAccount.objects.get(pk=response.data["id"])
        broker = account.broker
        server = BrokerServer.objects.get(broker=broker)
        adapter_get.assert_called_once_with(
            "/v1/servers/search",
            params={"company": "gerchik"},
        )
        self.assertEqual(broker.slug, "gerchik")
        self.assertEqual(broker.web_terminal_url, "https://gerchik.co/ru/mt5web")
        self.assertEqual(account.environment, TradingAccount.Environment.REAL)
        self.assertEqual(account.server, "Gerchik-Real")
        self.assertEqual(server.tls_server_name, "")
        self.assertTrue(server.is_default)
        risk_profile, _ = RiskProfile.objects.get_or_create(account=account)
        self.assertFalse(risk_profile.trading_enabled)
        self.assertNotIn("password", response.data)
        credential = AccountCredential.objects.get(account=account)
        self.assertEqual(
            decrypt_password(credential.password_encrypted),
            "main-trading-password",
        )

    @override_settings(
        MT5_ADAPTER_URL="http://mt5-adapter:8081",
        MT5_ADAPTER_API_TOKEN="test-internal-token",
        MT5_CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii"),
    )
    @patch("apps.accounts.broker_discovery.MT5AdapterClient.get")
    def test_web_terminal_url_rejects_unmatched_mt5_server_site(self, adapter_get):
        adapter_get.return_value = {
            "results": [
                {
                    "company": "Unrelated",
                    "servers": [
                        {
                            "name": "Unrelated-Real",
                            "site": "unrelated.example",
                            "is_demo": False,
                        }
                    ],
                }
            ]
        }
        self.client.force_authenticate(self.user)

        response = self.client.post(
            "/api/v1/accounts/",
            {
                "web_terminal_url": "https://gerchik.co/ru/mt5web",
                "credentials": {"login": "880012345", "password": "secret"},
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("web_terminal_url", response.data)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 0)

    def test_enable_trading_requires_explicit_confirmation_and_verified_gateway(self):
        account, _ = create_demo_account(self.user)
        RiskProfile.objects.filter(account=account).update(trading_enabled=False)
        self.client.force_authenticate(self.user)
        url = f"/api/v1/accounts/{account.pk}/risk/trading/"

        missing_confirmation = self.client.post(
            url, {"enabled": True}, format="json"
        )
        self.assertEqual(missing_confirmation.status_code, 400)

        enabled = self.client.post(
            url, {"enabled": True, "confirm": True}, format="json"
        )
        self.assertEqual(enabled.status_code, 200, enabled.data)
        self.assertTrue(enabled.data["trading_enabled"])

        disabled = self.client.post(
            url, {"enabled": False}, format="json"
        )
        self.assertEqual(disabled.status_code, 200)
        self.assertFalse(disabled.data["trading_enabled"])

    def test_mt5_account_creation_rejects_real_environment(self):
        self.client.force_authenticate(self.user)
        with override_settings(
            MT5_CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode("ascii")
        ):
            response = self.client.post(
                "/api/v1/accounts/",
                {
                    "broker_id": str(Broker.objects.get(slug="alfa-forex").pk),
                    "name": "Alfa real",
                    "environment": "real",
                    "server": "AlfaForex-Real",
                    "credentials": {
                        "login": "2000095616",
                        "password": "broker-secret",
                    },
                },
                format="json",
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(TradingAccount.objects.filter(user=self.user).count(), 0)


    @patch("apps.accounts.views.prewarm_account_market_data.delay")
    def test_demo_account_creation_schedules_market_history_prewarm(
        self,
        prewarm,
    ):
        self.client.force_authenticate(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/api/v1/accounts/demo/",
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 201)
        prewarm.assert_called_once_with(response.data["id"])

    @patch("apps.accounts.views.prewarm_account_market_data.delay")
    def test_successful_connection_schedules_market_history_prewarm(
        self,
        prewarm,
    ):
        account, _ = create_demo_account(self.user)
        self.client.force_authenticate(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f"/api/v1/accounts/{account.pk}/test-connection/",
                {},
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        prewarm.assert_called_once_with(str(account.pk))
