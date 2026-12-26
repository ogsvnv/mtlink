"""Read-only market context and validated order intents for MT Link advisors."""
from datetime import datetime
from decimal import Decimal, InvalidOperation
import uuid


def _decimal(value, field):
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field} must be a decimal value.") from None
    if not result.is_finite():
        raise ValueError(f"{field} must be finite.")
    return result


def _datetime(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


class Bar:
    __slots__ = (
        "time",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "volume_type",
        "synthetic",
    )

    def __init__(self, value):
        self.time = _datetime(value["time"])
        self.open = _decimal(value["open"], "open")
        self.high = _decimal(value["high"], "high")
        self.low = _decimal(value["low"], "low")
        self.close = _decimal(value["close"], "close")
        self.volume = _decimal(value.get("volume", "0"), "volume")
        self.volume_type = value.get("volume_type", "unknown")
        self.synthetic = bool(value.get("synthetic", False))


class PositionView:
    __slots__ = ("id", "side", "volume", "open_price", "stop_loss", "take_profit")

    def __init__(self, value):
        self.id = str(value["id"])
        self.side = value["side"]
        self.volume = _decimal(value["volume"], "position volume")
        self.open_price = _decimal(value["open_price"], "position open_price")
        self.stop_loss = (
            _decimal(value["stop_loss"], "position stop_loss")
            if value.get("stop_loss") is not None
            else None
        )
        self.take_profit = (
            _decimal(value["take_profit"], "position take_profit")
            if value.get("take_profit") is not None
            else None
        )


class Quote:
    __slots__ = ("bid", "ask", "observed_at")

    def __init__(self, value):
        self.bid = _decimal(value["bid"], "bid")
        self.ask = _decimal(value["ask"], "ask")
        self.observed_at = _datetime(value["observed_at"])


class MarketView:
    def __init__(self, bars, quote):
        self.bars = tuple(Bar(item) for item in bars)
        self.quote = Quote(quote) if quote else None
        self.last = self.bars[-1] if self.bars else None


class OrderCommands:
    def __init__(self, sink, bar_time):
        self._sink = sink
        self._bar_time = _datetime(bar_time).isoformat()

    def market_buy(self, volume, stop_loss=None, take_profit=None, comment=""):
        return self._create(
            "market_buy", volume, stop_loss, take_profit, comment
        )

    def market_sell(self, volume, stop_loss=None, take_profit=None, comment=""):
        return self._create(
            "market_sell", volume, stop_loss, take_profit, comment
        )

    buy = market_buy
    sell = market_sell

    def close_position(self, position_id, volume=None):
        try:
            normalized_id = str(uuid.UUID(str(position_id)))
        except (AttributeError, TypeError, ValueError):
            raise ValueError("position_id must be a UUID.") from None

        intent = {
            "command_id": str(uuid.uuid4()),
            "operation": "close_position",
            "position_id": normalized_id,
            "bar_time": self._bar_time,
        }
        if volume is not None:
            volume_value = _decimal(volume, "volume")
            if volume_value <= 0:
                raise ValueError("volume must be positive.")
            intent["volume"] = format(volume_value, "f")
        if len(self._sink) >= 5:
            raise ValueError("At most five orders are allowed per bar.")
        self._sink.append(intent)
        return intent["command_id"]

    def _create(self, operation, volume, stop_loss, take_profit, comment):
        volume_value = _decimal(volume, "volume")
        if volume_value <= 0:
            raise ValueError("volume must be positive.")
        if len(str(comment)) > 31:
            raise ValueError("comment must contain at most 31 characters.")

        intent = {
            "command_id": str(uuid.uuid4()),
            "operation": operation,
            "volume": format(volume_value, "f"),
            "comment": str(comment),
            "bar_time": self._bar_time,
        }
        for name, value in (
            ("stop_loss", stop_loss),
            ("take_profit", take_profit),
        ):
            if value is not None:
                price = _decimal(value, name)
                if price <= 0:
                    raise ValueError(f"{name} must be positive.")
                intent[name] = format(price, "f")
        if len(self._sink) >= 5:
            raise ValueError("At most five orders are allowed per bar.")
        self._sink.append(intent)
        return intent["command_id"]


class StrategyContext:
    """Context passed to new advisors; historical signals are not executed."""

    def __init__(
        self,
        *,
        symbol,
        timeframe,
        generation,
        bars,
        quote,
        bar_time=None,
        positions=None,
    ):
        self.symbol = symbol
        self.timeframe = timeframe
        self.generation = generation
        self.market = MarketView(bars, quote)
        self.positions = tuple(
            PositionView(item) for item in (positions or [])
        )
        resolved_bar_time = bar_time or (
            self.market.last.time if self.market.last else datetime.now().astimezone()
        )
        self.bar_time = _datetime(resolved_bar_time)
        self.orders_buffer = []
        self.logs = []
        self.orders = OrderCommands(
            self.orders_buffer,
            self.bar_time,
        )

    def log(self, message, level="info"):
        safe_level = level if level in ("debug", "info", "warning", "error") else "info"
        self.logs.append(
            {"level": safe_level, "message": str(message)[:1000]}
        )
