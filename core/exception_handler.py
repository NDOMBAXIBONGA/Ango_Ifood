"""
Handler global de exceções para Django REST Framework.
Garante respostas JSON estruturadas mesmo em falhas inesperadas de base de dados (HTTP 503),
impedindo que páginas HTML brutas de erro 500 cheguem ao frontend Web.
"""
from __future__ import annotations

import logging
from typing import Any

from django.db import DatabaseError, InterfaceError, OperationalError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("core.exception_handler")


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = exception_handler(exc, context)
    if response is not None:
        return response

    if isinstance(exc, (DatabaseError, OperationalError, InterfaceError)):
        view = context.get("view")
        logger.error(
            "[DRF 503] Falha de base de dados em %s: %s",
            type(view).__name__ if view else "view",
            exc,
        )
        return Response(
            {
                "erro": "base_dados_indisponivel",
                "detalhe": "Serviço de base de dados temporariamente indisponível. Tente novamente em instantes.",
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    return None
