# Diretrizes Permanentes de Governança e Controlo Administrativo (Ango_Ifood Delivery)

> **Documento Normativo e de Cumprimento Obrigatório para Todos os Desenvolvedores, Engenheiros e Agentes de IA que operam neste repositório.**

O painel administrativo oficial da plataforma é o **Painel Admin Personalizado (`/painel-admin/`)**, construído em `apps/custom_admin/` exclusivamente para contas `is_staff` e `is_superuser` com proteção automática de inatividade (5 minutos).

## As Três Regras de Ouro da Governança

### 1. Todo o Modelo Deve Pertencer ao Painel Admin Personalizado (`apps.custom_admin.registry`)
- Nenhuma tabela de `LOCAL_APPS` pode ficar órfã fora do painel administrativo.
- Todo novo modelo deve ser configurado em `apps/custom_admin/registry.py` (`ModelConfig`), definindo `protected_from_deletion`, `immutable`, `enable_soft_delete`, `list_display`, `search_fields`, `fieldsets` e `inlines`.
- **Auditoria Ativa:** `apps.custom_admin.apps.CustomAdminConfig.ready()` executa `discover_and_audit_models()`, incorporando automaticamente qualquer novo modelo não registado explicitamente.

### 2. Zero Parâmetros "Hardcoded" (`SystemConfiguration` & `support.Parametro`)
- É proibido fixar taxas, comissões, limites de frete ou feature flags no código-fonte.
- Use `SystemConfiguration.get_settings()` (Singleton editável em `/painel-admin/configuracao/`) e `support.Parametro` (com versionamento histórico automático e rollback em 1 clique).

### 3. Toda Ação Crítica Deve Ser Auditável, Protegida e Reversível (`core.AdminAuditLog`)
- Tabelas fiscais e críticas (`Pedido`, `Entrega`, `EventoPedido`, `LivroRazaoLedger`, `RegistoAlertaFraude`, `ListaBloqueioImutavel`, `AdminAuditLog`) possuem `protected_from_deletion=True` e/ou `immutable=True`.
- Toda mutação, exportação CSV (`;` UTF-8 BOM), alteração de palavra-passe, ação em massa, rollback ou alteração de tema grava um registo imutável em `core.AdminAuditLog` com ator, endereço IP real, diff JSON e timestamp.
