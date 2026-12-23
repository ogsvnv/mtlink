from django.urls import path

from apps.trading.views import (
    AccountRiskProfileView,
    AccountTradeRequestListCreateView,
    AccountTradingEnabledView,
    AccountTradingHaltView,
    TradeRequestDetailView,
)

urlpatterns = [
    path(
        "accounts/<uuid:account_id>/trade-requests/",
        AccountTradeRequestListCreateView.as_view(),
        name="account-trade-requests",
    ),
    path(
        "accounts/<uuid:account_id>/risk/",
        AccountRiskProfileView.as_view(),
        name="account-risk-profile",
    ),
    path(
        "accounts/<uuid:account_id>/risk/trading/",
        AccountTradingEnabledView.as_view(),
        name="account-trading-enabled",
    ),
    path(
        "accounts/<uuid:account_id>/risk/halt/",
        AccountTradingHaltView.as_view(),
        {"halted": True},
        name="account-risk-halt",
    ),
    path(
        "accounts/<uuid:account_id>/risk/resume/",
        AccountTradingHaltView.as_view(),
        {"halted": False},
        name="account-risk-resume",
    ),
    path(
        "trade-requests/<uuid:request_id>/",
        TradeRequestDetailView.as_view(),
        name="trade-request-detail",
    ),
]
