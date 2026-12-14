"""
Endpoint de Health Check (`/health/`, `/healthz/`, `/api/v1/health/`) rápido e seguro.
Valida conectividade real com base de dados e storage sem expor credenciais,
nomes de tabelas, stacktraces ou ações administrativas não autenticadas.
"""
from __future__ import annotations

import logging
import os
import time

from django.conf import settings
from django.core.cache import cache
from django.core.files.storage import default_storage
from django.db import connection
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

logger = logging.getLogger("sre.health")

_STORAGE_HEALTH_CACHE_KEY = "sre:health:r2_bucket_ok"


def _check_database() -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1;")
            cursor.fetchone()
        return True, round((time.perf_counter() - t0) * 1000.0, 2)
    except Exception as exc:
        logger.error("Health check database failure: %s", exc)
        return False, round((time.perf_counter() - t0) * 1000.0, 2)


def _check_storage() -> tuple[bool, float]:
    t0 = time.perf_counter()
    use_r2 = bool(getattr(settings, "USE_CLOUDFLARE_R2", False))
    try:
        if use_r2:
            cached = cache.get(_STORAGE_HEALTH_CACHE_KEY)
            if cached is not None:
                return bool(cached), round((time.perf_counter() - t0) * 1000.0, 2)

            import boto3
            from botocore.config import Config

            s3_client = boto3.client(
                "s3",
                endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
                aws_access_key_id=settings.R2_ACCESS_KEY_ID,
                aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
                region_name="auto",
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=1.5,
                    read_timeout=1.5,
                    retries={"max_attempts": 1},
                ),
            )
            s3_client.head_bucket(Bucket=settings.R2_BUCKET_NAME)
            cache.set(_STORAGE_HEALTH_CACHE_KEY, True, timeout=30)
            return True, round((time.perf_counter() - t0) * 1000.0, 2)

        media_root = getattr(settings, "MEDIA_ROOT", None)
        if media_root:
            os.makedirs(media_root, exist_ok=True)
            if not os.access(media_root, os.R_OK | os.W_OK):
                return False, round((time.perf_counter() - t0) * 1000.0, 2)
        # Exercita o backend default_storage de forma não destrutiva
        default_storage.exists(".healthcheck_probe")
        return True, round((time.perf_counter() - t0) * 1000.0, 2)
    except Exception as exc:
        logger.error("Health check storage failure: %s", exc)
        if use_r2:
            cache.set(_STORAGE_HEALTH_CACHE_KEY, False, timeout=5)
        return False, round((time.perf_counter() - t0) * 1000.0, 2)


@require_GET
def health_check(request: HttpRequest) -> JsonResponse:
    """
    `GET /health/`
    Verifica rapidamente base de dados (`SELECT 1`) e disponibilidade de storage.
    Devolve HTTP 200 quando saudável ou HTTP 503 se degradado, sem vazar informação sensível.
    """
    t_total = time.perf_counter()
    db_ok, db_ms = _check_database()
    storage_ok, storage_ms = _check_storage()
    overall_ok = db_ok and storage_ok
    total_ms = round((time.perf_counter() - t_total) * 1000.0, 2)

    resp = JsonResponse(
        {
            "status": "ok" if overall_ok else "degraded",
            "service": "delivery-backend-api",
            "checks": {
                "database": "ok" if db_ok else "error",
                "storage": "ok" if storage_ok else "error",
            },
            "latency_ms": {
                "database": db_ms,
                "storage": storage_ms,
                "total": total_ms,
            },
            "timestamp": timezone.now().isoformat(),
        },
        status=200 if overall_ok else 503,
    )
    resp["Cache-Control"] = "no-store, no-cache, must-revalidate"
    return resp
