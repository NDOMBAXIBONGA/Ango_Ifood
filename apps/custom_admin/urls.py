"""
Rotas URL do Painel Admin Personalizado (`/painel-admin/` e `/api/v1/painel-admin/`).
"""
from django.urls import path

from apps.custom_admin import api_views, views

app_name = "custom_admin"

urlpatterns = [
    # Interface HTML do Painel Admin Personalizado (exclusivo Staff & Superuser)
    path("painel-admin/", views.admin_dashboard_view, name="dashboard"),
    path("painel-admin/verificacao/", views.kyc_verification_queue_view, name="kyc-queue"),
    path("painel-admin/verificacao/toggle/", views.kyc_verification_toggle_view, name="kyc-toggle"),
    path("painel-admin/verificacao/<str:entity_type>/<uuid:pk>/decidir/", views.kyc_verification_decide_view, name="kyc-decide"),
    path("painel-admin/configuracao/", views.system_config_shortcut_view, name="system-config"),
    path("painel-admin/auditoria/", views.audit_logs_view, name="audit-logs"),
    path("painel-admin/tema/", views.theme_studio_view, name="theme-studio"),
    path("painel-admin/tema/dynamic.css", views.theme_dynamic_css_view, name="theme-css"),
    path("painel-admin/tema/guardar/", views.theme_save_view, name="theme-save"),
    path("painel-admin/tema/preset/<str:theme_name>/", views.theme_preset_view, name="theme-preset"),

    # Gestão Dinâmica Universal de Modelos & Utilizadores
    path("painel-admin/m/accounts/customuser/<str:pk>/password/", views.user_password_change_view, name="user-password"),
    path("painel-admin/m/<str:app_label>/<str:model_name>/", views.model_list_view, name="model-list"),
    path("painel-admin/m/<str:app_label>/<str:model_name>/novo/", views.model_create_view, name="model-create"),
    path("painel-admin/m/<str:app_label>/<str:model_name>/<str:pk>/", views.model_detail_edit_view, name="model-edit"),
    path("painel-admin/m/<str:app_label>/<str:model_name>/<str:pk>/eliminar/", views.model_delete_view, name="model-delete"),

    # APIs JSON & Exportação CSV do Painel Admin Personalizado
    path("api/v1/painel-admin/search-fk/<str:app_label>/<str:model_name>/", api_views.search_fk_api_view, name="api-search-fk"),
    path("api/v1/painel-admin/inline-update/<str:app_label>/<str:model_name>/<str:pk>/", api_views.inline_quick_update_api_view, name="api-inline-update"),
    path("api/v1/painel-admin/parametros/rollback/<str:history_pk>/", api_views.parametro_rollback_api_view, name="api-param-rollback"),
    path("api/v1/painel-admin/export/<str:app_label>/<str:model_name>/", api_views.export_csv_api_view, name="api-export-csv"),
]
