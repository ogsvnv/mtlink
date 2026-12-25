import asyncio
import json
import math
from urllib.parse import parse_qs

import httpx
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

from apps.accounts.models import TradingAccount
from apps.gateway.exceptions import GatewayUnavailable
from apps.gateway.mt5 import MT5Gateway


class MarketStreamAccessError(Exception):
    pass


def parse_market_stream_symbols(query):
    raw = query.get("symbols", query.get("symbol", [""]))[0].strip()
    symbols = [symbol.strip() for symbol in raw.split(",")]
    if (
        not raw
        or not 1 <= len(symbols) <= 100
        or any(not symbol or len(symbol) > 32 for symbol in symbols)
        or len(set(symbols)) != len(symbols)
    ):
        raise ValueError("Invalid market stream symbols.")
    return symbols


def build_market_stream_config(account_id, user_id, symbols):
    account = (
        TradingAccount.objects.select_related("broker")
        .filter(pk=account_id, user_id=user_id)
        .first()
    )
    if account is None:
        raise MarketStreamAccessError

    if account.broker.adapter_key != "mt5":
        return None

    gateway = MT5Gateway()
    login, params, broker_symbols = gateway.quote_stream_details(account, symbols)
    return {
        "base_url": settings.MT5_ADAPTER_URL.rstrip("/"),
        "token": settings.MT5_ADAPTER_API_TOKEN,
        "login": login,
        "params": {**params, "symbols": broker_symbols},
    }


class MarketStreamConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return

        query = parse_qs(self.scope.get("query_string", b"").decode("utf-8"))
        try:
            symbols = parse_market_stream_symbols(query)
        except ValueError:
            await self.close(code=4400)
            return

        account_id = self.scope["url_route"]["kwargs"]["account_id"]
        try:
            self.stream_config = await database_sync_to_async(
                build_market_stream_config
            )(account_id, user.pk, symbols)
        except MarketStreamAccessError:
            await self.close(code=4404)
            return
        except GatewayUnavailable:
            await self.close(code=1011)
            return

        await self.accept()
        if self.stream_config is None:
            await self.send_json(
                {
                    "type": "market.status",
                    "status": "unavailable",
                    "message": "Live ticks are not supported by this broker adapter.",
                }
            )
            await self.close(code=4406)
            return

        self.stream_task = asyncio.create_task(self._relay_adapter_stream())

    async def disconnect(self, close_code):
        task = getattr(self, "stream_task", None)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _relay_adapter_stream(self):
        config = self.stream_config
        url = (
            f"{config['base_url']}/v1/sessions/"
            f"{config['login']}/quotes/stream"
        )
        headers = {"Authorization": f"Bearer {config['token']}"}
        retry_delay = 1

        async with httpx.AsyncClient(timeout=None) as client:
            while True:
                try:
                    await self.send_json(
                        {"type": "market.status", "status": "connecting"}
                    )
                    async with client.stream(
                        "GET",
                        url,
                        params=config["params"],
                        headers=headers,
                    ) as response:
                        if response.status_code != 200:
                            await self.send_json(
                                {
                                    "type": "market.status",
                                    "status": "error",
                                    "code": "adapter_stream_unavailable",
                                }
                            )
                            await self.close(code=1011)
                            return

                        retry_delay = 1
                        await self.send_json(
                            {"type": "market.status", "status": "connected"}
                        )
                        await self._read_sse(response)
                except asyncio.CancelledError:
                    raise
                except httpx.RequestError:
                    await self.send_json(
                        {"type": "market.status", "status": "reconnecting"}
                    )

                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 15)

    async def _read_sse(self, response):
        event_name = "message"
        data_lines = []
        async for line in response.aiter_lines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
            elif not line and data_lines:
                await self._forward_sse_event(event_name, "\n".join(data_lines))
                event_name = "message"
                data_lines = []

    async def _forward_sse_event(self, event_name, payload):
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return

        if event_name == "quote":
            try:
                bid = float(data.get("bid"))
                ask = float(data.get("ask"))
            except (TypeError, ValueError):
                return
            if (
                not math.isfinite(bid)
                or not math.isfinite(ask)
                or bid <= 0
                or ask <= 0
                or ask < bid
            ):
                return
            await self.send_json({"type": "market.quote", "data": data})
        elif event_name == "positions":
            await self.send_json({"type": "market.positions", "data": data})
        elif event_name == "status":
            await self.send_json(
                {
                    "type": "market.status",
                    "status": data.get("status", "reconnecting"),
                }
            )
