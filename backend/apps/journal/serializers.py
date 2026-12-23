import re

from rest_framework import serializers

from apps.journal.models import JournalEvent
from apps.journal.services import metadata_size, sanitize_metadata, sanitize_text


class JournalEventSerializer(serializers.ModelSerializer):
    received_at = serializers.DateTimeField(source="created_at", read_only=True)

    class Meta:
        model = JournalEvent
        fields = (
            "id",
            "occurred_at",
            "received_at",
            "level",
            "subsystem",
            "source",
            "source_event_id",
            "source_ref",
            "code",
            "message",
            "correlation_id",
            "metadata",
        )
        read_only_fields = fields


class JournalEventInputSerializer(serializers.Serializer):
    source_event_id = serializers.CharField(max_length=128)
    occurred_at = serializers.DateTimeField(required=False)
    level = serializers.ChoiceField(choices=JournalEvent.Level.choices)
    subsystem = serializers.ChoiceField(
        choices=(
            JournalEvent.Subsystem.SYSTEM,
            JournalEvent.Subsystem.NETWORK,
            JournalEvent.Subsystem.TRADE,
            JournalEvent.Subsystem.GATEWAY,
        )
    )
    source_ref = serializers.CharField(
        max_length=128,
        required=False,
        allow_blank=True,
        default="",
    )
    code = serializers.CharField(max_length=100)
    message = serializers.CharField(max_length=2000)
    correlation_id = serializers.CharField(
        max_length=128,
        required=False,
        allow_blank=True,
        default="",
    )
    metadata = serializers.JSONField(required=False, default=dict)

    def validate_source_event_id(self, value):
        value = sanitize_text(value).strip()
        if not value:
            raise serializers.ValidationError("This field must not be blank.")
        return value

    def validate_code(self, value):
        value = value.strip()
        if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,99}", value) is None:
            raise serializers.ValidationError(
                "Code must be a lowercase identifier using letters, digits, dot, dash or underscore."
            )
        return value

    def validate_source_ref(self, value):
        return sanitize_text(value).strip()[:128]

    def validate_correlation_id(self, value):
        return sanitize_text(value).strip()[:128]

    def validate_message(self, value):
        value = sanitize_text(value).strip()
        if not value:
            raise serializers.ValidationError("This field must not be blank.")
        return value

    def validate_metadata(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Metadata must be a JSON object.")
        value = sanitize_metadata(value)
        if metadata_size(value) > 8192:
            raise serializers.ValidationError(
                "Metadata must not exceed 8 KiB after sanitization."
            )
        return value


class JournalEventBatchInputSerializer(serializers.Serializer):
    events = serializers.ListField(
        child=JournalEventInputSerializer(),
        allow_empty=False,
        max_length=100,
    )


class JournalFilterSerializer(serializers.Serializer):
    level = serializers.ChoiceField(
        choices=JournalEvent.Level.choices,
        required=False,
    )
    subsystem = serializers.ChoiceField(
        choices=JournalEvent.Subsystem.choices,
        required=False,
    )
    source = serializers.ChoiceField(
        choices=JournalEvent.Source.choices,
        required=False,
    )
    code = serializers.CharField(max_length=100, required=False)
    correlation_id = serializers.CharField(max_length=128, required=False)
    from_time = serializers.DateTimeField(required=False)
    to_time = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        start = attrs.get("from_time")
        end = attrs.get("to_time")
        if start and end and start >= end:
            raise serializers.ValidationError(
                {"to": "The end of the range must be later than the start."}
            )
        return attrs
