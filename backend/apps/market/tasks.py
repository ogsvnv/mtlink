import logging
from datetime import datetime, timedelta, timezone as datetime_timezone
from math import ceil

from celery import shared_task
from django.db.models import Max
from django.utils import timezone

from apps.accounts.models import AccountTerminalPreference, TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import (
    MarketBarCacheState,
    MarketDataFeed,
    TradingInstrument,
)
from apps.market.services import (
    get_market_bar_cache_gaps,
    get_market_data_feed,
    store_market_bars,
)


LOGGER = logging.getLogger(__name__)

ACCOUNT_PREWARM_TIMEFRAME = "M5"
ACCOUNT_PREWARM_BARS = 200
SELECTION_PREWARM_BARS = 100
MAX_ACCOUNT_PREWARM_INSTRUMENTS = 3
MAX_ACTIVE_MARKET_SERIES = 20
ACTIVE_MARKET_SERIES_TTL = timedelta(minutes=10)

DEFAULT_PREWARM_SYMBOLS = ("EURUSD", "GBPUSD", "XAUUSD")


def _aligned_bucket(value, timeframe):
    interval_seconds = TIMEFRAME_MINUTES[timeframe] * 60
    timestamp = int(value.timestamp())
    timestamp -= timestamp % interval_seconds
    return datetime.fromtimestamp(timestamp, tz=datetime_timezone.utc)


def _load_missing_market_ranges(
    account,
    instrument,
    feed,
    timeframe,
    start,
    end,
    gateway,
    now=None,
):
    now = now or timezone.now()
    if not gateway.capabilities.historical_data:
        raise GatewayUnavailable(
            "Historical market data is not supported by this gateway."
        )

    gaps = get_market_bar_cache_gaps(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        start=start,
        end=end,
        now=now,
    )
    saved = 0
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])

    for gap_start, gap_end in gaps:
        limit = max(
            1,
            ceil((gap_end - gap_start).total_seconds() / interval.total_seconds()),
        )
        bars = gateway.list_bars(
            account=account,
            instrument=instrument,
            timeframe=timeframe,
            start=gap_start,
            end=gap_end,
            limit=limit,
        )
        store_market_bars(
            account=account,
            instrument=instrument,
            feed=feed,
            timeframe=timeframe,
            start=gap_start,
            end=gap_end,
            bars=bars,
            source=gateway.source,
            synthetic=gateway.capabilities.synthetic_data,
            now=now,
        )
        saved += len(bars)

    return saved


def _prewarm_latest_history(
    account,
    instrument,
    feed,
    gateway,
    timeframe=ACCOUNT_PREWARM_TIMEFRAME,
    limit=ACCOUNT_PREWARM_BARS,
    now=None,
):
    now = now or timezone.now()
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    current_bucket = _aligned_bucket(now, timeframe)
    end = current_bucket + interval
    start = end - interval * limit
    return _load_missing_market_ranges(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        start=start,
        end=end,
        gateway=gateway,
        now=now,
    )


@shared_task(
    autoretry_for=(GatewayUnavailable,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)
def prewarm_market_bars(account_id, instrument_id, timeframe, end_at, limit=100):
    if timeframe not in TIMEFRAME_MINUTES or not 1 <= int(limit) <= 500:
        raise ValueError("Invalid market prewarm timeframe or limit.")

    try:
        anchor = datetime.fromisoformat(end_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        raise ValueError(
            "Market prewarm anchor must be an ISO 8601 timestamp."
        ) from None
    if timezone.is_naive(anchor):
        raise ValueError("Market prewarm anchor must include a timezone.")
    anchor = _aligned_bucket(anchor.astimezone(datetime_timezone.utc), timeframe)

    account = (
        TradingAccount.objects.select_related("broker")
        .filter(pk=account_id)
        .first()
    )
    if account is None:
        return {"saved": 0, "status": "account_missing"}

    instrument = TradingInstrument.objects.filter(
        pk=instrument_id,
        broker_id=account.broker_id,
        is_active=True,
    ).first()
    if instrument is None:
        return {"saved": 0, "status": "instrument_missing"}

    feed = get_market_data_feed(account)
    gateway = get_gateway(account)
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    start = anchor - interval * int(limit)
    saved = _load_missing_market_ranges(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        start=start,
        end=anchor,
        gateway=gateway,
    )
    return {"saved": saved, "status": "ok"}


@shared_task(
    autoretry_for=(GatewayUnavailable,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 2},
)
def prewarm_account_market_data(account_id):
    account = (
        TradingAccount.objects.select_related("broker")
        .filter(pk=account_id)
        .first()
    )
    if account is None:
        return {"prewarmed": 0, "status": "account_missing"}

    gateway = get_gateway(account)
    if not gateway.capabilities.historical_data:
        return {"prewarmed": 0, "status": "unsupported"}

    instruments = gateway.list_instruments(account)
    preference = AccountTerminalPreference.objects.filter(
        account=account
    ).first()
    if preference is None:
        wanted_symbols = list(DEFAULT_PREWARM_SYMBOLS)
    elif preference.active_symbols:
        wanted_symbols = preference.active_symbols
    else:
        return {"prewarmed": 0, "status": "empty_watchlist"}

    selected = []
    selected_ids = set()
    for symbol in wanted_symbols:
        match = next(
            (
                item for item in instruments
                if item.symbol == symbol or item.canonical_symbol == symbol
            ),
            None,
        )
        if match is not None and match.pk not in selected_ids:
            selected.append(match)
            selected_ids.add(match.pk)
        if len(selected) >= MAX_ACCOUNT_PREWARM_INSTRUMENTS:
            break

    if not selected and preference is None:
        selected = instruments[:MAX_ACCOUNT_PREWARM_INSTRUMENTS]

    feed = get_market_data_feed(account)
    prewarmed = 0
    for instrument in selected:
        try:
            _prewarm_latest_history(
                account=account,
                instrument=instrument,
                feed=feed,
                gateway=gateway,
            )
        except GatewayUnavailable:
            LOGGER.warning(
                "Could not prewarm market history: account=%s symbol=%s",
                account.pk,
                instrument.symbol,
                exc_info=True,
            )
            continue
        prewarmed += 1

    return {"prewarmed": prewarmed, "status": "ok"}


def _refresh_interval(timeframe):
    interval_seconds = TIMEFRAME_MINUTES[timeframe] * 60
    return timedelta(seconds=max(60, min(interval_seconds // 3, 3600)))


def _refresh_current_market_bar(candidate, now):
    account = (
        TradingAccount.objects.select_related("broker")
        .filter(pk=candidate["account_id"])
        .first()
    )
    if account is None:
        return "missing"

    instrument = TradingInstrument.objects.filter(
        pk=candidate["instrument_id"],
        broker_id=account.broker_id,
        is_active=True,
    ).first()
    feed = MarketDataFeed.objects.filter(
        pk=candidate["feed_id"],
        account=account,
    ).first()
    if instrument is None or feed is None:
        return "missing"

    current_feed = get_market_data_feed(account)
    if current_feed.pk != feed.pk:
        return "stale_feed"

    timeframe = candidate["timeframe"]
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    current_bucket = _aligned_bucket(now, timeframe)
    current_end = current_bucket + interval
    cached_current = MarketBarCacheState.objects.filter(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        coverage_start=current_bucket,
        coverage_end=current_end,
        refreshed_at__gte=now - _refresh_interval(timeframe),
    ).exists()
    if cached_current:
        return "fresh"

    gateway = get_gateway(account)
    if not gateway.capabilities.historical_data:
        return "unsupported"

    _load_missing_market_ranges(
        account=account,
        instrument=instrument,
        feed=feed,
        timeframe=timeframe,
        start=current_bucket,
        end=current_end,
        gateway=gateway,
        now=now,
    )
    return "refreshed"


@shared_task
def refresh_active_market_bars():
    now = timezone.now()
    active_since = now - ACTIVE_MARKET_SERIES_TTL
    candidates = list(
        MarketBarCacheState.objects.filter(
            last_requested_at__gte=active_since
        )
        .values("account_id", "instrument_id", "feed_id", "timeframe")
        .annotate(last_refreshed_at=Max("refreshed_at"))
        .order_by("last_refreshed_at")[:MAX_ACTIVE_MARKET_SERIES]
    )

    results = {
        "refreshed": 0,
        "fresh": 0,
        "stale_feed": 0,
        "unsupported": 0,
        "missing": 0,
        "failed": 0,
    }
    for candidate in candidates:
        try:
            status = _refresh_current_market_bar(candidate, now)
        except GatewayUnavailable:
            LOGGER.warning(
                (
                    "Could not refresh current OHLCV bar: "
                    "account=%s instrument=%s timeframe=%s"
                ),
                candidate["account_id"],
                candidate["instrument_id"],
                candidate["timeframe"],
                exc_info=True,
            )
            results["failed"] += 1
            continue
        results[status] = results.get(status, 0) + 1

    return results
