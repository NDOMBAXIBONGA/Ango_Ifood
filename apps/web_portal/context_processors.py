"""
Context processor para injetar configurações dinâmicas (Branding, Cores, Manutenção e Papel)
em todos os templates HTML da aplicação 100% Web.
"""
from __future__ import annotations

from typing import Any

from django.conf import settings
from django.http import HttpRequest


def platform_bootstrap(request: HttpRequest) -> dict[str, Any]:
    """Disponibiliza variáveis globais seguras do sistema e do utilizador aos templates."""
    brand_name = "Ango_Ifood Delivery"
    primary_color = "#EA1D2C"
    maintenance_mode = False
    maintenance_msg = (
        "A plataforma está em manutenção temporária para melhorias operacionais. Voltamos em breve!"
    )

    try:
        from apps.support.bootstrap_views import build_system_bootstrap_data

        data = build_system_bootstrap_data(request)
        branding = data.get("branding", {})
        ds = data.get("design_system", {})
        maint = data.get("maintenance", {})
        brand_name = branding.get("app_name") or brand_name
        primary_color = ds.get("primary_color") or primary_color
        maintenance_mode = bool(maint.get("ativo", False))
        maintenance_msg = maint.get("mensagem") or maintenance_msg
    except Exception:
        pass

    user = getattr(request, "user", None)
    is_auth = bool(user and getattr(user, "is_authenticated", False))
    user_role = (
        (getattr(user, "tipo_utilizador", None) or "CLIENTE").upper()
        if is_auth
        else "VISITANTE"
    )
    is_staff = bool(is_auth and (getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)))

    return {
        "site_brand_name": brand_name,
        "site_primary_color": primary_color,
        "maintenance_mode": maintenance_mode,
        "maintenance_message": maintenance_msg,
        "is_authenticated_user": is_auth,
        "user_role": user_role,
        "is_staff_user": is_staff,
        "google_web_client_id": getattr(settings, "GOOGLE_WEB_CLIENT_ID", "") or "",
    }
