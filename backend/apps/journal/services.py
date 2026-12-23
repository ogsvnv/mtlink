import hashlib
import json
import re

from django.db import transaction
from django.utils import timezone

from apps.journal.models import JournalEvent


_SECRET_KEY = re.compile(
    r"(password|passwd|secret|token|authorization|credential|api[_-]?key|"
    r"private[_-]?key|cookie|session)",
    re.IGNORECASE,
)
_BEARER_VALUE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")
_SECRET_ASSIGNMENT = re.compile(
    r"""(?i)((?:password|passwd|secret|token|authorization|api[_-]?key)"""
    r"""\s*["']?\s*[:=]\s*["']?)[^\s,"';}]+"""
)


def sanitize_text(value):
    text = str(value or "")
    text = _BEARER_VALUE.sub("Bearer [redacted]", text)
    text = _SECRET_ASSIGNMENT.sub(r"\1[redacted]", text)
    return text[:2000]


def sanitize_metadata(value, depth=0):
    if depth > 5:
        return "[truncated]"
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            safe_key = str(key)[:100]
            result[safe_key] = (
                "[redacted]"
                if _SECRET_KEY.search(safe_key)
                else sanitize_metadata(item, depth + 1)
            )
        return result
    if isinstance(value, list):
        return [sanitize_metadata(item, depth + 1) for item in value[:100]]
    if isinstance(value, str):
        return sanitize_text(value)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return sanitize_text(value)


def metadata_size(value):
    return len(
        json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    )


def record_journal_event(
    *,
    user_id,
    account_id=None,
    occurred_at=None,
    level=JournalEvent.Level.INFO,
    subsystem=JournalEvent.Subsystem.SYSTEM,
    source=JournalEvent.Source.MTLINK,
    source_event_id="",
    source_ref="",
    code,
    message,
    correlation_id="",
    metadata=None,
):
    safe_metadata = sanitize_metadata(metadata or {})
    if metadata_size(safe_metadata) > 8192:
        safe_metadata = {"truncated": True}
    defaults = {
        "account_id": account_id,
        "occurred_at": occurred_at or timezone.now(),
        "level": level,
        "subsystem": subsystem,
        "source_ref": sanitize_text(source_ref)[:128],
        "code": code,
        "message": sanitize_text(message),
        "correlation_id": sanitize_text(correlation_id)[:128],
        "metadata": safe_metadata,
    }
    source_event_id = sanitize_text(source_event_id).strip()[:128]
    if source_event_id:
        event, _ = JournalEvent.objects.get_or_create(
            user_id=user_id,
            source=source,
            source_event_id=source_event_id,
            defaults=defaults,
        )
        return event
    return JournalEvent.objects.create(
        user_id=user_id,
        source=source,
        **defaults,
    )


@transaction.atomic
def ingest_journal_events(*, account, events):
    created = 0
    duplicates = 0

    for item in events:
        safe_message = sanitize_text(item["message"])
        safe_metadata = sanitize_metadata(item.get("metadata") or {})
        if metadata_size(safe_metadata) > 8192:
            safe_metadata = {"truncated": True}
        safe_source_ref = sanitize_text(item.get("source_ref", ""))[:128]
        safe_correlation_id = sanitize_text(item.get("correlation_id", ""))[:128]
        occurred_at = item.get("occurred_at") or timezone.now()
        fingerprint_payload = {
            "occurred_at": occurred_at.isoformat(),
            "level": item["level"],
            "subsystem": item["subsystem"],
            "code": item["code"],
            "message": safe_message,
            "correlation_id": safe_correlation_id,
            "source_ref": safe_source_ref,
            "metadata": safe_metadata,
        }
        fingerprint = hashlib.sha256(
            json.dumps(
                fingerprint_payload,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
                default=str,
            ).encode("utf-8")
        ).hexdigest()

        event, was_created = JournalEvent.objects.get_or_create(
            user_id=account.user_id,
            source=JournalEvent.Source.MT5_ADAPTER,
            source_event_id=item["source_event_id"],
            defaults={
                "account": account,
                "occurred_at": occurred_at,
                "level": item["level"],
                "subsystem": item["subsystem"],
                "source_payload_hash": fingerprint,
                "source_ref": safe_source_ref,
                "code": item["code"],
                "message": safe_message,
                "correlation_id": safe_correlation_id,
                "metadata": safe_metadata,
            },
        )
        if was_created:
            created += 1
            continue

        if (
            event.account_id != account.pk
            or event.source_payload_hash != fingerprint
        ):
            raise JournalEventConflict(
                "The source event ID was already used with different data."
            )
        duplicates += 1

    return {"accepted": len(events), "created": created, "duplicates": duplicates}


class JournalEventConflict(Exception):
    pass
