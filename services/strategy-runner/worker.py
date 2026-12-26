"""Line-oriented worker process executed only inside the locked-down sandbox."""
import hashlib
import inspect
import json
import sys

from mtlink_sdk import StrategyContext


class BoundedOutput:
    def __init__(self, limit=4096):
        self.limit = limit
        self.written = 0

    def write(self, value):
        self.written = min(self.limit, self.written + len(value))
        return len(value)

    def flush(self):
        return None

    def isatty(self):
        return False


_PROTOCOL = sys.stdout
sys.stdout = BoundedOutput()
sys.stderr = BoundedOutput()


def emit(event_type, **payload):
    _PROTOCOL.write(
        json.dumps(
            {"type": event_type, **payload},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    )
    _PROTOCOL.flush()


def _invoke_on_bar(advisor, close, context):
    method = advisor.on_bar
    parameters = tuple(inspect.signature(method).parameters.values())
    positional = tuple(
        item
        for item in parameters
        if item.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    )
    if any(
        item.kind == inspect.Parameter.VAR_POSITIONAL
        for item in parameters
    ):
        return method(close, context)
    context_parameter = next(
        (item for item in parameters if item.name == "context"),
        None,
    )
    if context_parameter is not None:
        if context_parameter.kind == inspect.Parameter.KEYWORD_ONLY:
            return method(close, context=context)
        return method(close, context)
    if len(positional) >= 2:
        return method(close, context)
    return method(close)


def _context(metadata, bars, quote, bar_time, positions):
    return StrategyContext(
        symbol=metadata["symbol"],
        timeframe=metadata["timeframe"],
        generation=metadata["generation"],
        bars=bars,
        quote=quote,
        bar_time=bar_time,
        positions=positions,
    )


class Runtime:
    def __init__(self, message):
        source = message["source"]
        digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
        if digest != message["sha256"]:
            raise ValueError("advisor_source_hash_mismatch")

        namespace = {
            "__name__": "mtlink_advisor",
            "__file__": "<advisor>",
        }
        exec(compile(source, "<advisor>", "exec"), namespace)
        advisor_class = namespace.get("Advisor")
        if not isinstance(advisor_class, type):
            raise ValueError("advisor_class_missing")

        self.advisor = advisor_class(**message.get("parameters", {}))
        self.metadata = {
            "symbol": message["symbol"],
            "timeframe": message["timeframe"],
            "generation": message["generation"],
        }
        self.bars = list(message.get("bars", []))[-500:]
        self.quote = message.get("quote")
        self.positions = message.get("positions", [])

        # Historical warm-up reconstructs state, but never emits trade intents.
        for index, bar in enumerate(self.bars):
            context = _context(
                self.metadata,
                self.bars[:index + 1],
                self.quote,
                bar["time"],
                self.positions,
            )
            _invoke_on_bar(
                self.advisor,
                context.market.last.close,
                context,
            )

    def on_bar(self, bar):
        self.bars.append(bar)
        self.bars = self.bars[-500:]
        context = _context(
            self.metadata,
            self.bars,
            self.quote,
            bar["time"],
            self.positions,
        )
        _invoke_on_bar(
            self.advisor,
            context.market.last.close,
            context,
        )
        for item in context.logs:
            emit("log", **item)
        for intent in context.orders_buffer:
            emit("intent", intent=intent)
        emit("bar_processed", time=bar["time"])


def main():
    runtime = None
    for line in sys.stdin:
        try:
            message = json.loads(line)
            message_type = message.get("type")
            if message_type == "initialize":
                runtime = Runtime(message)
                emit("ready")
            elif message_type == "bar":
                if runtime is None:
                    raise ValueError("worker_not_initialized")
                runtime.quote = message.get("quote", runtime.quote)
                runtime.positions = message.get(
                    "positions",
                    runtime.positions,
                )
                runtime.on_bar(message["bar"])
            elif message_type == "stop":
                emit("stopped")
                return
        except Exception as error:
            emit(
                "error",
                code="advisor_callback_failed",
                message=f"{type(error).__name__}: {error}"[:255],
            )
            return


if __name__ == "__main__":
    main()
