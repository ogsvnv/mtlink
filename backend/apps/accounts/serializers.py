from rest_framework import serializers

from apps.accounts.models import AccountSnapshot, Broker, TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.registry import get_gateway


class BrokerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Broker
        fields = ("id", "slug", "name", "description", "capabilities")
        read_only_fields = fields


class AccountSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccountSnapshot
        fields = (
            "balance",
            "equity",
            "margin",
            "free_margin",
            "credit",
            "currency",
            "source",
            "observed_at",
        )
        read_only_fields = fields


class TradingAccountSerializer(serializers.ModelSerializer):
    broker = BrokerSerializer(read_only=True)
    connection_status = serializers.SerializerMethodField()
    last_checked_at = serializers.SerializerMethodField()
    snapshot = serializers.SerializerMethodField()

    class Meta:
        model = TradingAccount
        fields = (
            "id",
            "name",
            "broker",
            "environment",
            "external_id",
            "server",
            "currency",
            "leverage",
            "connection_status",
            "last_checked_at",
            "snapshot",
            "created_at",
        )
        read_only_fields = fields

    def get_connection_status(self, obj):
        if not hasattr(obj, "connection"):
            return "disconnected"
        return obj.connection.status

    def get_last_checked_at(self, obj):
        if not hasattr(obj, "connection"):
            return None
        return obj.connection.last_checked_at

    def get_snapshot(self, obj):
        try:
            snapshot = get_gateway(obj).get_account_snapshot(obj)
        except GatewayUnavailable:
            return None
        if snapshot is None:
            return None
        return AccountSnapshotSerializer(snapshot).data
