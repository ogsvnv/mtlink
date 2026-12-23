class GatewayUnavailable(Exception):
    """Raised when an account's configured gateway cannot be resolved."""


class GatewayExecutionUnknown(GatewayUnavailable):
    """Raised when a trade may have reached the broker without confirmation."""
