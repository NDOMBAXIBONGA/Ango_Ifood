"""
Módulo central de Rate Limiting (DevSecOps / SRE) para a plataforma Ango_Ifood.
Projetado para bloquear brute-force, flood e cache-busting sem penalizar
clientes reais em redes móveis angolanas (CGNAT Unitel / Africell).
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import time
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from rest_framework.settings import api_settings
from rest_framework.throttling import SimpleRateThrottle

logger = logging.getLogger("security.throttle")

LOGIN_LOCKOUT_MAX_FAILURES = 8
LOGIN_LOCKOUT_WINDOW_SECONDS = 900  # 15 minutos


def get_safe_client_ip(request: Any) -> str:
    """
    Extrai o IP do cliente de forma resiliente a spoofing de `X-Forwarded-For`
    atrás de proxies reversos (Render / Cloudflare), respeitando `NUM_PROXIES`.
    """
    meta = getattr(request, "META", {}) or {}
    xff = str(meta.get("HTTP_X_FORWARDED_FOR") or "").strip()
    num_proxies = int(getattr(settings, "REST_FRAMEWORK", {}).get("NUM_PROXIES") or 1)

    candidates: list[str] = []
    if xff:
        for raw_part in xff.split(","):
            part = raw_part.strip()
            if ":" in part and "." in part:
                part = part.split(":")[0].strip()
            try:
                ipaddress.ip_address(part)
                candidates.append(part)
            except ValueError:
                continue

    if candidates:
        if len(candidates) >= num_proxies:
            return candidates[-num_proxies]
        return candidates[-1]

    remote = str(meta.get("REMOTE_ADDR") or "").strip()
    if ":" in remote and "." in remote:
        remote = remote.split(":")[0].strip()
    try:
        ipaddress.ip_address(remote)
        return remote
    except ValueError:
        return "unknown"


class BaseSafeThrottle(SimpleRateThrottle):
    """Throttle base respeitando `RATE_LIMIT_ENABLED`, extração segura de IP e log estruturado."""

    def get_rate(self) -> str | None:
        if not getattr(self, "scope", None):
            raise ImproperlyConfigured(
                f"Não foi definido `scope` para {self.__class__.__name__}."
            )
        rates = getattr(api_settings, "DEFAULT_THROTTLE_RATES", None) or {}
        try:
            return rates[self.scope]
        except KeyError:
            raise ImproperlyConfigured(
                f"Não há taxa configurada em DEFAULT_THROTTLE_RATES para o scope '{self.scope}'."
            )

    def get_ident(self, request: Any) -> str:
        return get_safe_client_ip(request)

    def allow_request(self, request: Any, view: Any) -> bool:
        if not getattr(settings, "RATE_LIMIT_ENABLED", True):
            return True
        allowed = super().allow_request(request, view)
        if not allowed:
            logger.warning(
                "[RATE LIMIT] scope=%s path=%s ident=%s wait=%ss",
                self.scope,
                getattr(request, "path", ""),
                self.get_ident(request),
                self.wait(),
            )
        return allowed


class _IPAndUserMixin(BaseSafeThrottle):
    """Usa `user.pk` quando autenticado e IP seguro quando anónimo."""

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False):
            ident = f"u:{user.pk}"
        else:
            ident = f"ip:{self.get_ident(request)}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class _IPOnlyMixin(BaseSafeThrottle):
    """Chave estrita por IP do cliente (endpoints públicos anónimos)."""

    def get_cache_key(self, request: Any, view: Any) -> str | None:
        return self.cache_format % {"scope": self.scope, "ident": f"ip:{self.get_ident(request)}"}


class AuthLoginThrottle(_IPOnlyMixin):
    scope = "auth_login"


class AuthOTPRequestThrottle(_IPOnlyMixin):
    scope = "auth_otp"


class AuthVerifyAndRegisterThrottle(_IPOnlyMixin):
    scope = "auth_verify"


class PasswordResetLinkUserThrottle(_IPAndUserMixin):
    scope = "auth_reset_link"


class CatalogBrowseThrottle(_IPAndUserMixin):
    scope = "catalog_browse"


class CatalogTextSearchThrottle(_IPAndUserMixin):
    """
    Aplica limitação extra apenas quando há pesquisa textual livre (`q`),
    protegendo queries SQL `icontains` + `.distinct()` contra cache-busting.
    """

    scope = "catalog_search"

    def allow_request(self, request: Any, view: Any) -> bool:
        query_params = getattr(request, "query_params", None) or getattr(request, "GET", {})
        termo = str(query_params.get("q") or "").strip()
        if not termo:
            return True
        return super().allow_request(request, view)


class LogisticsFreteThrottle(_IPAndUserMixin):
    scope = "logistics_frete"


class CheckoutPreviewThrottle(_IPAndUserMixin):
    scope = "checkout_preview"


class CheckoutConfirmThrottle(_IPAndUserMixin):
    scope = "checkout_confirm"


# ==============================================================================
# PROTEÇÃO ANTI-BRUTE-FORCE POR CONTA/IP NO LOGIN (CACHE SEM QUERIES SQL)
# ==============================================================================

def _login_fail_cache_key(ip: str, identificador: str) -> str:
    ident_norm = (identificador or "").strip().lower()
    ident_hash = hashlib.sha256(ident_norm.encode("utf-8")).hexdigest()[:16]
    return f"sec:login_fail:{ip}:{ident_hash}"


def is_login_locked(request: Any, identificador: str) -> tuple[bool, int]:
    """Verifica se o par (IP, identificador) excedeu tentativas de palavra-passe."""
    if not getattr(settings, "RATE_LIMIT_ENABLED", True):
        return False, 0
    ip = get_safe_client_ip(request)
    key = _login_fail_cache_key(ip, identificador)
    data = cache.get(key)
    if not isinstance(data, dict):
        return False, 0
    count = int(data.get("count") or 0)
    expires_at = float(data.get("expires_at") or 0.0)
    now = time.time()
    if count >= LOGIN_LOCKOUT_MAX_FAILURES and expires_at > now:
        return True, max(1, int(expires_at - now))
    return False, 0


def record_login_failure(request: Any, identificador: str) -> int:
    """Incrementa falhas consecutivas de login por (IP, identificador) em cache."""
    if not getattr(settings, "RATE_LIMIT_ENABLED", True):
        return 0
    ip = get_safe_client_ip(request)
    key = _login_fail_cache_key(ip, identificador)
    now = time.time()
    data = cache.get(key)
    if not isinstance(data, dict) or float(data.get("expires_at") or 0.0) <= now:
        new_data = {"count": 1, "expires_at": now + LOGIN_LOCKOUT_WINDOW_SECONDS}
        cache.set(key, new_data, timeout=LOGIN_LOCKOUT_WINDOW_SECONDS)
        return 1
    new_count = int(data.get("count") or 0) + 1
    ttl = max(1, int(float(data["expires_at"]) - now))
    cache.set(key, {"count": new_count, "expires_at": data["expires_at"]}, timeout=ttl)
    if new_count == LOGIN_LOCKOUT_MAX_FAILURES:
        logger.warning(
            "[BRUTE-FORCE LOCK] ip=%s excedeu %d falhas de login consecutivas.",
            ip,
            LOGIN_LOCKOUT_MAX_FAILURES,
        )
    return new_count


def clear_login_failures(request: Any, identificador: str) -> None:
    """Limpa contador de falhas após autenticação bem-sucedida."""
    ip = get_safe_client_ip(request)
    cache.delete(_login_fail_cache_key(ip, identificador))
