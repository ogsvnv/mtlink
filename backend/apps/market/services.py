import hashlib
import json
from datetime import datetime, timedelta, timezone as datetime_timezone

from django.db import transaction
from django.utils import timezone

from apps.gateway.exceptions import GatewayUnavailable
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import MarketBar, MarketBarCacheState, MarketDataFeed


LIVE_BAR_CACHE_TTL = timedelta(seconds=15)


def get_market_data_feed(account):
    server_name = (account.server or "").strip()
    servers = account.broker.servers.filter(is_active=True)
    if server_name:
        server = servers.filter(name__iexact=server_name).first()
    else:
        server = servers.filter(is_default=True).first()

    server_config = {}
    if server is not None:
        server_name = server.name
        server_config = {
            "id": str(server.pk),
            "ws_host": server.ws_host.strip().casefold(),
            "tls_server_name": server.tls_server_name.strip().casefold(),
            "server_time_offset_seconds": server.server_time_offset_seconds,
            "is_demo": server.is_demo,
        }

    payload = {
        "version": 1,
        "account_id": str(account.pk),
        "broker_id": str(account.broker_id),
        "broker_slug": account.broker.slug,
        "adapter_key": account.broker.adapter_key,
        "server": server_name.casefold(),
        "environment": account.environment,
        "server_config": server_config,
    }
    identity = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    feed, _ = MarketDataFeed.objects.get_or_create(
        account=account,
        identity=identity,
        defaults={
            "broker_slug": account.broker.slug,
            "adapter_key": account.broker.adapter_key,
            "server": server_name,
            "environment": account.environment,
            "server_config": server_config,
        },
    )
    return feed


def get_market_bar_cache_gaps(
    account,
    instrument,
    feed,
    timeframe,
    start,
    end,
    now=None,
):
    now = now or timezone.now()
    interval_seconds = TIMEFRAME_MINUTES[timeframe] * 60
    current_bucket = datetime.fromtimestamp(
        int(now.timestamp()) // interval_seconds * interval_seconds,
        tz=datetime_timezone.utc,
    )
    states = MarketBarCacheState.objects.filter(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        coverage_start__lt=end,
        coverage_end__gt=start,
    )

    covered_ranges = []
    stale_cutoff = now - LIVE_BAR_CACHE_TTL
    for state in states:
        covered_start = max(start, state.coverage_start)
        covered_end = min(end, state.coverage_end)
        if covered_start >= covered_end:
            continue

        if (
            state.refreshed_at < stale_cutoff
            and covered_start <= current_bucket < covered_end
        ):
            if covered_start < current_bucket:
                covered_ranges.append((covered_start, current_bucket))
            continue

        covered_ranges.append((covered_start, covered_end))

    gaps = []
    cursor = start
    for covered_start, covered_end in sorted(covered_ranges):
        if covered_end <= cursor:
            continue
        if covered_start > cursor:
            gaps.append((cursor, covered_start))
        cursor = max(cursor, covered_end)
        if cursor >= end:
            break

    if cursor < end:
        gaps.append((cursor, end))
    return gaps


def get_cached_market_bars(
    account,
    instrument,
    feed,
    timeframe,
    start,
    end,
    now=None,
):
    now = now or timezone.now()
    if get_market_bar_cache_gaps(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        start=start,
        end=end,
        now=now,
    ):
        return None

    state = MarketBarCacheState.objects.filter(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        coverage_start__lt=end,
        coverage_end__gt=start,
    ).order_by("-refreshed_at").first()
    if state is None:
        return None

    bars = list(
        MarketBar.objects.filter(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=timeframe,
            time__gte=start,
            time__lt=end,
        ).order_by("time")
    )
    return state, bars


def mark_market_bar_cache_accessed(
    account,
    instrument,
    feed,
    timeframe,
    start,
    end,
    now=None,
):
    return MarketBarCacheState.objects.filter(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        coverage_start__lt=end,
        coverage_end__gt=start,
    ).update(last_requested_at=now or timezone.now())


def store_market_bars(
    account,
    instrument,
    feed,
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
    interval_seconds = int(interval.total_seconds())
    bars_by_time = {}
    rows = []

    for bar in bars:
        bar_time = bar.time
        if timezone.is_naive(bar_time):
            raise GatewayUnavailable("Gateway returned a naive candle timestamp.")
        bar_time = bar_time.astimezone(datetime_timezone.utc)
        if (
            bar_time < start
            or bar_time >= end
            or int(bar_time.timestamp()) % interval_seconds
        ):
            raise GatewayUnavailable(
                "Gateway returned a candle outside the requested range or timeframe."
            )
        bars_by_time[bar_time] = bar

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
                feed=feed,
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
                unique_fields=(
                    "account",
                    "feed",
                    "instrument",
                    "timeframe",
                    "time",
                ),
            )

        state, created = MarketBarCacheState.objects.select_for_update().get_or_create(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=timeframe,
            coverage_start=start,
            coverage_end=end,
            defaults={
                "refreshed_at": now,
                "source": source,
                "synthetic": synthetic,
            },
        )
        if not created:
            state.refreshed_at = now
            state.source = source
            state.synthetic = synthetic
            state.save(
                update_fields=(
                    "refreshed_at",
                    "source",
                    "synthetic",
                    "updated_at",
                )
            )

    return state
