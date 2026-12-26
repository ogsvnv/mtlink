import hashlib
from datetime import datetime, timedelta, timezone as datetime_timezone

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import TradingAccount
from apps.advisors.authentication import StrategyRunnerAuthentication
from apps.advisors.models import AdvisorLog, AdvisorRun
from apps.advisors.parsers import AdvisorJSONParser
from apps.advisors.run_serializers import AdvisorRunLogsBatchSerializer
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import MarketBar, Quote
from apps.journal.services import sanitize_text
from apps.market.services import get_cached_market_bars, store_market_bars
from apps.trading.models import Position, TradeRequest
from apps.trading.serializers import TradeRequestSerializer
from apps.trading.services import (
    IdempotencyConflict,
    submit_trade_request,
)


class RunnerWorkerQuerySerializer(serializers.Serializer):
    worker_id = serializers.RegexField(
        regex=r"^[A-Za-z0-9_.:-]{1,128}$",
        max_length=128,
    )
    generation = serializers.IntegerField(min_value=1)
    refresh_positions = serializers.BooleanField(
        required=False,
        default=False,
    )
    limit = serializers.IntegerField(
        required=False,
        default=200,
        min_value=1,
        max_value=500,
    )


class AdvisorTradeIntentSerializer(serializers.Serializer):
    command_id = serializers.UUIDField()
    operation = serializers.ChoiceField(
        choices=(
            TradeRequest.Operation.MARKET_BUY,
            TradeRequest.Operation.MARKET_SELL,
            TradeRequest.Operation.CLOSE_POSITION,
        )
    )
    position_id = serializers.UUIDField(required=False)
    bar_time = serializers.DateTimeField()
    volume = serializers.DecimalField(
        max_digits=20,
        decimal_places=8,
        min_value=0,
        required=False,
        allow_null=True,
    )
    stop_loss = serializers.DecimalField(
        max_digits=24,
        decimal_places=10,
        min_value=0,
        required=False,
        allow_null=True,
    )
    take_profit = serializers.DecimalField(
        max_digits=24,
        decimal_places=10,
        min_value=0,
        required=False,
        allow_null=True,
    )
    comment = serializers.CharField(
        max_length=31,
        required=False,
        allow_blank=True,
        trim_whitespace=True,
    )

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Ожидается JSON-объект.")
        allowed = {
            "command_id",
            "operation",
            "position_id",
            "bar_time",
            "volume",
            "stop_loss",
            "take_profit",
            "comment",
        }
        unknown = set(data) - allowed
        if unknown:
            raise serializers.ValidationError(
                {field: "Неизвестное поле." for field in sorted(unknown)}
            )
        return super().to_internal_value(data)

    def validate(self, attrs):
        operation = attrs["operation"]
        if operation == TradeRequest.Operation.CLOSE_POSITION:
            if not attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "Для закрытия нужна позиция."}
                )
            if attrs.get("volume") is not None and attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "Объём закрытия должен быть положительным."}
                )
            if (
                attrs.get("stop_loss") is not None
                or attrs.get("take_profit") is not None
                or attrs.get("comment")
            ):
                raise serializers.ValidationError(
                    "Закрытие принимает только position_id и необязательный volume."
                )
        else:
            if attrs.get("position_id"):
                raise serializers.ValidationError(
                    {"position_id": "Для рыночной заявки position_id не допускается."}
                )
            if attrs.get("volume") is None or attrs["volume"] <= 0:
                raise serializers.ValidationError(
                    {"volume": "Объём должен быть положительным."}
                )
            for field in ("stop_loss", "take_profit"):
                if attrs.get(field) is not None and attrs[field] <= 0:
                    raise serializers.ValidationError(
                        {field: "Цена должна быть положительной."}
                    )
        return attrs


def _get_leased_run(run_id, values, *, lock=True, running_only=False):
    now = timezone.now()
    statuses = (
        (AdvisorRun.Status.RUNNING,)
        if running_only
        else (AdvisorRun.Status.STARTING, AdvisorRun.Status.RUNNING)
    )
    queryset = AdvisorRun.objects.filter(
        pk=run_id,
        worker_id=values["worker_id"],
        generation=values["generation"],
        lease_expires_at__gt=now,
        status__in=statuses,
        desired_state=AdvisorRun.DesiredState.RUNNING,
        restart_requested=False,
    ).select_related(
        "user",
        "advisor_instance__advisor_script",
        "account__broker",
        "instrument",
        "feed",
    )
    if lock:
        queryset = queryset.select_for_update()
    return queryset.first()


class AdvisorRunSourceView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)

    def get(self, request, run_id):
        query = RunnerWorkerQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        run = _get_leased_run(run_id, query.validated_data, lock=False)
        if run is None:
            return Response(
                {"detail": "Run lease is stale or stopping."},
                status=status.HTTP_409_CONFLICT,
            )

        script = run.advisor_instance.advisor_script
        digest = hashlib.sha256(script.code.encode("utf-8")).hexdigest()
        if digest != script.sha256:
            return Response(
                {"detail": "Advisor source hash verification failed."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            {
                "source": script.code,
                "sha256": digest,
                "sdk_version": "0.1",
                "version": script.version,
            }
        )


class AdvisorRunMarketView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)

    def get(self, request, run_id):
        query = RunnerWorkerQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        values = query.validated_data
        run = _get_leased_run(run_id, values, lock=False)
        if run is None:
            return Response(
                {"detail": "Run lease is stale or stopping."},
                status=status.HTTP_409_CONFLICT,
            )

        now = timezone.now()
        interval_seconds = TIMEFRAME_MINUTES[run.timeframe] * 60
        end_timestamp = int(now.timestamp())
        end_timestamp -= end_timestamp % interval_seconds
        end = datetime.fromtimestamp(
            end_timestamp,
            tz=datetime_timezone.utc,
        )
        start = end - timedelta(seconds=interval_seconds * values["limit"])

        try:
            gateway = get_gateway(run.account)
            if not gateway.capabilities.historical_data:
                raise GatewayUnavailable(
                    "Historical market data is not supported by this gateway."
                )
            cached = get_cached_market_bars(
                account=run.account,
                instrument=run.instrument,
                feed=run.feed,
                timeframe=run.timeframe,
                start=start,
                end=end,
                now=now,
            )
            if cached is None:
                gateway_bars = gateway.list_bars(
                    account=run.account,
                    instrument=run.instrument,
                    timeframe=run.timeframe,
                    start=start,
                    end=end,
                    limit=values["limit"],
                )
                cache_state = store_market_bars(
                    account=run.account,
                    instrument=run.instrument,
                    feed=run.feed,
                    timeframe=run.timeframe,
                    start=start,
                    end=end,
                    bars=gateway_bars,
                    source=gateway.source,
                    synthetic=gateway.capabilities.synthetic_data,
                    now=now,
                )
                bars = list(
                    MarketBar.objects.filter(
                        account=run.account,
                        instrument=run.instrument,
                        feed=run.feed,
                        timeframe=run.timeframe,
                        time__gte=start,
                        time__lt=end,
                        is_complete=True,
                    ).order_by("time")
                )
                cached_hit = False
            else:
                cache_state, bars = cached
                cached_hit = True
        except (GatewayUnavailable, ValueError) as error:
            return Response(
                {"detail": str(error) or "Market data is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        bars = [bar for bar in bars if bar.is_complete]

        try:
            if values["refresh_positions"]:
                gateway.list_positions(run.account)
            gateway_quotes = gateway.list_quotes(
                run.account,
                symbols=[run.instrument.symbol],
            )
        except GatewayUnavailable as error:
            return Response(
                {"detail": str(error) or "Market data is unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        quote = gateway_quotes[0] if gateway_quotes else None
        if quote is None:
            quote = Quote.objects.filter(
                account=run.account,
                instrument=run.instrument,
            ).order_by("-observed_at").first()
        quote_payload = None
        if quote is not None:
            quote_payload = {
                "bid": str(quote.bid),
                "ask": str(quote.ask),
                "observed_at": quote.observed_at.isoformat(),
            }

        return Response(
            {
                "symbol": run.instrument.symbol,
                "timeframe": run.timeframe,
                "feed_id": str(run.feed_id),
                "source": cache_state.source,
                "synthetic": cache_state.synthetic,
                "cached": cached_hit,
                "quote": quote_payload,
                "positions": [
                    {
                        "id": str(position.pk),
                        "side": position.side,
                        "volume": str(position.volume),
                        "open_price": str(position.open_price),
                        "stop_loss": (
                            str(position.stop_loss)
                            if position.stop_loss is not None
                            else None
                        ),
                        "take_profit": (
                            str(position.take_profit)
                            if position.take_profit is not None
                            else None
                        ),
                    }
                    for position in Position.objects.filter(
                        account=run.account,
                        instrument=run.instrument,
                        status=Position.Status.OPEN,
                    ).order_by("opened_at")
                ],
                "bars": [
                    {
                        "time": bar.time.isoformat(),
                        "open": str(bar.open),
                        "high": str(bar.high),
                        "low": str(bar.low),
                        "close": str(bar.close),
                        "volume": str(bar.volume),
                        "volume_type": bar.volume_type,
                        "is_complete": bar.is_complete,
                        "synthetic": bar.synthetic,
                    }
                    for bar in bars
                ],
            }
        )


class AdvisorRunTradeIntentView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)

    @transaction.atomic
    def post(self, request, run_id):
        query = RunnerWorkerQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        intent = AdvisorTradeIntentSerializer(data=request.data)
        intent.is_valid(raise_exception=True)

        run = _get_leased_run(
            run_id,
            query.validated_data,
            running_only=True,
        )
        if run is None:
            return Response(
                {"detail": "Run lease is stale, stopping, or not running."},
                status=status.HTTP_409_CONFLICT,
            )
        is_demo_gateway = (
            run.account.environment == TradingAccount.Environment.DEMO
            and run.account.broker.adapter_key == "demo-gateway"
        )
        is_mt5_account = (
            run.account.broker.adapter_key == "mt5"
            and run.account.environment in (
                TradingAccount.Environment.DEMO,
                TradingAccount.Environment.REAL,
            )
        )
        is_confirmed_live_mt5 = (
            run.account.environment == TradingAccount.Environment.REAL
            and is_mt5_account
            and run.live_trading_confirmed_at is not None
        )
        is_authorised_account = (
            is_demo_gateway
            or (
                is_mt5_account
                and (
                    run.account.environment == TradingAccount.Environment.DEMO
                    or is_confirmed_live_mt5
                )
            )
        )
        if (
            not is_authorised_account
            or run.instrument.broker_id != run.account.broker_id
            or not run.instrument.is_active
        ):
            return Response(
                {"detail": "This strategy run is not authorised to trade on the selected account."},
                status=status.HTTP_403_FORBIDDEN,
            )

        values = intent.validated_data
        if (
            run.account.environment == TradingAccount.Environment.REAL
            and values["operation"] != TradeRequest.Operation.CLOSE_POSITION
            and not settings.STRATEGY_RUNNER_ALLOW_LIVE_TRADING
        ):
            return Response(
                {"detail": "New real-account strategy orders are disabled by the platform operator."},
                status=status.HTTP_403_FORBIDDEN,
            )
        bar_time = values["bar_time"]
        bar_digest = hashlib.sha256(
            bar_time.isoformat().encode("utf-8")
        ).hexdigest()[:16]
        idempotency_prefix = (
            f"strategy:{run.pk}:{run.generation}:{bar_digest}:"
        )
        idempotency_key = f"{idempotency_prefix}{values['command_id']}"
        existing_request = TradeRequest.objects.filter(
            user=run.user,
            idempotency_key=idempotency_key,
        ).first()
        if existing_request is None:
            latest_bar = MarketBar.objects.filter(
                account=run.account,
                instrument=run.instrument,
                feed=run.feed,
                timeframe=run.timeframe,
                is_complete=True,
            ).order_by("-time").first()
            if latest_bar is None or latest_bar.time != bar_time:
                return Response(
                    {"detail": "The order must reference the latest completed bar."},
                    status=status.HTTP_409_CONFLICT,
                )
            bar_order_count = TradeRequest.objects.filter(
                user=run.user,
                idempotency_key__startswith=idempotency_prefix,
            ).count()
            if bar_order_count >= 5:
                return Response(
                    {"detail": "The limit of five strategy orders per bar was reached."},
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

        if values["operation"] == TradeRequest.Operation.CLOSE_POSITION:
            gateway = get_gateway(run.account)
            try:
                gateway.list_positions(run.account)
            except GatewayUnavailable as error:
                return Response(
                    {"detail": str(error) or "Position state is unavailable."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            position = Position.objects.select_for_update().filter(
                pk=values["position_id"],
                account=run.account,
                instrument=run.instrument,
                status=Position.Status.OPEN,
            ).first()
            if existing_request is None and position is None:
                return Response(
                    {"detail": "The position is not open for this run."},
                    status=status.HTTP_409_CONFLICT,
                )
            payload = {
                "operation": TradeRequest.Operation.CLOSE_POSITION,
                "position_id": values["position_id"],
                "volume": values.get("volume"),
            }
        else:
            payload = {
                "operation": values["operation"],
                "symbol": run.instrument.symbol,
                "volume": values["volume"],
                "stop_loss": values.get("stop_loss"),
                "take_profit": values.get("take_profit"),
                "comment": values.get("comment", ""),
            }
        try:
            trade_request, created = submit_trade_request(
                user=run.user,
                account_id=run.account_id,
                payload=payload,
                idempotency_key=idempotency_key,
                source=TradeRequest.Source.STRATEGY,
            )
        except IdempotencyConflict as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_409_CONFLICT,
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response_status = (
            status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
        return Response(
            TradeRequestSerializer(trade_request).data,
            status=response_status,
        )


MAX_USER_ADVISOR_LOGS = 10000


class AdvisorRunLogsView(APIView):
    authentication_classes = (StrategyRunnerAuthentication,)
    permission_classes = (IsAuthenticated,)
    parser_classes = [AdvisorJSONParser]

    def post(self, request, run_id):
        query = RunnerWorkerQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        batch = AdvisorRunLogsBatchSerializer(data=request.data)
        batch.is_valid(raise_exception=True)

        events = batch.validated_data["events"]
        with transaction.atomic():
            run = _get_leased_run(
                run_id,
                query.validated_data,
                running_only=True,
            )
            if run is None:
                return Response(
                    {"detail": "Run lease is stale, stopping, or not running."},
                    status=status.HTTP_409_CONFLICT,
                )

            get_user_model().objects.select_for_update().get(pk=run.user_id)
            records = [
                AdvisorLog(
                    user_id=run.user_id,
                    advisor_instance_id=run.advisor_instance_id,
                    run_id=run.pk,
                    event_id=item["event_id"],
                    advisor_name=run.advisor_instance.name,
                    run_name=run.name,
                    symbol=run.instrument.symbol,
                    timeframe=run.timeframe,
                    generation=run.generation,
                    level=item["level"],
                    message=sanitize_text(item["message"])[:1000],
                )
                for item in events
            ]
            AdvisorLog.objects.bulk_create(records, ignore_conflicts=True)
            overflow_ids = list(
                AdvisorLog.objects.filter(user_id=run.user_id)
                .order_by("-created_at", "-pk")
                .values_list("pk", flat=True)[MAX_USER_ADVISOR_LOGS:]
            )
            if overflow_ids:
                AdvisorLog.objects.filter(pk__in=overflow_ids).delete()

        return Response(
            {"accepted": len(events)},
            status=status.HTTP_202_ACCEPTED,
        )
