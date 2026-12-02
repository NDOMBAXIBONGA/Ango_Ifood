"""
Middlewares HTTP da plataforma Web Ango_Ifood.
"""
from __future__ import annotations

PUBLIC_PATH_FRAGMENTS = (
    "/api/v1/auth/otp/",
    "/api/v1/auth/login/",
    "/api/v1/auth/register/",
    "/api/v1/auth/google/",
    "/api/v1/catalog/lojas/",
    "/api/v1/catalog/feed/",
    "/api/v1/system/bootstrap/",
    "/api/v1/logistics/calcular-frete/",
)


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
