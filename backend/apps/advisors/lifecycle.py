from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.advisors.models import AdvisorRun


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


@transaction.atomic
def start_advisor_run(run_id, user):
    run = AdvisorRun.objects.select_for_update().get(pk=run_id, user=user)
    if run.status in (
        AdvisorRun.Status.QUEUED,
        AdvisorRun.Status.STARTING,
        AdvisorRun.Status.RUNNING,
    ):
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
    run.save()
    return run


@transaction.atomic
def stop_advisor_run(run_id, user):
    run = AdvisorRun.objects.select_for_update().get(pk=run_id, user=user)
    run.desired_state = AdvisorRun.DesiredState.STOPPED
    run.restart_requested = False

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
def restart_advisor_run(run_id, user, now=None):
    now = now or timezone.now()
    run = AdvisorRun.objects.select_for_update().get(pk=run_id, user=user)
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
        _clear_lease(run)
    elif run.desired_state == AdvisorRun.DesiredState.STOPPED:
        if worker_state == AdvisorRun.Status.STOPPED:
            run.status = AdvisorRun.Status.STOPPED
            run.restart_requested = False
            run.stopped_at = now
            _clear_lease(run)
        else:
            run.status = AdvisorRun.Status.STOPPING
            run.heartbeat_at = now
            run.lease_expires_at = _lease_expiry(now)
    elif run.restart_requested:
        if worker_state == AdvisorRun.Status.STOPPED:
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
