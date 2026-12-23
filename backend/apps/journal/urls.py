from django.urls import path

from apps.journal.views import (
    AccountJournalListView,
    InternalJournalEventIngestView,
)

urlpatterns = [
    path(
        "accounts/<uuid:account_id>/journal/",
        AccountJournalListView.as_view(),
        name="account-journal",
    ),
    path(
        "internal/accounts/<uuid:account_id>/journal-events/",
        InternalJournalEventIngestView.as_view(),
        name="internal-account-journal-events",
    ),
]
