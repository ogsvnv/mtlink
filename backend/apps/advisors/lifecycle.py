from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import (
    AccountCredential,
    BrokerServer,
    TradingAccount,
)
from apps.advisors.models import AdvisorRun
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.services import get_market_data_feed
from apps.trading.models import RiskProfile


ACTIVE_RUN_STATUSES = (
    AdvisorRun.Status.QUEUED,
    AdvisorRun.Status.STARTING,
    AdvisorRun.Status.RUNNING,
    AdvisorRun.Status.STOPPING,
)

WORKER_STATES = (
    AdvisorRun.Status.STARTING,
    AdvisorRun.Status.RUNNING,
    AdvisorRun.Status.STOPPING,
    AdvisorRun.Status.STOPPED,
    AdvisorRun.Status.FAILED,
)


class AdvisorRunStateConflict(Exception):
    pass


class StaleAdvisorRunLease(Exception):
    pass


class InvalidAdvisorRunHeartbeat(Exception):
    pass


def _lease_expiry(now):
    return now + timedelta(seconds=settings.STRATEGY_RUNNER_LEASE_SECONDS)


def _clear_lease(run):
    run.worker_id = ""
    run.lease_expires_at = None


def _refresh_run_feed(run):
    run.feed = get_market_data_feed(run.account)


def _validate_run_account(run, *, confirm_live_trading, now):
    account = (
        TradingAccount.objects.select_related("broker")
        .get(pk=run.account_id)
    )
    if (
        account.environment == TradingAccount.Environment.DEMO
        and account.broker.adapter_key == "demo-gateway"
    ):
        return None

    if account.broker.adapter_key != "mt5":
        raise AdvisorRunStateConflict(
            "Strategy Runner supports Demo Gateway and MT5 accounts only."
        )

    is_demo = account.environment == TradingAccount.Environment.DEMO
    if account.environment not in (
        TradingAccount.Environment.DEMO,
        TradingAccount.Environment.REAL,
    ):
        raise AdvisorRunStateConflict("The MT5 account environment is invalid.")

    server_profile = BrokerServer.objects.filter(
        broker=account.broker,
        name=account.server,
        is_active=True,
    ).first()
    if (
        server_profile is None
        or not server_profile.tls_server_name.strip()
        or server_profile.is_demo != is_demo
    ):
        raise AdvisorRunStateConflict(
            "MT5 server profile is inactive, has no TLS SNI, or does not "
            "match the account environment."
        )
    if not AccountCredential.objects.filter(account=account).exists():
        raise AdvisorRunStateConflict(
            "MT5 account credentials are not configured."
        )

    if not is_demo:
        if not settings.STRATEGY_RUNNER_ALLOW_LIVE_TRADING:
            raise AdvisorRunStateConflict(
                "Real-account strategy trading is disabled by the platform "
                "operator (STRATEGY_RUNNER_ALLOW_LIVE_TRADING)."
            )
        if confirm_live_trading is not True:
            raise AdvisorRunStateConflict(
                "Explicit confirmation is required before starting a strategy "
                "on a real account."
            )
        profile = (
            RiskProfile.objects.select_for_update()
            .filter(account=account)
            .first()
        )
        if profile is None or not profile.trading_enabled:
            raise AdvisorRunStateConflict(
                "Enable trading for this account in its Risk settings first."
            )
        if profile.is_halted:
            raise AdvisorRunStateConflict(
                "Trading is halted for this account. Resolve the Risk Manager "
                "halt before starting a real-account strategy."
            )

    try:
        gateway = get_gateway(account)
        if not gateway.capabilities.trading:
            raise AdvisorRunStateConflict(
                "The MT5 gateway does not support trading."
            )
        health = gateway.test_connection(account)
    except GatewayUnavailable as error:
        raise AdvisorRunStateConflict(
            str(error) or "MT5 connection is not available."
        ) from None
    if not health.available:
        raise AdvisorRunStateConflict(
            health.error_message or "MT5 connection is not available."
        )

    return None if is_demo else now


@transaction.atomic
def start_advisor_run(run_id, user, confirm_live_trading=False):
    run = (
        AdvisorRun.objects.select_for_update()
        .select_related("account__broker")
        .get(pk=run_id, user=user)
    )
    confirmation_time = _validate_run_account(
        run,
        confirm_live_trading=confirm_live_trading,
        now=timezone.now(),
    )
    current_feed = get_market_data_feed(run.account)
    if run.status in (
        AdvisorRun.Status.QUEUED,
        AdvisorRun.Status.STARTING,
        AdvisorRun.Status.RUNNING,
    ):
        if run.feed_id != current_feed.pk:
            raise AdvisorRunStateConflict(
                "The account market-data source changed. Stop the run before "
                "starting it again with the updated source."
            )
        run.live_trading_confirmed_at = confirmation_time
        run.save(update_fields=("live_trading_confirmed_at", "updated_at"))
        return run
    if run.status == AdvisorRun.Status.STOPPING:
        raise AdvisorRunStateConflict(
            "The previous runner is still stopping. Retry after it stops."
        )
    if run.last_error_code in ("heartbeat_timeout", "stop_unconfirmed"):
        raise AdvisorRunStateConflict(
            "The previous worker shutdown is unconfirmed. "
            "Do not start another worker for this run."
        )

    run.generation += 1
    run.desired_state = AdvisorRun.DesiredState.RUNNING
    run.restart_requested = False
    run.status = AdvisorRun.Status.QUEUED
    _clear_lease(run)
    run.heartbeat_at = None
    run.started_at = None
    run.stopped_at = None
    run.last_error_code = ""
    run.last_error_message = ""
    run.live_trading_confirmed_at = confirmation_time
    run.feed = current_feed
    run.save()
    return run


@transaction.atomic
def stop_advisor_run(run_id, user):
    run = AdvisorRun.objects.select_for_update().get(pk=run_id, user=user)
    run.desired_state = AdvisorRun.DesiredState.STOPPED
    run.restart_requested = False
    run.live_trading_confirmed_at = None

    if run.status == AdvisorRun.Status.QUEUED:
        run.generation += 1
        run.status = AdvisorRun.Status.STOPPED
        _clear_lease(run)
        run.stopped_at = timezone.now()
    elif run.status in (
        AdvisorRun.Status.STARTING,
        AdvisorRun.Status.RUNNING,
    ):
        run.status = AdvisorRun.Status.STOPPING
    elif run.status == AdvisorRun.Status.CREATED:
        run.status = AdvisorRun.Status.STOPPED
        _clear_lease(run)
        run.stopped_at = timezone.now()

    run.save()
    return run


@transaction.atomic
def restart_advisor_run(
    run_id,
    user,
    now=None,
    confirm_live_trading=False,
):
    now = now or timezone.now()
    run = (
        AdvisorRun.objects.select_for_update()
        .select_related("account__broker")
        .get(pk=run_id, user=user)
    )
    confirmation_time = _validate_run_account(
        run,
        confirm_live_trading=confirm_live_trading,
        now=now,
    )
    if run.status in (
        AdvisorRun.Status.STARTING,
        AdvisorRun.Status.RUNNING,
        AdvisorRun.Status.STOPPING,
    ):
        if (
            run.worker_id
            and run.lease_expires_at is not None
            and run.lease_expires_at > now
        ):
            run.desired_state = AdvisorRun.DesiredState.RUNNING
            run.restart_requested = True
            run.status = AdvisorRun.Status.STOPPING
            run.live_trading_confirmed_at = confirmation_time
            run.save()
            return run
        raise AdvisorRunStateConflict(
            "The current worker lease is missing or expired. "
            "The previous process shutdown is unconfirmed."
        )

    if run.last_error_code in ("heartbeat_timeout", "stop_unconfirmed"):
        raise AdvisorRunStateConflict(
            "The previous worker shutdown is unconfirmed. "
            "Do not start another worker for this run."
        )

    run.generation += 1
    run.desired_state = AdvisorRun.DesiredState.RUNNING
    run.restart_requested = False
    run.status = AdvisorRun.Status.QUEUED
    _clear_lease(run)
    run.heartbeat_at = None
    run.started_at = None
    run.stopped_at = None
    run.last_error_code = ""
    run.last_error_message = ""
    run.live_trading_confirmed_at = confirmation_time
    _refresh_run_feed(run)
    run.save()
    return run


@transaction.atomic
def claim_next_advisor_run(worker_id, now=None):
    now = now or timezone.now()
    existing_claim = (
        AdvisorRun.objects.select_for_update(skip_locked=True)
        .filter(
            worker_id=worker_id,
            status__in=(
                AdvisorRun.Status.STARTING,
                AdvisorRun.Status.RUNNING,
                AdvisorRun.Status.STOPPING,
            ),
            lease_expires_at__gt=now,
        )
        .order_by("created_at")
        .first()
    )
    if existing_claim is not None:
        return existing_claim

    expired_runs = (
        AdvisorRun.objects.select_for_update(skip_locked=True)
        .filter(
            status__in=(
                AdvisorRun.Status.STARTING,
                AdvisorRun.Status.RUNNING,
                AdvisorRun.Status.STOPPING,
            ),
        )
        .filter(Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lte=now))
        .order_by("lease_expires_at")
    )
    for run in expired_runs:
        run.status = AdvisorRun.Status.FAILED
        run.stopped_at = now
        run.restart_requested = False
        run.live_trading_confirmed_at = None
        if run.desired_state == AdvisorRun.DesiredState.STOPPED:
            run.last_error_code = "stop_unconfirmed"
            run.last_error_message = (
                "Runner stop was not confirmed before its heartbeat lease expired."
            )
        else:
            run.last_error_code = "heartbeat_timeout"
            run.last_error_message = "Runner heartbeat lease expired."
        _clear_lease(run)
        run.save(
            update_fields=(
                "status",
                "stopped_at",
                "restart_requested",
                "live_trading_confirmed_at",
                "last_error_code",
                "last_error_message",
                "worker_id",
                "lease_expires_at",
                "updated_at",
            )
        )

    run = (
        AdvisorRun.objects.select_for_update(skip_locked=True)
        .filter(
            status=AdvisorRun.Status.QUEUED,
            desired_state=AdvisorRun.DesiredState.RUNNING,
        )
        .order_by("created_at")
        .first()
    )
    if run is None:
        return None

    run.status = AdvisorRun.Status.STARTING
    run.worker_id = worker_id
    run.heartbeat_at = now
    run.lease_expires_at = _lease_expiry(now)
    run.save(
        update_fields=(
            "status",
            "worker_id",
            "heartbeat_at",
            "lease_expires_at",
            "updated_at",
        )
    )
    return run


@transaction.atomic
def record_advisor_run_heartbeat(
    run_id,
    worker_id,
    generation,
    worker_state,
    error_code="",
    error_message="",
    now=None,
):
    now = now or timezone.now()
    run = AdvisorRun.objects.select_for_update().filter(pk=run_id).first()
    if (
        run is None
        or run.generation != generation
        or run.worker_id != worker_id
        or run.status not in ACTIVE_RUN_STATUSES
        or run.lease_expires_at is None
        or run.lease_expires_at <= now
    ):
        raise StaleAdvisorRunLease

    if worker_state not in WORKER_STATES:
        raise InvalidAdvisorRunHeartbeat("Unsupported runner state.")

    if worker_state == AdvisorRun.Status.FAILED:
        run.status = AdvisorRun.Status.FAILED
        run.restart_requested = False
        run.last_error_code = error_code or "runner_failed"
        run.last_error_message = error_message[:255]
        run.stopped_at = now
        run.live_trading_confirmed_at = None
        _clear_lease(run)
    elif run.desired_state == AdvisorRun.DesiredState.STOPPED:
        if worker_state == AdvisorRun.Status.STOPPED:
            run.status = AdvisorRun.Status.STOPPED
            run.restart_requested = False
            run.stopped_at = now
            run.live_trading_confirmed_at = None
            _clear_lease(run)
        else:
            run.status = AdvisorRun.Status.STOPPING
            run.heartbeat_at = now
            run.lease_expires_at = _lease_expiry(now)
    elif run.restart_requested:
        if worker_state == AdvisorRun.Status.STOPPED:
            _refresh_run_feed(run)
            run.generation += 1
            run.restart_requested = False
            run.status = AdvisorRun.Status.QUEUED
            run.heartbeat_at = None
            run.started_at = None
            run.stopped_at = now
            run.last_error_code = ""
            run.last_error_message = ""
            _clear_lease(run)
        else:
            run.status = AdvisorRun.Status.STOPPING
            run.heartbeat_at = now
            run.lease_expires_at = _lease_expiry(now)
    elif worker_state == AdvisorRun.Status.STOPPED:
        run.status = AdvisorRun.Status.FAILED
        run.last_error_code = "unexpected_runner_exit"
        run.last_error_message = "Runner stopped while the run was still desired."
        run.stopped_at = now
        run.live_trading_confirmed_at = None
        _clear_lease(run)
    elif worker_state == AdvisorRun.Status.STOPPING:
        raise InvalidAdvisorRunHeartbeat(
            "Runner cannot stop while the desired state is running."
        )
    elif (
        run.status == AdvisorRun.Status.RUNNING
        and worker_state == AdvisorRun.Status.STARTING
    ):
        raise InvalidAdvisorRunHeartbeat("Runner state cannot move backwards.")
    else:
        run.status = worker_state
        run.heartbeat_at = now
        run.lease_expires_at = _lease_expiry(now)
        if worker_state == AdvisorRun.Status.RUNNING and run.started_at is None:
            run.started_at = now

    run.save()
    return run
