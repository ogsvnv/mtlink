from django.urls import path

from apps.advisors.views import AdvisorFileListCreateView

urlpatterns = [
    path("advisors/files/", AdvisorFileListCreateView.as_view(), name="advisor-files"),
]
