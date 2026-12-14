"""
Sinais Django para invalidação automática e instantânea de cache de catálogo e geografia.
Garante que alterações de preço, disponibilidade, opções, horários ou estado de loja
(inclusive via Django Admin, painel customizado ou ORM) reflitam imediatamente nas APIs.
"""
from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.catalog.models import (
    CategoriaItem,
    GrupoOpcao,
    HorarioFuncionamento,
    ItemMenu,
    MidiaLoja,
    OpcaoItem,
    ParceiroLoja,
)
from apps.catalog.tasks import invalidar_cache_catalogo_imediato

logger = logging.getLogger("catalog.signals")


def _resolver_loja_id(instance: Any) -> str | None:
    """Resolve o UUID da loja associado ao modelo alterado sem disparar queries extras desnecessárias."""
    if isinstance(instance, ParceiroLoja):
        return str(instance.pk)
    if getattr(instance, "loja_id", None):
        return str(instance.loja_id)
    if isinstance(instance, ItemMenu) and getattr(instance, "categoria_id", None):
        cat = getattr(instance, "categoria", None)
        if cat and getattr(cat, "loja_id", None):
            return str(cat.loja_id)
    if isinstance(instance, GrupoOpcao):
        item = getattr(instance, "item", None)
        if item:
            return _resolver_loja_id(item)
    if isinstance(instance, OpcaoItem):
        item = getattr(instance, "item", None)
        if item:
            return _resolver_loja_id(item)
        grupo = getattr(instance, "grupo", None)
        if grupo:
            return _resolver_loja_id(grupo)
    return None


@receiver([post_save, post_delete], sender=ItemMenu)
@receiver([post_save, post_delete], sender=CategoriaItem)
@receiver([post_save, post_delete], sender=GrupoOpcao)
@receiver([post_save, post_delete], sender=OpcaoItem)
@receiver([post_save, post_delete], sender=HorarioFuncionamento)
@receiver([post_save, post_delete], sender=MidiaLoja)
@receiver([post_save, post_delete], sender=ParceiroLoja)
def invalidar_cache_catalogo_por_sinal(sender: Any, instance: Any, **kwargs: Any) -> None:
    """
    Invalida imediatamente as versões de cache da loja e global (e geografia se ParceiroLoja)
    e agenda reforço pós-commit para eliminar janelas de corrida em transações atómicas.
    """
    if kwargs.get("raw"):
        return

    loja_id = _resolver_loja_id(instance)
    item_id = str(instance.pk) if isinstance(instance, ItemMenu) and instance.pk else None
    is_disponivel = getattr(instance, "is_disponivel", None) if isinstance(instance, ItemMenu) else None
    invalidate_geo = isinstance(instance, ParceiroLoja)
    motivo = f"signal:{sender.__name__}"

    invalidar_cache_catalogo_imediato(
        loja_id=loja_id,
        item_id=item_id,
        is_disponivel=is_disponivel,
        motivo=motivo,
        invalidate_geo=invalidate_geo,
    )

    try:
        conn = transaction.get_connection()
        if conn.in_atomic_block:
            transaction.on_commit(
                lambda lid=loja_id, iid=item_id, disp=is_disponivel, m=motivo, geo=invalidate_geo: (
                    invalidar_cache_catalogo_imediato(
                        loja_id=lid,
                        item_id=iid,
                        is_disponivel=disp,
                        motivo=f"{m}:commit",
                        invalidate_geo=geo,
                    )
                )
            )
    except Exception:
        pass
