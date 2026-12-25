from django.urls import path

from apps.advisors.views import AdvisorLibraryView

urlpatterns = [
    path(
        "advisors/library/",
        AdvisorLibraryView.as_view(),
        name="advisor-library",
    ),
]
