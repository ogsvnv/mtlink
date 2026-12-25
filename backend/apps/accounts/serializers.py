from django.db import transaction
from rest_framework import serializers

from apps.accounts.credentials import encrypt_password
from apps.accounts.models import (
    AccountCredential,
    AccountSnapshot,
    Broker,
    BrokerServer,
    TradingAccount,
)


class BrokerServerSerializer(serializers.ModelSerializer):
    tls_configured = serializers.SerializerMethodField()

    def get_tls_configured(self, obj):
        return bool(obj.tls_server_name.strip())

    class Meta:
        model = BrokerServer
        fields = ("id", "name", "is_demo", "is_default", "tls_configured")
        read_only_fields = fields


class BrokerSerializer(serializers.ModelSerializer):
    servers = serializers.SerializerMethodField()

    def get_servers(self, obj):
        servers = obj.servers.filter(is_active=True).order_by("-is_default", "name")
        return BrokerServerSerializer(servers, many=True).data

    class Meta:
        model = Broker
        fields = (
            "id", "slug", "name", "adapter_key", "web_terminal_url",
            "description", "capabilities", "servers",
        )
        read_only_fields = fields


class AccountSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountSnapshot
        fields = (
            "balance",
            "equity",
            "margin",
            "free_margin",
            "credit",
            "currency",
            "source",
            "observed_at",
        )
        read_only_fields = fields


class MT5CredentialsSerializer(serializers.Serializer):
    login = serializers.CharField(max_length=20, trim_whitespace=True)
    password = serializers.CharField(
        max_length=256,
        trim_whitespace=False,
        write_only=True,
    )

    def validate_login(self, value):
        if not value.isdecimal() or int(value) <= 0 or int(value) >= 2**64:
            raise serializers.ValidationError(
                "Login must be a positive MT5 account number."
            )
        return str(int(value))


class TradingAccountCreateSerializer(serializers.Serializer):
    web_terminal_url = serializers.CharField(max_length=500, required=False)
    broker_id = serializers.PrimaryKeyRelatedField(
        source="broker",
        queryset=Broker.objects.filter(is_active=True),
        required=False,
    )
    name = serializers.CharField(max_length=120, required=False)
    environment = serializers.ChoiceField(
        choices=TradingAccount.Environment.choices,
        required=False,
    )
    server = serializers.CharField(max_length=128, required=False)
    server_id = serializers.PrimaryKeyRelatedField(
        queryset=BrokerServer.objects.filter(is_active=True),
        required=False,
        write_only=True,
    )
    credentials = MT5CredentialsSerializer()

    def validate(self, attrs):
        web_terminal_url = attrs.pop("web_terminal_url", "").strip()
        server_profile = attrs.pop("server_id", None)
        user = self.context["request"].user

        if server_profile is not None:
            if web_terminal_url:
                raise serializers.ValidationError(
                    "Use either the web-terminal URL or the selected broker server."
                )
            if any(key in attrs for key in ("name", "environment", "server")):
                raise serializers.ValidationError(
                    "When server_id is supplied, name and environment are derived from it."
                )
            broker = attrs.get("broker")
            if broker is None:
                raise serializers.ValidationError(
                    {"broker_id": "This field is required when selecting a server."}
                )
            if broker.adapter_key != "mt5":
                raise serializers.ValidationError(
                    {"broker_id": "This endpoint currently supports MT5 brokers only."}
                )
            if server_profile.broker_id != broker.pk:
                raise serializers.ValidationError(
                    {"server_id": "The selected server does not belong to this broker."}
                )
            if not server_profile.tls_server_name.strip():
                raise serializers.ValidationError(
                    {
                        "server_id": (
                            "Администратор должен указать точное TLS Server Name (SNI) "
                            "для этого MT5-сервера в Django Admin → Brokers → Servers."
                        )
                    }
                )

            environment = (
                TradingAccount.Environment.DEMO
                if server_profile.is_demo
                else TradingAccount.Environment.REAL
            )
            login = attrs["credentials"]["login"]
            attrs.update(
                {
                    "server": server_profile.name,
                    "environment": environment,
                    "name": f"{broker.name} {login}"[:120],
                }
            )
            if TradingAccount.objects.filter(
                user=user,
                broker=broker,
                environment=environment,
                external_id=login,
            ).exists():
                raise serializers.ValidationError(
                    {"credentials": {"login": "This MT5 account is already connected."}}
                )
            return attrs

        if web_terminal_url:
            if any(key in attrs for key in ("broker", "name", "environment", "server")):
                raise serializers.ValidationError(
                    "Use either the web-terminal URL or the legacy broker/server fields."
                )
            from apps.accounts.broker_discovery import (
                BrokerResolutionError,
                resolve_web_terminal,
            )

            try:
                broker, server = resolve_web_terminal(web_terminal_url)
            except BrokerResolutionError as error:
                raise serializers.ValidationError(
                    {"web_terminal_url": str(error)}
                ) from None
            attrs.update(
                {
                    "broker": broker,
                    "server": server.name,
                    "environment": (
                        TradingAccount.Environment.DEMO
                        if server.is_demo
                        else TradingAccount.Environment.REAL
                    ),
                    "name": f"{broker.name} {attrs['credentials']['login']}"[:120],
                }
            )
            if TradingAccount.objects.filter(
                user=user,
                broker=broker,
                environment=attrs["environment"],
                external_id=attrs["credentials"]["login"],
            ).exists():
                raise serializers.ValidationError(
                    {"credentials": {"login": "This MT5 account is already connected."}}
                )
            return attrs

        required = ("broker", "name", "environment", "server")
        missing = [field for field in required if field not in attrs]
        if missing:
            raise serializers.ValidationError(
                {field: "This field is required." for field in missing}
            )
        if attrs["broker"].adapter_key != "mt5":
            raise serializers.ValidationError(
                {"broker_id": "This endpoint currently supports MT5 brokers only."}
            )
        if attrs["environment"] != TradingAccount.Environment.DEMO:
            raise serializers.ValidationError(
                {"environment": "Use a broker web-terminal URL to add a real account."}
            )
        user = self.context["request"].user
        if TradingAccount.objects.filter(
            user=user,
            broker=attrs["broker"],
            environment=attrs["environment"],
            name=attrs["name"],
        ).exists():
            raise serializers.ValidationError(
                {"name": "An account with this name already exists for this broker."}
            )
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        credentials = validated_data.pop("credentials")
        account = TradingAccount.objects.create(
            user=self.context["request"].user,
            external_id=credentials["login"],
            **validated_data,
        )
        AccountCredential.objects.create(
            account=account,
            password_encrypted=encrypt_password(credentials["password"]),
        )
        return account


class AccountTerminalPreferencesSerializer(serializers.Serializer):
    active_symbols = serializers.ListField(
        child=serializers.CharField(max_length=32, trim_whitespace=True),
        max_length=100,
        allow_empty=True,
    )

    def validate_active_symbols(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Symbols must be unique.")
        return value


class TradingAccountSerializer(serializers.ModelSerializer):
    broker = BrokerSerializer(read_only=True)
    connection_status = serializers.SerializerMethodField()
    last_checked_at = serializers.SerializerMethodField()
    credentials_configured = serializers.SerializerMethodField()
    snapshot = serializers.SerializerMethodField()

    class Meta:
        model = TradingAccount
        fields = (
            "id",
            "name",
            "broker",
            "environment",
            "external_id",
            "server",
            "currency",
            "leverage",
            "connection_status",
            "last_checked_at",
            "credentials_configured",
            "snapshot",
            "created_at",
        )
        read_only_fields = fields

    def get_connection_status(self, obj):
        if not hasattr(obj, "connection"):
            return "disconnected"
        return obj.connection.status

    def get_last_checked_at(self, obj):
        if not hasattr(obj, "connection"):
            return None
        return obj.connection.last_checked_at

    def get_credentials_configured(self, obj):
        try:
            obj.credentials
        except AccountCredential.DoesNotExist:
            return False
        return True

    def get_snapshot(self, obj):
        snapshot = obj.snapshots.order_by("-observed_at").first()
        if snapshot is None:
            return None
        return AccountSnapshotSerializer(snapshot).data
