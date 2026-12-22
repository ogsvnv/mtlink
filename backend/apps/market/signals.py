from functools import partial

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from apps.market.models import Quote


def _process_quote_update(quote_id):
    quote = (
        Quote.objects.select_related("account__broker", "instrument")
        .filter(pk=quote_id)
        .first()
    )
    if quote is None:
        return

    from apps.gateway.exceptions import GatewayUnavailable
    from apps.gateway.registry import get_gateway

    try:
        gateway = get_gateway(quote.account)
    except GatewayUnavailable:
        return

    if not gateway.capabilities.orders or not gateway.capabilities.trading:
        return

    if gateway.source == "demo-gateway":
        gateway.process_position_protection(quote.account, quote.instrument)
    gateway.process_pending_orders(quote.account, quote.instrument)


@receiver(pre_save, sender=Quote)
def remember_previous_quote(sender, instance, update_fields=None, **kwargs):
    if update_fields is not None and not {"bid", "ask"}.intersection(update_fields):
        instance._previous_prices = None
        return
    if instance.pk is None:
        instance._previous_prices = None
        return

    instance._previous_prices = (
        Quote.objects.filter(pk=instance.pk)
        .values_list("bid", "ask")
        .first()
    )


@receiver(post_save, sender=Quote)
def process_pending_orders_after_quote_change(
    sender,
    instance,
    created,
    update_fields=None,
    **kwargs,
):
    previous_prices = getattr(instance, "_previous_prices", None)
    if created or previous_prices is None:
        return
    if previous_prices == (instance.bid, instance.ask):
        return
    if update_fields is not None and not {"bid", "ask"}.intersection(update_fields):
        return

    transaction.on_commit(
        partial(_process_quote_update, instance.pk),
        robust=True,
    )
