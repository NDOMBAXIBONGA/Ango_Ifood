"""
Handler global de exceções para Django REST Framework e rotas HTML/API.
Garante respostas JSON estruturadas com `error_id` em falhas inesperadas e HTTP 503
em indisponibilidade da base de dados, impedindo páginas HTML brutas de erro 500 nas APIs.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

from django.db import DatabaseError, InterfaceError, OperationalError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.defaults import page_not_found, server_error
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("core.exception_handler")


def custom_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    response = exception_handler(exc, context)
    if response is not None:
        return response

    view = context.get("view")
    view_name = type(view).__name__ if view else "view"

    if isinstance(exc, (DatabaseError, OperationalError, InterfaceError)):
        logger.error("[DRF 503] Falha de base de dados em %s: %s", view_name, exc)
        return Response(
            {
                "erro": "base_dados_indisponivel",
                "detalhe": "Serviço de base de dados temporariamente indisponível. Tente novamente em instantes.",
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    error_id = uuid.uuid4().hex[:10]
    logger.exception("[DRF 500] Exceção não tratada em %s (error_id=%s): %s", view_name, error_id, exc)
    return Response(
        {
            "erro": "erro_interno_servidor",
            "detalhe": "Ocorreu um erro inesperado ao processar o pedido. Tente novamente em instantes.",
            "error_id": error_id,
        },
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def custom_404_handler(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    path = (getattr(request, "path_info", "") or "").lower()
    if path.startswith("/api/"):
        return JsonResponse(
            {
                "erro": "recurso_nao_encontrado",
                "detalhe": "O recurso solicitado não foi encontrado.",
            },
            status=404,
        )
    return page_not_found(request, exception)


def custom_500_handler(request: HttpRequest) -> HttpResponse:
    path = (getattr(request, "path_info", "") or "").lower()
    if path.startswith("/api/"):
        error_id = uuid.uuid4().hex[:10]
        logger.error("[HTTP 500] Falha interna em %s (error_id=%s)", path, error_id)
        return JsonResponse(
            {
                "erro": "erro_interno_servidor",
                "detalhe": "Ocorreu um erro interno no servidor.",
                "error_id": error_id,
            },
            status=500,
        )
    return server_error(request)

