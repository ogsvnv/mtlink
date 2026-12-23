from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.journal.models import JournalEvent
from apps.journal.services import record_journal_event
from apps.trading.models import AuditEvent


_AUDIT_MESSAGES = {
    "trade_request_created": "Trading request created",
    "trade_risk_approved": "Risk check approved",
    "trade_risk_rejected": "Risk check rejected",
    "trade_executed": "Trade execution completed",
    "trade_execution_failed": "Trade execution failed",
    "trade_execution_unknown": "Trade execution outcome is unknown",
    "trading_enabled": "Trading enabled",
    "trading_disabled": "Trading disabled",
    "trading_halted": "Trading halted",
    "trading_resumed": "Trading resumed",
}

_AUDIT_WARNING_EVENTS = {
    "trade_risk_rejected",
    "trade_execution_failed",
    "trade_execution_unknown",
    "trading_halted",
}


@receiver(
    post_save,
    sender=AuditEvent,
    dispatch_uid="journal.mirror_trading_audit_event",
)
def mirror_audit_event(sender, instance, created, **kwargs):
    if not created:
        return

    event_type = instance.event_type
    subsystem = (
        JournalEvent.Subsystem.TRADE
        if event_type.startswith("trade_")
        else JournalEvent.Subsystem.SYSTEM
    )
    level = (
        JournalEvent.Level.WARNING
        if event_type in _AUDIT_WARNING_EVENTS
        else JournalEvent.Level.INFO
    )
    message = _AUDIT_MESSAGES.get(event_type, "Trading control event")
    user_id = instance.account.user_id
    event_id = str(instance.pk)
    account_id = instance.account_id
    occurred_at = instance.created_at
    correlation_id = str(instance.trade_request_id or "")
    metadata = instance.details

    transaction.on_commit(
        lambda: record_journal_event(
            user_id=user_id,
            account_id=account_id,
            occurred_at=occurred_at,
            level=level,
            subsystem=subsystem,
            source=JournalEvent.Source.MTLINK,
            source_event_id=f"audit:{event_id}",
            code=f"audit.{event_type}",
            message=message,
            correlation_id=correlation_id,
            metadata=metadata,
        ),
        robust=True,
    )
