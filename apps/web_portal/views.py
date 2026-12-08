"""
Views HTML, PWA e Sincronização de Sessão Web para a Aplicação 100% Web Ango_Ifood.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth import login as django_login, logout as django_logout
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.csrf import csrf_exempt
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication


def _render_portal(
    request: HttpRequest,
    template_name: str,
    *,
    theme: str = "theme-customer",
    extra_context: dict[str, Any] | None = None,
    allow_during_maintenance: bool = False,
) -> HttpResponse:
    """
    Renderiza um template do Portal Web, respeitando o modo manutenção global
    (exceto para utilizadores staff/admin).
    """
    ctx: dict[str, Any] = {
        "page_theme": theme,
        **(extra_context or {}),
    }

    # Verifica modo manutenção via context/bootstrap
    is_maint = False
    maint_msg = ""
    try:
        from apps.support.bootstrap_views import build_system_bootstrap_data

        b_data = build_system_bootstrap_data(request)
        maint = b_data.get("maintenance", {})
        is_maint = bool(maint.get("ativo", False))
        maint_msg = str(maint.get("mensagem") or "")
    except Exception:
        pass

    user = getattr(request, "user", None)
    is_staff = bool(user and getattr(user, "is_authenticated", False) and (user.is_staff or user.is_superuser))

    if is_maint and not is_staff and not allow_during_maintenance:
        return render(
            request,
            "web_portal/maintenance.html",
            {"page_theme": theme, "maintenance_message": maint_msg},
            status=503,
        )

    return render(request, template_name, ctx)


# ==============================================================================
# 1. PWA (MANIFEST & SERVICE WORKER NA RAIZ)
# ==============================================================================

def manifest_view(request: HttpRequest) -> HttpResponse:
    manifest_path = Path(settings.BASE_DIR) / "static" / "manifest.json"
    if manifest_path.exists():
        content = manifest_path.read_text(encoding="utf-8")
        resp = HttpResponse(content, content_type="application/manifest+json; charset=utf-8")
    else:
        resp = JsonResponse({"name": "Ango_Ifood Delivery", "short_name": "Ango_Ifood", "start_url": "/", "display": "standalone"})
    resp["Cache-Control"] = "no-cache"
    return resp


def service_worker_view(request: HttpRequest) -> HttpResponse:
    sw_path = Path(settings.BASE_DIR) / "static" / "sw.js"
    content = sw_path.read_text(encoding="utf-8") if sw_path.exists() else "self.addEventListener('fetch', () => {});"
    resp = HttpResponse(content, content_type="application/javascript; charset=utf-8")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


def maintenance_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/maintenance.html",
        theme="theme-customer",
        allow_during_maintenance=True,
    )


# ==============================================================================
# 2. SINCRONIZAÇÃO DE SESSÃO WEB (JWT <-> DJANGO SESSION)
# ==============================================================================

class WebSessionSyncView(APIView):
    """
    POST /api/v1/web-session/sync/
    Valida o token Bearer JWT e sincroniza a sessão Django (`django.contrib.auth.login`)
    para que o utilizador autenticado tenha acesso transparente a todas as rotas Web e Django Admin.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request: Request) -> Response:
        user = request.user
        django_login(request._request, user, backend="django.contrib.auth.backends.ModelBackend")
        from apps.accounts.serializers import UtilizadorResumoSerializer

        is_privileged = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
        timeout = int(getattr(settings, "STAFF_INACTIVITY_TIMEOUT_SECONDS", 300))
        if is_privileged:
            request._request.session["staff_last_activity_ts"] = time.time()
            request._request.session.set_expiry(timeout)
        else:
            request._request.session.pop("staff_last_activity_ts", None)
            request._request.session.set_expiry(
                int(getattr(settings, "SESSION_COOKIE_AGE", 60 * 60 * 24 * 365 * 5))
            )

        return Response(
            {
                "sucesso": True,
                "perfil": UtilizadorResumoSerializer(user).data,
                "is_staff": is_privileged,
                "inactivity_timeout_seconds": timeout if is_privileged else None,
            },
            status=status.HTTP_200_OK,
        )


@csrf_exempt
def web_session_logout_view(request: HttpRequest) -> JsonResponse:
    """POST /api/v1/web-session/logout/ — Revoga refresh token (se enviado) e encerra a sessão Django."""
    try:
        if request.body:
            payload = json.loads(request.body.decode("utf-8"))
            refresh_raw = payload.get("refresh") if isinstance(payload, dict) else None
            if refresh_raw:
                from rest_framework_simplejwt.tokens import RefreshToken

                RefreshToken(str(refresh_raw)).blacklist()
    except Exception:
        pass
    django_logout(request)
    return JsonResponse({"sucesso": True, "mensagem": "Sessão encerrada com sucesso."})


# ==============================================================================
# 3. AUTENTICAÇÃO & PAPÉIS
# ==============================================================================

def auth_login_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/auth/auth_portal.html",
        theme="theme-customer",
        extra_context={
            "active_nav": "login",
            "initial_auth_mode": "login",
            "google_client_id": getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", ""),
        },
        allow_during_maintenance=True,
    )


def auth_register_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/auth/auth_portal.html",
        theme="theme-customer",
        extra_context={
            "active_nav": "register",
            "initial_auth_mode": "register",
            "google_client_id": getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", ""),
        },
        allow_during_maintenance=True,
    )


def auth_reset_password_link_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/auth/reset_password_link.html",
        theme="theme-customer",
        extra_context={"active_nav": "login"},
        allow_during_maintenance=True,
    )


def auth_role_select_view(request: HttpRequest) -> HttpResponse:
    user = getattr(request, "user", None)
    if not (user and getattr(user, "is_authenticated", False)):
        return redirect("/entrar/?next=/escolher-papel/")
    if not (getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)):
        return render(
            request,
            "web_portal/auth/forbidden.html",
            {"page_theme": "theme-customer", "active_nav": "role"},
            status=403,
        )
    return _render_portal(
        request,
        "web_portal/auth/role_select.html",
        theme="theme-customer",
        extra_context={"active_nav": "role"},
    )


# ==============================================================================
# 4. PORTAL DO CLIENTE
# ==============================================================================

def customer_home_view(request: HttpRequest) -> HttpResponse:
    user = getattr(request, "user", None)
    if user and getattr(user, "is_authenticated", False):
        is_staff = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
        if not is_staff:
            role = str(getattr(user, "tipo_utilizador", "") or "CLIENTE").upper()
            if role == "PARCEIRO":
                return redirect("/parceiro/terminal/")
            if role == "ESTAFETA":
                return redirect("/estafeta/radar/")
            if role in ("OPERACOES", "SUPORTE", "FINANCEIRO", "ADMIN"):
                return redirect("/operacoes/kpis/")
    return _render_portal(
        request,
        "web_portal/customer/home.html",
        theme="theme-customer",
        extra_context={"active_nav": "home"},
    )


def customer_addresses_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/addresses.html",
        theme="theme-customer",
        extra_context={"active_nav": "profile"},
    )


def customer_store_detail_view(request: HttpRequest, store_id: str) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/store_detail.html",
        theme="theme-customer",
        extra_context={"active_nav": "home", "store_id": str(store_id)},
    )


def customer_cart_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/cart.html",
        theme="theme-customer",
        extra_context={"active_nav": "cart"},
    )


def customer_checkout_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/checkout.html",
        theme="theme-customer",
        extra_context={"active_nav": "cart"},
    )


def customer_orders_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/orders.html",
        theme="theme-customer",
        extra_context={"active_nav": "orders"},
    )


def customer_tracking_view(request: HttpRequest, order_id: str) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/tracking.html",
        theme="theme-customer",
        extra_context={"active_nav": "orders", "order_id": str(order_id)},
    )


def customer_profile_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/profile.html",
        theme="theme-customer",
        extra_context={"active_nav": "profile"},
    )


def customer_help_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/customer/help.html",
        theme="theme-customer",
        extra_context={"active_nav": "profile"},
    )


# ==============================================================================
# 5. PORTAL DO PARCEIRO
# ==============================================================================

def partner_root_redirect(request: HttpRequest) -> HttpResponse:
    return redirect("web_portal:partner-terminal")


def partner_onboarding_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/onboarding.html",
        theme="theme-partner",
        extra_context={"active_nav": "onboarding"},
    )


def partner_terminal_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/terminal.html",
        theme="theme-partner",
        extra_context={"active_nav": "terminal"},
    )


def partner_menu_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/menu.html",
        theme="theme-partner",
        extra_context={"active_nav": "menu"},
    )


def partner_storefront_cms_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/storefront_cms.html",
        theme="theme-partner",
        extra_context={"active_nav": "cms"},
    )


def partner_hours_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/hours.html",
        theme="theme-partner",
        extra_context={"active_nav": "hours"},
    )


def partner_profile_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/partner/profile.html",
        theme="theme-partner",
        extra_context={"active_nav": "profile"},
    )


# ==============================================================================
# 6. PORTAL DO ESTAFETA
# ==============================================================================

def courier_root_redirect(request: HttpRequest) -> HttpResponse:
    return redirect("web_portal:courier-radar")


def courier_onboarding_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/courier/onboarding.html",
        theme="theme-courier",
        extra_context={"active_nav": "onboarding"},
    )


def courier_radar_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/courier/radar.html",
        theme="theme-courier",
        extra_context={"active_nav": "radar"},
    )


def courier_active_deliveries_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/courier/active_deliveries.html",
        theme="theme-courier",
        extra_context={"active_nav": "deliveries"},
    )


def courier_wallet_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/courier/wallet.html",
        theme="theme-courier",
        extra_context={"active_nav": "wallet"},
    )


def courier_profile_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/courier/profile.html",
        theme="theme-courier",
        extra_context={"active_nav": "profile"},
    )


# ==============================================================================
# 7. CENTRO DE OPERAÇÕES, KPIs, RISCO & SUPORTE
# ==============================================================================

def ops_root_redirect(request: HttpRequest) -> HttpResponse:
    return redirect("web_portal:ops-kpis")


def ops_kpis_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/ops/kpis.html",
        theme="theme-ops",
        extra_context={"active_nav": "kpis"},
        allow_during_maintenance=True,
    )


def ops_risk_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/ops/risk.html",
        theme="theme-ops",
        extra_context={"active_nav": "risk"},
        allow_during_maintenance=True,
    )


def ops_support_view(request: HttpRequest) -> HttpResponse:
    return _render_portal(
        request,
        "web_portal/ops/support.html",
        theme="theme-ops",
        extra_context={"active_nav": "support"},
        allow_during_maintenance=True,
    )
