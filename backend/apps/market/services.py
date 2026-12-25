from datetime import datetime, timedelta, timezone as datetime_timezone

from django.db import transaction
from django.utils import timezone

from apps.gateway.exceptions import GatewayUnavailable
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import MarketBar, MarketBarCacheState


LIVE_BAR_CACHE_TTL = timedelta(seconds=15)
HISTORICAL_BAR_CACHE_TTL = timedelta(days=1)


def get_cached_market_bars(account, instrument, timeframe, start, end, now=None):
    now = now or timezone.now()
    interval_seconds = TIMEFRAME_MINUTES[timeframe] * 60
    current_bucket = datetime.fromtimestamp(
        int(now.timestamp()) // interval_seconds * interval_seconds,
        tz=datetime_timezone.utc,
    )
    includes_current_bar = end > current_bucket
    required_coverage_end = current_bucket if includes_current_bar else end

    state = MarketBarCacheState.objects.filter(
        account=account,
        instrument=instrument,
        timeframe=timeframe,
        coverage_start__lte=start,
        coverage_end__gte=required_coverage_end,
    ).first()
    if state is None:
        return None

    ttl = (
        LIVE_BAR_CACHE_TTL
        if includes_current_bar
        else HISTORICAL_BAR_CACHE_TTL
    )
    if state.refreshed_at < now - ttl:
        return None

    bars = list(
        MarketBar.objects.filter(
            account=account,
            instrument=instrument,
            timeframe=timeframe,
            time__gte=start,
            time__lt=end,
        ).order_by("time")
    )
    return state, bars


def store_market_bars(
    account,
    instrument,
    timeframe,
    start,
    end,
    bars,
    source,
    synthetic,
    now=None,
):
    now = now or timezone.now()
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    bars_by_time = {bar.time: bar for bar in bars}
    rows = []

    for bar_time, bar in sorted(bars_by_time.items()):
        if (
            timezone.is_naive(bar_time)
            or bar.open <= 0
            or bar.high <= 0
            or bar.low <= 0
            or bar.close <= 0
            or bar.volume < 0
            or bar.low > min(bar.open, bar.close)
            or bar.high < max(bar.open, bar.close)
        ):
            raise GatewayUnavailable("Gateway returned invalid OHLCV data.")

        rows.append(
            MarketBar(
                account=account,
                instrument=instrument,
                timeframe=timeframe,
                time=bar_time,
                open=bar.open,
                high=bar.high,
                low=bar.low,
                close=bar.close,
                volume=bar.volume,
                volume_type=bar.volume_type,
                source=source,
                synthetic=synthetic,
                is_complete=bar_time + interval <= now,
            )
        )

    with transaction.atomic():
        if rows:
            MarketBar.objects.bulk_create(
                rows,
                update_conflicts=True,
                update_fields=(
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                    "volume_type",
                    "source",
                    "synthetic",
                    "is_complete",
                    "updated_at",
                ),
                unique_fields=("account", "instrument", "timeframe", "time"),
            )

        state, created = (
            MarketBarCacheState.objects.select_for_update().get_or_create(
                account=account,
                instrument=instrument,
                timeframe=timeframe,
                defaults={
                    "coverage_start": start,
                    "coverage_end": end,
                    "refreshed_at": now,
                    "source": source,
                    "synthetic": synthetic,
                },
            )
        )
        if not created:
            overlaps_existing_range = (
                start <= state.coverage_end and end >= state.coverage_start
            )
            if overlaps_existing_range:
                state.coverage_start = min(state.coverage_start, start)
                state.coverage_end = max(state.coverage_end, end)
            else:
                state.coverage_start = start
                state.coverage_end = end
            state.refreshed_at = now
            state.source = source
            state.synthetic = synthetic
            state.save(
                update_fields=(
                    "coverage_start",
                    "coverage_end",
                    "refreshed_at",
                    "source",
                    "synthetic",
                    "updated_at",
                )
            )

    return state
