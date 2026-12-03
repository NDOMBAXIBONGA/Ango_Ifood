"""
Difusão centralizada de eventos em tempo real via Django Channels para o ciclo de entrega.
Garante que Cliente, Parceiro e Estafeta recebem atualizações instantâneas de estado e etapas
logísticas sem depender exclusivamente de polling HTTP, falhando de forma segura e não-bloqueante
caso o Channel Layer não esteja disponível.
"""
from __future__ import annotations

import logging
from typing import Any

from asgiref.sync import async_to_sync
from django.utils import timezone

try:
    from channels.layers import get_channel_layer
except ImportError:
    def get_channel_layer():  # type: ignore[misc]
        return None


logger = logging.getLogger(__name__)


def broadcast_order_realtime(
    pedido_id: Any,
    *,
    estado: str | None = None,
    estado_logistico: str | None = None,
    event: str = "order.status_updated",
    extra: dict[str, Any] | None = None,
) -> bool:
    """
    Emite atualização em tempo real para todos os grupos WebSocket associados ao pedido:
    - `group_order_tracking_{pedido_id}` (OrderTrackingConsumer — Portal Web & App Mobile)
    - `delivery_tracking_{pedido_id}` (DeliveryTrackingConsumer)
    - `entrega_{pedido_id}` (TrackingEntregaConsumer)
    """
    if not pedido_id:
        return False

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return False

    pid = str(pedido_id)
    now_iso = timezone.now().isoformat()
    payload: dict[str, Any] = {
        "event": event,
        "pedido_id": pid,
        "timestamp": now_iso,
    }
    if estado is not None:
        payload["estado"] = estado
    if estado_logistico is not None:
        payload["estado_logistico"] = estado_logistico
    if extra:
        payload.update(extra)

    send = async_to_sync(channel_layer.group_send)
    enviado = False

    try:
        send(
            f"group_order_tracking_{pid}",
            {
                "type": "order_status_updated",
                "data": payload,
            },
        )
        enviado = True
    except Exception as exc:
        logger.debug("Realtime broadcast ignorado em group_order_tracking_%s: %s", pid, exc)

    try:
        send(
            f"delivery_tracking_{pid}",
            {
                "type": "delivery_status_changed",
                "data": payload,
            },
        )
    except Exception as exc:
        logger.debug("Realtime broadcast ignorado em delivery_tracking_%s: %s", pid, exc)

    try:
        send(
            f"entrega_{pid}",
            {
                "type": "order_status_updated",
                "data": payload,
            },
        )
    except Exception as exc:
        logger.debug("Realtime broadcast ignorado em entrega_%s: %s", pid, exc)

    return enviado
