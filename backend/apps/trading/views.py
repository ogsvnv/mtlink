from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.trading.models import RiskProfile, TradeRequest
from apps.trading.serializers import (
    RiskProfileSerializer,
    TradeRequestInputSerializer,
    TradeRequestSerializer,
)
from apps.trading.services import (
    IdempotencyConflict,
    set_account_trading_enabled,
    set_trading_halt,
    submit_trade_request,
)


class AccountTradeRequestListCreateView(APIView):
    def get_account(self, user, account_id):
        return get_object_or_404(
            TradingAccount.objects.select_related("broker"),
            pk=account_id,
            user=user,
        )

    def get(self, request, account_id):
        account = self.get_account(request.user, account_id)
        queryset = TradeRequest.objects.filter(
            user=request.user,
            account=account,
        ).select_related("instrument", "position")
        return Response(TradeRequestSerializer(queryset, many=True).data)

    def post(self, request, account_id):
        account = self.get_account(request.user, account_id)
        serializer = TradeRequestInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not idempotency_key or len(idempotency_key) > 128:
            return Response(
                {"detail": "Idempotency-Key must contain 1 to 128 characters."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            trade_request, created = submit_trade_request(
                user=request.user,
                account_id=account.pk,
                payload=serializer.validated_data,
                idempotency_key=idempotency_key,
            )
        except IdempotencyConflict as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_409_CONFLICT,
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        response_status = (
            status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
        return Response(
            TradeRequestSerializer(trade_request).data,
            status=response_status,
        )


class TradeRequestDetailView(APIView):
    def get(self, request, request_id):
        trade_request = get_object_or_404(
            TradeRequest.objects.select_related("instrument", "position"),
            pk=request_id,
            user=request.user,
        )
        return Response(TradeRequestSerializer(trade_request).data)


class AccountRiskProfileView(APIView):
    def get(self, request, account_id):
        account = get_object_or_404(
            TradingAccount,
            pk=account_id,
            user=request.user,
        )
        profile, _ = RiskProfile.objects.get_or_create(account=account)
        return Response(RiskProfileSerializer(profile).data)


class AccountTradingEnabledView(APIView):
    def post(self, request, account_id):
        enabled = request.data.get("enabled")
        if not isinstance(enabled, bool):
            return Response(
                {"enabled": "A boolean value is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if enabled and request.data.get("confirm") is not True:
            return Response(
                {"detail": "Explicit confirmation is required to enable trading."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            profile = set_account_trading_enabled(
                user=request.user,
                account_id=account_id,
                enabled=enabled,
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except GatewayUnavailable as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response(RiskProfileSerializer(profile).data)


class AccountTradingHaltView(APIView):
    def post(self, request, account_id, halted):
        reason = request.data.get("reason", "")
        if halted and not isinstance(reason, str):
            return Response(
                {"reason": "A text reason is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            profile = set_trading_halt(
                user=request.user,
                account_id=account_id,
                halted=halted,
                reason=reason or "Manual emergency stop",
            )
        except ValueError as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(RiskProfileSerializer(profile).data)
