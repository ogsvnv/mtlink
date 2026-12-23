from django.urls import path

from apps.accounts.views import (
    AccountConnectionTestView,
    AccountDealListView,
    AccountDetailView,
    AccountInstrumentListView,
    AccountListView,
    AccountOrderListView,
    AccountPositionListView,
    AccountQuoteListView,
    AccountTerminalPreferencesView,
    BrokerListView,
    CsrfTokenView,
    DemoAccountCreateView,
)

urlpatterns = [
    path("csrf/", CsrfTokenView.as_view(), name="csrf"),
    path("brokers/", BrokerListView.as_view(), name="broker-list"),
    path("accounts/", AccountListView.as_view(), name="account-list"),
    path("accounts/demo/", DemoAccountCreateView.as_view(), name="demo-account-create"),
    path(
        "accounts/<uuid:account_id>/",
        AccountDetailView.as_view(),
        name="account-detail",
    ),
    path(
        "accounts/<uuid:account_id>/preferences/",
        AccountTerminalPreferencesView.as_view(),
        name="account-terminal-preferences",
    ),
    path(
        "accounts/<uuid:account_id>/test-connection/",
        AccountConnectionTestView.as_view(),
        name="account-test-connection",
    ),
    path(
        "accounts/<uuid:account_id>/instruments/",
        AccountInstrumentListView.as_view(),
        name="account-instruments",
    ),
    path(
        "accounts/<uuid:account_id>/quotes/",
        AccountQuoteListView.as_view(),
        name="account-quotes",
    ),
    path(
        "accounts/<uuid:account_id>/positions/",
        AccountPositionListView.as_view(),
        name="account-positions",
    ),
    path(
        "accounts/<uuid:account_id>/orders/",
        AccountOrderListView.as_view(),
        name="account-orders",
    ),
    path(
        "accounts/<uuid:account_id>/deals/",
        AccountDealListView.as_view(),
        name="account-deals",
    ),
]
