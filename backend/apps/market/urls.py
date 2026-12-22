from django.urls import path

from apps.market.views import MarketBarsView

urlpatterns = [
    path("market/bars/", MarketBarsView.as_view(), name="market-bars"),
]
