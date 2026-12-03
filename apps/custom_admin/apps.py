"""
Configuração da app `apps.custom_admin` com descoberta ativa anti-órfãos.
Substitui integralmente `core.apps` no controlo administrativo de modelos.
"""
from __future__ import annotations

import logging
from django.apps import AppConfig

logger = logging.getLogger(__name__)


class CustomAdminConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.custom_admin"
    verbose_name = "Painel Admin Personalizado"

    def ready(self) -> None:
        try:
            from apps.custom_admin.registry import bootstrap_registry

            bootstrap_registry()
        except Exception as exc:
            logger.error("[CUSTOM ADMIN] Erro ao inicializar registo de modelos: %s", exc)
