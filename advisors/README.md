# Python-советники MT Link

Файлы `.adv` — обычный UTF-8 исходный код Python. Платформа проверяет AST и метаданные при загрузке, но не исполняет код в Django.

## Примеры

- `sma_cross.adv` — исторический пример генератора сигналов с `on_bar(close)`.
- `sma_cross_trader.adv` — исполняемый пример SDK 0.1: SMA crossover открывает позицию и закрывает противоположную перед разворотом.

## Контракт SDK 0.1

Обязательные метаданные: `NAME`, `VERSION`, `SDK_VERSION = "0.1"` и `PARAMETER_SCHEMA`. `VERSION` задаёт разработчик советника; SDK_VERSION обозначает совместимость с MT Link.

Сохраняется обратная совместимость с `on_bar(close)`. Новый код может принимать второй аргумент `context`:

```python
class Advisor:
    def on_bar(self, close, context):
        bars = context.market.bars
        quote = context.market.quote
        positions = context.positions
        context.log(f"{context.symbol} close={close}")

        for position in positions:
            if position.side == "sell":
                context.orders.close_position(position.id)

        context.orders.market_buy("0.01", stop_loss="1.08000")
```

Цены и объёмы передаются как `Decimal`, время — timezone-aware UTC. `context.market.bars` содержит до 500 баров, `context.market.last` — последний завершённый бар, `context.market.quote` — последнюю сохранённую котировку. `context.positions` содержит только открытые позиции счёта и инструмента текущего AdvisorRun. Runner передаёт до 200 закрытых баров для прогрева, затем новые завершённые бары.

Торговые команды доступны только через `context.orders`:

- `market_buy(volume, stop_loss=None, take_profit=None, comment="")`;
- `market_sell(volume, stop_loss=None, take_profit=None, comment="")`;
- `close_position(position_id, volume=None)` — полный или частичный выход.

SDK ограничивает пять intents за callback. Backend независимо проверяет, что команда относится к последнему завершённому бару, и ограничивает пять intents на этот бар. Закрыть можно только открытую позицию того же счёта и инструмента, которые закреплены за запуском. Сервер сам выбирает account/instrument; прямой доступ к Gateway, API, БД, Redis, Docker socket и credentials отсутствует. Любая команда проходит Trade Request и Risk Manager. Риск-отклонённая команда не исполняется.

## Типы счетов и live-защита

Поддерживаемые варианты запуска:

- Demo Gateway Demo — синтетическая торговля;
- MT5 Demo — брокерский демо-счёт с реальными котировками/исполнением на сервере брокера;
- MT5 Real — доступен только после явного операторского и пользовательского разрешения.

Для MT5 Runner проверяет активный BrokerServer, соответствие `is_demo` среде счёта, TLS SNI, наличие зашифрованных credentials и доступность Gateway. MT5 Real дополнительно требует:

1. операторский `STRATEGY_RUNNER_ALLOW_LIVE_TRADING=true` (по умолчанию `false`);
2. `RiskProfile.trading_enabled=true` и отсутствие `RiskProfile.is_halted`;
3. отдельное подтверждение пользователя при каждом start/restart.

Остановка сбрасывает подтверждение. Глобальный live kill switch блокирует новые BUY/SELL, но не блокирует закрытие позиции текущим подтверждённым запуском. Все операции проходят стандартный Trade Request и Risk Manager. Запуск Runner не снимает ограничения Risk Profile и не включает разрешение на торговлю для счёта.

## Изоляция и ограничения

Только доверенный Strategy Runner имеет доступ к Docker socket. Исходник запускается в отдельном контейнере с UID 10001, без сети и host mounts, с read-only root filesystem, tmpfs для /tmp, без capabilities и с лимитами CPU, RAM, PID и callback timeout. Сам Runner — доверенный компонент инфраструктуры; он получает исходник и котировки через внутренний API и не передаёт sandbox credentials, БД или Docker socket.

Перед запуском Compose создайте секрет командой `openssl rand -hex 32` и укажите его как `STRATEGY_RUNNER_TOKEN` в локальном `.env`. Compose использует одно значение для backend и Strategy Runner. При пустом токене Runner остаётся неактивным. Не храните токен в Git или в коде советника.

Реальные сделки автоматизированными тестами и CI не выполняются. Поддержка конкретного MT5-сервера требует отдельного контролируемого испытания на демо-счёте брокера до включения live-режима.

## Проверка примеров

```bash
python -m unittest discover -s advisors -p 'test_*.py'
```

Тесты примеров не подключаются к реальному брокеру.
