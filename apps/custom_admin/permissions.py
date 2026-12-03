"""
Controlo de Acesso e Auditoria do Painel Admin Personalizado.
Garante acesso estritamente exclusivo a utilizadores com `is_staff=True` ou `is_superuser=True`.
"""
from __future__ import annotations

import logging
from functools import wraps
from typing import Any
from urllib.parse import quote

from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render

logger = logging.getLogger(__name__)


def is_staff_or_superuser(user: Any) -> bool:
    """Retorna True apenas se o utilizador estiver autenticado e for Staff ou Superuser."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))


def staff_required_html(view_func):
    """Decorador HTML que restringe a rota exclusivamente a Staff e Superuser."""

    @wraps(view_func)
    def _wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not getattr(request.user, "is_authenticated", False):
            next_url = quote(request.get_full_path() or "/painel-admin/")
            return redirect(f"/entrar/?next={next_url}")
        if not is_staff_or_superuser(request.user):
            return render(
                request,
                "custom_admin/403_forbidden.html",
                {
                    "page_title": "Acesso Reservado à Equipa Administrativa",
                    "user_role": (getattr(request.user, "tipo_utilizador", "") or "CLIENTE").upper(),
                },
                status=403,
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


def staff_required_api(view_func):
    """Decorador JSON/API que restringe o endpoint exclusivamente a Staff e Superuser."""

    @wraps(view_func)
    def _wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if not getattr(request.user, "is_authenticated", False):
            return JsonResponse(
                {
                    "erro": "autenticacao_obrigatoria",
                    "detalhe": "Autenticação administrativa necessária para aceder a este recurso.",
                },
                status=401,
            )
        if not is_staff_or_superuser(request.user):
            return JsonResponse(
                {
                    "erro": "acesso_negado_staff",
                    "detalhe": "Apenas contas com estatuto de Staff ou Superuser têm permissão.",
                },
                status=403,
            )
        return view_func(request, *args, **kwargs)

    return _wrapped


def get_client_ip(request: HttpRequest | None) -> str:
    """Extrai o IP real do operador respeitando proxies reversos (Render/Cloudflare/Nginx)."""
    if not request:
        return "127.0.0.1"
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return str(x_forwarded_for).split(",")[0].strip()
    return str(request.META.get("REMOTE_ADDR") or "127.0.0.1")


def record_audit_log(
    request: HttpRequest | None,
    *,
    app_label: str,
    model_name: str,
    object_id: Any = "",
    object_repr: str = "",
    action_type: str = "UPDATE",
    message: str = "",
    changes: dict[str, Any] | None = None,
) -> None:
    """Grava um registo imutável na trilha de auditoria `core.AdminAuditLog`."""
    try:
        from core.models import AdminAuditLog

        user = getattr(request, "user", None) if request else None
        actor = user if (user and getattr(user, "is_authenticated", False)) else None
        actor_label = ""
        if actor:
            actor_label = (
                getattr(actor, "nome", "")
                or getattr(actor, "email", "")
                or getattr(actor, "telemovel", "")
                or str(actor.pk)
            )
        else:
            actor_label = "Sistema / CLI"

        AdminAuditLog.objects.create(
            actor=actor,
            actor_label=str(actor_label)[:255],
            ip_address=get_client_ip(request)[:64],
            app_label=str(app_label)[:100],
            model_name=str(model_name)[:100],
            object_id=str(object_id if object_id is not None else "")[:255],
            object_repr=str(object_repr or "")[:255],
            action_type=action_type,
            message=message or "",
            changes_json=changes or {},
        )
    except Exception as exc:
        logger.warning("[CUSTOM ADMIN AUDIT] Falha ao gravar AdminAuditLog: %s", exc)
