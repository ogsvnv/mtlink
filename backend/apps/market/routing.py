from django.urls import path

from apps.market.consumers import MarketStreamConsumer

websocket_urlpatterns = [
    path(
        "ws/v1/accounts/<uuid:account_id>/market/",
        MarketStreamConsumer.as_asgi(),
    ),
]
