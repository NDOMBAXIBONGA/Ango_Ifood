"""
Middlewares HTTP da plataforma Web Ango_Ifood.
"""
from __future__ import annotations

import logging
import time
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import logout as django_logout
from django.contrib.auth.middleware import AuthenticationMiddleware, get_user
from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import DatabaseError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.utils.functional import SimpleLazyObject

from core.throttling import get_safe_client_ip

logger = logging.getLogger(__name__)
throttle_logger = logging.getLogger("security.throttle")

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
    "/health/",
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


class StaffInactivityTimeoutMiddleware:
    """
    Protege contas com estatuto `is_staff` ou `is_superuser`:
    - Se ficarem 5 minutos (300s por padrão) sem atividade, a sessão é encerrada automaticamente.
    Utilizadores comuns permanecem com sessão persistente até decidirem terminar a sessão manualmente.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        try:
            user = getattr(request, "user", None)
            if user and getattr(user, "is_authenticated", False):
                is_privileged = bool(
                    getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)
                )
                session = getattr(request, "session", None)
                if session is not None:
                    if is_privileged:
                        timeout = int(getattr(settings, "STAFF_INACTIVITY_TIMEOUT_SECONDS", 300))
                        now = time.time()
                        last_ts = session.get("staff_last_activity_ts")
                        if last_ts is not None and (now - float(last_ts)) > timeout:
                            django_logout(request)
                            path = (request.path_info or "").lower()
                            if path.startswith("/api/"):
                                if (
                                    path.startswith("/api/v1/web-session/")
                                    or path.startswith("/api/v1/auth/login")
                                    or path.startswith("/api/v1/auth/complete-registration")
                                    or path.startswith("/api/v1/auth/email/")
                                    or path.startswith("/api/v1/auth/google")
                                    or path.startswith("/api/v1/auth/password-reset/")
                                    or path.startswith("/api/v1/auth/token/")
                                ):
                                    return self.get_response(request)
                                return JsonResponse(
                                    {
                                        "erro": "sessao_expirada_inatividade",
                                        "detalhe": "Sessão administrativa encerrada automaticamente após 5 minutos de inatividade.",
                                    },
                                    status=401,
                                )
                            if path.startswith("/painel-admin/"):
                                return redirect(f"/entrar/?reason=staff_timeout&next={quote(request.get_full_path())}")
                            if not (
                                path.startswith("/entrar")
                                or path.startswith("/registar")
                            ):
                                return redirect("/entrar/?reason=staff_timeout")
                        else:
                            session["staff_last_activity_ts"] = now
                            session.set_expiry(timeout)
                    else:
                        if "staff_last_activity_ts" in session:
                            session.pop("staff_last_activity_ts", None)
                        persistent_age = int(getattr(settings, "SESSION_COOKIE_AGE", 60 * 60 * 24 * 365 * 5))
                        session.set_expiry(persistent_age)
        except Exception as exc:
            logger.warning("Aviso no StaffInactivityTimeoutMiddleware: %s", exc)

        return self.get_response(request)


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


NO_STORE_PATH_PREFIXES = (
    "/api/v1/cart/",
    "/api/v1/orders/",
    "/api/v1/logistics/trips/",
    "/api/v1/logistics/orders/",
    "/api/v1/logistics/couriers/",
    "/api/v1/logistics/delivery/",
    "/api/v1/partner/",
    "/api/v1/auth/",
    "/api/auth/",
    "/auth/",
    "/api/v1/web-session/",
    "/api/v1/ops/",
    "/api/v1/support/",
    "/api/v1/admin/",
    "/painel-admin/",
    "/parceiro/",
    "/estafeta/",
    "/operacoes/",
    "/checkout/",
    "/carrinho/",
    "/pedidos/",
    "/perfil/",
    "/moradas/",
    "/entrar/",
    "/registar/",
    "/redefinir-senha/",
    "/escolher-papel/",
)


class SmartCacheControlMiddleware:
    """
    Garante que rotas transacionais, autenticadas e HTML dinâmicos do portal
    nunca fiquem presos em caches intermediários/proxies móveis (no-store),
    preservando cabeçalhos `Cache-Control` definidos explicitamente por views públicas/PWA.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.has_header("Cache-Control"):
            return response

        path_lower = (request.path_info or "").lower()
        if (
            path_lower.startswith("/static/")
            or path_lower.startswith("/media/")
            or path_lower in ("/manifest.json", "/sw.js")
        ):
            return response

        content_type = str(response.get("Content-Type") or "").lower()
        user = getattr(request, "user", None)
        is_authenticated = bool(user and getattr(user, "is_authenticated", False))
        is_private_path = any(path_lower.startswith(p) for p in NO_STORE_PATH_PREFIXES)

        if (
            request.method not in ("GET", "HEAD")
            or is_private_path
            or is_authenticated
            or "text/html" in content_type
        ):
            response["Cache-Control"] = "private, no-cache, no-store, must-revalidate"
            response["Pragma"] = "no-cache"
            response["Expires"] = "0"

        return response


WEB_AUTH_RATE_LIMITED_PATHS = (
    "/entrar/",
    "/registar/",
    "/redefinir-senha/",
    "/api/v1/web-session/logout/",
)

JSON_PAYLOAD_GUARD_PREFIXES = (
    "/api/v1/auth/",
    "/api/auth/",
    "/auth/",
    "/api/v1/orders/",
    "/api/v1/cart/",
    "/api/v1/logistics/calcular-frete/",
    "/api/entregas/calcular-frete/",
    "/api/v1/web-session/",
)


class LightweightWebSecurityMiddleware:
    """
    Protege rotas Web Django puras (fora do DRF) contra flood e impõe teto
    de tamanho para payloads JSON antes da leitura em memória (`413 Payload Too Large`).
    """

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request) -> HttpResponse:
        path_lower = (getattr(request, "path_info", "") or "").lower()

        # 1. Guarda rápida de payload JSON em APIs transacionais/autenticação (anti-OOM)
        if request.method in ("POST", "PUT", "PATCH") and any(
            path_lower.startswith(prefix) for prefix in JSON_PAYLOAD_GUARD_PREFIXES
        ):
            content_type = str(request.META.get("CONTENT_TYPE") or "").lower()
            if "multipart/form-data" not in content_type:
                raw_len = request.META.get("CONTENT_LENGTH")
                if raw_len:
                    try:
                        max_json_bytes = int(getattr(settings, "API_JSON_MAX_BYTES", 1024 * 1024))
                        if int(raw_len) > max_json_bytes:
                            return JsonResponse(
                                {
                                    "erro": "payload_muito_grande",
                                    "detalhe": "O corpo da requisição excede o limite máximo permitido.",
                                },
                                status=413,
                            )
                    except (ValueError, TypeError):
                        pass

        # 2. Rate limiting leve por IP em rotas HTML públicas de autenticação/logout
        if getattr(settings, "RATE_LIMIT_ENABLED", True) and any(
            path_lower.startswith(p) for p in WEB_AUTH_RATE_LIMITED_PATHS
        ):
            ip = get_safe_client_ip(request)
            limit = int(getattr(settings, "WEB_AUTH_RATE_LIMIT_PER_MIN", 60))
            bucket = int(time.time() // 60)
            cache_key = f"sec:web_auth_rl:{ip}:{bucket}"
            try:
                if cache.add(cache_key, 1, timeout=65):
                    count = 1
                else:
                    count = int(cache.incr(cache_key))
            except Exception:
                count = 1

            if count > limit:
                throttle_logger.warning("[WEB RATE LIMIT] ip=%s path=%s count=%s", ip, path_lower, count)
                if path_lower.startswith("/api/"):
                    resp = JsonResponse(
                        {
                            "erro": "demasiadas_requisicoes",
                            "detalhe": "Demasiadas requisições num curto espaço de tempo. Aguarde um minuto.",
                        },
                        status=429,
                    )
                else:
                    resp = HttpResponse(
                        "Demasiadas requisições num curto espaço de tempo. Aguarde um minuto e tente novamente.",
                        status=429,
                        content_type="text/plain; charset=utf-8",
                    )
                resp["Retry-After"] = "60"
                return resp

        return self.get_response(request)
