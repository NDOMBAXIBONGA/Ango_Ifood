"""
Rotas principais (URLconf) do projeto, incluindo endpoints JWT.
"""
import os
from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from django.utils import timezone
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenVerifyView,
)

from apps.accounts.views import RoleAwareTokenRefreshView

from apps.catalog.urls import partner_router as partner_catalog_router
from apps.logistics.views import CalcularFreteView
from apps.support.bootstrap_views import system_bootstrap_api_view
from core.admin_theme import (
    admin_dynamic_css_view,
    admin_theme_picker_view,
    save_theme_custom_view,
    set_theme_redirect_view,
)


def health_check(request):
    """
    Endpoint de alta performance para healthcheck e warm-up (sub-5ms).
    Executa verificação profunda ou migrações apenas sob parâmetros explícitos
    (?diagnostics=true, ?migrate=true, ?check_events=..., ?list_senders=true).
    """
    is_deep_check = bool(
        request.GET.get("diagnostics") == "true"
        or request.GET.get("migrate") == "true"
        or request.GET.get("sync_stores") == "true"
        or request.GET.get("check_events")
        or request.GET.get("list_senders") == "true"
        or request.GET.get("test_email")
        or request.GET.get("reset_otp")
    )

    if not is_deep_check:
        return JsonResponse(
            {
                "status": "healthy",
                "version": "v1.0.21-web-pc-resilience",
                "service": "delivery-backend-api",
                "timestamp": timezone.now().isoformat(),
            },
            status=200,
        )

    db_ok = False
    db_engine = "unknown"
    db_tables = []
    db_err = None
    migration_output = None
    sync_stores_result = None
    try:
        from django.db import connection
        db_engine = connection.vendor
        with connection.cursor() as cursor:
            if db_engine == "sqlite":
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
            else:
                cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public';")
            db_tables = [r[0] for r in cursor.fetchall()]
            db_ok = True

        if request.GET.get("migrate") == "true":
            import io
            from django.core.management import call_command
            buffer = io.StringIO()
            try:
                call_command("makemigrations", interactive=False, stdout=buffer)
            except Exception as mm_err:
                buffer.write(f"Aviso makemigrations: {mm_err}\n")

            todas_apps = [
                "contenttypes", "auth", "accounts", "sessions", "token_blacklist",
                "core", "catalog", "orders", "logistics", "finance", "promotions", "support"
            ]
            for app_target in todas_apps:
                try:
                    call_command("migrate", app_target, interactive=False, stdout=buffer)
                except Exception as app_err:
                    buffer.write(f"Aviso migração {app_target}: {app_err}\n")
            try:
                call_command("migrate", interactive=False, stdout=buffer)
            except Exception as final_err:
                buffer.write(f"Aviso migrate global: {final_err}\n")
            migration_output = buffer.getvalue()
            with connection.cursor() as cursor:
                if db_engine == "sqlite":
                    cursor.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
                else:
                    cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public';")
                db_tables = [r[0] for r in cursor.fetchall()]
        if request.GET.get("sync_stores") == "true" or request.GET.get("migrate") == "true":
            try:
                from datetime import timedelta
                from apps.accounts.models import CustomUser
                from apps.accounts.views import (
                    garantir_loja_parceiro_ativa,
                    garantir_morada_cliente_padrao,
                )
                from apps.catalog.models import ParceiroLoja
                from apps.promotions.models import CupaoDesconto

                parceiros = CustomUser.objects.filter(tipo_utilizador=CustomUser.TipoUtilizador.PARCEIRO)
                total = 0
                for p in parceiros:
                    garantir_loja_parceiro_ativa(p)
                    total += 1
                ParceiroLoja.objects.filter(estado=ParceiroLoja.EstadoLoja.PENDENTE).update(estado=ParceiroLoja.EstadoLoja.ATIVO)

                clientes = CustomUser.objects.filter(tipo_utilizador=CustomUser.TipoUtilizador.CLIENTE)
                for c in clientes:
                    garantir_morada_cliente_padrao(c)

                agora = timezone.now()
                CupaoDesconto.objects.update_or_create(
                    codigo="BEMVINDO10",
                    defaults={
                        "tipo_desconto": CupaoDesconto.TipoDesconto.PERCENTAGEM,
                        "valor": 10,
                        "financiador": CupaoDesconto.FinanciadorCupao.PLATAFORMA,
                        "montante_minimo_pedido": 50_000,
                        "limite_global_uso": 10_000,
                        "limite_por_utilizador": 5,
                        "validade_inicio": agora - timedelta(days=1),
                        "validade_fim": agora + timedelta(days=365),
                    },
                )
                CupaoDesconto.objects.update_or_create(
                    codigo="ANGOLA500",
                    defaults={
                        "tipo_desconto": CupaoDesconto.TipoDesconto.FIXO,
                        "valor": 50_000,
                        "financiador": CupaoDesconto.FinanciadorCupao.PLATAFORMA,
                        "montante_minimo_pedido": 100_000,
                        "limite_global_uso": 10_000,
                        "limite_por_utilizador": 5,
                        "validade_inicio": agora - timedelta(days=1),
                        "validade_fim": agora + timedelta(days=365),
                    },
                )
                sync_stores_result = {
                    "parceiros_processados": total,
                    "lojas_ativas": ParceiroLoja.objects.filter(estado=ParceiroLoja.EstadoLoja.ATIVO).count(),
                    "cupoes_ativos": ["BEMVINDO10", "ANGOLA500"],
                    "lojas": [
                        {
                            "id": str(l["id"]),
                            "nome": l["nome"],
                            "estado": l["estado"],
                            "raio_km": float(l["raio_entrega_km"] or 0),
                        }
                        for l in ParceiroLoja.objects.values("id", "nome", "estado", "raio_entrega_km")
                    ],
                }
            except Exception as ss_err:
                sync_stores_result = {"error": str(ss_err)}
    except Exception as e:
        db_err = str(e)

    brevo_key_present = bool(os.environ.get("BREVO_API_KEY") or getattr(settings, "BREVO_API_KEY", ""))
    from apps.accounts.brevo_service import BrevoEmailService
    brevo_svc = BrevoEmailService()
    brevo_sender = brevo_svc.sender_email

    test_email = request.GET.get("test_email")
    brevo_test_result = None
    if test_email:
        import requests
        headers = {
            "api-key": brevo_svc.api_key,
            "content-type": "application/json",
            "accept": "application/json",
        }
        payload = {
            "sender": {"name": brevo_svc.sender_name, "email": brevo_svc.sender_email},
            "to": [{"email": test_email.strip().lower()}],
            "subject": "Seu Código de Confirmação - Delivery Pro",
            "htmlContent": brevo_svc._gerar_html_template_otp("123456"),
        }
        try:
            resp = requests.post(brevo_svc.api_url, json=payload, headers=headers, timeout=15)
            brevo_test_result = {
                "status_code": resp.status_code,
                "response_text": resp.text,
                "sender_used": brevo_svc.sender_email,
                "api_key_prefix": brevo_svc.api_key[:10] + "..." if brevo_svc.api_key else "EMPTY",
            }
        except Exception as te:
            brevo_test_result = {"error": str(te)}

    brevo_events = None
    if request.GET.get("check_events") and brevo_svc.api_key:
        try:
            import requests
            target_email = request.GET.get("check_events").strip().lower()
            r = requests.get(
                f"https://api.brevo.com/v3/smtp/statistics/events?email={target_email}&limit=10",
                headers={"api-key": brevo_svc.api_key, "accept": "application/json"},
                timeout=10,
            )
            brevo_events = r.json()
        except Exception as ee:
            brevo_events = {"error": str(ee)}

    brevo_senders = None
    if request.GET.get("list_senders") == "true" and brevo_svc.api_key:
        try:
            import requests
            r = requests.get(
                "https://api.brevo.com/v3/senders",
                headers={"api-key": brevo_svc.api_key, "accept": "application/json"},
                timeout=10,
            )
            brevo_senders = r.json()
        except Exception as se:
            brevo_senders = {"error": str(se)}

    reset_otp_result = None
    reset_target = request.GET.get("reset_otp")
    if reset_target:
        try:
            from apps.accounts.models import RegistoOTPEmail
            deleted_count, _ = RegistoOTPEmail.objects.filter(email__iexact=reset_target.strip().lower()).delete()
            reset_otp_result = {"email": reset_target, "registos_eliminados": deleted_count}
        except Exception as reset_err:
            reset_otp_result = {"error": str(reset_err)}

    return JsonResponse(
        {
            "status": "healthy" if db_ok else "degraded",
            "version": "v1.0.11-otp-verify-fix",
            "service": "delivery-backend-api",
            "sync_stores": sync_stores_result,
            "reset_otp": reset_otp_result,
            "brevo_senders": brevo_senders,
            "brevo_events": brevo_events,
            "database": {
                "connected": db_ok,
                "engine": db_engine,
                "tables_count": len(db_tables),
                "tables": db_tables,
                "has_accounts_custom_user": "accounts_custom_user" in db_tables,
                "has_accounts_registo_otp_email": "accounts_registo_otp_email" in db_tables,
                "migration_output": migration_output,
                "error": db_err,
            },
            "brevo": {
                "api_key_configured": brevo_key_present,
                "sender_email": brevo_sender,
                "test_result": brevo_test_result,
            },
            "timestamp": timezone.now().isoformat(),
        },
        status=200 if db_ok else 503,
    )



urlpatterns = [
    # Endpoints de Saúde e Despertar do Contentor Render (Cold Start Wake-up)
    path("api/v1/health/", health_check, name="health-check"),
    path("healthz/", health_check, name="healthz"),
    # Endpoints de Personalização Visual Total e Temas do Django Admin (Unfold / Tailwind)
    path("admin/theme/", admin_theme_picker_view, name="admin-theme-picker"),
    path("admin/theme/dynamic.css", admin_dynamic_css_view, name="admin-theme-css"),
    path("admin/theme/save/", save_theme_custom_view, name="admin-theme-save"),
    path("admin/theme/set/<str:theme_name>/", set_theme_redirect_view, name="admin-theme-set"),
    path("admin/", admin.site.urls),
    # Endpoints de Autenticação Passwordless OTP e Gestão de Conta (RN-001, RN-002, RN-003, RN-006)
    path("api/v1/auth/", include(("apps.accounts.urls", "accounts"), namespace="accounts")),
    path("api/auth/", include(("apps.accounts.urls", "accounts"), namespace="accounts-api-alias")),
    path("auth/", include(("apps.accounts.urls", "accounts"), namespace="accounts-auth-alias")),
    # Endpoints de Descoberta Geoespacial de Lojas (RN-025 a RN-030)
    path("api/v1/catalog/", include("apps.catalog.urls", namespace="catalog")),
    # Endpoints de Cobertura Geográfica e Expansão Nacional de Angola (18 Províncias e Municípios)
    path("api/v1/geo/", include("apps.catalog.geo_urls", namespace="geo")),
    # Endpoints de Gestão do Catálogo pelo Parceiro (RN-014, RN-015, RN-016, RN-017, RN-020)
    path("api/v1/partner/catalog/", include((partner_catalog_router.urls, "partner-catalog"))),
    # Endpoints de Operação e Horários da Loja pelo Parceiro (RN-012, RN-013)
    path("api/v1/partner/store/", include("apps.catalog.partner_store_urls", namespace="partner-store")),
    # Endpoints de Carrinho e Gestão de Itens (RN-040, RN-042, RN-044, RN-063)
    path("api/v1/cart/", include("apps.cart.urls", namespace="cart")),
    # Endpoints de Checkout e Gestão de Pedidos OMS (Secções 4 e 5, RN-040 a RN-067)
    path("api/v1/orders/", include("apps.orders.urls", namespace="orders")),
    # Endpoints de Logística, Entregas e Verificação de PIN (RN-094 a RN-097)
    path("api/v1/logistics/", include("apps.logistics.urls", namespace="logistics")),
    path("api/entregas/calcular-frete/", CalcularFreteView.as_view(), name="entregas-calcular-frete"),
    # Bootstrap Unificado do Sistema & Server-Driven UI (100% Controlo Remoto)
    path("api/v1/system/bootstrap/", system_bootstrap_api_view, name="system-bootstrap"),
    path("api/system/bootstrap/", system_bootstrap_api_view, name="system-bootstrap-alias"),
    # Endpoints de Administração e Dashboard Operacional de KPIs (Secção 10 e Secção 8.1)
    path("api/v1/admin/", include("apps.orders.admin_urls", namespace="admin-portal")),
    # Endpoints de Suporte, Mediação de Disputas e Incidentes (RN-106, RN-138 a RN-142)
    path("api/v1/support/", include("apps.support.urls", namespace="support")),
    # Endpoints de Gestão de Tokens JWT (SimpleJWT)
    path("api/v1/auth/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/v1/auth/token/refresh/", RoleAwareTokenRefreshView.as_view(), name="token_refresh"),
    path("api/v1/auth/token/verify/", TokenVerifyView.as_view(), name="token_verify"),
    # Aplicação 100% Web Ango_Ifood (Cliente, Parceiro, Estafeta, Operações e PWA)
    path("", include("apps.web_portal.urls")),
]

# Rota para servir ficheiros de mídia e estáticos como fallback resiliente (WhiteNoise + Daphne)
from django.urls import re_path
from django.views.static import serve
from apps.catalog.views import MediaStreamView

urlpatterns += [
    re_path(r"^static/(?P<path>.*)$", serve, {"document_root": settings.STATIC_ROOT}),
    re_path(r"^media/(?P<path>.*)$", MediaStreamView.as_view(), name="media-stream"),
]
