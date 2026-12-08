"""
Rotas da Aplicação 100% Web (`apps/web_portal/urls.py`).
"""
from django.urls import path

from apps.web_portal import ops_api_views, views

app_name = "web_portal"

urlpatterns = [
    # PWA & Sistema
    path("manifest.json", views.manifest_view, name="pwa-manifest"),
    path("sw.js", views.service_worker_view, name="pwa-sw"),
    path("manutencao/", views.maintenance_view, name="maintenance"),
    path("api/v1/web-session/sync/", views.WebSessionSyncView.as_view(), name="web-session-sync"),
    path("api/v1/web-session/logout/", views.web_session_logout_view, name="web-session-logout"),

    # Autenticação & Papéis
    path("entrar/", views.auth_login_view, name="auth-login"),
    path("registar/", views.auth_register_view, name="auth-register"),
    path("redefinir-senha/", views.auth_reset_password_link_view, name="auth-reset-password-link"),
    path("escolher-papel/", views.auth_role_select_view, name="auth-role-select"),

    # Portal do Cliente
    path("", views.customer_home_view, name="customer-home"),
    path("moradas/", views.customer_addresses_view, name="customer-addresses"),
    path("loja/<uuid:store_id>/", views.customer_store_detail_view, name="customer-store-detail"),
    path("carrinho/", views.customer_cart_view, name="customer-cart"),
    path("checkout/", views.customer_checkout_view, name="customer-checkout"),
    path("pedidos/", views.customer_orders_view, name="customer-orders"),
    path("pedidos/<uuid:order_id>/rastrear/", views.customer_tracking_view, name="customer-tracking"),
    path("perfil/", views.customer_profile_view, name="customer-profile"),
    path("ajuda/", views.customer_help_view, name="customer-help"),

    # Portal do Parceiro
    path("parceiro/", views.partner_root_redirect, name="partner-root"),
    path("parceiro/onboarding/", views.partner_onboarding_view, name="partner-onboarding"),
    path("parceiro/terminal/", views.partner_terminal_view, name="partner-terminal"),
    path("parceiro/cardapio/", views.partner_menu_view, name="partner-menu"),
    path("parceiro/vitrine/", views.partner_storefront_cms_view, name="partner-cms"),
    path("parceiro/horarios/", views.partner_hours_view, name="partner-hours"),
    path("parceiro/perfil/", views.partner_profile_view, name="partner-profile"),

    # Portal do Estafeta
    path("estafeta/", views.courier_root_redirect, name="courier-root"),
    path("estafeta/onboarding/", views.courier_onboarding_view, name="courier-onboarding"),
    path("estafeta/radar/", views.courier_radar_view, name="courier-radar"),
    path("estafeta/entregas/", views.courier_active_deliveries_view, name="courier-deliveries"),
    path("estafeta/carteira/", views.courier_wallet_view, name="courier-wallet"),
    path("estafeta/perfil/", views.courier_profile_view, name="courier-profile"),

    # Centro de Operações & Backoffice Web
    path("operacoes/", views.ops_root_redirect, name="ops-root"),
    path("operacoes/kpis/", views.ops_kpis_view, name="ops-kpis"),
    path("operacoes/risco/", views.ops_risk_view, name="ops-risk"),
    path("operacoes/suporte/", views.ops_support_view, name="ops-support"),

    # APIs REST reais de Operações (Risco, Blacklist, Reatribuição e Consola de Suporte)
    path("api/v1/ops/risk/overview/", ops_api_views.OpsRiskOverviewView.as_view(), name="ops-risk-overview"),
    path("api/v1/ops/risk/suspend-account/", ops_api_views.OpsRiskSuspendAccountView.as_view(), name="ops-risk-suspend"),
    path("api/v1/ops/risk/blacklist/", ops_api_views.OpsRiskBlacklistView.as_view(), name="ops-risk-blacklist"),
    path("api/v1/ops/risk/force-reassign/", ops_api_views.OpsRiskForceReassignView.as_view(), name="ops-risk-reassign"),
    path("api/v1/ops/support/tickets/", ops_api_views.OpsSupportTicketsView.as_view(), name="ops-support-tickets"),
    path("api/v1/ops/support/tickets/<uuid:pk>/resolve/", ops_api_views.OpsSupportResolveTicketView.as_view(), name="ops-support-resolve"),
]
