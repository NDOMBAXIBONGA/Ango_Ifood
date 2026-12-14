"""
Rotas principais (URLconf) do projeto, incluindo endpoints JWT e Health Check.
"""
from django.conf import settings
from django.urls import include, path
from apps.accounts.views import (
    RoleAwareTokenRefreshView,
    ThrottledTokenObtainPairView,
    ThrottledTokenVerifyView,
)
from apps.catalog.urls import partner_router as partner_catalog_router
from apps.logistics.views import CalcularFreteView
from apps.support.bootstrap_views import system_bootstrap_api_view
from core.health_views import health_check
from core.storage_views import R2PresignedUploadView


urlpatterns = [
    # Endpoints de Saúde / Readiness & Liveness (Render / Docker / Monitores)
    path("health/", health_check, name="health"),
    path("api/v1/health/", health_check, name="health-check"),
    path("healthz/", health_check, name="healthz"),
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
    # Upload direto via Presigned URL (Cloudflare R2)
    path("api/v1/storage/presigned-url/", R2PresignedUploadView.as_view(), name="r2-presigned-url"),
    path("api/v1/system/bootstrap/", system_bootstrap_api_view, name="system-bootstrap"),
    path("api/system/bootstrap/", system_bootstrap_api_view, name="system-bootstrap-alias"),
    # Endpoints de Administração e Dashboard Operacional de KPIs (Secção 10 e Secção 8.1)
    path("api/v1/admin/", include("apps.orders.admin_urls", namespace="admin-portal")),
    # Endpoints de Suporte, Mediação de Disputas e Incidentes (RN-106, RN-138 a RN-142)
    path("api/v1/support/", include("apps.support.urls", namespace="support")),
    # Endpoints de Gestão de Tokens JWT (SimpleJWT)
    path("api/v1/auth/token/", ThrottledTokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/v1/auth/token/refresh/", RoleAwareTokenRefreshView.as_view(), name="token_refresh"),
    path("api/v1/auth/token/verify/", ThrottledTokenVerifyView.as_view(), name="token_verify"),
    # Painel Administrativo Personalizado (Staff & Superuser exclusivo)
    path("", include("apps.custom_admin.urls")),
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

handler404 = "core.exception_handler.custom_404_handler"
handler500 = "core.exception_handler.custom_500_handler"
