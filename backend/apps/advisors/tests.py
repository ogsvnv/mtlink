import hashlib
import uuid
from datetime import timedelta
from importlib import import_module
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ParseError

from apps.accounts.models import (
    AccountCredential,
    Broker,
    BrokerServer,
    TradingAccount,
)
from apps.accounts.services import create_demo_account
from apps.advisors.lifecycle import claim_next_advisor_run
from apps.advisors.models import AdvisorInstance, AdvisorLog, AdvisorRun, AdvisorScript
from apps.market.models import MarketBar, Quote, TradingInstrument
from apps.market.services import get_market_data_feed
from apps.trading.models import Position, RiskProfile, TradeRequest
from apps.advisors.parsers import (
    AdvisorJSONParser,
    MAX_ADVISOR_REQUEST_SIZE,
)


User = get_user_model()

VALID_ADVISOR_SOURCE = """SDK_VERSION = "0.1"
NAME = "SMA crossover"
VERSION = "1.2.0"
PARAMETER_SCHEMA = {
    "fast_period": {"type": "integer", "default": 10, "minimum": 1},
}

class Advisor:
    def __init__(self):
        pass

    def on_bar(self, close):
        return None
"""


class AdvisorLibraryApiTests(TestCase):
    url = "/api/v1/advisors/library/"

    def setUp(self):
        self.user = User.objects.create_user(
            username="advisor-user",
            password="strong-test-password-2026",
        )
        self.other_user = User.objects.create_user(
            username="other-advisor-user",
            password="strong-test-password-2026",
        )
        self.client = Client()
        self.client.force_login(self.user)

    def create_script(self, code=VALID_ADVISOR_SOURCE):
        return self.client.post(
            self.url,
            {"code": code},
            content_type="application/json",
        )

    def test_create_stores_valid_advisor_and_version(self):
        response = self.create_script()

        self.assertEqual(response.status_code, 201)
        script = AdvisorScript.objects.get()
        self.assertEqual(script.user, self.user)
        self.assertEqual(script.name, "SMA crossover")
        self.assertEqual(script.version, "1.2.0")
        self.assertEqual(script.code, VALID_ADVISOR_SOURCE)
        self.assertEqual(response.json()["id"], str(script.id))
        self.assertEqual(response.json()["version"], "1.2.0")
        self.assertEqual(script.size_bytes, len(script.code.encode("utf-8")))
        self.assertEqual(
            script.parameter_schema,
            {
                "fast_period": {
                    "type": "integer",
                    "default": 10,
                    "minimum": 1,
                },
            },
        )

    def test_rejects_missing_developer_version(self):
        source = VALID_ADVISOR_SOURCE.replace('VERSION = "1.2.0"\n', "")
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("VERSION", response.json()["code"][0])

    def test_same_advisor_name_can_have_distinct_developer_versions(self):
        first = self.create_script()
        second_source = VALID_ADVISOR_SOURCE.replace(
            'VERSION = "1.2.0"',
            'VERSION = "2.0.0"',
        )
        second = self.create_script(code=second_source)

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 201)
        self.assertNotEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(
            set(AdvisorScript.objects.values_list("version", flat=True)),
            {"1.2.0", "2.0.0"},
        )

    def test_identical_source_reuses_library_entry(self):
        first = self.create_script()
        second = self.create_script()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json()["id"], second.json()["id"])
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_library_is_scoped_to_current_user(self):
        own = self.create_script()
        self.client.force_login(self.other_user)
        self.create_script(
            code=VALID_ADVISOR_SOURCE.replace("SMA crossover", "Other advisor")
        )

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [own.json()["id"]],
        )

    def test_list_contains_name_version_and_created_at(self):
        self.create_script()

        response = self.client.get(self.url)
        item = response.json()["results"][0]

        self.assertEqual(item["name"], "SMA crossover")
        self.assertEqual(item["version"], "1.2.0")
        self.assertIn("created_at", item)

    def test_delete_removes_advisor_from_current_users_library(self):
        created = self.create_script()

        response = self.client.delete(f"{self.url}{created.json()['id']}/")

        self.assertEqual(response.status_code, 204)
        self.assertFalse(AdvisorScript.objects.exists())

    def test_user_cannot_delete_another_users_advisor(self):
        self.client.force_login(self.other_user)
        created = self.create_script()

        self.client.force_login(self.user)
        response = self.client.delete(f"{self.url}{created.json()['id']}/")

        self.assertEqual(response.status_code, 404)
        self.assertTrue(AdvisorScript.objects.filter(pk=created.json()["id"]).exists())

    def test_rejects_invalid_python_syntax(self):
        response = self.create_script(code="def broken(:\n")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_missing_required_metadata(self):
        response = self.create_script(code="class Advisor:\n    pass\n")

        self.assertEqual(response.status_code, 400)
        self.assertIn("SDK_VERSION", response.json()["code"][0])

    def test_rejects_invalid_unicode_in_advisor_name(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'NAME = "SMA crossover"',
            r'NAME = "\ud800"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("NAME", response.json()["code"][0])

    def test_rejects_invalid_unicode_in_developer_version(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'VERSION = "1.2.0"',
            r'VERSION = "\ud800"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("VERSION", response.json()["code"][0])

    def test_rejects_unsupported_sdk_version(self):
        source = VALID_ADVISOR_SOURCE.replace(
            'SDK_VERSION = "0.1"',
            'SDK_VERSION = "9.9"',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("Неподдерживаемая", response.json()["code"][0])

    def test_rejects_missing_on_bar_method(self):
        source = VALID_ADVISOR_SOURCE.replace(
            "    def on_bar(self, close):\n        return None\n",
            "",
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("on_bar", response.json()["code"][0])

    def test_rejects_invalid_parameter_schema(self):
        source = VALID_ADVISOR_SOURCE.replace(
            '"fast_period": {"type": "integer", "default": 10, "minimum": 1},',
            '"fast_period": 10,',
        )
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 400)
        self.assertIn("PARAMETER_SCHEMA", response.json()["code"][0])

    def test_rejects_empty_source(self):
        response = self.create_script(code="  \n")

        self.assertEqual(response.status_code, 400)

    def test_rejects_null_character(self):
        response = self.create_script(code=VALID_ADVISOR_SOURCE + "\x00")

        self.assertEqual(response.status_code, 400)

    def test_rejects_lone_unicode_surrogate(self):
        response = self.create_script(code=VALID_ADVISOR_SOURCE + "\ud800")

        self.assertEqual(response.status_code, 400)
        self.assertIn("code", response.json())

    def test_rejects_source_over_size_limit(self):
        response = self.create_script(
            code=VALID_ADVISOR_SOURCE + ("#" * (256 * 1024))
        )

        self.assertEqual(response.status_code, 400)

    def test_rejects_oversized_json_request_body(self):
        body = b'{"code":"' + (b"x" * MAX_ADVISOR_REQUEST_SIZE) + b'"}'

        response = self.client.generic(
            "POST",
            self.url,
            body,
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdvisorScript.objects.count(), 0)

    def test_parser_bounds_body_without_content_length(self):
        class ReadTrackingStream(BytesIO):
            requested_size = None

            def read(self, size=-1):
                self.requested_size = size
                return super().read(size)

        stream = ReadTrackingStream(b"x" * (MAX_ADVISOR_REQUEST_SIZE + 10))
        parser = AdvisorJSONParser()

        with self.assertRaises(ParseError):
            parser.parse(
                stream,
                parser_context={
                    "request": SimpleNamespace(META={}),
                    "encoding": "utf-8",
                },
            )

        self.assertEqual(stream.requested_size, MAX_ADVISOR_REQUEST_SIZE + 1)
        self.assertEqual(stream.tell(), MAX_ADVISOR_REQUEST_SIZE + 1)

    def test_stores_source_without_executing_it(self):
        source = VALID_ADVISOR_SOURCE + '\nraise RuntimeError("must not execute")\n'
        response = self.create_script(code=source)

        self.assertEqual(response.status_code, 201)
        self.assertEqual(AdvisorScript.objects.get().code, source)

    def test_enforces_per_user_storage_quota(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        used_bytes = len(VALID_ADVISOR_SOURCE.encode("utf-8"))
        with patch(
            "apps.advisors.views.MAX_USER_ADVISOR_STORAGE",
            used_bytes + 1,
        ):
            response = self.create_script(
                code=VALID_ADVISOR_SOURCE + "# additional source\n"
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_enforces_per_user_script_count_quota(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        with patch("apps.advisors.views.MAX_USER_ADVISOR_SCRIPTS", 1):
            response = self.create_script(
                code=VALID_ADVISOR_SOURCE.replace(
                    "SMA crossover",
                    "Second advisor",
                )
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdvisorScript.objects.count(), 1)

    def test_duplicate_script_is_returned_at_script_count_limit(self):
        first = self.create_script()
        self.assertEqual(first.status_code, 201)

        with patch("apps.advisors.views.MAX_USER_ADVISOR_SCRIPTS", 1):
            duplicate = self.create_script()

        self.assertEqual(duplicate.status_code, 200)
        self.assertEqual(duplicate.json()["id"], first.json()["id"])

    def test_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.url)

        self.assertIn(response.status_code, (401, 403))



class AdvisorInstanceApiTests(TestCase):
    library_url = "/api/v1/advisors/library/"
    instances_url = "/api/v1/advisor-instances/"

    def setUp(self):
        self.user = User.objects.create_user(
            username="instance-user",
            password="strong-test-password-2026",
        )
        self.other_user = User.objects.create_user(
            username="instance-other-user",
            password="strong-test-password-2026",
        )
        self.client = Client()
        self.client.force_login(self.user)
        response = self.client.post(
            self.library_url,
            {"code": VALID_ADVISOR_SOURCE},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 201)
        self.script = AdvisorScript.objects.get(user=self.user)

    def create_instance(self, **overrides):
        payload = {
            "advisor_script_id": str(self.script.id),
            **overrides,
        }
        return self.client.post(
            self.instances_url,
            payload,
            content_type="application/json",
        )

    def test_create_instance_uses_schema_defaults_and_pins_version(self):
        response = self.create_instance()

        self.assertEqual(response.status_code, 201)
        instance = AdvisorInstance.objects.get()
        self.assertEqual(instance.user, self.user)
        self.assertEqual(instance.advisor_script, self.script)
        self.assertEqual(instance.name, "SMA crossover")
        self.assertEqual(instance.parameters, {"fast_period": 10})
        self.assertEqual(response.json()["advisor_script_id"], str(self.script.id))
        self.assertEqual(response.json()["advisor_version"], "1.2.0")
        self.assertEqual(
            response.json()["parameter_schema"],
            self.script.parameter_schema,
        )

    def test_create_instance_accepts_valid_parameter_values(self):
        response = self.create_instance(
            name="EURUSD fast",
            parameters={"fast_period": 20},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["name"], "EURUSD fast")
        self.assertEqual(response.json()["parameters"], {"fast_period": 20})

    def test_create_instance_rejects_unknown_parameter(self):
        response = self.create_instance(
            parameters={"fast_period": 10, "not_defined": 1},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorInstance.objects.exists())

    def test_instance_quota_is_enforced(self):
        with patch("apps.advisors.views.MAX_USER_ADVISOR_INSTANCES", 1):
            first = self.create_instance()
            second = self.create_instance(name="Second instance")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(AdvisorInstance.objects.filter(user=self.user).count(), 1)

    def test_schema_rejects_unhashable_parameter_type_without_server_error(self):
        source = VALID_ADVISOR_SOURCE.replace('"type": "integer"', '"type": []')
        response = self.client.post(
            self.library_url,
            {"code": source},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(AdvisorScript.objects.filter(user=self.user).count(), 1)

    def test_schema_rejects_non_finite_numeric_default(self):
        source = VALID_ADVISOR_SOURCE.replace(
            '"default": 10',
            '"default": 1e9999',
        )
        response = self.client.post(
            self.library_url,
            {"code": source},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_create_instance_rejects_wrong_type_and_out_of_range(self):
        wrong_type = self.create_instance(parameters={"fast_period": True})
        out_of_range = self.create_instance(parameters={"fast_period": 0})

        self.assertEqual(wrong_type.status_code, 400)
        self.assertEqual(out_of_range.status_code, 400)
        self.assertFalse(AdvisorInstance.objects.exists())

    def test_create_instance_supports_all_parameter_types(self):
        source = VALID_ADVISOR_SOURCE.replace(
            '"fast_period": {"type": "integer", "default": 10, "minimum": 1},',
            '"amount": {"type": "number", "default": 1.5, "minimum": 0.5, '
            '"maximum": 5.0, "step": 0.5},\n'
            '    "enabled": {"type": "boolean", "default": True},\n'
            '    "label": {"type": "string", "default": "EURUSD", '
            '"min_length": 3, "max_length": 20},\n'
            '    "mode": {"type": "choice", "default": "cross", '
            '"choices": ["cross", "direction"]},',
        )
        upload = self.client.post(
            self.library_url,
            {"code": source},
            content_type="application/json",
        )
        self.assertEqual(upload.status_code, 201)

        response = self.client.post(
            self.instances_url,
            {
                "advisor_script_id": upload.json()["id"],
                "parameters": {
                    "amount": 2.5,
                    "enabled": False,
                    "label": "Gold",
                    "mode": "direction",
                },
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.json()["parameters"],
            {
                "amount": 2.5,
                "enabled": False,
                "label": "Gold",
                "mode": "direction",
            },
        )

    def test_create_instance_rejects_value_off_numeric_step(self):
        source = VALID_ADVISOR_SOURCE.replace(
            '"minimum": 1}',
            '"minimum": 0, "step": 2}',
        )
        upload = self.client.post(
            self.library_url,
            {"code": source},
            content_type="application/json",
        )
        self.assertEqual(upload.status_code, 201)

        response = self.client.post(
            self.instances_url,
            {
                "advisor_script_id": upload.json()["id"],
                "parameters": {"fast_period": 11},
            },
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_patch_instance_updates_parameters_and_preserves_omitted_values(self):
        created = self.create_instance()
        instance_id = created.json()["id"]

        response = self.client.patch(
            f"{self.instances_url}{instance_id}/",
            {"name": "SMA EURUSD", "parameters": {"fast_period": 15}},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "SMA EURUSD")
        self.assertEqual(response.json()["parameters"], {"fast_period": 15})

    def test_patch_instance_rejects_invalid_parameters(self):
        created = self.create_instance()
        response = self.client.patch(
            f"{self.instances_url}{created.json()['id']}/",
            {"parameters": {"fast_period": -1}},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            AdvisorInstance.objects.get().parameters,
            {"fast_period": 10},
        )

    def test_patch_cannot_change_pinned_script_version(self):
        created = self.create_instance()
        response = self.client.patch(
            f"{self.instances_url}{created.json()['id']}/",
            {"advisor_script_id": str(self.script.id)},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)

    def test_list_instances_is_scoped_to_current_user(self):
        own = self.create_instance()
        self.client.force_login(self.other_user)
        other_source = VALID_ADVISOR_SOURCE.replace(
            "SMA crossover",
            "Other advisor",
        )
        upload = self.client.post(
            self.library_url,
            {"code": other_source},
            content_type="application/json",
        )
        self.assertEqual(upload.status_code, 201)
        self.client.post(
            self.instances_url,
            {"advisor_script_id": upload.json()["id"]},
            content_type="application/json",
        )

        self.client.force_login(self.user)
        response = self.client.get(self.instances_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["id"] for item in response.json()["results"]],
            [own.json()["id"]],
        )

    def test_user_cannot_create_instance_from_another_users_script(self):
        self.client.force_login(self.other_user)
        response = self.create_instance()

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorInstance.objects.exists())

    def test_user_cannot_read_update_or_delete_another_users_instance(self):
        created = self.create_instance()
        instance_id = created.json()["id"]
        self.client.force_login(self.other_user)

        get_response = self.client.get(f"{self.instances_url}{instance_id}/")
        patch_response = self.client.patch(
            f"{self.instances_url}{instance_id}/",
            {"name": "Changed"},
            content_type="application/json",
        )
        delete_response = self.client.delete(f"{self.instances_url}{instance_id}/")

        self.assertEqual(get_response.status_code, 404)
        self.assertEqual(patch_response.status_code, 404)
        self.assertEqual(delete_response.status_code, 404)
        self.assertTrue(AdvisorInstance.objects.filter(pk=instance_id).exists())

    def test_script_version_cannot_be_deleted_while_instance_exists(self):
        self.create_instance()

        response = self.client.delete(
            f"{self.library_url}{self.script.id}/"
        )

        self.assertEqual(response.status_code, 409)
        self.assertTrue(AdvisorScript.objects.filter(pk=self.script.id).exists())

    def test_delete_instance_releases_script_version(self):
        created = self.create_instance()
        instance_id = created.json()["id"]

        response = self.client.delete(f"{self.instances_url}{instance_id}/")
        script_response = self.client.delete(
            f"{self.library_url}{self.script.id}/"
        )

        self.assertEqual(response.status_code, 204)
        self.assertEqual(script_response.status_code, 204)
        self.assertFalse(AdvisorInstance.objects.exists())

    def test_instance_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.instances_url)

        self.assertIn(response.status_code, (401, 403))



class AdvisorSchemaMigrationTests(SimpleTestCase):
    def test_migration_backfill_rejects_nul_containing_choice(self):
        migration = import_module(
            "apps.advisors.migrations.0002_parameter_schema_and_instances"
        )
        source = r'''
PARAMETER_SCHEMA = {
    "mode": {
        "type": "choice",
        "default": "safe",
        "choices": ["safe", "\x00"],
    },
}
'''

        self.assertEqual(migration._extract_schema(source), {})



class AdvisorRunApiTests(TestCase):
    runs_url = "/api/v1/advisor-runs/"
    claim_url = "/api/v1/internal/strategy-runner/runs/claim/"
    heartbeat_url = "/api/v1/internal/strategy-runner/runs/{run_id}/heartbeat/"
    runner_token = "test-strategy-runner-token-32-bytes"

    def setUp(self):
        self.user = User.objects.create_user(
            username="run-user",
            password="strong-test-password-2026",
        )
        self.other_user = User.objects.create_user(
            username="run-other-user",
            password="strong-test-password-2026",
        )
        self.account, _ = create_demo_account(self.user)
        self.instrument = TradingInstrument.objects.get(
            broker=self.account.broker,
            symbol="EURUSD",
        )
        self.script = AdvisorScript.objects.create(
            user=self.user,
            name="SMA crossover",
            version="1.2.0",
            code=VALID_ADVISOR_SOURCE,
            sha256=hashlib.sha256(
                VALID_ADVISOR_SOURCE.encode("utf-8")
            ).hexdigest(),
            size_bytes=len(VALID_ADVISOR_SOURCE.encode("utf-8")),
            parameter_schema={
                "fast_period": {
                    "type": "integer",
                    "default": 10,
                    "minimum": 1,
                },
            },
        )
        self.instance = AdvisorInstance.objects.create(
            user=self.user,
            advisor_script=self.script,
            name="SMA EURUSD",
            parameters={"fast_period": 15},
        )
        self.client = Client()
        self.client.force_login(self.user)

    def create_run(self, **overrides):
        payload = {
            "advisor_instance_id": str(self.instance.pk),
            "account_id": str(self.account.pk),
            "instrument_id": str(self.instrument.pk),
            "timeframe": "M5",
            **overrides,
        }
        return self.client.post(
            self.runs_url,
            payload,
            content_type="application/json",
        )

    def test_runner_logs_are_persisted_and_visible_across_accounts(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")
        event_id = str(uuid.uuid4())
        payload = {
            "events": [
                {
                    "event_id": event_id,
                    "level": "warning",
                    "message": "Spread is high; Bearer abcsecret",
                }
            ]
        }

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "logs-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "logs-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query = f"?worker_id=logs-worker&generation={generation}"
            endpoint = f"/api/v1/internal/strategy-runner/runs/{run_id}/logs/{query}"
            first = self.runner_post(endpoint, payload)
            retry = self.runner_post(endpoint, payload)

        self.assertEqual(first.status_code, 202, first.data)
        self.assertEqual(retry.status_code, 202, retry.data)
        self.assertEqual(AdvisorLog.objects.filter(user=self.user).count(), 1)
        log = AdvisorLog.objects.get(user=self.user)
        self.assertEqual(log.event_id, uuid.UUID(event_id))
        self.assertEqual(log.advisor_instance, self.instance)
        self.assertEqual(log.run_id, uuid.UUID(run_id))
        self.assertEqual(log.symbol, self.instrument.symbol)
        self.assertEqual(log.level, AdvisorLog.Level.WARNING)
        self.assertEqual(log.message, "Spread is high; Bearer [redacted]")

        AdvisorLog.objects.create(
            user=self.other_user,
            advisor_name="Other strategy",
            run_name="Other run",
            symbol="GBPUSD",
            timeframe="M5",
            generation=1,
            level=AdvisorLog.Level.INFO,
            message="Private event",
        )
        response = self.client.get("/api/v1/advisor-logs/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)
        self.assertEqual(response.json()["results"][0]["advisor_name"], self.instance.name)

    def test_runner_logs_reject_stale_generation(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "stale-logs-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "stale-logs-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            response = self.runner_post(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/logs/"
                f"?worker_id=stale-logs-worker&generation={generation + 1}",
                {
                    "events": [
                        {
                            "event_id": str(uuid.uuid4()),
                            "level": "info",
                            "message": "stale event",
                        }
                    ]
                },
            )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(AdvisorLog.objects.exists())

    def test_advisor_log_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get("/api/v1/advisor-logs/")

        self.assertIn(response.status_code, (401, 403))

    def create_mt5_account(self, environment=TradingAccount.Environment.REAL):
        broker = Broker.objects.get(slug="alfa-forex")
        is_demo = environment == TradingAccount.Environment.DEMO
        server_name = "AlfaForex-Demo" if is_demo else "AlfaForexRU-Real"
        BrokerServer.objects.update_or_create(
            broker=broker,
            name=server_name,
            defaults={
                "tls_server_name": "trade.alfaforex.ru",
                "is_demo": is_demo,
                "is_active": True,
            },
        )
        account = TradingAccount.objects.create(
            user=self.user,
            broker=broker,
            name=f"MT5 {environment}",
            environment=environment,
            external_id="300001234",
            server=server_name,
            currency="USD",
            leverage=100,
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted="encrypted-test-credential",
        )
        instrument, _ = TradingInstrument.objects.get_or_create(
            broker=broker,
            symbol="EURUSD",
            defaults={
                "display_name": "Euro / US Dollar",
                "asset_class": TradingInstrument.AssetClass.FOREX,
                "base_currency": "EUR",
                "quote_currency": "USD",
                "digits": 5,
                "point": "0.00001",
                "contract_size": "100000",
                "min_volume": "0.01",
                "max_volume": "100",
                "volume_step": "0.01",
                "is_active": True,
            },
        )
        instrument.is_active = True
        instrument.save(update_fields=("is_active", "updated_at"))
        RiskProfile.objects.update_or_create(
            account=account,
            defaults={"trading_enabled": True, "is_halted": False},
        )
        return account, instrument

    def create_run_for_account(self, account, instrument):
        return self.client.post(
            self.runs_url,
            {
                "advisor_instance_id": str(self.instance.pk),
                "account_id": str(account.pk),
                "instrument_id": str(instrument.pk),
                "timeframe": "M5",
            },
            content_type="application/json",
        )

    @staticmethod
    def mt5_gateway_stub():
        return SimpleNamespace(
            capabilities=SimpleNamespace(trading=True),
            test_connection=Mock(
                return_value=SimpleNamespace(
                    available=True,
                    error_message="",
                )
            ),
        )

    def runner_post(self, url, payload):
        return self.client.post(
            url,
            payload,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.runner_token}",
        )

    def runner_get(self, url):
        return self.client.get(
            url,
            HTTP_AUTHORIZATION=f"Bearer {self.runner_token}",
        )

    def test_create_run_pins_demo_feed_and_parameter_snapshot(self):
        response = self.create_run()

        self.assertEqual(response.status_code, 201)
        run = AdvisorRun.objects.get()
        self.assertEqual(run.user, self.user)
        self.assertEqual(run.advisor_instance, self.instance)
        self.assertEqual(run.account, self.account)
        self.assertEqual(run.instrument, self.instrument)
        self.assertEqual(run.feed.account, self.account)
        self.assertEqual(run.parameters, {"fast_period": 15})
        self.assertEqual(response.json()["status"], AdvisorRun.Status.CREATED)
        self.assertEqual(response.json()["desired_state"], "stopped")
        self.assertEqual(response.json()["advisor_version"], "1.2.0")

    def test_run_copies_parameters_and_is_not_changed_by_later_instance_edits(self):
        response = self.create_run()
        run = AdvisorRun.objects.get(pk=response.json()["id"])

        self.instance.parameters = {"fast_period": 30}
        self.instance.save(update_fields=("parameters", "updated_at"))

        run.refresh_from_db()
        self.assertEqual(run.parameters, {"fast_period": 15})

    def test_run_requires_demo_gateway_account(self):
        self.account.environment = TradingAccount.Environment.REAL
        self.account.save(update_fields=("environment", "updated_at"))

        response = self.create_run()

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorRun.objects.exists())

    def test_run_accepts_mt5_demo_account_with_matching_server_profile(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.DEMO
        )

        response = self.create_run_for_account(account, instrument)

        self.assertEqual(response.status_code, 201, response.data)
        run = AdvisorRun.objects.get(pk=response.json()["id"])
        self.assertEqual(run.account, account)
        self.assertEqual(run.feed.adapter_key, "mt5")
        self.assertIsNone(run.live_trading_confirmed_at)

    def test_mt5_demo_start_does_not_require_live_opt_in(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.DEMO
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=False),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            response = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 202, response.data)
        self.assertIsNone(
            AdvisorRun.objects.get(pk=run_id).live_trading_confirmed_at
        )
        gateway.test_connection.assert_called_once_with(account)

    def test_stopped_run_rebinds_feed_after_mt5_environment_change(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.DEMO
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        run = AdvisorRun.objects.get(pk=run_id)
        original_feed_id = run.feed_id
        gateway = self.mt5_gateway_stub()

        with patch("apps.advisors.lifecycle.get_gateway", return_value=gateway):
            started = self.client.post(f"{self.runs_url}{run_id}/start/")

        self.assertEqual(started.status_code, 202, started.data)

        account.environment = TradingAccount.Environment.REAL
        account.server = "AlfaForexRU-Real"
        account.save(update_fields=("environment", "server", "updated_at"))
        BrokerServer.objects.update_or_create(
            broker=account.broker,
            name=account.server,
            defaults={
                "tls_server_name": "trade.alfaforex.ru",
                "is_demo": False,
                "is_active": True,
            },
        )

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            active_start = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )
            stopped = self.client.post(f"{self.runs_url}{run_id}/stop/")
            restarted = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(active_start.status_code, 409, active_start.data)
        self.assertEqual(stopped.status_code, 200, stopped.data)
        self.assertEqual(restarted.status_code, 202, restarted.data)

        run.refresh_from_db()
        self.assertNotEqual(run.feed_id, original_feed_id)
        self.assertEqual(run.feed.environment, TradingAccount.Environment.REAL)
        self.assertEqual(run.feed.server, "AlfaForexRU-Real")
        self.assertFalse(run.feed.server_config["is_demo"])

    def test_real_mt5_restart_requires_a_fresh_confirmation(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            started = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )
            stopped = self.client.post(f"{self.runs_url}{run_id}/stop/")
            unconfirmed = self.client.post(
                f"{self.runs_url}{run_id}/restart/",
                {},
                content_type="application/json",
            )
            restarted = self.client.post(
                f"{self.runs_url}{run_id}/restart/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(started.status_code, 202)
        self.assertEqual(stopped.status_code, 200)
        self.assertEqual(unconfirmed.status_code, 409)
        self.assertEqual(restarted.status_code, 202)
        self.assertIsNotNone(
            AdvisorRun.objects.get(pk=run_id).live_trading_confirmed_at
        )

    def test_real_mt5_run_requires_a_real_server_profile(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        BrokerServer.objects.filter(
            broker=account.broker,
            name=account.server,
        ).update(is_demo=True)

        response = self.create_run_for_account(account, instrument)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorRun.objects.exists())

    def test_real_mt5_start_requires_operator_flag_and_explicit_confirmation(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=False),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            disabled = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(disabled.status_code, 409)
        gateway.test_connection.assert_not_called()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            unconfirmed = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {},
                content_type="application/json",
            )

        self.assertEqual(unconfirmed.status_code, 409)
        gateway.test_connection.assert_not_called()

    def test_real_mt5_start_requires_enabled_non_halted_risk_profile(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        RiskProfile.objects.filter(account=account).update(
            trading_enabled=False
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            response = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 409)
        gateway.test_connection.assert_not_called()
        self.assertEqual(
            AdvisorRun.objects.get(pk=run_id).status,
            AdvisorRun.Status.CREATED,
        )

    def test_real_mt5_start_checks_gateway_and_records_confirmation(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            response = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 202, response.data)
        gateway.test_connection.assert_called_once_with(account)
        run = AdvisorRun.objects.get(pk=run_id)
        self.assertEqual(run.status, AdvisorRun.Status.QUEUED)
        self.assertIsNotNone(run.live_trading_confirmed_at)

    def test_stopping_real_mt5_run_clears_live_confirmation(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            started = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )
            stopped = self.client.post(f"{self.runs_url}{run_id}/stop/")

        self.assertEqual(started.status_code, 202)
        self.assertEqual(stopped.status_code, 200)
        run = AdvisorRun.objects.get(pk=run_id)
        self.assertIsNone(run.live_trading_confirmed_at)
        self.assertEqual(run.status, AdvisorRun.Status.STOPPED)

    def test_real_mt5_strategy_order_requires_live_confirmation_and_platform_flag(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()
        bar_time = timezone.now() - timedelta(minutes=5)
        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            started = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )
        self.assertEqual(started.status_code, 202, started.data)

        run = AdvisorRun.objects.get(pk=run_id)
        MarketBar.objects.create(
            account=account,
            instrument=instrument,
            feed=run.feed,
            timeframe="M5",
            time=bar_time,
            open="1.10000",
            high="1.10100",
            low="1.09900",
            close="1.10050",
            volume="10",
            volume_type=MarketBar.VolumeType.TICK,
            source="mt5",
            synthetic=False,
            is_complete=True,
        )

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "live-strategy-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "live-strategy-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query_url = (
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/"
                f"?worker_id=live-strategy-worker&generation={generation}"
            )
            payload = {
                "command_id": str(uuid.uuid4()),
                "operation": "market_buy",
                "volume": "0.01",
                "bar_time": bar_time.isoformat(),
            }
            with (
                override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=False),
                patch("apps.advisors.runner_api.submit_trade_request") as submit,
            ):
                disabled = self.runner_post(query_url, payload)

            self.assertEqual(disabled.status_code, 403)
            submit.assert_not_called()

            with (
                override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
                patch(
                    "apps.advisors.runner_api.submit_trade_request",
                    return_value=(object(), True),
                ) as submit,
                patch("apps.advisors.runner_api.TradeRequestSerializer") as serializer,
            ):
                serializer.return_value.data = {"source": "strategy"}
                accepted = self.runner_post(query_url, payload)

        self.assertEqual(accepted.status_code, 201, accepted.data)
        self.assertEqual(accepted.data["source"], "strategy")
        self.assertEqual(
            submit.call_args.kwargs["source"],
            TradeRequest.Source.STRATEGY,
        )
        self.assertEqual(
            submit.call_args.kwargs["account_id"],
            account.pk,
        )

    def test_run_rejects_account_owned_by_another_user(self):
        other_account, _ = create_demo_account(self.other_user)

        response = self.create_run(account_id=str(other_account.pk))

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorRun.objects.exists())

    def test_run_rejects_instance_owned_by_another_user(self):
        other_script = AdvisorScript.objects.create(
            user=self.other_user,
            name="Other SMA",
            version="1.0.0",
            code=VALID_ADVISOR_SOURCE,
            sha256="b" * 64,
            size_bytes=len(VALID_ADVISOR_SOURCE.encode("utf-8")),
            parameter_schema={},
        )
        other_instance = AdvisorInstance.objects.create(
            user=self.other_user,
            advisor_script=other_script,
            name="Other instance",
            parameters={},
        )

        response = self.create_run(advisor_instance_id=str(other_instance.pk))

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorRun.objects.exists())

    def test_run_rejects_instrument_from_another_broker(self):
        other_broker = Broker.objects.create(
            slug="other-demo",
            name="Other Demo",
            adapter_key="demo-gateway",
        )
        other_instrument = TradingInstrument.objects.create(
            broker=other_broker,
            symbol="EURUSD",
            display_name="EUR/USD",
        )

        response = self.create_run(instrument_id=str(other_instrument.pk))

        self.assertEqual(response.status_code, 400)
        self.assertFalse(AdvisorRun.objects.exists())

    def test_list_runs_is_scoped_to_current_user(self):
        created = self.create_run()
        self.assertEqual(created.status_code, 201)
        other_account, _ = create_demo_account(self.other_user)
        other_instrument = TradingInstrument.objects.get(
            broker=other_account.broker,
            symbol="EURUSD",
        )
        other_script = AdvisorScript.objects.create(
            user=self.other_user,
            name="Other SMA",
            version="1.0.0",
            code=VALID_ADVISOR_SOURCE,
            sha256="c" * 64,
            size_bytes=len(VALID_ADVISOR_SOURCE.encode("utf-8")),
            parameter_schema={},
        )
        other_instance = AdvisorInstance.objects.create(
            user=self.other_user,
            advisor_script=other_script,
            name="Other instance",
            parameters={},
        )
        AdvisorRun.objects.create(
            user=self.other_user,
            advisor_instance=other_instance,
            account=other_account,
            instrument=other_instrument,
            feed=get_market_data_feed(other_account),
            name="Other run",
            timeframe="M5",
            parameters={},
        )

        response = self.client.get(self.runs_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)
        self.assertEqual(response.json()["results"][0]["id"], created.json()["id"])

    def test_start_stop_and_restart_increment_fencing_generation(self):
        created = self.create_run()
        run_id = created.json()["id"]

        started = self.client.post(f"{self.runs_url}{run_id}/start/")
        repeated_start = self.client.post(f"{self.runs_url}{run_id}/start/")
        stopped = self.client.post(f"{self.runs_url}{run_id}/stop/")
        restarted = self.client.post(f"{self.runs_url}{run_id}/restart/")

        self.assertEqual(started.status_code, 202)
        self.assertEqual(started.json()["status"], AdvisorRun.Status.QUEUED)
        self.assertEqual(started.json()["generation"], 1)
        self.assertEqual(repeated_start.json()["generation"], 1)
        self.assertEqual(stopped.json()["status"], AdvisorRun.Status.STOPPED)
        self.assertEqual(stopped.json()["generation"], 2)
        self.assertEqual(restarted.json()["status"], AdvisorRun.Status.QUEUED)
        self.assertEqual(restarted.json()["generation"], 3)

    def test_restart_waits_for_current_worker_ack_before_new_generation_is_queued(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-before-restart"},
            )
            old_generation = claimed.json()["generation"]
            running = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-before-restart",
                    "generation": old_generation,
                    "status": "running",
                },
            )
            self.assertEqual(running.json()["status"], AdvisorRun.Status.RUNNING)

            restart = self.client.post(f"{self.runs_url}{run_id}/restart/")
            self.assertEqual(restart.status_code, 202)
            self.assertEqual(restart.json()["status"], AdvisorRun.Status.STOPPING)
            self.assertEqual(restart.json()["desired_state"], "running")
            self.assertTrue(restart.json()["restart_requested"])
            self.assertEqual(restart.json()["generation"], old_generation)

            second_worker_early = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-after-restart"},
            )
            self.assertEqual(second_worker_early.status_code, 204)

            stopping = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-before-restart",
                    "generation": old_generation,
                    "status": "running",
                },
            )
            self.assertEqual(stopping.json()["status"], AdvisorRun.Status.STOPPING)
            self.assertTrue(stopping.json()["restart_requested"])

            stopped = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-before-restart",
                    "generation": old_generation,
                    "status": "stopped",
                },
            )
            self.assertEqual(stopped.json()["status"], AdvisorRun.Status.QUEUED)
            self.assertFalse(stopped.json()["restart_requested"])
            self.assertEqual(stopped.json()["generation"], old_generation + 1)

            second_worker = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-after-restart"},
            )

        self.assertEqual(second_worker.status_code, 200)
        self.assertEqual(second_worker.json()["id"], run_id)
        self.assertEqual(second_worker.json()["generation"], old_generation + 1)

    def test_unconfirmed_worker_shutdown_blocks_restart_create_and_delete(self):
        created = self.create_run()
        run_id = created.json()["id"]
        run = AdvisorRun.objects.get(pk=run_id)
        run.status = AdvisorRun.Status.FAILED
        run.last_error_code = "heartbeat_timeout"
        run.last_error_message = "Worker heartbeat expired."
        run.save(
            update_fields=(
                "status",
                "last_error_code",
                "last_error_message",
                "updated_at",
            )
        )

        restart = self.client.post(f"{self.runs_url}{run_id}/restart/")
        delete = self.client.delete(f"{self.runs_url}{run_id}/")
        create_another = self.create_run(timeframe="M15")

        self.assertEqual(restart.status_code, 409)
        self.assertEqual(delete.status_code, 409)
        self.assertEqual(create_another.status_code, 409)
        self.assertEqual(AdvisorRun.objects.filter(advisor_instance=self.instance).count(), 1)

    def test_stop_cancels_a_pending_restart(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-stop-restart"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-stop-restart",
                    "generation": generation,
                    "status": "running",
                },
            )

            restart = self.client.post(f"{self.runs_url}{run_id}/restart/")
            self.assertTrue(restart.json()["restart_requested"])

            stopped_by_user = self.client.post(f"{self.runs_url}{run_id}/stop/")
            self.assertFalse(stopped_by_user.json()["restart_requested"])
            self.assertEqual(
                stopped_by_user.json()["desired_state"],
                AdvisorRun.DesiredState.STOPPED,
            )

            worker_stopped = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-stop-restart",
                    "generation": generation,
                    "status": "stopped",
                },
            )

        self.assertEqual(worker_stopped.json()["status"], AdvisorRun.Status.STOPPED)
        self.assertFalse(worker_stopped.json()["restart_requested"])
        self.assertEqual(worker_stopped.json()["generation"], generation)

    def test_start_rejects_second_active_run_for_same_instance_and_market_series(self):
        first = self.create_run()
        second = self.create_run()
        first_start = self.client.post(
            f"{self.runs_url}{first.json()['id']}/start/"
        )
        second_start = self.client.post(
            f"{self.runs_url}{second.json()['id']}/start/"
        )

        self.assertEqual(first_start.status_code, 202)
        self.assertEqual(second_start.status_code, 409)

    def test_stop_running_run_waits_for_worker_acknowledgement(self):
        response = self.create_run()
        run_id = response.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-1"},
            )
            self.assertEqual(claimed.status_code, 200)
            generation = claimed.json()["generation"]
            running = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-1",
                    "generation": generation,
                    "status": "running",
                },
            )
            self.assertEqual(running.json()["status"], "running")

        stopping = self.client.post(f"{self.runs_url}{run_id}/stop/")
        self.assertEqual(stopping.status_code, 202)
        self.assertEqual(stopping.json()["status"], AdvisorRun.Status.STOPPING)

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            stop_requested = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-1",
                    "generation": generation,
                    "status": "running",
                },
            )
            self.assertEqual(stop_requested.json()["desired_state"], "stopped")
            self.assertEqual(stop_requested.json()["status"], AdvisorRun.Status.STOPPING)

            stopped = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-1",
                    "generation": generation,
                    "status": "stopped",
                },
            )

        self.assertEqual(stopped.json()["status"], AdvisorRun.Status.STOPPED)
        self.assertIsNone(stopped.json()["lease_expires_at"])

    def test_claim_requires_configured_bearer_token(self):
        self.create_run()
        run = AdvisorRun.objects.get()
        self.client.post(f"{self.runs_url}{run.pk}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=""):
            response = self.client.post(
                self.claim_url,
                {"worker_id": "worker-1"},
                content_type="application/json",
            )

        self.assertEqual(response.status_code, 401)
        run.refresh_from_db()
        self.assertEqual(run.status, AdvisorRun.Status.QUEUED)

    def test_claim_retry_returns_the_same_worker_lease(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            first = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-retry"},
            )
            retry = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-retry"},
            )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["id"], first.json()["id"])
        self.assertEqual(retry.json()["generation"], first.json()["generation"])

    def test_claim_returns_only_run_metadata_not_source_or_credentials(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            response = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-1"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], run_id)
        self.assertEqual(response.json()["symbol"], "EURUSD")
        self.assertEqual(response.json()["parameters"], {"fast_period": 15})
        self.assertIn("advisor_script_sha256", response.json())
        self.assertNotIn("code", response.json())
        self.assertNotIn("password", response.json())
        self.assertEqual(TradeRequest.objects.count(), 0)

    def test_runner_reads_verified_source_and_cached_closed_bars(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        quote = Quote.objects.get(
            account=self.account,
            instrument=self.instrument,
        )
        previous_quote_time = quote.observed_at
        stale_quote_time = timezone.now() - timedelta(hours=1)
        Quote.objects.filter(pk=quote.pk).update(
            observed_at=stale_quote_time
        )

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "market-worker"},
            )
            generation = claimed.json()["generation"]
            query = f"?worker_id=market-worker&generation={generation}"
            source = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/source/{query}"
            )
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/{query}"
            )

        self.assertEqual(source.status_code, 200, source.data)
        self.assertEqual(source.data["source"], VALID_ADVISOR_SOURCE)
        self.assertEqual(
            source.data["sha256"],
            hashlib.sha256(VALID_ADVISOR_SOURCE.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(source.data["sdk_version"], "0.1")
        self.assertEqual(market.status_code, 200, market.data)
        self.assertEqual(market.data["symbol"], "EURUSD")
        self.assertEqual(market.data["feed_id"], claimed.json()["feed_id"])
        self.assertTrue(market.data["synthetic"])
        quote.refresh_from_db()
        self.assertGreater(quote.observed_at, stale_quote_time)
        self.assertGreaterEqual(quote.observed_at, previous_quote_time)
        self.assertEqual(
            market.data["quote"]["observed_at"],
            quote.observed_at.isoformat(),
        )
        self.assertTrue(market.data["bars"])
        self.assertTrue(all(bar["is_complete"] for bar in market.data["bars"]))
        self.assertLessEqual(len(market.data["bars"]), 200)

    def test_strategy_order_executes_on_demo_through_risk_manager(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "demo-trading-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "demo-trading-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query = (
                f"?worker_id=demo-trading-worker&generation={generation}"
            )
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/{query}"
            )
            response = self.runner_post(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/{query}",
                {
                    "command_id": str(uuid.uuid4()),
                    "operation": "market_buy",
                    "volume": "0.01",
                    "bar_time": market.data["bars"][-1]["time"],
                    "comment": "SMA test",
                },
            )

        self.assertEqual(market.status_code, 200, market.data)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["source"], TradeRequest.Source.STRATEGY)
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        self.assertEqual(response.data["risk_code"], "approved")
        self.assertEqual(Position.objects.filter(account=self.account).count(), 3)
        self.assertEqual(TradeRequest.objects.filter(account=self.account).count(), 1)

    def test_strategy_can_close_only_its_instrument_position_with_trading_disabled(self):
        position = Position.objects.create(
            account=self.account,
            instrument=self.instrument,
            external_id="strategy-close-test",
            side=Position.Side.BUY,
            status=Position.Status.OPEN,
            volume="0.01",
            open_price="1.0800000000",
            opened_at=timezone.now(),
        )
        RiskProfile.objects.filter(account=self.account).update(
            trading_enabled=False
        )
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "close-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "close-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query = f"?worker_id=close-worker&generation={generation}"
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/{query}"
            )
            position_ids = [item["id"] for item in market.data["positions"]]
            seeded_eurusd = Position.objects.get(
                account=self.account,
                external_id="DEMO-POS-1001",
            )
            seeded_gbpusd = Position.objects.get(
                account=self.account,
                external_id="DEMO-POS-1002",
            )
            self.assertCountEqual(
                position_ids,
                [str(position.pk), str(seeded_eurusd.pk)],
            )
            self.assertNotIn(str(seeded_gbpusd.pk), position_ids)
            response = self.runner_post(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/{query}",
                {
                    "command_id": str(uuid.uuid4()),
                    "operation": "close_position",
                    "position_id": str(position.pk),
                    "bar_time": market.data["bars"][-1]["time"],
                },
            )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["source"], TradeRequest.Source.STRATEGY)
        self.assertEqual(
            response.data["operation"],
            TradeRequest.Operation.CLOSE_POSITION,
        )
        self.assertEqual(response.data["status"], TradeRequest.Status.FILLED)
        self.assertEqual(response.data["risk_code"], "approved")
        position.refresh_from_db()
        self.assertEqual(position.status, Position.Status.CLOSED)

    def test_strategy_cannot_close_position_from_another_instrument(self):
        other_instrument = (
            TradingInstrument.objects
            .filter(broker=self.account.broker)
            .exclude(pk=self.instrument.pk)
            .first()
        )
        self.assertIsNotNone(other_instrument)
        position = Position.objects.create(
            account=self.account,
            instrument=other_instrument,
            external_id="foreign-instrument-position",
            side=Position.Side.BUY,
            status=Position.Status.OPEN,
            volume="0.01",
            open_price="0.8500000000",
            opened_at=timezone.now(),
        )
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "scope-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "scope-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/"
                f"?worker_id=scope-worker&generation={generation}"
            )
            response = self.runner_post(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/"
                f"?worker_id=scope-worker&generation={generation}",
                {
                    "command_id": str(uuid.uuid4()),
                    "operation": "close_position",
                    "position_id": str(position.pk),
                    "bar_time": market.data["bars"][-1]["time"],
                },
            )

        self.assertEqual(response.status_code, 409)
        position.refresh_from_db()
        self.assertEqual(position.status, Position.Status.OPEN)

    def test_strategy_order_limit_is_enforced_by_backend_per_bar(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "order-limit-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "order-limit-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query = (
                f"?worker_id=order-limit-worker&generation={generation}"
            )
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/{query}"
            )
            bar_time = market.data["bars"][-1]["time"]
            responses = [
                self.runner_post(
                    f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/{query}",
                    {
                        "command_id": str(uuid.uuid4()),
                        "operation": "market_buy",
                        "volume": "0.01",
                        "bar_time": bar_time,
                    },
                )
                for _ in range(6)
            ]

        self.assertEqual(
            [response.status_code for response in responses],
            [201, 201, 201, 201, 201, 429],
        )
        self.assertEqual(TradeRequest.objects.count(), 5)

    def test_strategy_order_is_idempotent_and_passes_risk_manager(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")
        RiskProfile.objects.filter(account=self.account).update(
            trading_enabled=False
        )

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "trading-worker"},
            )
            generation = claimed.json()["generation"]
            heartbeat = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "trading-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            self.assertEqual(heartbeat.json()["status"], AdvisorRun.Status.RUNNING)
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/"
                f"?worker_id=trading-worker&generation={generation}"
            )
            orders_url = (
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/"
                f"?worker_id=trading-worker&generation={generation}"
            )
            command_id = str(uuid.uuid4())
            payload = {
                "command_id": command_id,
                "operation": "market_buy",
                "volume": "0.01",
                "bar_time": market.data["bars"][-1]["time"],
            }
            first = self.runner_post(orders_url, payload)
            duplicate = self.runner_post(orders_url, payload)

        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data["source"], TradeRequest.Source.STRATEGY)
        self.assertEqual(first.data["status"], TradeRequest.Status.RISK_REJECTED)
        self.assertEqual(first.data["risk_code"], "trading_disabled")
        self.assertEqual(duplicate.status_code, 200, duplicate.data)
        self.assertEqual(duplicate.data["id"], first.data["id"])
        self.assertEqual(
            TradeRequest.objects.filter(account=self.account).count(),
            1,
        )

    def test_confirmed_real_run_can_close_position_after_live_kill_switch(self):
        account, instrument = self.create_mt5_account(
            TradingAccount.Environment.REAL
        )
        position = Position.objects.create(
            account=account,
            instrument=instrument,
            external_id="live-close-test",
            side=Position.Side.BUY,
            status=Position.Status.OPEN,
            volume="0.01",
            open_price="1.0800000000",
            opened_at=timezone.now(),
        )
        created = self.create_run_for_account(account, instrument)
        run_id = created.json()["id"]
        gateway = self.mt5_gateway_stub()
        gateway.list_positions = Mock(return_value=[position])

        with (
            override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=True),
            patch("apps.advisors.lifecycle.get_gateway", return_value=gateway),
        ):
            started = self.client.post(
                f"{self.runs_url}{run_id}/start/",
                {"confirm_live_trading": True},
                content_type="application/json",
            )

        self.assertEqual(started.status_code, 202, started.data)
        run = AdvisorRun.objects.get(pk=run_id)
        bar_time = timezone.now() - timedelta(minutes=5)
        MarketBar.objects.create(
            account=account,
            instrument=instrument,
            feed=run.feed,
            timeframe="M5",
            time=bar_time,
            open="1.10000",
            high="1.10100",
            low="1.09900",
            close="1.10050",
            volume="10",
            volume_type=MarketBar.VolumeType.TICK,
            source="mt5",
            synthetic=False,
            is_complete=True,
        )

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "live-close-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "live-close-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            query_url = (
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/"
                f"?worker_id=live-close-worker&generation={generation}"
            )
            payload = {
                "command_id": str(uuid.uuid4()),
                "operation": "close_position",
                "position_id": str(position.pk),
                "bar_time": bar_time.isoformat(),
            }
            with (
                override_settings(STRATEGY_RUNNER_ALLOW_LIVE_TRADING=False),
                patch("apps.advisors.runner_api.get_gateway", return_value=gateway),
                patch(
                    "apps.advisors.runner_api.submit_trade_request",
                    return_value=(object(), True),
                ) as submit,
                patch("apps.advisors.runner_api.TradeRequestSerializer") as serializer,
            ):
                serializer.return_value.data = {"source": "strategy"}
                response = self.runner_post(query_url, payload)

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["source"], "strategy")
        gateway.list_positions.assert_called_once_with(account)
        self.assertEqual(
            submit.call_args.kwargs["source"],
            TradeRequest.Source.STRATEGY,
        )
        self.assertEqual(
            submit.call_args.kwargs["payload"]["operation"],
            TradeRequest.Operation.CLOSE_POSITION,
        )

    def test_strategy_order_is_rejected_after_restart_is_requested(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "restart-worker"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "restart-worker",
                    "generation": generation,
                    "status": "running",
                },
            )
            market = self.runner_get(
                f"/api/v1/internal/strategy-runner/runs/{run_id}/market/"
                f"?worker_id=restart-worker&generation={generation}"
            )
            restart = self.client.post(
                f"{self.runs_url}{run_id}/restart/"
            )
            orders_url = (
                f"/api/v1/internal/strategy-runner/runs/{run_id}/orders/"
                f"?worker_id=restart-worker&generation={generation}"
            )
            response = self.runner_post(
                orders_url,
                {
                    "command_id": str(uuid.uuid4()),
                    "operation": "market_buy",
                    "volume": "0.01",
                    "bar_time": market.data["bars"][-1]["time"],
                },
            )

        self.assertEqual(restart.status_code, 202)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(TradeRequest.objects.count(), 0)

    def test_stale_generation_cannot_send_heartbeat_after_restart(self):
        response = self.create_run()
        run_id = response.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-1"},
            )
            old_generation = claimed.json()["generation"]

            restarted = self.client.post(f"{self.runs_url}{run_id}/restart/")
            self.assertEqual(restarted.status_code, 202)
            self.assertEqual(restarted.json()["generation"], old_generation)
            self.assertTrue(restarted.json()["restart_requested"])

            stopped = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-1",
                    "generation": old_generation,
                    "status": "stopped",
                },
            )
            self.assertEqual(stopped.json()["status"], AdvisorRun.Status.QUEUED)
            self.assertEqual(stopped.json()["generation"], old_generation + 1)

            stale = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-1",
                    "generation": old_generation,
                    "status": "running",
                },
            )

        self.assertEqual(stale.status_code, 409)
        self.assertEqual(
            AdvisorRun.objects.get(pk=run_id).status,
            AdvisorRun.Status.QUEUED,
        )

    def test_heartbeat_timeout_marks_run_failed_on_next_claim_poll(self):
        run = AdvisorRun.objects.create(
            user=self.user,
            advisor_instance=self.instance,
            account=self.account,
            instrument=self.instrument,
            feed=get_market_data_feed(self.account),
            name="Timed run",
            timeframe="M5",
            parameters=self.instance.parameters,
            status=AdvisorRun.Status.RUNNING,
            desired_state=AdvisorRun.DesiredState.RUNNING,
            generation=1,
            worker_id="lost-worker",
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        claimed = claim_next_advisor_run("worker-2")

        self.assertIsNone(claimed)
        run.refresh_from_db()
        self.assertEqual(run.status, AdvisorRun.Status.FAILED)
        self.assertEqual(run.last_error_code, "heartbeat_timeout")
        self.assertEqual(run.worker_id, "")

    def test_worker_failure_clears_pending_restart_flag(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        with override_settings(STRATEGY_RUNNER_TOKEN=self.runner_token):
            claimed = self.runner_post(
                self.claim_url,
                {"worker_id": "worker-failing-during-restart"},
            )
            generation = claimed.json()["generation"]
            self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-failing-during-restart",
                    "generation": generation,
                    "status": "running",
                },
            )

            restart = self.client.post(f"{self.runs_url}{run_id}/restart/")
            self.assertTrue(restart.json()["restart_requested"])

            failed = self.runner_post(
                self.heartbeat_url.format(run_id=run_id),
                {
                    "worker_id": "worker-failing-during-restart",
                    "generation": generation,
                    "status": "failed",
                    "error_code": "runner_crashed",
                },
            )
            next_claim = self.runner_post(
                self.claim_url,
                {"worker_id": "replacement-worker"},
            )

        self.assertEqual(failed.status_code, 200)
        self.assertEqual(failed.json()["status"], AdvisorRun.Status.FAILED)
        self.assertFalse(failed.json()["restart_requested"])
        self.assertIsNone(failed.json()["lease_expires_at"])
        self.assertEqual(next_claim.status_code, 204)

        run = AdvisorRun.objects.get(pk=run_id)
        self.assertEqual(run.last_error_code, "runner_crashed")
        self.assertFalse(run.restart_requested)

    def test_expired_lease_clears_pending_restart_flag(self):
        run = AdvisorRun.objects.create(
            user=self.user,
            advisor_instance=self.instance,
            account=self.account,
            instrument=self.instrument,
            feed=get_market_data_feed(self.account),
            name="Restart timeout",
            timeframe="M5",
            parameters=self.instance.parameters,
            status=AdvisorRun.Status.STOPPING,
            desired_state=AdvisorRun.DesiredState.RUNNING,
            restart_requested=True,
            generation=1,
            worker_id="lost-restart-worker",
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        claimed = claim_next_advisor_run("worker-after-restart-timeout")

        self.assertIsNone(claimed)
        run.refresh_from_db()
        self.assertEqual(run.status, AdvisorRun.Status.FAILED)
        self.assertEqual(run.last_error_code, "heartbeat_timeout")
        self.assertFalse(run.restart_requested)

    def test_active_run_without_lease_is_failed_on_supervisor_poll(self):
        run = AdvisorRun.objects.create(
            user=self.user,
            advisor_instance=self.instance,
            account=self.account,
            instrument=self.instrument,
            feed=get_market_data_feed(self.account),
            name="Missing lease",
            timeframe="M5",
            parameters=self.instance.parameters,
            status=AdvisorRun.Status.RUNNING,
            desired_state=AdvisorRun.DesiredState.RUNNING,
            generation=1,
            worker_id="worker-without-lease",
            lease_expires_at=None,
        )

        claimed = claim_next_advisor_run("worker-after-missing-lease")

        self.assertIsNone(claimed)
        run.refresh_from_db()
        self.assertEqual(run.status, AdvisorRun.Status.FAILED)
        self.assertEqual(run.last_error_code, "heartbeat_timeout")
        self.assertEqual(run.worker_id, "")

    def test_expired_stop_lease_is_not_reported_as_confirmed_stopped(self):
        run = AdvisorRun.objects.create(
            user=self.user,
            advisor_instance=self.instance,
            account=self.account,
            instrument=self.instrument,
            feed=get_market_data_feed(self.account),
            name="Stop timeout",
            timeframe="M5",
            parameters=self.instance.parameters,
            status=AdvisorRun.Status.STOPPING,
            desired_state=AdvisorRun.DesiredState.STOPPED,
            generation=1,
            worker_id="lost-stop-worker",
            lease_expires_at=timezone.now() - timedelta(seconds=1),
        )

        claim_next_advisor_run("worker-after-timeout")

        run.refresh_from_db()
        self.assertEqual(run.status, AdvisorRun.Status.FAILED)
        self.assertEqual(run.last_error_code, "stop_unconfirmed")
        self.assertNotEqual(run.status, AdvisorRun.Status.STOPPED)

    def test_run_cannot_be_deleted_while_active(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.post(f"{self.runs_url}{run_id}/start/")

        response = self.client.delete(f"{self.runs_url}{run_id}/")

        self.assertEqual(response.status_code, 409)
        self.assertTrue(AdvisorRun.objects.filter(pk=run_id).exists())

    def test_instance_cannot_be_deleted_while_run_history_exists(self):
        self.create_run()

        response = self.client.delete(
            f"/api/v1/advisor-instances/{self.instance.pk}/"
        )

        self.assertEqual(response.status_code, 409)
        self.assertTrue(AdvisorInstance.objects.filter(pk=self.instance.pk).exists())

    def test_user_cannot_read_or_delete_another_users_run(self):
        created = self.create_run()
        run_id = created.json()["id"]
        self.client.force_login(self.other_user)

        read = self.client.get(f"{self.runs_url}{run_id}/")
        delete = self.client.delete(f"{self.runs_url}{run_id}/")

        self.assertEqual(read.status_code, 404)
        self.assertEqual(delete.status_code, 404)

    def test_run_api_requires_authentication(self):
        self.client.logout()

        response = self.client.get(self.runs_url)

        self.assertIn(response.status_code, (401, 403))
