import hashlib
from datetime import datetime, timedelta, timezone as datetime_timezone

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import TradingAccount
from apps.advisors.authentication import StrategyRunnerAuthentication
from apps.advisors.models import AdvisorRun
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import MarketBar, Quote
from apps.market.services import get_cached_market_bars, store_market_bars
from apps.trading.models import TradeRequest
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
        )
    )
    volume = serializers.DecimalField(
        max_digits=20,
        decimal_places=8,
        min_value=0,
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

    def validate_volume(self, value):
        if value <= 0:
            raise serializers.ValidationError("Объём должен быть положительным.")
        return value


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
            gateway_quotes = gateway.list_quotes(
                run.account,
                symbols=[run.instrument.symbol],
            )
        except GatewayUnavailable as error:
            return Response(
                {"detail": str(error) or "Market quote is unavailable."},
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
        if (
            run.account.environment != TradingAccount.Environment.DEMO
            or run.account.broker.adapter_key != "demo-gateway"
            or run.instrument.broker_id != run.account.broker_id
            or not run.instrument.is_active
        ):
            return Response(
                {"detail": "Strategy orders are restricted to active Demo Gateway instruments."},
                status=status.HTTP_403_FORBIDDEN,
            )

        values = intent.validated_data
        payload = {
            "operation": values["operation"],
            "symbol": run.instrument.symbol,
            "volume": values["volume"],
            "stop_loss": values.get("stop_loss"),
            "take_profit": values.get("take_profit"),
            "comment": values.get("comment", ""),
        }
        idempotency_key = (
            f"strategy:{run.pk}:{run.generation}:{values['command_id']}"
        )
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
