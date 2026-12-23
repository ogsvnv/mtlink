from apps.market.models import TradingInstrument


class BrokerSymbolNormalizer:
    def __init__(self, broker):
        self.mappings = dict(
            broker.symbol_mappings.values_list("broker_symbol", "canonical_symbol")
        )
        self.rules = list(
            broker.symbol_rules.filter(is_active=True).values_list(
                "prefix", "suffix"
            )
        )

    def normalize(self, symbol):
        mapped = self.mappings.get(symbol)
        if mapped:
            return mapped

        upper_symbol = symbol.upper()
        for prefix, suffix in self.rules:
            upper_prefix = prefix.upper()
            upper_suffix = suffix.upper()
            if upper_prefix and not upper_symbol.startswith(upper_prefix):
                continue
            if upper_suffix and not upper_symbol.endswith(upper_suffix):
                continue

            start = len(prefix) if prefix else 0
            end = len(symbol) - len(suffix) if suffix else len(symbol)
            normalized = symbol[start:end].strip()
            if normalized:
                return normalized.upper()

        return symbol


class AmbiguousBrokerSymbolError(ValueError):
    pass


def resolve_broker_instrument(broker, symbol):
    instruments = TradingInstrument.objects.filter(
        broker=broker,
        is_active=True,
    )
    exact = instruments.filter(symbol=symbol).first()
    if exact is not None:
        return exact

    matches = list(instruments.filter(canonical_symbol=symbol)[:2])
    if len(matches) > 1:
        raise AmbiguousBrokerSymbolError(
            "Canonical symbol maps to multiple broker instruments; "
            "use the exact broker symbol."
        )
    return matches[0] if matches else None
