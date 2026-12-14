"""
Middleware leve de observabilidade de latência (SRE) com cabeçalho `X-Response-Time`
em ambiente de diagnóstico e registo automático de rotas lentas (> 300ms).
"""
from __future__ import annotations

import logging
import time

from django.conf import settings
from django.http import HttpRequest, HttpResponse

from core.throttling import get_safe_client_ip

latency_logger = logging.getLogger("sre.latency")


class ResponseLatencyMiddleware:
    """
    Mede o tempo de execução de cada requisição HTTP com custo praticamente nulo (`perf_counter`).
    - Adiciona `X-Response-Time: <ms>ms` quando `DEBUG=True`, `ENABLE_RESPONSE_TIME_HEADER=True`
      ou para utilizadores `is_staff` / `is_superuser`.
    - Regista `[SLOW REQUEST]` no logger `sre.latency` sempre que ultrapassar
      `SLOW_REQUEST_THRESHOLD_MS` (padrão: 300ms).
    """

    def __init__(self, get_response) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        t0 = time.perf_counter()
        response = self.get_response(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        threshold_ms = float(getattr(settings, "SLOW_REQUEST_THRESHOLD_MS", 300))
        path = request.path_info or "/"

        if elapsed_ms >= threshold_ms and not path.startswith("/static/"):
            latency_logger.warning(
                "[SLOW REQUEST] method=%s path=%s status=%s duration_ms=%.2f ip=%s",
                request.method,
                path,
                getattr(response, "status_code", 0),
                elapsed_ms,
                get_safe_client_ip(request),
            )

        expose_header = bool(
            getattr(settings, "DEBUG", False)
            or getattr(settings, "ENABLE_RESPONSE_TIME_HEADER", False)
        )
        if not expose_header and hasattr(request, "_cached_user"):
            cached_user = getattr(request, "_cached_user", None)
            if cached_user and getattr(cached_user, "is_authenticated", False) and (
                getattr(cached_user, "is_staff", False) or getattr(cached_user, "is_superuser", False)
            ):
                expose_header = True
        if expose_header:
            response["X-Response-Time"] = f"{elapsed_ms:.2f}ms"

        return response
