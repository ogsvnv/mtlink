from datetime import datetime, timedelta, timezone as datetime_timezone
from functools import partial
from math import ceil

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import MarketBarCacheState
from apps.market.serializers import MarketBarSerializer
from apps.market.services import (
    get_cached_market_bars,
    get_market_bar_cache_gaps,
    get_market_data_feed,
    mark_market_bar_cache_accessed,
    store_market_bars,
)
from apps.market.symbols import (
    AmbiguousBrokerSymbolError,
    resolve_broker_instrument,
)
from apps.market.tasks import SELECTION_PREWARM_BARS, prewarm_market_bars


class MarketBarsQuerySerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    symbol = serializers.CharField(max_length=32)
    timeframe = serializers.ChoiceField(choices=tuple(TIMEFRAME_MINUTES))
    start = serializers.DateTimeField(required=False)
    end = serializers.DateTimeField(required=False)
    limit = serializers.IntegerField(
        required=False,
        default=100,
        min_value=1,
        max_value=500,
    )


class MarketBarsActivityQuerySerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    symbol = serializers.CharField(max_length=32)
    timeframe = serializers.ChoiceField(choices=tuple(TIMEFRAME_MINUTES))


class MarketBarsView(APIView):
    def get(self, request):
        query_data = {
            "account_id": request.query_params.get("account_id"),
            "symbol": request.query_params.get("symbol"),
            "timeframe": request.query_params.get("timeframe", "M5"),
            "limit": request.query_params.get("limit", 100),
        }
        for field, parameter in (("start", "from"), ("end", "to")):
            value = request.query_params.get(parameter)
            if value is not None:
                query_data[field] = value

        query_serializer = MarketBarsQuerySerializer(data=query_data)
        query_serializer.is_valid(raise_exception=True)
        query = query_serializer.validated_data

        account = get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=query["account_id"],
            user=request.user,
        )
        try:
            instrument = resolve_broker_instrument(
                account.broker, query["symbol"]
            )
        except AmbiguousBrokerSymbolError as error:
            raise serializers.ValidationError({"symbol": str(error)}) from None
        if instrument is None:
            raise Http404("Instrument not found for this account broker.")

        interval = timedelta(minutes=TIMEFRAME_MINUTES[query["timeframe"]])
        interval_seconds = int(interval.total_seconds())
        end = query.get("end") or timezone.now()
        start = query.get("start")
        if start is None:
            end_timestamp = int(end.timestamp())
            aligned_end = end_timestamp - end_timestamp % interval_seconds
            if end.microsecond == 0 and aligned_end == end_timestamp:
                aligned_end -= interval_seconds
            start = datetime.fromtimestamp(
                aligned_end - interval_seconds * (query["limit"] - 1),
                tz=datetime_timezone.utc,
            )
        now = timezone.now()

        if end > now:
            raise serializers.ValidationError(
                {"to": "The end of a historical range cannot be in the future."}
            )
        if start >= end:
            raise serializers.ValidationError(
                {"from": "The start of the range must be before its end."}
            )

        start_timestamp = int(start.timestamp())
        aligned_start = datetime.fromtimestamp(
            start_timestamp - start_timestamp % interval_seconds,
            tz=datetime_timezone.utc,
        )
        requested_bars = ceil(
            (end - aligned_start).total_seconds() / interval_seconds
        )
        if requested_bars > query["limit"]:
            raise serializers.ValidationError(
                {
                    "limit": (
                        f"The requested range contains {requested_bars} bars; "
                        f"the maximum for this request is {query['limit']}."
                    )
                }
            )

        end_timestamp = int(end.timestamp())
        if end.microsecond:
            end_timestamp += 1
        aligned_end_timestamp = (
            (end_timestamp + interval_seconds - 1) // interval_seconds
        ) * interval_seconds
        aligned_end = datetime.fromtimestamp(
            aligned_end_timestamp,
            tz=datetime_timezone.utc,
        )
        feed = get_market_data_feed(account)
        missing_ranges = get_market_bar_cache_gaps(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=query["timeframe"],
            start=aligned_start,
            end=aligned_end,
            now=now,
        )
        cache_hit = not missing_ranges
        try:
            if missing_ranges:
                gateway = get_gateway(account)
                if not gateway.capabilities.historical_data:
                    raise GatewayUnavailable(
                        "Historical market data is not supported by this gateway."
                    )
                for gap_start, gap_end in missing_ranges:
                    gap_limit = ceil(
                        (gap_end - gap_start).total_seconds()
                        / interval.total_seconds()
                    )
                    bars = gateway.list_bars(
                        account=account,
                        instrument=instrument,
                        timeframe=query["timeframe"],
                        start=gap_start,
                        end=gap_end,
                        limit=gap_limit,
                    )
                    store_market_bars(
                        account=account,
                        instrument=instrument,
                        feed=feed,
                        timeframe=query["timeframe"],
                        start=gap_start,
                        end=gap_end,
                        bars=bars,
                        source=gateway.source,
                        synthetic=gateway.capabilities.synthetic_data,
                        now=now,
                    )

            cached = get_cached_market_bars(
                account=account,
                instrument=instrument,
                feed=feed,
                timeframe=query["timeframe"],
                start=aligned_start,
                end=aligned_end,
                now=now,
            )
            if cached is None:
                raise GatewayUnavailable(
                    "The requested market data range could not be cached."
                )
            cache_state, bars = cached
            source = cache_state.source
            synthetic = cache_state.synthetic
            cache_updated_at = cache_state.refreshed_at
        except GatewayUnavailable as error:
            return Response(
                {
                    "detail": (
                        str(error)
                        or "Gateway is not available for this account."
                    )
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        mark_market_bar_cache_accessed(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=query["timeframe"],
            start=aligned_start,
            end=aligned_end,
            now=now,
        )
        if missing_ranges:
            transaction.on_commit(
                partial(
                    prewarm_market_bars.delay,
                    str(account.pk),
                    str(instrument.pk),
                    query["timeframe"],
                    aligned_start.isoformat(),
                    SELECTION_PREWARM_BARS,
                ),
                robust=True,
            )

        return Response(
            {
                "symbol": instrument.symbol,
                "timeframe": query["timeframe"],
                "source": source,
                "synthetic": synthetic,
                "feed_id": str(feed.pk),
                "feed": {
                    "broker": feed.broker_slug,
                    "adapter": feed.adapter_key,
                    "server": feed.server,
                    "environment": feed.environment,
                },
                "cached": cache_hit,
                "cache_updated_at": cache_updated_at,
                "updated_at": now,
                "results": MarketBarSerializer(bars[: query["limit"]], many=True).data,
            }
        )



class MarketBarsActivityView(APIView):
    def post(self, request):
        serializer = MarketBarsActivityQuerySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        query = serializer.validated_data

        account = get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=query["account_id"],
            user=request.user,
        )
        try:
            instrument = resolve_broker_instrument(
                account.broker, query["symbol"]
            )
        except AmbiguousBrokerSymbolError as error:
            raise serializers.ValidationError({"symbol": str(error)}) from None
        if instrument is None:
            raise Http404("Instrument not found for this account broker.")

        feed = get_market_data_feed(account)
        updated = MarketBarCacheState.objects.filter(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=query["timeframe"],
        ).update(last_requested_at=timezone.now())
        return Response(
            {"active": updated > 0},
            status=status.HTTP_202_ACCEPTED,
        )
