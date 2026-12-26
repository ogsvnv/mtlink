from django.urls import path

from apps.market.views import MarketBarsActivityView, MarketBarsView

urlpatterns = [
    path("market/bars/", MarketBarsView.as_view(), name="market-bars"),
    path(
        "market/bars/activity/",
        MarketBarsActivityView.as_view(),
        name="market-bars-activity",
    ),
]
