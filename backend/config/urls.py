from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.core.urls")),
    path("api/v1/", include("apps.users.urls")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.market.urls")),
    path("api/v1/", include("apps.trading.urls")),
    path("api/v1/", include("apps.journal.urls")),
    path("api/v1/", include("apps.advisors.urls")),
]
