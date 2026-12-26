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
    def __init__(self, sink):
        self._sink = sink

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

    def __init__(self, *, symbol, timeframe, generation, bars, quote):
        self.symbol = symbol
        self.timeframe = timeframe
        self.generation = generation
        self.market = MarketView(bars, quote)
        self.orders_buffer = []
        self.logs = []
        self.orders = OrderCommands(self.orders_buffer)

    def log(self, message, level="info"):
        safe_level = level if level in ("debug", "info", "warning", "error") else "info"
        self.logs.append(
            {"level": safe_level, "message": str(message)[:1000]}
        )
