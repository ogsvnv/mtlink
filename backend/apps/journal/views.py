import secrets

from django.conf import settings
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import TradingAccount
from apps.journal.models import JournalEvent
from apps.journal.serializers import (
    JournalEventBatchInputSerializer,
    JournalEventSerializer,
    JournalFilterSerializer,
)
from apps.journal.services import JournalEventConflict, ingest_journal_events


class JournalCursorPagination(CursorPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = ("-occurred_at", "-id")


class InternalServicePrincipal:
    is_authenticated = True
    is_anonymous = False


class InternalAdapterAuthentication(BaseAuthentication):
    def authenticate(self, request):
        expected = settings.MT5_ADAPTER_API_TOKEN
        authorization = request.headers.get("Authorization", "")
        scheme, separator, supplied = authorization.partition(" ")

        if (
            not expected
            or not separator
            or scheme.lower() != "bearer"
            or not secrets.compare_digest(supplied, expected)
        ):
            raise AuthenticationFailed("Invalid internal service credentials.")

        return InternalServicePrincipal(), supplied

    def authenticate_header(self, request):
        return "Bearer"


class AccountJournalListView(APIView):
    def get(self, request, account_id):
        account = get_object_or_404(
            TradingAccount,
            pk=account_id,
            user=request.user,
        )
        filter_data = {}
        for name in (
            "level",
            "subsystem",
            "source",
            "code",
            "correlation_id",
        ):
            if name in request.query_params:
                filter_data[name] = request.query_params[name]
        if "from" in request.query_params:
            filter_data["from_time"] = request.query_params["from"]
        if "to" in request.query_params:
            filter_data["to_time"] = request.query_params["to"]

        filters = JournalFilterSerializer(data=filter_data)
        filters.is_valid(raise_exception=True)
        values = filters.validated_data

        queryset = JournalEvent.objects.filter(
            user=request.user,
            account=account,
        )
        for field in ("level", "subsystem", "source", "code", "correlation_id"):
            if field in values:
                queryset = queryset.filter(**{field: values[field]})
        if "from_time" in values:
            queryset = queryset.filter(occurred_at__gte=values["from_time"])
        if "to_time" in values:
            queryset = queryset.filter(occurred_at__lt=values["to_time"])

        paginator = JournalCursorPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = JournalEventSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class InternalJournalEventIngestView(APIView):
    authentication_classes = (InternalAdapterAuthentication,)
    permission_classes = (IsAuthenticated,)

    def post(self, request, account_id):
        account = get_object_or_404(
            TradingAccount.objects.select_related("user"),
            pk=account_id,
        )
        serializer = JournalEventBatchInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            result = ingest_journal_events(
                account=account,
                events=serializer.validated_data["events"],
            )
        except JournalEventConflict as error:
            return Response(
                {"detail": str(error)},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(result, status=status.HTTP_202_ACCEPTED)
