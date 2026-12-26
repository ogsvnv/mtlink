import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.credentials import decrypt_password
from apps.accounts.models import (
    AccountConnection,
    AccountCredential,
    AccountSnapshot,
    BrokerServer,
    TradingAccount,
)
from apps.gateway.contracts import (
    GatewayCapabilities,
    GatewayExecutionResult,
    GatewayHealth,
    MarketBar,
)
from apps.gateway.exceptions import (
    GatewayExecutionUnknown,
    GatewayUnavailable,
)
from apps.market.constants import TIMEFRAME_MINUTES
from apps.market.models import Quote, TradingInstrument
from apps.journal.models import JournalEvent
from apps.journal.services import record_journal_event
from apps.market.symbols import BrokerSymbolNormalizer
from apps.trading.models import Deal, Order, Position


logger = logging.getLogger(__name__)


def _safe_adapter_error_code(code):
    value = str(code or "")
    if not re.fullmatch(r"[a-z0-9_]{1,64}", value):
        return "adapter_error"
    return value


def _adapter_error_message(action, error):
    return (
        f"MT5 adapter {action} failed "
        f"(HTTP {error.status_code}, {_safe_adapter_error_code(error.code)})."
    )


class AdapterRequestError(Exception):
    def __init__(self, status_code, code, message=""):
        self.status_code = status_code
        self.code = _safe_adapter_error_code(code)
        self.message = message
        super().__init__(self.code)


class MT5ConnectionError(GatewayUnavailable):
    def __init__(self, code, message):
        self.code = _safe_adapter_error_code(code)
        super().__init__(message)


class MT5AccountDataUnavailable(GatewayUnavailable):
    pass


class MT5AdapterClient:
    max_response_bytes = 16 * 1024 * 1024

    def __init__(self):
        self.base_url = settings.MT5_ADAPTER_URL
        self.token = settings.MT5_ADAPTER_API_TOKEN
        self.timeout = settings.MT5_ADAPTER_TIMEOUT
        if not self.base_url or not self.token:
            raise GatewayUnavailable("MT5 adapter is not configured.")

    def get(self, path, params=None):
        return self._request("GET", path, params=params)

    def post(self, path, payload, params=None):
        return self._request("POST", path, params=params, payload=payload)

    def delete(self, path, params=None):
        return self._request("DELETE", path, params=params)

    def _request(self, method, path, params=None, payload=None):
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        data = None
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.token}",
        }
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read(self.max_response_bytes + 1)
            if len(raw) > self.max_response_bytes:
                raise GatewayUnavailable("MT5 adapter response exceeds the allowed size.")
        except HTTPError as error:
            try:
                body = json.loads(error.read(4096).decode("utf-8"))
                details = body.get("error", {})
                code = details.get("code", "adapter_error")
                message = details.get("message", "")
            except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                code = "adapter_error"
                message = ""
            raise AdapterRequestError(error.code, code, message) from None
        except (TimeoutError, URLError, OSError):
            raise GatewayUnavailable("MT5 adapter request failed.") from None

        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"), parse_float=Decimal)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise GatewayUnavailable("MT5 adapter returned an invalid response.") from None


class MT5Gateway:
    source = "mt5"
    capabilities = GatewayCapabilities(
        account_info=True,
        instruments=True,
        quotes=True,
        historical_data=True,
        synthetic_data=False,
        positions=True,
        orders=True,
        deal_history=True,
        trading=True,
        pending_order_modification=False,
    )

    def __init__(self):
        self.client = MT5AdapterClient()

    @staticmethod
    def _validate_account(account):
        if account.broker.adapter_key != "mt5":
            raise GatewayUnavailable("The MT5 adapter requires an MT5 broker account.")
        if not account.external_id.isdecimal() or not account.server:
            raise GatewayUnavailable("MT5 account login or server is missing.")

    def _ensure_session(self, account):
        self._validate_account(account)
        try:
            password = decrypt_password(account.credentials.password_encrypted)
        except (
            AccountCredential.DoesNotExist,
            AttributeError,
            ImproperlyConfigured,
        ):
            raise GatewayUnavailable("MT5 account credentials are unavailable.") from None

        server_profile = BrokerServer.objects.filter(
            broker=account.broker,
            name=account.server,
        ).first()
        if server_profile is not None and not server_profile.is_active:
            raise GatewayUnavailable("MT5 server configuration is disabled.")
        if server_profile is None or not server_profile.tls_server_name:
            raise MT5ConnectionError(
                "mt5_tls_profile_required",
                "Администратор должен указать точное TLS Server Name (SNI) "
                "для этого MT5-сервера в Django Admin → Brokers → Servers.",
            )
        expected_demo = (
            account.environment == TradingAccount.Environment.DEMO
        )
        if server_profile.is_demo != expected_demo:
            raise GatewayUnavailable(
                "The MT5 server environment does not match the connected account."
            )

        connection_verified = False
        try:
            connection_verified = (
                account.connection.status == AccountConnection.Status.CONNECTED
            )
        except AccountConnection.DoesNotExist:
            pass

        login = int(account.external_id)
        params = {
            "server": account.server,
            "profile_key": account.broker.slug,
        }
        path = f"/v1/sessions/{login}/status"

        try:
            session = self.client.get(path, params=params)
        except AdapterRequestError as error:
            if error.status_code != 404:
                raise MT5ConnectionError(
                    error.code,
                    _adapter_error_message("session status request", error),
                ) from None
            session = None

        if session is not None and not connection_verified:
            raise GatewayUnavailable(
                "An existing MT5 session is not linked to this account record."
            )

        session_created = session is None or session.get("state") == "auth_failed"
        if session_created:
            if session is not None:
                try:
                    self.client.delete(f"/v1/sessions/{login}", params=params)
                except AdapterRequestError as error:
                    raise MT5ConnectionError(
                        error.code,
                        _adapter_error_message("session restart", error),
                    ) from None
            try:
                session = self.client.post(
                    "/v1/sessions",
                    {
                        "login": login,
                        "account_id": str(account.pk),
                        "password": password,
                        "server": account.server,
                        "profile_key": account.broker.slug,
                        "ws_host": server_profile.ws_host if server_profile else "",
                        "tls_server_name": (
                            server_profile.tls_server_name if server_profile else ""
                        ),
                        "server_time_offset_seconds": (
                            server_profile.server_time_offset_seconds
                            if server_profile else 0
                        ),
                    },
                )
            except AdapterRequestError as error:
                raise MT5ConnectionError(
                    error.code,
                    error.message or "Не удалось установить соединение с торговым сервером MT5.",
                ) from None

        if session.get("state") != "connected":
            raise MT5ConnectionError(
                session.get("error_code") or "broker_connection_failed",
                session.get("error_message")
                or "Не удалось установить соединение с торговым сервером MT5.",
            )
        if session_created:
            now = timezone.now()
            connection, _ = AccountConnection.objects.get_or_create(
                account=account,
            )
            connection.status = AccountConnection.Status.CONNECTED
            connection.last_checked_at = now
            connection.last_connected_at = now
            connection.last_error_code = ""
            connection.save()
            transaction.on_commit(
                lambda: record_journal_event(
                    user_id=account.user_id,
                    account_id=account.pk,
                    occurred_at=now,
                    level=JournalEvent.Level.INFO,
                    subsystem=JournalEvent.Subsystem.SYSTEM,
                    source=JournalEvent.Source.MT5_ADAPTER,
                    source_event_id=(
                        f"mt5-session:{account.pk}:{now.isoformat()}:started"
                    ),
                    code="mt5.session.started",
                    message="MT5 adapter session started",
                    correlation_id=str(account.pk),
                    metadata={
                        "login": account.external_id,
                        "server": account.server,
                    },
                ),
                robust=True,
            )
            transaction.on_commit(
                lambda: record_journal_event(
                    user_id=account.user_id,
                    account_id=account.pk,
                    occurred_at=now,
                    level=JournalEvent.Level.INFO,
                    subsystem=JournalEvent.Subsystem.NETWORK,
                    source=JournalEvent.Source.MT5_ADAPTER,
                    source_event_id=(
                        f"mt5-session:{account.pk}:{now.isoformat()}:authorized"
                    ),
                    code="mt5.account.authorized",
                    message=f"{account.external_id} authorized on {account.server}",
                    correlation_id=str(account.pk),
                    metadata={
                        "login": account.external_id,
                        "server": account.server,
                    },
                ),
                robust=True,
            )
        return login, params

    def quote_stream_details(self, account, symbols):
        self._validate_account(account)
        if isinstance(symbols, str):
            symbols = [symbols]
        if (
            not 1 <= len(symbols) <= 100
            or any(not symbol or len(symbol) > 32 for symbol in symbols)
            or len(set(symbols)) != len(symbols)
        ):
            raise GatewayUnavailable("The requested MT5 symbol list is invalid.")

        available = {
            instrument.symbol: instrument
            for instrument in TradingInstrument.objects.filter(
                broker=account.broker,
                symbol__in=symbols,
                is_active=True,
            )
        }
        if any(symbol not in available for symbol in symbols):
            raise GatewayUnavailable(
                "One or more selected MT5 symbols are not available for this broker."
            )
        login, params = self._ensure_session(account)
        return login, params, ",".join(symbols)

    def _fetch(self, path, params):
        try:
            return self.client.get(path, params=params)
        except AdapterRequestError as error:
            raise MT5ConnectionError(
                error.code,
                _adapter_error_message("data request", error),
            ) from None

    def _account_data(self, account):
        login, params = self._ensure_session(account)
        return self._fetch(f"/v1/sessions/{login}/account", params)

    def test_connection(self, account):
        try:
            data = self._account_data(account)
            self._save_snapshot(account, data)
        except MT5ConnectionError as error:
            return GatewayHealth(
                available=False, status="error", checked_at=timezone.now(),
                source=self.source, error_code=error.code, error_message=str(error),
            )
        except MT5AccountDataUnavailable as error:
            return GatewayHealth(
                available=False, status="error", checked_at=timezone.now(),
                source=self.source, error_code="broker_data_unavailable",
                error_message=str(error),
            )
        except (GatewayUnavailable, AdapterRequestError) as error:
            return GatewayHealth(
                available=False,
                status="error",
                checked_at=timezone.now(),
                source=self.source,
                error_code=getattr(error, "code", "connection_failed"),
                error_message=str(error)
                or "Не удалось проверить соединение с MT5. Проверьте настройки адаптера.",
            )
        return GatewayHealth(
            available=True,
            status="connected",
            checked_at=timezone.now(),
            source=self.source,
        )

    def get_account_snapshot(self, account):
        return self._save_snapshot(account, self._account_data(account))

    def _save_snapshot(self, account, data):
        if (
            not isinstance(data, dict)
            or str(data.get("login") or "") != account.external_id
            or not str(data.get("currency") or "").strip()
        ):
            raise MT5AccountDataUnavailable(
                "MT5 авторизовал сессию, но не вернул корректные данные счёта."
            )

        now = timezone.now()
        snapshot = AccountSnapshot.objects.create(
            account=account,
            source=self.source,
            observed_at=now,
            balance=_decimal(data.get("balance")),
            equity=_decimal(data.get("equity")),
            margin=_decimal(data.get("margin")),
            free_margin=(
                _decimal(data.get("free_margin"))
                if data.get("free_margin_available")
                else None
            ),
            credit=_decimal(data.get("credit")),
            currency=data["currency"][:8],
        )
        update_fields = []
        if data.get("currency"):
            account.currency = data["currency"][:8]
            update_fields.append("currency")
        if data.get("leverage"):
            account.leverage = int(data["leverage"])
            update_fields.append("leverage")
        if update_fields:
            account.save(update_fields=(*update_fields, "updated_at"))
        return snapshot

    def list_instruments(self, account):
        login, params = self._ensure_session(account)
        data = self._fetch(
            f"/v1/sessions/{login}/symbols",
            params,
        )
        results = data.get("results", [])
        normalizer = BrokerSymbolNormalizer(account.broker)
        for item in results:
            symbol = item.get("name", "").strip()
            if not symbol:
                continue
            defaults = {
                "canonical_symbol": normalizer.normalize(symbol),
                "display_name": symbol,
                "group_path": str(item.get("path") or "")[:255],
                "asset_class": TradingInstrument.AssetClass.OTHER,
                "digits": max(0, min(int(item.get("digits") or 0), 10)),
                "is_active": True,
            }
            if item.get("specification_available"):
                defaults["point"] = _decimal(item.get("point"))
                defaults["contract_size"] = _decimal(item.get("contract_size"))
                tick_size = _decimal(item.get("tick_size"))
                if tick_size > 0:
                    defaults["tick_size"] = tick_size

            raw_volume_limits = (
                int(item.get("min_volume_raw") or 0),
                int(item.get("max_volume_raw") or 0),
                int(item.get("volume_step_raw") or 0),
            )
            if all(value > 0 for value in raw_volume_limits):
                volume_scale = Decimal("100000000")
                defaults.update(
                    {
                        "min_volume": Decimal(raw_volume_limits[0]) / volume_scale,
                        "max_volume": Decimal(raw_volume_limits[1]) / volume_scale,
                        "volume_step": Decimal(raw_volume_limits[2]) / volume_scale,
                    }
                )

            TradingInstrument.objects.update_or_create(
                broker=account.broker,
                symbol=symbol,
                defaults=defaults,
            )
        symbols = [item.get("name") for item in results if item.get("name")]
        return list(
            TradingInstrument.objects.filter(
                broker=account.broker,
                symbol__in=symbols,
                is_active=True,
            ).order_by("symbol")
        )

    def list_quotes(self, account, symbols=None):
        instruments = self.list_instruments(account)
        if symbols is not None:
            available = {instrument.symbol: instrument for instrument in instruments}
            if any(symbol not in available for symbol in symbols):
                raise GatewayUnavailable(
                    "One or more requested symbols are not available for this broker."
                )
            instruments = [available[symbol] for symbol in symbols]
        login, params = self._ensure_session(account)
        quotes = []
        for offset in range(0, len(instruments), 100):
            batch = instruments[offset : offset + 100]
            if not batch:
                continue
            data = self._fetch(
                f"/v1/sessions/{login}/quotes",
                {
                    **params,
                    "symbols": ",".join(item.symbol for item in batch),
                },
            )
            quote_items = data.get("results", [])
            by_symbol = {item.get("symbol"): item for item in quote_items}
            for instrument in batch:
                item = by_symbol.get(instrument.symbol)
                if item is None:
                    continue
                bid = _decimal(item.get("bid"))
                ask = _decimal(item.get("ask"))
                if bid <= 0 or ask <= 0 or ask < bid:
                    continue
                quote, _ = Quote.objects.update_or_create(
                    account=account,
                    instrument=instrument,
                    defaults={
                        "source": self.source,
                        "bid": bid,
                        "ask": ask,
                        "observed_at": _datetime(item.get("time")),
                    },
                )
                quotes.append(quote)

        # Subscription may deliver the full symbol specification after the first directory read.
        self.list_instruments(account)
        return quotes

    def list_bars(self, account, instrument, timeframe, start, end, limit):
        self._validate_account(account)
        interval_minutes = TIMEFRAME_MINUTES.get(timeframe)
        if interval_minutes is None:
            raise GatewayUnavailable("MT5 timeframe is not supported.")
        if not timezone.is_aware(start) or not timezone.is_aware(end) or start >= end:
            raise ValueError("A valid timezone-aware market data range is required.")

        interval = timedelta(minutes=interval_minutes)
        bars_from_now = math.ceil(
            (timezone.now() - start).total_seconds() / interval.total_seconds()
        )
        count = max(1, bars_from_now)
        if count > 1000:
            raise GatewayUnavailable("Requested MT5 candle range exceeds 1000 bars.")

        login, params = self._ensure_session(account)
        data = self._fetch(
            f"/v1/sessions/{login}/candles/{quote(instrument.symbol, safe='')}",
            {
                **params,
                "timeframe": timeframe,
                "count": count,
            },
        )
        result = []
        for item in data.get("results", []):
            bar_time = _datetime(item.get("time"))
            if start <= bar_time < end:
                result.append(
                    MarketBar(
                        time=bar_time,
                        open=_decimal(item.get("open")),
                        high=_decimal(item.get("high")),
                        low=_decimal(item.get("low")),
                        close=_decimal(item.get("close")),
                        volume=_decimal(item.get("tick_volume")),
                        volume_type="tick",
                    )
                )
        return result[:limit]

    @staticmethod
    def _position_deal_volume(account, ticket, entry_types):
        total = Deal.objects.filter(
            account=account,
            external_position_id=str(ticket),
            entry_type__in=entry_types,
        ).aggregate(total=Sum("volume"))["total"]
        return total or Decimal("0")

    @staticmethod
    def _instrument_for_symbol(account, symbol, instruments):
        symbol = str(symbol or "").strip()
        if not symbol or len(symbol) > 32:
            raise GatewayUnavailable(
                "MT5 returned a record with an invalid instrument symbol."
            )

        instrument = instruments.get(symbol)
        if instrument is None:
            instrument, _ = TradingInstrument.objects.get_or_create(
                broker=account.broker,
                symbol=symbol,
                defaults={
                    # An incomplete catalog cannot establish a safe canonical alias.
                    "canonical_symbol": "",
                    "display_name": symbol,
                    "asset_class": TradingInstrument.AssetClass.OTHER,
                },
            )
            instruments[symbol] = instrument
        return instrument

    def list_positions(self, account, *, reconcile_missing=True):
        login, params = self._ensure_session(account)
        data = self._fetch(
            f"/v1/sessions/{login}/positions",
            params,
        )
        logger.info("MT5 positions received: account=%s count=%d", account.pk, len(data.get("results", [])))
        instruments = {
            item.symbol: item
            for item in self.list_instruments(account)
        }
        positions = []
        for item in data.get("results", []):
            side = item.get("side")
            if side not in (Position.Side.BUY, Position.Side.SELL):
                raise GatewayUnavailable("MT5 returned an unknown position side.")
            instrument = self._instrument_for_symbol(
                account, item.get("symbol"), instruments
            )
            position, _ = Position.objects.update_or_create(
                account=account,
                external_id=str(item["ticket"]),
                defaults={
                    "instrument": instrument,
                    "side": side,
                    "status": Position.Status.OPEN,
                    "volume": _decimal(item.get("volume")),
                    "open_price": _decimal(item.get("open_price")),
                    "stop_loss": _optional_decimal(item.get("stop_loss")),
                    "take_profit": _optional_decimal(item.get("take_profit")),
                    "profit": _decimal(item.get("profit")),
                    "swap": _decimal(item.get("swap")),
                    "commission": _decimal(item.get("commission")),
                    "opened_at": _datetime(item.get("opened_at")),
                },
            )
            positions.append(position)

        current_ids = [position.external_id for position in positions]
        stale_positions = list(
            Position.objects.filter(
                account=account,
                status__in=(Position.Status.OPEN, Position.Status.UNKNOWN),
            ).exclude(external_id__in=current_ids)
        )
        for stale in stale_positions:
            if stale.status != Position.Status.UNKNOWN:
                stale.status = Position.Status.UNKNOWN
                stale.save(update_fields=("status", "updated_at"))

        history_available = False
        if stale_positions and reconcile_missing:
            try:
                self.list_deals(account)
            except GatewayUnavailable:
                pass
            else:
                history_available = True

        if history_available:
            for stale in stale_positions:
                opened_volume = self._position_deal_volume(
                    account,
                    stale.external_id,
                    (Deal.EntryType.IN,),
                )
                closed_volume = self._position_deal_volume(
                    account,
                    stale.external_id,
                    (Deal.EntryType.OUT, Deal.EntryType.INOUT),
                )
                if opened_volume > 0 and closed_volume >= opened_volume:
                    stale.status = Position.Status.CLOSED
                    stale.save(update_fields=("status", "updated_at"))

        positions.extend(
            stale for stale in stale_positions
            if stale.status == Position.Status.UNKNOWN
        )
        logger.info("MT5 positions synchronized: account=%s count=%d", account.pk, len(positions))
        return positions

    def list_orders(self, account):
        login, params = self._ensure_session(account)
        data = self._fetch(
            f"/v1/sessions/{login}/orders",
            params,
        )
        instruments = {
            item.symbol: item
            for item in self.list_instruments(account)
        }
        orders = []
        type_map = {
            "buy_limit": (Order.Side.BUY, Order.OrderType.LIMIT),
            "sell_limit": (Order.Side.SELL, Order.OrderType.LIMIT),
            "buy_stop": (Order.Side.BUY, Order.OrderType.STOP),
            "sell_stop": (Order.Side.SELL, Order.OrderType.STOP),
            "buy_stop_limit": (Order.Side.BUY, Order.OrderType.STOP_LIMIT),
            "sell_stop_limit": (Order.Side.SELL, Order.OrderType.STOP_LIMIT),
        }
        for item in data.get("results", []):
            order_type = type_map.get(item.get("type"))
            if order_type is None:
                raise GatewayUnavailable("MT5 returned an unknown pending order type.")
            instrument = self._instrument_for_symbol(
                account, item.get("symbol"), instruments
            )
            side, kind = order_type
            order, _ = Order.objects.update_or_create(
                account=account,
                external_id=str(item["ticket"]),
                defaults={
                    "instrument": instrument,
                    "side": side,
                    "order_type": kind,
                    "status": Order.Status.PENDING,
                    "volume": _decimal(item.get("volume")),
                    "price": _decimal(item.get("price")),
                    "stop_loss": None,
                    "take_profit": None,
                    "created_at_broker": None,
                },
            )
            orders.append(order)
        return orders

    def list_deals(self, account):
        login, params = self._ensure_session(account)
        data = self._fetch(
            f"/v1/sessions/{login}/deals",
            params,
        )
        instruments = {
            item.symbol: item
            for item in self.list_instruments(account)
        }
        deals = []
        entry_map = {
            "in": Deal.EntryType.IN,
            "out": Deal.EntryType.OUT,
            "entry_2": Deal.EntryType.INOUT,
            "entry_3": Deal.EntryType.OUT,
        }
        for item in data.get("results", []):
            if not item.get("symbol"):
                continue

            side = item.get("side")
            entry_type = entry_map.get(item.get("entry"))
            if side not in (Deal.Side.BUY, Deal.Side.SELL) or entry_type is None:
                raise GatewayUnavailable("MT5 returned an unknown deal side or type.")
            instrument = self._instrument_for_symbol(
                account, item.get("symbol"), instruments
            )
            deal, _ = Deal.objects.update_or_create(
                account=account,
                external_id=str(item["ticket"]),
                defaults={
                    "instrument": instrument,
                    "external_order_id": str(item.get("order") or ""),
                    "external_position_id": str(item.get("position") or ""),
                    "side": side,
                    "entry_type": entry_type,
                    "volume": _decimal(item.get("volume")),
                    "price": _decimal(item.get("price")),
                    "profit": _decimal(item.get("profit")),
                    "commission": _decimal(item.get("commission")),
                    "swap": _decimal(item.get("swap")),
                    "executed_at": _datetime(item.get("executed_at")),
                },
            )
            deals.append(deal)
        return deals

    def _submit_trade(self, account, payload):
        login, params = self._ensure_session(account)
        try:
            result = self.client.post(
                f"/v1/sessions/{login}/trade",
                payload,
                params=params,
            )
        except GatewayExecutionUnknown:
            raise
        except GatewayUnavailable as error:
            raise GatewayExecutionUnknown(
                "The MT5 adapter did not confirm the trade result. "
                "Refresh positions and deal history before retrying."
            ) from error
        except AdapterRequestError as error:
            if error.code == "trade_outcome_unknown":
                raise GatewayExecutionUnknown(
                    "MT5 did not confirm the operation. Refresh positions and deal history before retrying."
                ) from None
            if error.code == "trade_rejected":
                raise GatewayUnavailable(
                    error.message or "The broker rejected the trading request."
                ) from None
            raise GatewayUnavailable(
                "MT5 adapter could not execute the trading request."
            ) from None

        if not isinstance(result, dict) or result.get("status") not in (
            "filled", "partially_filled", "placed"
        ):
            raise GatewayExecutionUnknown(
                "MT5 returned an incomplete trade result. Reconcile account activity before retrying."
            )
        return result

    @staticmethod
    def _execution_result(result, external_id=""):
        external_id = external_id or str(
            result.get("order") or result.get("deal") or result.get("position") or ""
        )
        if not external_id:
            raise GatewayExecutionUnknown(
                "MT5 confirmed the request without returning a ticket. Reconcile account activity before retrying."
            )
        details = {
            key: str(result.get(key) or "")
            for key in ("retcode", "order", "deal", "position", "volume", "price")
        }
        return GatewayExecutionResult(
            status=result["status"],
            external_id=external_id,
            details=details,
        )

    def execute_market_order(
        self,
        account,
        instrument,
        side,
        volume,
        stop_loss,
        take_profit,
        request_id,
        comment="",
    ):
        self._validate_account(account)
        if (
            instrument.broker_id != account.broker_id
            or not instrument.is_active
            or side not in (Position.Side.BUY, Position.Side.SELL)
            or volume <= 0
        ):
            raise GatewayUnavailable("The requested MT5 market order is invalid.")

        operation = (
            "market_buy" if side == Position.Side.BUY else "market_sell"
        )
        result = self._submit_trade(
            account,
            {
                "operation": operation,
                "symbol": instrument.symbol,
                "volume": float(volume),
                "stop_loss": (
                    float(stop_loss) if stop_loss is not None else None
                ),
                "take_profit": (
                    float(take_profit) if take_profit is not None else None
                ),
                "comment": comment,
                "request_id": request_id,
            },
        )
        return self._execution_result(result)

    def place_pending_order(
        self,
        account,
        instrument,
        side,
        order_type,
        volume,
        price,
        stop_loss,
        take_profit,
        request_id,
        comment="",
    ):
        self._validate_account(account)
        type_map = {
            Order.OrderType.LIMIT: Order.OrderType.LIMIT,
            Order.OrderType.STOP: Order.OrderType.STOP,
        }
        if (
            instrument.broker_id != account.broker_id
            or not instrument.is_active
            or side not in (Order.Side.BUY, Order.Side.SELL)
            or order_type not in type_map
            or volume <= 0
            or price <= 0
        ):
            raise GatewayUnavailable("The requested MT5 pending order is invalid.")

        result = self._submit_trade(
            account,
            {
                "operation": "place_pending_order",
                "symbol": instrument.symbol,
                "side": side,
                "order_type": order_type,
                "volume": float(volume),
                "price": float(price),
                "stop_loss": (
                    float(stop_loss) if stop_loss is not None else None
                ),
                "take_profit": (
                    float(take_profit) if take_profit is not None else None
                ),
                "comment": comment,
                "request_id": request_id,
            },
        )
        ticket = str(result.get("order") or "")
        if not ticket:
            raise GatewayExecutionUnknown(
                "MT5 did not return the pending-order ticket. Reconcile open orders before retrying."
            )
        order, _ = Order.objects.update_or_create(
            account=account,
            external_id=ticket,
            defaults={
                "instrument": instrument,
                "side": side,
                "order_type": order_type,
                "status": Order.Status.PENDING,
                "volume": volume,
                "price": price,
                "stop_loss": stop_loss,
                "take_profit": take_profit,
                "rejection_reason": "",
            },
        )
        details = {
            "order_id": str(order.pk),
            "ticket": ticket,
            "retcode": str(result.get("retcode") or ""),
            "price": str(result.get("price") or ""),
        }
        return GatewayExecutionResult(
            status=result["status"],
            external_id=ticket,
            details=details,
        )

    def modify_pending_order(self, *args, **kwargs):
        raise GatewayUnavailable(
            "MT5 pending-order modification is not yet supported safely by the adapter."
        )

    def cancel_pending_order(self, account, order):
        self._validate_account(account)
        try:
            ticket = int(order.external_id)
        except (TypeError, ValueError):
            raise GatewayUnavailable("The MT5 order ticket is invalid.") from None
        result = self._submit_trade(
            account,
            {"operation": "cancel_pending_order", "ticket": ticket},
        )
        order.status = Order.Status.CANCELLED
        order.save(update_fields=("status", "updated_at"))
        return self._execution_result(result, external_id=str(ticket))

    def process_pending_orders(self, account, instrument):
        self._validate_account(account)
        return 0

    def modify_position_protection(
        self,
        account,
        position,
        stop_loss,
        take_profit,
    ):
        self._validate_account(account)
        try:
            ticket = int(position.external_id)
        except (TypeError, ValueError):
            raise GatewayUnavailable("The MT5 position ticket is invalid.") from None
        result = self._submit_trade(
            account,
            {
                "operation": "modify_position_protection",
                "ticket": ticket,
                "stop_loss": float(stop_loss or 0),
                "take_profit": float(take_profit or 0),
            },
        )
        update_fields = ["updated_at"]
        if stop_loss is not None:
            position.stop_loss = stop_loss
            update_fields.append("stop_loss")
        if take_profit is not None:
            position.take_profit = take_profit
            update_fields.append("take_profit")
        position.save(update_fields=update_fields)
        return self._execution_result(result, external_id=str(ticket))

    def close_position(self, account, position, volume):
        self._validate_account(account)
        try:
            ticket = int(position.external_id)
        except (TypeError, ValueError):
            raise GatewayUnavailable("The MT5 position ticket is invalid.") from None
        if volume is None or volume <= 0 or volume > position.volume:
            raise GatewayUnavailable("The MT5 close volume is invalid.")

        exit_types = (Deal.EntryType.OUT, Deal.EntryType.INOUT)
        result = self._submit_trade(
            account,
            {
                "operation": "close_position",
                "ticket": ticket,
                "volume": float(volume),
            },
        )
        deal_ticket = str(result.get("deal") or "")
        if not deal_ticket:
            raise GatewayExecutionUnknown(
                "MT5 did not return the close deal ticket. Reconcile positions and deal history before retrying."
            )
        executed_volume = _decimal(result.get("volume") or volume)
        if executed_volume <= 0 or executed_volume > volume:
            raise GatewayExecutionUnknown(
                "MT5 returned an invalid close volume. Reconcile positions and deal history before retrying."
            )

        try:
            broker_positions = self.list_positions(
                account,
                reconcile_missing=False,
            )
            self.list_deals(account)
        except GatewayUnavailable as error:
            raise GatewayExecutionUnknown(
                "MT5 accepted the close request, but the updated position and deal history could not be verified."
            ) from error

        close_deal = Deal.objects.filter(
            account=account,
            external_id=deal_ticket,
            external_position_id=str(ticket),
            entry_type__in=exit_types,
        ).first()
        if close_deal is None or close_deal.volume < executed_volume:
            raise GatewayExecutionUnknown(
                "MT5 returned a successful close response without the matching exit deal. Reconcile the account before retrying."
            )

        live_position = next(
            (
                item for item in broker_positions
                if item.external_id == str(ticket)
                and item.status == Position.Status.OPEN
            ),
            None,
        )
        remaining_volume = position.volume - executed_volume
        if remaining_volume <= 0:
            if live_position is not None:
                raise GatewayExecutionUnknown(
                    "MT5 still reports the position as open after the close request."
                )
            position.status = Position.Status.CLOSED
            position.save(update_fields=("status", "updated_at"))
        else:
            if live_position is None or live_position.volume != remaining_volume:
                raise GatewayExecutionUnknown(
                    "The broker position volume does not match the confirmed partial close."
                )

        return self._execution_result(result, external_id=str(ticket))



def _decimal(value):
    try:
        number = Decimal(str(value if value is not None else 0))
    except (InvalidOperation, ValueError, TypeError):
        raise GatewayUnavailable("MT5 adapter returned an invalid decimal value.") from None
    if not number.is_finite():
        raise GatewayUnavailable("MT5 adapter returned a non-finite decimal value.")
    return number


def _optional_decimal(value):
    number = _decimal(value)
    return number if number > 0 else None


def _datetime(value):
    if not value:
        raise GatewayUnavailable("MT5 adapter did not return a timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        raise GatewayUnavailable("MT5 adapter returned an invalid timestamp.") from None
    if timezone.is_naive(parsed):
        parsed = parsed.replace(tzinfo=datetime_timezone.utc)
    return parsed.astimezone(datetime_timezone.utc)
