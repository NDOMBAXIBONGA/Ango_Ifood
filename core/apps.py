"""
Configuração da Aplicação Core com Governança Central.
A auditoria anti-órfãos de modelos é executada por `apps.custom_admin.apps.CustomAdminConfig`.
"""
from __future__ import annotations

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "Governança e Controlo Central"
