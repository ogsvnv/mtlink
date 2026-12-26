from rest_framework import serializers

from apps.accounts.models import BrokerServer, TradingAccount
from apps.advisors.models import AdvisorInstance, AdvisorLog, AdvisorRun
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import TradingInstrument


class AdvisorRunSerializer(serializers.ModelSerializer):
    advisor_instance_id = serializers.UUIDField(read_only=True)
    advisor_name = serializers.CharField(
        source="advisor_instance.name",
        read_only=True,
    )
    advisor_version = serializers.CharField(
        source="advisor_instance.advisor_script.version",
        read_only=True,
    )
    account_id = serializers.UUIDField(read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    account_environment = serializers.CharField(
        source="account.environment",
        read_only=True,
    )
    instrument_id = serializers.UUIDField(read_only=True)
    live_trading_confirmed_at = serializers.DateTimeField(read_only=True)
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)
    feed_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = AdvisorRun
        fields = (
            "id",
            "name",
            "advisor_instance_id",
            "advisor_name",
            "advisor_version",
            "account_id",
            "account_name",
            "account_environment",
            "instrument_id",
            "live_trading_confirmed_at",
            "symbol",
            "feed_id",
            "timeframe",
            "parameters",
            "status",
            "desired_state",
            "restart_requested",
            "generation",
            "lease_expires_at",
            "heartbeat_at",
            "started_at",
            "stopped_at",
            "last_error_code",
            "last_error_message",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class AdvisorRunCreateSerializer(serializers.Serializer):
    advisor_instance_id = serializers.PrimaryKeyRelatedField(
        source="advisor_instance",
        queryset=AdvisorInstance.objects.none(),
    )
    account_id = serializers.PrimaryKeyRelatedField(
        source="account",
        queryset=TradingAccount.objects.none(),
    )
    instrument_id = serializers.PrimaryKeyRelatedField(
        source="instrument",
        queryset=TradingInstrument.objects.none(),
    )
    timeframe = serializers.ChoiceField(choices=tuple(TIMEFRAME_MINUTES))
    name = serializers.CharField(max_length=120, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        user = self.context["request"].user
        self.fields["advisor_instance_id"].queryset = AdvisorInstance.objects.filter(
            user=user
        )
        self.fields["account_id"].queryset = TradingAccount.objects.filter(
            user=user
        )
        self.fields["instrument_id"].queryset = TradingInstrument.objects.filter(
            is_active=True
        )

    def validate(self, attrs):
        instance = attrs["advisor_instance"]
        account = attrs["account"]
        instrument = attrs["instrument"]

        is_demo_gateway = (
            account.environment == TradingAccount.Environment.DEMO
            and account.broker.adapter_key == "demo-gateway"
        )
        is_mt5_account = account.broker.adapter_key == "mt5"
        if not (is_demo_gateway or is_mt5_account):
            raise serializers.ValidationError(
                {
                    "account_id": (
                        "Советники доступны только на Demo Gateway или MT5."
                    )
                }
            )
        if is_mt5_account:
            server_profile = BrokerServer.objects.filter(
                broker=account.broker,
                name=account.server,
                is_active=True,
            ).first()
            if (
                server_profile is None
                or not server_profile.tls_server_name.strip()
                or server_profile.is_demo
                != (account.environment == TradingAccount.Environment.DEMO)
            ):
                raise serializers.ValidationError(
                    {
                        "account_id": (
                            "MT5-сервер неактивен, не настроен для TLS "
                            "или не соответствует типу счёта."
                        )
                    }
                )
        if instrument.broker_id != account.broker_id or not instrument.is_active:
            raise serializers.ValidationError(
                {
                    "instrument_id": (
                        "Инструмент должен быть активен и принадлежать "
                        "выбранному брокеру."
                    )
                }
            )

        name = attrs.get("name") or (
            f"{instance.name} · {instrument.symbol} · {attrs['timeframe']}"
        )
        name = name.strip()[:120]
        if not name or "\x00" in name:
            raise serializers.ValidationError(
                {"name": "Имя запуска должно быть непустой строкой."}
            )
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise serializers.ValidationError(
                {"name": "Имя запуска содержит некорректный Unicode."}
            ) from None

        attrs["name"] = name
        attrs["parameters"] = dict(instance.parameters)
        return attrs


class AdvisorRunClaimRequestSerializer(serializers.Serializer):
    worker_id = serializers.RegexField(
        regex=r"^[A-Za-z0-9_.:-]{1,128}$",
        max_length=128,
    )


class AdvisorRunHeartbeatSerializer(serializers.Serializer):
    worker_id = serializers.RegexField(
        regex=r"^[A-Za-z0-9_.:-]{1,128}$",
        max_length=128,
    )
    generation = serializers.IntegerField(min_value=1)
    status = serializers.ChoiceField(
        choices=(
            AdvisorRun.Status.STARTING,
            AdvisorRun.Status.RUNNING,
            AdvisorRun.Status.STOPPING,
            AdvisorRun.Status.STOPPED,
            AdvisorRun.Status.FAILED,
        )
    )
    error_code = serializers.RegexField(
        regex=r"^[a-z0-9_.-]{1,64}$",
        max_length=64,
        required=False,
        default="",
    )
    error_message = serializers.CharField(
        max_length=255,
        required=False,
        allow_blank=True,
        default="",
        trim_whitespace=True,
    )


class AdvisorRunClaimSerializer(serializers.ModelSerializer):
    advisor_instance_id = serializers.UUIDField(read_only=True)
    advisor_script_id = serializers.UUIDField(
        source="advisor_instance.advisor_script_id",
        read_only=True,
    )
    advisor_script_sha256 = serializers.CharField(
        source="advisor_instance.advisor_script.sha256",
        read_only=True,
    )
    advisor_version = serializers.CharField(
        source="advisor_instance.advisor_script.version",
        read_only=True,
    )
    account_id = serializers.UUIDField(read_only=True)
    instrument_id = serializers.UUIDField(read_only=True)
    symbol = serializers.CharField(source="instrument.symbol", read_only=True)
    feed_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = AdvisorRun
        fields = (
            "id",
            "generation",
            "desired_state",
            "advisor_instance_id",
            "advisor_script_id",
            "advisor_script_sha256",
            "advisor_version",
            "account_id",
            "instrument_id",
            "symbol",
            "feed_id",
            "timeframe",
            "parameters",
        )
        read_only_fields = fields


class AdvisorRunSupervisorStateSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdvisorRun
        fields = (
            "id",
            "generation",
            "status",
            "desired_state",
            "restart_requested",
            "lease_expires_at",
        )
        read_only_fields = fields


class AdvisorLogEventSerializer(serializers.Serializer):
    event_id = serializers.UUIDField()
    level = serializers.ChoiceField(choices=AdvisorLog.Level.choices)
    message = serializers.CharField(max_length=1000, trim_whitespace=True)

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Ожидается JSON-объект.")
        unknown = set(data) - {"event_id", "level", "message"}
        if unknown:
            raise serializers.ValidationError(
                {field: "Неизвестное поле." for field in sorted(unknown)}
            )
        return super().to_internal_value(data)

    def validate_message(self, value):
        if not value:
            raise serializers.ValidationError("Сообщение не должно быть пустым.")
        return value


class AdvisorRunLogsBatchSerializer(serializers.Serializer):
    events = serializers.ListField(
        child=AdvisorLogEventSerializer(),
        allow_empty=False,
        max_length=100,
    )

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Ожидается JSON-объект.")
        unknown = set(data) - {"events"}
        if unknown:
            raise serializers.ValidationError(
                {field: "Неизвестное поле." for field in sorted(unknown)}
            )
        return super().to_internal_value(data)


class AdvisorLogFilterSerializer(serializers.Serializer):
    level = serializers.ChoiceField(
        choices=AdvisorLog.Level.choices,
        required=False,
    )
    advisor_instance_id = serializers.UUIDField(required=False)
