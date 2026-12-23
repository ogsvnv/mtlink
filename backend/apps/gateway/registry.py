from apps.gateway.demo import DemoGateway
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.mt5 import MT5Gateway


_GATEWAYS = {
    "demo-gateway": DemoGateway,
    "mt5": MT5Gateway,
}


def get_gateway(account):
    gateway_class = _GATEWAYS.get(account.broker.adapter_key)
    if gateway_class is None:
        raise GatewayUnavailable(
            f"No gateway is registered for adapter '{account.broker.adapter_key}'."
        )
    return gateway_class()
