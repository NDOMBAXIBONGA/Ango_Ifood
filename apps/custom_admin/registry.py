"""
Registo Declarativo Centralizado de Modelos do Painel Admin Personalizado.
Substitui django.contrib.admin.site._registry e core/admin_audit.py com paridade a 100%
para todos os 32 modelos existentes + core.AdminAuditLog + descoberta automática anti-órfãos.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from django.apps import apps
from django.db import models

logger = logging.getLogger(__name__)

# Mesmas apps governadas pela Regra de Ouro #1
GOVERNED_LOCAL_APPS = {
    "core",
    "accounts",
    "catalog",
    "orders",
    "logistics",
    "finance",
    "promotions",
    "support",
}


@dataclass
class InlineConfig:
    """Configuração de tabela inline associada a um modelo pai."""

    model_label: str  # ex: "catalog.horariofuncionamento"
    fk_name: str
    title: str
    fields: list[str]
    readonly_fields: list[str] = field(default_factory=list)
    can_add: bool = True
    can_delete: bool = True
    ordering: list[str] = field(default_factory=list)
    is_history_rollback: bool = False


@dataclass
class ActionConfig:
    """Configuração de ação em massa disponível na tabela de registos."""

    name: str
    label: str
    tone: str = "neutral"  # neutral | primary | success | warning | danger
    confirm_message: str = ""
    handler: Callable[..., tuple[int, str, str]] | None = None


@dataclass
class ModelConfig:
    """Configuração completa de apresentação, segurança e governança de um modelo."""

    app_label: str
    model_name: str
    section: str
    title: str
    icon: str = "table"
    list_display: list[str] = field(default_factory=list)
    list_filter: list[str] = field(default_factory=list)
    search_fields: list[str] = field(default_factory=list)
    readonly_fields: list[str] = field(default_factory=list)
    exclude_fields: list[str] = field(default_factory=list)
    ordering: list[str] = field(default_factory=list)
    fieldsets: list[tuple[str, list[str], str]] = field(default_factory=list)
    inlines: list[InlineConfig] = field(default_factory=list)
    actions: list[ActionConfig] = field(default_factory=list)
    list_editable: list[str] = field(default_factory=list)
    badge_fields: dict[str, dict[str, str]] = field(default_factory=dict)
    protected_from_deletion: bool = False
    enable_soft_delete: bool = True
    immutable: bool = False
    is_singleton: bool = False
    can_add: bool = True
    per_page: int = 30
    is_auto_discovered: bool = False
    description: str = ""

    @property
    def key(self) -> str:
        return f"{self.app_label}.{self.model_name}"

    def get_model(self) -> type[models.Model]:
        return apps.get_model(self.app_label, self.model_name)


SECTION_ORDER = [
    ("Operações & Pedidos", "shopping_bag"),
    ("Logística & Estafetas", "local_shipping"),
    ("Catálogo & Restaurantes", "storefront"),
    ("Finanças & Marketing", "account_balance"),
    ("Utilizadores, RBAC & Segurança", "shield_person"),
    ("Governança & Sistema", "settings"),
    ("Outros Modelos (Auto-Descobertos)", "extension"),
]


class CustomAdminRegistry:
    """Registo centralizado em memória dos modelos geridos pelo Painel Admin Personalizado."""

    def __init__(self) -> None:
        self._configs: dict[str, ModelConfig] = {}
        self._bootstrapped = False

    def clear(self) -> None:
        self._configs.clear()
        self._bootstrapped = False

    def register(self, cfg: ModelConfig) -> None:
        key = f"{cfg.app_label.lower()}.{cfg.model_name.lower()}"
        cfg.app_label = cfg.app_label.lower()
        cfg.model_name = cfg.model_name.lower()
        self._configs[key] = cfg

    def get(self, app_label: str, model_name: str) -> ModelConfig | None:
        if not self._bootstrapped:
            bootstrap_registry()
        return self._configs.get(f"{app_label.lower()}.{model_name.lower()}")

    def all(self) -> list[ModelConfig]:
        if not self._bootstrapped:
            bootstrap_registry()
        return list(self._configs.values())

    def grouped_navigation(self) -> list[dict[str, Any]]:
        """Retorna secções ordenadas com os seus respetivos modelos para a sidebar."""
        if not self._bootstrapped:
            bootstrap_registry()
        buckets: dict[str, list[ModelConfig]] = {name: [] for name, _ in SECTION_ORDER}
        for cfg in self._configs.values():
            sec = cfg.section if cfg.section in buckets else "Outros Modelos (Auto-Descobertos)"
            buckets[sec].append(cfg)

        nav = []
        for sec_name, sec_icon in SECTION_ORDER:
            items = buckets.get(sec_name) or []
            if items:
                nav.append({"title": sec_name, "icon": sec_icon, "items": items})
        return nav


admin_registry = CustomAdminRegistry()


def _register_explicit_models() -> None:
    """Regista todos os 32 modelos do sistema anterior + core.AdminAuditLog."""

    # ==========================================================================
    # 1. OPERAÇÕES & PEDIDOS
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="pedido",
            section="Operações & Pedidos",
            title="Pedidos (OMS)",
            icon="shopping_bag",
            protected_from_deletion=True,
            list_display=[
                "id",
                "cliente",
                "loja",
                "estado",
                "total_cobrado",
                "metodo_pagamento",
                "data_criacao",
            ],
            list_filter=["estado", "metodo_pagamento", "loja", "data_criacao"],
            search_fields=["id", "cliente__nome", "cliente__telemovel", "cliente__email", "loja__nome"],
            readonly_fields=["id", "data_criacao", "data_atualizacao"],
            ordering=["-data_criacao"],
            badge_fields={
                "estado": {
                    "CRIADO": "neutral",
                    "PAGAMENTO": "info",
                    "AGUARDA_PARCEIRO": "info",
                    "ACEITE": "primary",
                    "EM_PREPARACAO": "warning",
                    "PRONTO": "purple",
                    "RECOLHIDO": "purple",
                    "EM_TRANSITO": "primary",
                    "ENTREGUE": "success",
                    "CONCLUIDO": "success",
                    "REJEITADO": "danger",
                    "CANCELADO": "danger",
                    "FALHA_ENTREGA": "danger",
                    "REEMBOLSADO": "warning",
                },
                "metodo_pagamento": {
                    "CARTAO": "primary",
                    "CARTEIRA_DIGITAL": "info",
                    "REFERENCIA_TRANSFERENCIA": "neutral",
                    "CARTEIRA_INTERNA": "purple",
                    "NUMERARIO": "warning",
                },
            },
            fieldsets=[
                ("Identificação do Pedido", ["id", "cliente", "loja", "estado", "metodo_pagamento"], ""),
                (
                    "Discriminação Financeira (Centavos / AOA)",
                    [
                        "subtotal",
                        "taxa_entrega",
                        "taxa_servico",
                        "taxa_pequeno_pedido",
                        "gorjeta_estafeta",
                        "descontos",
                        "total_cobrado",
                    ],
                    "",
                ),
                ("Prazos e Auditoria", ["cotacao_expira_em", "data_criacao", "data_atualizacao"], ""),
            ],
            inlines=[
                InlineConfig(
                    model_label="orders.linhapedido",
                    fk_name="pedido",
                    title="Linhas do Pedido",
                    fields=["item", "quantidade", "preco_unitario_historico", "preco_unitario_no_momento", "notas"],
                    readonly_fields=["preco_unitario_historico"],
                )
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="linhapedido",
            section="Operações & Pedidos",
            title="Linhas de Pedido",
            icon="receipt_long",
            list_display=["pedido", "item", "quantidade", "preco_unitario_historico", "preco_unitario_no_momento"],
            list_filter=["pedido__estado", "pedido__loja"],
            search_fields=["pedido__id", "item__nome"],
            readonly_fields=["preco_unitario_historico"],
            inlines=[
                InlineConfig(
                    model_label="orders.linhapedidoopcaoselecionada",
                    fk_name="linha_pedido",
                    title="Opções Selecionadas",
                    fields=["opcao", "preco_adicional_historico", "preco_no_momento"],
                    readonly_fields=["preco_adicional_historico"],
                )
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="linhapedidoopcaoselecionada",
            section="Operações & Pedidos",
            title="Opções de Linhas de Pedido",
            icon="checklist",
            list_display=["linha_pedido", "opcao", "preco_adicional_historico", "preco_no_momento"],
            search_fields=["opcao__nome", "linha_pedido__pedido__id"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="support",
            model_name="ticketdisputa",
            section="Operações & Pedidos",
            title="Tickets & Disputas",
            icon="support_agent",
            list_display=["id", "pedido", "tipo_incidente", "prioridade", "estado", "decisao", "data_criacao"],
            list_filter=["estado", "prioridade", "tipo_incidente", "decisao", "data_criacao"],
            search_fields=["id", "pedido__id", "pedido__cliente__nome", "pedido__cliente__telemovel", "motivo"],
            readonly_fields=["id", "data_criacao", "data_atualizacao"],
            ordering=["-data_criacao"],
            badge_fields={
                "prioridade": {"ALTA": "danger", "MEDIA": "warning", "BAIXA": "info"},
                "estado": {"ABERTO": "warning", "EM_ANALISE": "info", "RESOLVIDO": "success", "REJEITADO": "neutral"},
            },
        )
    )

    # ==========================================================================
    # 2. LOGÍSTICA & ESTAFETAS
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="logistics",
            model_name="estafeta",
            section="Logística & Estafetas",
            title="Estafetas",
            icon="two_wheeler",
            list_display=[
                "utilizador",
                "tipo_veiculo",
                "carta_conducao",
                "status_onboarding",
                "is_online",
                "score_reputacao",
                "saldo_carteira",
            ],
            list_filter=["status_onboarding", "is_online", "tipo_veiculo"],
            search_fields=["utilizador__nome", "utilizador__telemovel", "utilizador__email", "carta_conducao"],
            ordering=["-score_reputacao", "utilizador__nome"],
            badge_fields={
                "status_onboarding": {
                    "PENDENTE": "warning",
                    "APROVADO": "success",
                    "REJEITADO": "danger",
                    "BLOQUEADO": "danger",
                }
            },
            fieldsets=[
                (
                    "Identificação e Veículo",
                    [
                        "utilizador",
                        "tipo_veiculo",
                        "marca_modelo_veiculo",
                        "matricula_veiculo",
                        "carta_conducao",
                        "carta_conducao_url",
                        "documentos_veiculo_url",
                        "navegador_padrao",
                    ],
                    "",
                ),
                ("Dados Bancários e Fiscais (Repasses)", ["nif", "banco_nome", "numero_conta", "iban"], ""),
                (
                    "Operação, GPS e Desempenho",
                    ["status_onboarding", "is_online", "ultima_geolocalizacao", "score_reputacao", "saldo_carteira"],
                    "Para localização GPS, utilize 'lat, lng' (ex.: -8.838333, 13.234444).",
                ),
            ],
            actions=[
                ActionConfig(
                    name="aprovar_onboarding",
                    label="Aprovar Onboarding Selecionados",
                    tone="success",
                ),
                ActionConfig(
                    name="bloquear_estafeta",
                    label="Bloquear Estafetas Selecionados",
                    tone="danger",
                    confirm_message="Confirma o bloqueio e desligamento imediato dos estafetas selecionados?",
                ),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="logistics",
            model_name="entrega",
            section="Logística & Estafetas",
            title="Entregas & Despacho",
            icon="local_shipping",
            protected_from_deletion=True,
            list_display=[
                "id",
                "pedido",
                "estafeta",
                "estado_logistico",
                "pin_entrega",
                "distancia_metros",
                "eta_estimada",
            ],
            list_filter=["estado_logistico", "eta_estimada"],
            search_fields=["id", "pedido__id", "estafeta__utilizador__nome", "estafeta__utilizador__telemovel", "pin_entrega"],
            readonly_fields=["id", "eta_estimada"],
            ordering=["-eta_estimada"],
            badge_fields={
                "estado_logistico": {
                    "PENDENTE_ATRIBUICAO": "neutral",
                    "ATRIBUIDO": "info",
                    "A_CAMINHO_RECOLHA": "warning",
                    "RECOLHIDO": "purple",
                    "A_CAMINHO_ENTREGA": "primary",
                    "ENTREGUE": "success",
                    "FALHADA": "danger",
                }
            },
            actions=[
                ActionConfig(
                    name="marcar_entregue_manual",
                    label="Forçar Conclusão de Entrega (Auditado)",
                    tone="primary",
                    confirm_message="Tem a certeza que pretende marcar manualmente as entregas selecionadas como ENTREGUE?",
                ),
            ],
        )
    )

    # ==========================================================================
    # 3. CATÁLOGO & RESTAURANTES
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="parceiroloja",
            section="Catálogo & Restaurantes",
            title="Restaurantes Parceiros",
            icon="storefront",
            list_display=[
                "nome",
                "nif",
                "contacto",
                "estado",
                "raio_entrega_km",
                "comissao_percentagem",
                "score_reputacao",
                "is_patrocinado",
                "is_entrega_gratis",
            ],
            list_filter=["estado", "is_patrocinado", "is_entrega_gratis"],
            search_fields=["nome", "nif", "contacto", "morada_texto"],
            ordering=["nome"],
            badge_fields={
                "estado": {
                    "PENDENTE": "warning",
                    "ATIVO": "success",
                    "SUSPENSO": "danger",
                    "INATIVO": "neutral",
                }
            },
            fieldsets=[
                ("Informações Gerais", ["nome", "nif", "proprietario", "estado", "contacto", "morada_texto"], ""),
                ("Licenças e Fiscal", ["alvara", "licenca_sanitaria", "dados_bancarios"], ""),
                (
                    "Logística e Cobertura Geográfica",
                    ["geolocalizacao", "raio_entrega_km", "poligono_cobertura", "is_entrega_gratis"],
                    "Ponto geográfico aceita 'lat, lng' ou WKT/GeoJSON.",
                ),
                ("Métricas e Reputação", ["comissao_percentagem", "score_reputacao", "is_patrocinado"], ""),
            ],
            inlines=[
                InlineConfig(
                    model_label="catalog.horariofuncionamento",
                    fk_name="loja",
                    title="Horários de Funcionamento",
                    fields=["dia_semana", "hora_abertura", "hora_fecho", "is_pausa_temporaria"],
                    ordering=["dia_semana"],
                ),
                InlineConfig(
                    model_label="catalog.midialoja",
                    fk_name="loja",
                    title="Galeria & Mídias da Loja",
                    fields=["tipo", "nome_arquivo", "url", "legenda"],
                ),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="categoriaitem",
            section="Catálogo & Restaurantes",
            title="Categorias de Itens",
            icon="category",
            list_display=["nome", "loja", "ordem_exibicao"],
            list_filter=["loja"],
            search_fields=["nome", "loja__nome"],
            ordering=["loja", "ordem_exibicao", "nome"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="itemmenu",
            section="Catálogo & Restaurantes",
            title="Cardápio & Artigos",
            icon="restaurant_menu",
            list_display=["nome", "loja", "categoria", "preco", "is_disponivel", "is_destaque"],
            list_filter=["is_disponivel", "is_destaque", "loja", "categoria"],
            search_fields=["nome", "descricao", "loja__nome"],
            ordering=["loja", "categoria", "nome"],
            fieldsets=[
                (
                    "Identificação do Produto",
                    ["loja", "categoria", "nome", "descricao", "preco", "imagem_url", "alergenos"],
                    "",
                ),
                ("Disponibilidade e Destaque", ["is_disponivel", "is_destaque"], ""),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="grupoopcao",
            section="Catálogo & Restaurantes",
            title="Grupos de Opções",
            icon="tune",
            list_display=["nome", "item", "minimo_escolhas", "maximo_escolhas", "is_obrigatorio"],
            list_filter=["is_obrigatorio", "item__loja"],
            search_fields=["nome", "item__nome", "item__loja__nome"],
            inlines=[
                InlineConfig(
                    model_label="catalog.opcaoitem",
                    fk_name="grupo",
                    title="Opções do Grupo",
                    fields=["nome", "preco_adicional", "is_disponivel"],
                )
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="opcaoitem",
            section="Catálogo & Restaurantes",
            title="Opções de Itens",
            icon="add_circle",
            list_display=["nome", "grupo", "preco_adicional", "is_disponivel"],
            list_filter=["is_disponivel", "grupo__item__loja"],
            search_fields=["nome", "grupo__nome"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="horariofuncionamento",
            section="Catálogo & Restaurantes",
            title="Horários de Funcionamento",
            icon="schedule",
            list_display=["loja", "dia_semana", "hora_abertura", "hora_fecho", "is_pausa_temporaria"],
            list_filter=["dia_semana", "is_pausa_temporaria", "loja"],
            ordering=["loja", "dia_semana"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="catalog",
            model_name="midialoja",
            section="Catálogo & Restaurantes",
            title="Galeria / Vitrine",
            icon="photo_library",
            list_display=["loja", "tipo", "nome_arquivo", "url", "criado_em"],
            list_filter=["tipo", "loja", "criado_em"],
            search_fields=["loja__nome", "nome_arquivo", "legenda"],
            ordering=["loja", "-criado_em"],
        )
    )

    # ==========================================================================
    # 4. FINANÇAS & MARKETING
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="finance",
            model_name="livrorazaoledger",
            section="Finanças & Marketing",
            title="Livro-Razão (Ledger)",
            icon="account_balance",
            protected_from_deletion=True,
            enable_soft_delete=False,
            immutable=True,
            can_add=False,
            list_display=["timestamp", "referencia_pedido", "conta_origem", "conta_destino", "debito", "credito"],
            list_filter=["conta_origem", "conta_destino", "timestamp"],
            search_fields=["referencia_pedido__id", "conta_origem", "conta_destino"],
            readonly_fields=["id", "referencia_pedido", "conta_origem", "conta_destino", "debito", "credito", "timestamp"],
            ordering=["-timestamp"],
            description="Registos financeiros invioláveis (100% Read-Only para conformidade contábil).",
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="finance",
            model_name="eventopedido",
            section="Finanças & Marketing",
            title="Eventos de Liquidação",
            icon="payments",
            protected_from_deletion=True,
            enable_soft_delete=False,
            immutable=True,
            can_add=False,
            list_display=["timestamp", "tipo_evento", "autor", "pedido"],
            list_filter=["tipo_evento", "timestamp"],
            search_fields=["pedido__id", "autor", "tipo_evento"],
            readonly_fields=["id", "pedido", "tipo_evento", "autor", "timestamp", "dados_adicionais"],
            ordering=["-timestamp"],
            description="Histórico financeiro imutável de eventos de liquidação.",
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="promotions",
            model_name="cupaodesconto",
            section="Finanças & Marketing",
            title="Cupões de Desconto",
            icon="confirmation_number",
            list_display=[
                "codigo",
                "tipo_desconto",
                "valor",
                "financiador",
                "montante_minimo_pedido",
                "limite_global_uso",
                "validade_inicio",
                "validade_fim",
            ],
            list_filter=["tipo_desconto", "financiador", "validade_inicio", "validade_fim"],
            search_fields=["codigo"],
            ordering=["-validade_inicio", "codigo"],
            badge_fields={
                "tipo_desconto": {"PERCENTAGEM": "primary", "FIXO": "success", "VALOR_FIXO": "success", "ENTREGA_GRATIS": "info"},
                "financiador": {"PLATAFORMA": "purple", "PARCEIRO": "warning", "MISTO": "neutral"},
            },
        )
    )

    # ==========================================================================
    # 5. UTILIZADORES, RBAC & SEGURANÇA
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="accounts",
            model_name="customuser",
            section="Utilizadores, RBAC & Segurança",
            title="Contas de Utilizadores",
            icon="group",
            enable_soft_delete=True,
            list_display=["telemovel", "nome", "email", "tipo_utilizador", "estado", "is_staff", "is_active", "data_criacao"],
            list_filter=["tipo_utilizador", "estado", "is_staff", "is_superuser", "is_active", "data_criacao"],
            search_fields=["telemovel", "nome", "email"],
            readonly_fields=["data_criacao", "last_login"],
            exclude_fields=["password", "first_name", "last_name", "date_joined", "username"],
            ordering=["-data_criacao"],
            badge_fields={
                "tipo_utilizador": {"CLIENTE": "info", "PARCEIRO": "primary", "ESTAFETA": "warning", "ADMIN": "purple"},
                "estado": {"ATIVO": "success", "SUSPENSO": "warning", "PENDENTE": "neutral"},
            },
            fieldsets=[
                ("Identificação e Papel", ["telemovel", "email", "nome", "tipo_utilizador", "estado"], ""),
                ("Dados Pessoais", ["data_nascimento"], ""),
                ("Permissões, Grupos e Acesso", ["is_active", "is_staff", "is_superuser", "groups", "user_permissions"], ""),
                ("Auditoria", ["last_login", "data_criacao"], ""),
            ],
            actions=[
                ActionConfig(name="ativar_contas", label="Ativar Contas Selecionadas", tone="success"),
                ActionConfig(name="suspender_contas", label="Suspender Contas Selecionadas", tone="warning"),
                ActionConfig(
                    name="bloquear_contas",
                    label="Bloquear Contas (Revogar Staff & Desativar)",
                    tone="danger",
                    confirm_message="Esta ação desativa as contas selecionadas e revoga eventuais privilégios Staff. Continuar?",
                ),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="auth",
            model_name="group",
            section="Utilizadores, RBAC & Segurança",
            title="Grupos & Permissões RBAC",
            icon="admin_panel_settings",
            enable_soft_delete=False,
            list_display=["id", "name"],
            search_fields=["name"],
            ordering=["name"],
            fieldsets=[
                ("Identificação do Grupo", ["name"], ""),
                ("Permissões Atribuídas", ["permissions"], "Selecione as permissões concedidas aos membros deste grupo."),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="accounts",
            model_name="morada",
            section="Utilizadores, RBAC & Segurança",
            title="Moradas de Entrega",
            icon="location_on",
            list_display=["id", "utilizador", "texto_endereco", "referencia", "andar_porta"],
            list_filter=["utilizador"],
            search_fields=["texto_endereco", "referencia", "andar_porta", "utilizador__nome", "utilizador__telemovel", "utilizador__email"],
            ordering=["utilizador"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="accounts",
            model_name="perfilconsentimento",
            section="Utilizadores, RBAC & Segurança",
            title="Perfis de Consentimento (RGPD)",
            icon="verified_user",
            protected_from_deletion=True,
            list_display=["utilizador", "termos_utilizacao", "politica_privacidade", "marketing", "localizacao_segundo_plano", "timestamp"],
            list_filter=["termos_utilizacao", "politica_privacidade", "marketing", "localizacao_segundo_plano"],
            search_fields=["utilizador__nome", "utilizador__telemovel", "utilizador__email"],
            readonly_fields=["timestamp"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="accounts",
            model_name="registootp",
            section="Utilizadores, RBAC & Segurança",
            title="Auditoria OTP (SMS)",
            icon="pin",
            protected_from_deletion=True,
            list_display=["telemovel", "codigo_otp", "tentativas_restantes", "expira_em", "bloqueado_ate", "contagem_envios_hora"],
            list_filter=["expira_em", "bloqueado_ate"],
            search_fields=["telemovel"],
            readonly_fields=["expira_em"],
            ordering=["-expira_em"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="accounts",
            model_name="registootpemail",
            section="Utilizadores, RBAC & Segurança",
            title="Auditoria OTP (E-mail)",
            icon="mark_email_read",
            protected_from_deletion=True,
            list_display=["email", "tentativas_restantes", "is_verificado", "ip_origem", "expira_em", "criado_em"],
            list_filter=["is_verificado", "expira_em", "criado_em"],
            search_fields=["email", "ip_origem"],
            readonly_fields=["criado_em", "atualizado_em"],
            ordering=["-criado_em"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="registoalertafraude",
            section="Utilizadores, RBAC & Segurança",
            title="Alertas Antifraude",
            icon="security",
            protected_from_deletion=True,
            list_display=["tipo_fraude", "severidade", "score_atribuido", "pedido", "utilizador", "estafeta", "data_criacao"],
            list_filter=["severidade", "tipo_fraude", "data_criacao"],
            search_fields=["tipo_fraude", "acao_tomada", "utilizador__nome", "estafeta__utilizador__nome"],
            readonly_fields=["data_criacao"],
            ordering=["-data_criacao"],
            badge_fields={"severidade": {"CRITICA": "danger", "ALTA": "danger", "MEDIA": "warning", "BAIXA": "info"}},
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="listabloqueioimutavel",
            section="Utilizadores, RBAC & Segurança",
            title="Lista de Bloqueio (Blacklist)",
            icon="block",
            protected_from_deletion=True,
            list_display=["tipo_identificador", "valor_identificador", "motivo", "score_risco", "bloqueado_por", "is_ativo", "data_bloqueio"],
            list_filter=["tipo_identificador", "is_ativo", "data_bloqueio"],
            search_fields=["valor_identificador", "motivo", "bloqueado_por"],
            readonly_fields=["data_bloqueio"],
            ordering=["-data_bloqueio"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="dispositivoutilizador",
            section="Utilizadores, RBAC & Segurança",
            title="Dispositivos Registados",
            icon="devices",
            list_display=["device_id", "utilizador", "ip_origem", "data_primeiro_acesso", "data_ultimo_acesso"],
            list_filter=["data_primeiro_acesso"],
            search_fields=["device_id", "utilizador__nome", "utilizador__telemovel", "ip_origem"],
            readonly_fields=["data_primeiro_acesso", "data_ultimo_acesso"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="orders",
            model_name="impressaodigitalcartao",
            section="Utilizadores, RBAC & Segurança",
            title="Impressões de Cartão",
            icon="credit_card",
            list_display=["card_fingerprint", "utilizador", "ultimos_quatro", "bandeira", "data_associacao"],
            list_filter=["bandeira", "data_associacao"],
            search_fields=["card_fingerprint", "utilizador__nome", "utilizador__telemovel", "ultimos_quatro"],
            readonly_fields=["data_associacao"],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="token_blacklist",
            model_name="outstandingtoken",
            section="Utilizadores, RBAC & Segurança",
            title="Tokens JWT Emitidos",
            icon="vpn_key",
            enable_soft_delete=False,
            can_add=False,
            list_display=["jti", "user", "created_at", "expires_at"],
            search_fields=["user__nome", "user__telemovel", "user__email", "jti"],
            readonly_fields=["user", "jti", "token", "created_at", "expires_at"],
            ordering=["-created_at"],
            actions=[
                ActionConfig(
                    name="revogar_tokens",
                    label="Revogar Tokens (Enviar para Blacklist)",
                    tone="danger",
                    confirm_message="Revogar os refresh tokens selecionados invalidará sessões ativas associadas. Continuar?",
                ),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="token_blacklist",
            model_name="blacklistedtoken",
            section="Utilizadores, RBAC & Segurança",
            title="Tokens JWT Revogados",
            icon="key_off",
            enable_soft_delete=False,
            can_add=False,
            list_display=["id", "token", "blacklisted_at"],
            search_fields=["token__jti", "token__user__nome", "token__user__telemovel"],
            readonly_fields=["token", "blacklisted_at"],
            ordering=["-blacklisted_at"],
        )
    )

    # ==========================================================================
    # 6. GOVERNANÇA & SISTEMA
    # ==========================================================================
    admin_registry.register(
        ModelConfig(
            app_label="core",
            model_name="systemconfiguration",
            section="Governança & Sistema",
            title="Configuração Global (Singleton)",
            icon="tune",
            protected_from_deletion=True,
            enable_soft_delete=False,
            is_singleton=True,
            list_display=[
                "modo_manutencao",
                "entregas_ativas",
                "taxa_base_entrega_aoa",
                "valor_km_entrega_aoa",
                "comissao_marketplace_percentagem",
                "atualizado_em",
                "atualizado_por",
            ],
            readonly_fields=["atualizado_em", "atualizado_por"],
            fieldsets=[
                (
                    "Estado Global da Plataforma & Manutenção",
                    ["modo_manutencao", "mensagem_manutencao", "entregas_ativas"],
                    "Alterações propagam imediatamente sem reiniciar o servidor.",
                ),
                (
                    "Logística e Regras de Frete (AOA)",
                    [
                        "taxa_base_entrega_aoa",
                        "valor_km_entrega_aoa",
                        "fator_correcao_urbana",
                        "raio_maximo_entrega_km",
                        "tempo_tolerancia_estafeta_minutos",
                        "exigir_pin_entrega",
                    ],
                    "",
                ),
                (
                    "Marketplace e Monetização",
                    ["comissao_marketplace_percentagem", "taxa_servico_fixa_aoa", "valor_minimo_saque_aoa"],
                    "",
                ),
                (
                    "Métodos de Pagamento Habilitados (Feature Flags)",
                    ["permitir_pagamento_dinheiro", "permitir_pagamento_multicaixa_express", "permitir_pagamento_carteira"],
                    "",
                ),
                ("Auditoria de Governança", ["atualizado_em", "atualizado_por"], ""),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="support",
            model_name="parametro",
            section="Governança & Sistema",
            title="Parâmetros do Sistema (Server-Driven)",
            icon="settings",
            list_display=["categoria", "chave", "tipo_dado", "valor", "ambito", "versao", "data_atualizacao"],
            list_filter=["categoria", "tipo_dado", "ambito"],
            search_fields=["chave", "nome", "valor", "descricao", "regra_associada"],
            ordering=["categoria", "chave"],
            readonly_fields=["data_criacao", "data_atualizacao"],
            badge_fields={
                "categoria": {
                    "BRANDING": "purple",
                    "DESIGN_SYSTEM": "primary",
                    "TEXTOS_CMS": "info",
                    "FINANCAS_TAXAS": "success",
                    "LOGISTICA": "warning",
                    "FEATURE_FLAGS": "danger",
                    "OUTRO": "neutral",
                }
            },
            fieldsets=[
                (
                    "Identificação e Classificação Operacional",
                    ["chave", "nome", "categoria", "tipo_dado", "ambito", "regra_associada"],
                    "Definição canónica do parâmetro e mapeamento funcional.",
                ),
                (
                    "Valor e Configuração Dinâmica (Server-Driven)",
                    ["valor", "valor_numerico", "valor_booleano", "valor_json", "ficheiro_asset", "unidade"],
                    "Preencha o campo correspondente ao Tipo de Dado selecionado acima.",
                ),
                (
                    "Vigência, Prazos e Governança",
                    ["descricao", "vigencia_inicio", "vigencia_fim", "versao", "autor"],
                    "Cada gravação cria automaticamente um snapshot imutável de versão anterior.",
                ),
            ],
            inlines=[
                InlineConfig(
                    model_label="support.parametrohistorico",
                    fk_name="parametro",
                    title="Histórico de Versões & Rollback 1-Clique",
                    fields=["versao", "alterado_por", "ip_origem", "motivo_alteracao", "snapshot_valor", "criado_em"],
                    readonly_fields=["versao", "alterado_por", "ip_origem", "motivo_alteracao", "snapshot_valor", "criado_em"],
                    can_add=False,
                    can_delete=False,
                    ordering=["-versao", "-criado_em"],
                    is_history_rollback=True,
                )
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="support",
            model_name="parametrohistorico",
            section="Governança & Sistema",
            title="Histórico & Rollback de Parâmetros",
            icon="history",
            can_add=False,
            list_display=["parametro", "versao", "alterado_por", "ip_origem", "motivo_alteracao", "criado_em"],
            list_filter=["alterado_por", "parametro__categoria"],
            search_fields=["parametro__chave", "alterado_por", "motivo_alteracao"],
            readonly_fields=["parametro", "versao", "snapshot_valor", "alterado_por", "ip_origem", "motivo_alteracao", "criado_em"],
            ordering=["-criado_em"],
            actions=[
                ActionConfig(
                    name="reverter_para_snapshot",
                    label="Reverter Parâmetro para Snapshot Selecionado",
                    tone="warning",
                    confirm_message="Reverter o parâmetro para o snapshot histórico selecionado?",
                ),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="support",
            model_name="appbannerdinamico",
            section="Governança & Sistema",
            title="Banners & Avisos Dinâmicos",
            icon="campaign",
            list_display=["titulo", "tipo_banner", "publico_alvo", "ativo", "ordem", "inicio_vigencia", "fim_vigencia"],
            list_filter=["tipo_banner", "publico_alvo", "ativo"],
            list_editable=["ativo", "ordem"],
            search_fields=["titulo", "subtitulo", "deeplink"],
            ordering=["ordem", "-criado_em"],
            badge_fields={
                "tipo_banner": {"HOME_CAROUSEL": "info", "TOP_BAR_AVISO": "warning", "POPUP_MODAL": "danger"},
                "publico_alvo": {"TODOS": "neutral", "CLIENTE": "info", "PARCEIRO": "primary", "ESTAFETA": "success"},
            },
            fieldsets=[
                ("Conteúdo Visual e Ação", ["titulo", "subtitulo", "imagem", "imagem_url_externa", "deeplink"], ""),
                ("Segmentação e Apresentação", ["tipo_banner", "publico_alvo", "cor_fundo_hex", "cor_texto_hex", "ordem", "ativo"], ""),
                ("Período de Vigência", ["inicio_vigencia", "fim_vigencia"], ""),
            ],
        )
    )

    admin_registry.register(
        ModelConfig(
            app_label="core",
            model_name="adminauditlog",
            section="Governança & Sistema",
            title="Trilha de Auditoria Admin",
            icon="fact_check",
            protected_from_deletion=True,
            enable_soft_delete=False,
            immutable=True,
            can_add=False,
            list_display=["criado_em", "actor_label", "ip_address", "action_type", "app_label", "model_name", "object_id", "message"],
            list_filter=["action_type", "app_label", "model_name", "criado_em"],
            search_fields=["actor_label", "ip_address", "object_id", "object_repr", "message"],
            readonly_fields=["actor", "actor_label", "ip_address", "app_label", "model_name", "object_id", "object_repr", "action_type", "message", "changes_json", "criado_em"],
            ordering=["-criado_em"],
            badge_fields={
                "action_type": {
                    "CREATE": "success",
                    "UPDATE": "info",
                    "SOFT_DELETE": "warning",
                    "DELETE": "danger",
                    "BULK_ACTION": "purple",
                    "ROLLBACK": "warning",
                    "EXPORT": "neutral",
                    "PASSWORD_CHANGE": "primary",
                    "THEME_CHANGE": "primary",
                }
            },
            description="Auditoria completa e imutável de todas as mutações efetuadas pelo Staff/Superuser.",
        )
    )


def discover_and_audit_models() -> list[str]:
    """
    Regra de Ouro #1: Varre todas as LOCAL_APPS e auto-regista qualquer modelo gerido
    que não tenha sido registado explicitamente, garantindo zero tabelas órfãs.
    """
    auto_added: list[str] = []
    for model in apps.get_models():
        app_label = model._meta.app_label
        if app_label not in GOVERNED_LOCAL_APPS:
            continue
        if not model._meta.managed or model._meta.abstract:
            continue
        key = f"{app_label}.{model._meta.model_name}"
        if key in admin_registry._configs:
            continue

        field_names = [f.name for f in model._meta.fields[:6]]
        search_candidates = [
            f.name
            for f in model._meta.fields
            if f.get_internal_type() in ("CharField", "TextField", "EmailField", "UUIDField")
        ][:4]
        filter_candidates = [
            f.name
            for f in model._meta.fields
            if f.get_internal_type() in ("BooleanField", "DateTimeField") or getattr(f, "choices", None)
        ][:4]
        ro_fields = [
            f.name
            for f in model._meta.fields
            if not f.editable or f.name in ("criado_em", "atualizado_em", "data_criacao", "data_atualizacao")
        ]

        admin_registry.register(
            ModelConfig(
                app_label=app_label,
                model_name=model._meta.model_name,
                section="Outros Modelos (Auto-Descobertos)",
                title=str(model._meta.verbose_name_plural).title(),
                icon="extension",
                list_display=field_names,
                list_filter=filter_candidates,
                search_fields=search_candidates,
                readonly_fields=ro_fields,
                is_auto_discovered=True,
                description="Modelo incorporado automaticamente pela auditoria de governança anti-órfãos.",
            )
        )
        auto_added.append(key)
        logger.warning("[ADMIN AUDIT] Modelo '%s' registado automaticamente para controlo total.", key)

    return auto_added


def bootstrap_registry() -> None:
    """Inicializa o registo declarativo e executa a auditoria anti-órfãos."""
    admin_registry._configs.clear()
    _register_explicit_models()
    discover_and_audit_models()
    admin_registry._bootstrapped = True
