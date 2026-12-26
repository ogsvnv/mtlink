from functools import partial

from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import generics, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import (
    AccountConnection,
    AccountTerminalPreference,
    Broker,
    TradingAccount,
)
from apps.accounts.serializers import (
    AccountTerminalPreferencesSerializer,
    BrokerSerializer,
    TradingAccountCreateSerializer,
    TradingAccountSerializer,
)
from apps.accounts.services import create_demo_account
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway
from apps.market.models import TradingInstrument
from apps.market.tasks import prewarm_account_market_data
from apps.market.serializers import (
    QuoteSerializer,
    TradingInstrumentSerializer,
)
from apps.trading.serializers import (
    DealSerializer,
    OrderSerializer,
    PositionSerializer,
)


class CsrfTokenView(APIView):
    authentication_classes = ()
    permission_classes = (AllowAny,)

    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        return Response({"csrf": "available"})


class BrokerListView(generics.ListAPIView):
    serializer_class = BrokerSerializer

    def get_queryset(self):
        return Broker.objects.filter(is_active=True)


class AccountListView(generics.ListCreateAPIView):
    def get_serializer_class(self):
        if self.request.method == "POST":
            return TradingAccountCreateSerializer
        return TradingAccountSerializer

    def get_queryset(self):
        return (
            TradingAccount.objects.filter(user=self.request.user)
            .select_related("broker", "connection", "credentials")
            .order_by("name")
        )

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            account = serializer.save()
        except ImproperlyConfigured:
            return Response(
                {"detail": "Encrypted credential storage is not configured."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        account = (
            TradingAccount.objects.select_related("broker", "connection", "credentials")
            .get(pk=account.pk)
        )
        return Response(
            TradingAccountSerializer(account).data,
            status=status.HTTP_201_CREATED,
        )


class DemoAccountCreateView(APIView):
    def post(self, request):
        account, created = create_demo_account(request.user)
        account = (
            TradingAccount.objects.select_related("broker", "connection")
            .get(pk=account.pk)
        )
        response_status = (
            status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
        if created:
            transaction.on_commit(
                partial(prewarm_account_market_data.delay, str(account.pk)),
                robust=True,
            )
        return Response(
            TradingAccountSerializer(account).data,
            status=response_status,
        )


class AccountDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = TradingAccountSerializer
    lookup_url_kwarg = "account_id"

    def get_queryset(self):
        return (
            TradingAccount.objects.filter(user=self.request.user)
            .select_related("broker", "connection")
        )


class AccountGatewayListView(APIView):
    serializer_class = None

    def get_account(self):
        return get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=self.kwargs["account_id"],
            user=self.request.user,
        )

    def get_items(self, gateway, account):
        raise NotImplementedError

    def get(self, request, *args, **kwargs):
        account = self.get_account()
        try:
            gateway = get_gateway(account)
            items = self.get_items(gateway, account)
        except GatewayUnavailable as error:
            return Response(
                {"detail": str(error) or "Gateway is not available for this account."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        serializer = self.serializer_class(items, many=True)
        return Response(
            {
                "source": gateway.source,
                "updated_at": timezone.now(),
                "results": serializer.data,
            }
        )


class AccountInstrumentListView(AccountGatewayListView):
    serializer_class = TradingInstrumentSerializer

    def get_items(self, gateway, account):
        return gateway.list_instruments(account)


class AccountQuoteListView(AccountGatewayListView):
    serializer_class = QuoteSerializer

    def get_items(self, gateway, account):
        raw_symbols = self.request.query_params.get("symbols")
        if raw_symbols is None:
            return gateway.list_quotes(account)

        symbols = [symbol.strip() for symbol in raw_symbols.split(",")]
        if (
            not 1 <= len(symbols) <= 100
            or any(not symbol or len(symbol) > 32 for symbol in symbols)
            or len(set(symbols)) != len(symbols)
        ):
            raise serializers.ValidationError(
                {"symbols": "Provide 1 to 100 unique symbols, each up to 32 characters."}
            )
        return gateway.list_quotes(account, symbols=symbols)


class AccountPositionListView(AccountGatewayListView):
    serializer_class = PositionSerializer

    def get_items(self, gateway, account):
        return gateway.list_positions(account)


class AccountOrderListView(AccountGatewayListView):
    serializer_class = OrderSerializer

    def get_items(self, gateway, account):
        return gateway.list_orders(account)


class AccountDealListView(AccountGatewayListView):
    serializer_class = DealSerializer

    def get_items(self, gateway, account):
        return gateway.list_deals(account)


class AccountTerminalPreferencesView(APIView):
    def get_account(self, account_id, user):
        return get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=account_id,
            user=user,
        )

    def get(self, request, account_id):
        account = self.get_account(account_id, request.user)
        preference = AccountTerminalPreference.objects.filter(
            account=account,
        ).first()
        return Response(
            {
                "account_id": str(account.pk),
                "active_symbols": (
                    preference.active_symbols if preference is not None else None
                ),
            }
        )

    def patch(self, request, account_id):
        account = self.get_account(account_id, request.user)
        serializer = AccountTerminalPreferencesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        symbols = serializer.validated_data["active_symbols"]

        available_symbols = set(
            TradingInstrument.objects.filter(
                broker=account.broker,
                is_active=True,
                symbol__in=symbols,
            ).values_list("symbol", flat=True)
        )
        unavailable = [symbol for symbol in symbols if symbol not in available_symbols]
        if unavailable:
            raise serializers.ValidationError(
                {
                    "active_symbols": {
                        "unknown_symbols": unavailable,
                        "detail": (
                            "Symbols must belong to the selected account broker."
                        ),
                    }
                }
            )

        preference, _ = AccountTerminalPreference.objects.update_or_create(
            account=account,
            defaults={"active_symbols": symbols},
        )
        return Response(
            {
                "account_id": str(account.pk),
                "active_symbols": preference.active_symbols,
            }
        )


class AccountConnectionTestView(APIView):
    def post(self, request, account_id):
        account = get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=account_id,
            user=request.user,
        )
        try:
            gateway = get_gateway(account)
            health = gateway.test_connection(account)
        except GatewayUnavailable:
            connection, _ = AccountConnection.objects.get_or_create(account=account)
            connection.status = AccountConnection.Status.ERROR
            connection.last_checked_at = timezone.now()
            connection.last_error_code = "gateway_unavailable"
            connection.save()
            return Response(
                {"status": "error", "error_code": "gateway_unavailable"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        connection, _ = AccountConnection.objects.get_or_create(account=account)
        connection.status = (
            AccountConnection.Status.CONNECTED
            if health.available
            else AccountConnection.Status.ERROR
        )
        connection.last_checked_at = health.checked_at
        connection.last_connected_at = (
            health.checked_at if health.available else connection.last_connected_at
        )
        connection.last_error_code = health.error_code or ""
        connection.save()
        if health.available:
            transaction.on_commit(
                partial(prewarm_account_market_data.delay, str(account.pk)),
                robust=True,
            )

        return Response(
            {
                "status": connection.status,
                "source": gateway.source,
                "checked_at": connection.last_checked_at,
                "error_code": connection.last_error_code or None,
                "error_message": health.error_message,
            }
        )
