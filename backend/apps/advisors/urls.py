from django.urls import path

from apps.advisors.views import (
    AdvisorInstanceDetailView,
    AdvisorInstanceListView,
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
    path(
        "advisor-instances/",
        AdvisorInstanceListView.as_view(),
        name="advisor-instance-list",
    ),
    path(
        "advisor-instances/<uuid:instance_id>/",
        AdvisorInstanceDetailView.as_view(),
        name="advisor-instance-detail",
    ),
]
