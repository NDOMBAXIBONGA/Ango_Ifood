"""
Middlewares HTTP da plataforma Web Ango_Ifood.
"""
from __future__ import annotations

import logging

from django.contrib.auth.middleware import AuthenticationMiddleware, get_user
from django.contrib.auth.models import AnonymousUser
from django.db import DatabaseError
from django.utils.functional import SimpleLazyObject

logger = logging.getLogger(__name__)

PUBLIC_PATH_FRAGMENTS = (
    "/api/v1/auth/email/",
    "/api/v1/auth/request-otp/",
    "/api/v1/auth/verify-otp/",
    "/api/v1/auth/complete-registration/",
    "/api/v1/auth/otp/",
    "/api/v1/auth/login/",
    "/api/v1/auth/password-reset/",
    "/api/v1/auth/register/",
    "/api/v1/auth/google/",
    "/api/v1/auth/token/refresh/",
    "/api/v1/catalog/stores/",
    "/api/v1/catalog/public/",
    "/api/v1/catalog/lojas/",
    "/api/v1/catalog/feed/",
    "/api/v1/geo/",
    "/api/v1/system/bootstrap/",
    "/api/v1/logistics/calcular-frete/",
    "/api/v1/health/",
    "/healthz/",
)


def _get_resilient_user(request):
    if not hasattr(request, "_cached_user"):
        try:
            request._cached_user = get_user(request)
        except (DatabaseError, Exception) as exc:
            logger.warning("Sessao Web degradada; utilizando AnonymousUser: %s", exc)
            request._cached_user = AnonymousUser()
    return request._cached_user


class ResilientAuthenticationMiddleware(AuthenticationMiddleware):
    """
    Substitui AuthenticationMiddleware padrao para evitar erro HTTP 500
    quando navegadores PC enviam cookies antigos de sessao (`sessionid`)
    e a tabela de sessoes/base de dados nao consegue resolver a consulta.
    """

    def process_request(self, request):
        request.user = SimpleLazyObject(lambda: _get_resilient_user(request))


class PublicEndpointAuthCleanupMiddleware:
    """
    Remove tokens JWT residuais ou expirados em endpoints públicos de autenticação
    e catálogo aberto, evitando falhas HTTP 401 no DRF antes de executar a view pública.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path_lower = (request.path_info or "").lower()
        if any(frag in path_lower for frag in PUBLIC_PATH_FRAGMENTS):
            request.META.pop("HTTP_AUTHORIZATION", None)
        return self.get_response(request)
