from django.contrib import admin

from apps.journal.models import JournalEvent


@admin.register(JournalEvent)
class JournalEventAdmin(admin.ModelAdmin):
    list_display = (
        "occurred_at",
        "user",
        "account",
        "level",
        "subsystem",
        "source",
        "code",
    )
    list_filter = ("level", "subsystem", "source")
    search_fields = (
        "code",
        "message",
        "correlation_id",
        "source_event_id",
    )
    readonly_fields = tuple(
        field.name for field in JournalEvent._meta.fields
    )
    ordering = ("-occurred_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
