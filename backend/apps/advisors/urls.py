from django.urls import path

from apps.advisors.views import (
    AdvisorLibraryDetailView,
    AdvisorLibraryView,
)

urlpatterns = [
    path(
        "advisors/library/",
        AdvisorLibraryView.as_view(),
        name="advisor-library",
    ),
    path(
        "advisors/library/<uuid:advisor_id>/",
        AdvisorLibraryDetailView.as_view(),
        name="advisor-library-detail",
    ),
]
