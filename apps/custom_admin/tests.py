"""
Testes Automatizados Exaustivos de Paridade 100% do Painel Admin Personalizado (`/painel-admin/`).
Portão Obrigatório da Fase 2: valida todos os 33 modelos, inlines, ações,
imutabilidade financeira, soft delete, RBAC, GeoDjango, CSV, Temas e Auditoria.
"""
from __future__ import annotations

import time
from decimal import Decimal

from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.gis.geos import Point
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.utils import timezone

from apps.accounts.models import CustomUser
from apps.catalog.models import GrupoOpcao, HorarioFuncionamento, ItemMenu, CategoriaItem, OpcaoItem, ParceiroLoja
from apps.custom_admin.registry import GOVERNED_LOCAL_APPS, admin_registry
from apps.finance.models import EventoPedido, LivroRazaoLedger
from apps.logistics.models import Entrega, Estafeta
from apps.orders.models import Pedido
from apps.support.models import AppBannerDinamico, Parametro, ParametroHistorico
from core.models import AdminAuditLog, SystemConfiguration


class CustomAdminParityTests(TestCase):
    """Garante 100% de paridade funcional antes de remover o Django Admin."""

    @classmethod
    def setUpTestData(cls):
        cls.superuser = CustomUser.objects.create_superuser(
            telemovel="+244923100001",
            email="super@angoifood.ao",
            nome="Super Admin",
            password="StrongPass@2026!",
            tipo_utilizador=CustomUser.TipoUtilizador.ADMIN,
        )
        cls.staff_user = CustomUser.objects.create_user(
            telemovel="+244923100002",
            email="staff@angoifood.ao",
            nome="Staff Operador",
            password="StrongPass@2026!",
            tipo_utilizador=CustomUser.TipoUtilizador.ADMIN,
            is_staff=True,
            is_superuser=False,
        )
        cls.cliente_user = CustomUser.objects.create_user(
            telemovel="+244923100003",
            email="cliente@angoifood.ao",
            nome="Cliente Comum",
            password="StrongPass@2026!",
            tipo_utilizador=CustomUser.TipoUtilizador.CLIENTE,
            is_staff=False,
            is_superuser=False,
        )
        cls.parceiro_user = CustomUser.objects.create_user(
            telemovel="+244923100004",
            email="parceiro@angoifood.ao",
            nome="Dono Loja",
            password="StrongPass@2026!",
            tipo_utilizador=CustomUser.TipoUtilizador.PARCEIRO,
            is_staff=False,
        )
        cls.loja = ParceiroLoja.objects.create(
            nome="Kero Gourmet",
            nif="5401122334",
            proprietario=cls.parceiro_user,
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            contacto="+244923100004",
            morada_texto="Luanda, Talatona",
            alvara="ALV-001",
            licenca_sanitaria="SAN-001",
            dados_bancarios={"banco": "BAI", "iban": "AO06004000001"},
            geolocalizacao=Point(13.234444, -8.838333, srid=4326),
        )
        cls.categoria = CategoriaItem.objects.create(loja=cls.loja, nome="Pratos Quentes", ordem_exibicao=1)
        cls.item = ItemMenu.objects.create(
            loja=cls.loja,
            categoria=cls.categoria,
            nome="Funge de Carne Seca",
            preco=350000,
        )
        cls.pedido = Pedido.objects.create(
            cliente=cls.cliente_user,
            loja=cls.loja,
            estado=Pedido.EstadoPedido.AGUARDA_PARCEIRO,
            subtotal=350000,
            taxa_entrega=50000,
            taxa_servico=10000,
            total_cobrado=410000,
            metodo_pagamento=Pedido.MetodoPagamento.NUMERARIO,
        )

    def _login_staff(self, user=None) -> Client:
        client = Client()
        client.force_login(user or self.superuser)
        return client

    # 1. CONTROLO DE ACESSO & TIMEOUT 5 MIN
    def test_access_control_strict_staff_and_superuser_only(self):
        anon = Client()
        r_anon = anon.get("/painel-admin/")
        self.assertEqual(r_anon.status_code, 302)
        self.assertIn("/entrar/", r_anon["Location"])

        r_anon_api = anon.get("/api/v1/painel-admin/export/accounts/customuser/")
        self.assertEqual(r_anon_api.status_code, 401)

        c_cli = Client()
        c_cli.force_login(self.cliente_user)
        self.assertEqual(c_cli.get("/painel-admin/").status_code, 403)
        self.assertEqual(c_cli.get("/painel-admin/tema/").status_code, 403)
        self.assertEqual(c_cli.get("/api/v1/painel-admin/export/accounts/customuser/").status_code, 403)

        c_staff = self._login_staff(self.staff_user)
        self.assertEqual(c_staff.get("/painel-admin/").status_code, 200)

        c_super = self._login_staff(self.superuser)
        self.assertEqual(c_super.get("/painel-admin/").status_code, 200)

    def test_staff_5_minute_inactivity_auto_logout_on_custom_admin(self):
        client = self._login_staff(self.staff_user)
        self.assertEqual(client.get("/painel-admin/").status_code, 200)

        session = client.session
        session["staff_last_activity_ts"] = time.time() - 360
        session.save()

        r_expired = client.get("/painel-admin/")
        self.assertEqual(r_expired.status_code, 302)
        self.assertIn("staff_timeout", r_expired["Location"])

    # 2. PARIDADE DE TODOS OS 33 MODELOS + ZERO ÓRFÃOS + CSV BOM
    def test_all_33_models_registered_accessible_and_csv_exportable(self):
        expected_keys = {
            "core.systemconfiguration",
            "core.adminauditlog",
            "accounts.customuser",
            "accounts.morada",
            "accounts.perfilconsentimento",
            "accounts.registootp",
            "accounts.registootpemail",
            "auth.group",
            "token_blacklist.outstandingtoken",
            "token_blacklist.blacklistedtoken",
            "catalog.parceiroloja",
            "catalog.categoriaitem",
            "catalog.grupoopcao",
            "catalog.opcaoitem",
            "catalog.itemmenu",
            "catalog.horariofuncionamento",
            "catalog.midialoja",
            "orders.pedido",
            "orders.linhapedido",
            "orders.linhapedidoopcaoselecionada",
            "orders.dispositivoutilizador",
            "orders.impressaodigitalcartao",
            "orders.listabloqueioimutavel",
            "orders.registoalertafraude",
            "logistics.estafeta",
            "logistics.entrega",
            "finance.eventopedido",
            "finance.livrorazaoledger",
            "promotions.cupaodesconto",
            "support.ticketdisputa",
            "support.parametro",
            "support.parametrohistorico",
            "support.appbannerdinamico",
        }
        registered_keys = {cfg.key for cfg in admin_registry.all()}
        self.assertTrue(expected_keys.issubset(registered_keys))

        # Nenhum modelo local gerido pode estar fora do registo
        for m in apps.get_models():
            if m._meta.app_label in GOVERNED_LOCAL_APPS and m._meta.managed and not m._meta.abstract:
                self.assertIn(f"{m._meta.app_label}.{m._meta.model_name}", registered_keys)

        client = self._login_staff()
        for key in sorted(expected_keys):
            app_label, model_name = key.split(".")
            res = client.get(f"/painel-admin/m/{app_label}/{model_name}/")
            self.assertEqual(res.status_code, 200, f"Falha na listagem de {key}")

            res_q = client.get(f"/painel-admin/m/{app_label}/{model_name}/?q=teste")
            self.assertEqual(res_q.status_code, 200, f"Falha na pesquisa de {key}")

            res_csv = client.get(f"/api/v1/painel-admin/export/{app_label}/{model_name}/")
            self.assertEqual(res_csv.status_code, 200, f"Falha CSV em {key}")
            content = res_csv.content.decode("utf-8")
            self.assertTrue(content.startswith("\ufeff"), f"CSV sem BOM UTF-8 em {key}")
            self.assertIn(";", content.splitlines()[0], f"CSV sem separador ';' em {key}")

    # 3. GOVERNANÇA: SINGLETON, IMUTABILIDADE, PROTEÇÃO CONTRA EXCLUSÃO & SOFT DELETE
    def test_singleton_system_configuration_update_and_protection(self):
        client = self._login_staff()
        cfg_obj = SystemConfiguration.get_settings()

        r_get = client.get("/painel-admin/configuracao/")
        self.assertEqual(r_get.status_code, 200)

        r_post = client.post(
            f"/painel-admin/m/core/systemconfiguration/{cfg_obj.pk}/",
            {
                "taxa_base_entrega_aoa": "750.00",
                "valor_km_entrega_aoa": "200.00",
                "fator_correcao_urbana": "1.35",
                "raio_maximo_entrega_km": "30.00",
                "tempo_tolerancia_estafeta_minutos": "10",
                "comissao_marketplace_percentagem": "15.00",
                "taxa_servico_fixa_aoa": "150.00",
                "valor_minimo_saque_aoa": "2500.00",
                "mensagem_manutencao": "Manutenção de teste",
                "entregas_ativas": "on",
                "permitir_pagamento_dinheiro": "on",
                "permitir_pagamento_multicaixa_express": "on",
                "permitir_pagamento_carteira": "on",
                "exigir_pin_entrega": "on",
            },
        )
        self.assertEqual(r_post.status_code, 302)
        cfg_obj.refresh_from_db()
        self.assertEqual(cfg_obj.taxa_base_entrega_aoa, Decimal("750.00"))
        self.assertEqual(cfg_obj.atualizado_por_id, self.superuser.pk)

        # Não permite eliminar Singleton
        r_del = client.post(f"/painel-admin/m/core/systemconfiguration/{cfg_obj.pk}/eliminar/")
        self.assertEqual(r_del.status_code, 403)
        self.assertTrue(SystemConfiguration.objects.filter(pk=cfg_obj.pk).exists())

    def test_immutable_financial_models_are_strictly_read_only(self):
        ev = EventoPedido.objects.create(
            pedido=self.pedido,
            tipo_evento="TESTE_EVENTO",
            autor="sistema",
            dados_adicionais={"ok": True},
        )
        ledger = LivroRazaoLedger.objects.create(
            conta_origem="CONTA_CLIENTE",
            conta_destino="CONTA_PLATAFORMA",
            debito=410000,
            credito=410000,
            referencia_pedido=self.pedido,
        )

        client = self._login_staff()
        self.assertEqual(client.get(f"/painel-admin/m/finance/eventopedido/{ev.pk}/").status_code, 200)
        self.assertEqual(client.get(f"/painel-admin/m/finance/livrorazaoledger/{ledger.pk}/").status_code, 200)

        # Edição e exclusão bloqueadas (403)
        self.assertEqual(client.post(f"/painel-admin/m/finance/eventopedido/{ev.pk}/", {"autor": "hacker"}).status_code, 403)
        self.assertEqual(client.post(f"/painel-admin/m/finance/eventopedido/{ev.pk}/eliminar/").status_code, 403)
        self.assertEqual(client.post(f"/painel-admin/m/finance/livrorazaoledger/{ledger.pk}/", {"debito": "0"}).status_code, 403)
        self.assertEqual(client.post(f"/painel-admin/m/finance/livrorazaoledger/{ledger.pk}/eliminar/").status_code, 403)

    def test_protected_models_block_deletion_and_user_soft_deletes(self):
        client = self._login_staff()

        # Pedido protegido contra exclusão individual e em massa
        self.assertEqual(client.post(f"/painel-admin/m/orders/pedido/{self.pedido.pk}/eliminar/").status_code, 403)
        self.assertEqual(
            client.post(
                "/painel-admin/m/orders/pedido/",
                {"action": "delete_selected", "selected_ids": [str(self.pedido.pk)]},
            ).status_code,
            403,
        )
        self.assertTrue(Pedido.objects.filter(pk=self.pedido.pk).exists())

        # CustomUser usa Soft Delete (is_active=False)
        temp_user = CustomUser.objects.create_user(
            telemovel="+244923999888",
            email="softdel@angoifood.ao",
            nome="Soft Delete User",
            password="StrongPass@2026!",
        )
        r_soft = client.post(f"/painel-admin/m/accounts/customuser/{temp_user.pk}/eliminar/")
        self.assertEqual(r_soft.status_code, 302)
        temp_user.refresh_from_db()
        self.assertFalse(temp_user.is_active)
        self.assertTrue(AdminAuditLog.objects.filter(action_type="SOFT_DELETE", object_id=str(temp_user.pk)).exists())

    # 4. FLUXOS ESPECIAIS: UTILIZADORES/SENHA/RBAC, INLINES, PARÂMETROS/ROLLBACK, BANNERS, TEMAS
    def test_customuser_creation_password_change_rbac_and_bulk_actions(self):
        client = self._login_staff()

        # Criar utilizador via formulário
        r_create = client.post(
            "/painel-admin/m/accounts/customuser/novo/",
            {
                "telemovel": "+244923777111",
                "email": "novo.staff@angoifood.ao",
                "nome": "Novo Gestor",
                "password1": "GestorForte@2026",
                "password2": "GestorForte@2026",
                "tipo_utilizador": "ADMIN",
                "estado": "ATIVO",
                "is_staff": "on",
                "is_active": "on",
            },
        )
        self.assertEqual(r_create.status_code, 302)
        created_u = CustomUser.objects.get(telemovel="+244923777111")
        self.assertTrue(created_u.check_password("GestorForte@2026"))
        self.assertTrue(created_u.is_staff)

        # Alterar senha
        r_pw = client.post(
            f"/painel-admin/m/accounts/customuser/{created_u.pk}/password/",
            {"new_password1": "NovaSenhaForte@2027", "new_password2": "NovaSenhaForte@2027"},
        )
        self.assertEqual(r_pw.status_code, 302)
        created_u.refresh_from_db()
        self.assertTrue(created_u.check_password("NovaSenhaForte@2027"))

        # Criar Group RBAC com permissão e associar ao utilizador
        perm = Permission.objects.first()
        r_grp = client.post(
            "/painel-admin/m/auth/group/novo/",
            {"name": "Operadores Financeiros", "permissions": [str(perm.pk)]},
        )
        self.assertEqual(r_grp.status_code, 302)
        grp = Group.objects.get(name="Operadores Financeiros")
        self.assertIn(perm, grp.permissions.all())

        # Ações em massa de CustomUser (incl. bloquear_contas sem crash!)
        client.post("/painel-admin/m/accounts/customuser/", {"action": "suspender_contas", "selected_ids": [str(created_u.pk)]})
        created_u.refresh_from_db()
        self.assertEqual(created_u.estado, CustomUser.EstadoConta.SUSPENSO)
        self.assertFalse(created_u.is_active)

        client.post("/painel-admin/m/accounts/customuser/", {"action": "ativar_contas", "selected_ids": [str(created_u.pk)]})
        created_u.refresh_from_db()
        self.assertEqual(created_u.estado, CustomUser.EstadoConta.ATIVO)
        self.assertTrue(created_u.is_active)

        client.post("/painel-admin/m/accounts/customuser/", {"action": "bloquear_contas", "selected_ids": [str(created_u.pk)]})
        created_u.refresh_from_db()
        self.assertFalse(created_u.is_active)
        self.assertFalse(created_u.is_staff)

    def test_inlines_parceiro_loja_and_geo_point_parsing(self):
        client = self._login_staff()
        r_edit = client.post(
            f"/painel-admin/m/catalog/parceiroloja/{self.loja.pk}/",
            {
                "nome": "Kero Gourmet Atualizado",
                "nif": "5401122334",
                "proprietario": str(self.parceiro_user.pk),
                "estado": "ATIVO",
                "contacto": "+244923100004",
                "morada_texto": "Luanda Sul",
                "alvara": "ALV-001",
                "licenca_sanitaria": "SAN-001",
                "dados_bancarios": '{"banco":"BAI"}',
                "geolocalizacao": "-8.850000, 13.250000",
                "raio_entrega_km": "10.00",
                "comissao_percentagem": "14.00",
                "score_reputacao": "4.80",
                # Inline 0 = HorarioFuncionamento (criar nova linha)
                "in_0__new_indices": ["0"],
                "in_0__new_0__dia_semana": "1",
                "in_0__new_0__hora_abertura": "08:00",
                "in_0__new_0__hora_fecho": "22:00",
            },
        )
        self.assertEqual(r_edit.status_code, 302)
        self.loja.refresh_from_db()
        self.assertEqual(self.loja.nome, "Kero Gourmet Atualizado")
        self.assertAlmostEqual(self.loja.geolocalizacao.y, -8.85, places=3)
        self.assertTrue(HorarioFuncionamento.objects.filter(loja=self.loja, dia_semana=1).exists())

        # GrupoOpcao + OpcaoItem inline
        grupo = GrupoOpcao.objects.create(item=self.item, nome="Acompanhamentos", minimo_escolhas=0, maximo_escolhas=2)
        r_grp = client.post(
            f"/painel-admin/m/catalog/grupoopcao/{grupo.pk}/",
            {
                "item": str(self.item.pk),
                "nome": "Acompanhamentos",
                "minimo_escolhas": "1",
                "maximo_escolhas": "3",
                "in_0__new_indices": ["0"],
                "in_0__new_0__nome": "Banana Frita",
                "in_0__new_0__preco_adicional": "500",
                "in_0__new_0__is_disponivel": "on",
            },
        )
        self.assertEqual(r_grp.status_code, 302)
        self.assertTrue(OpcaoItem.objects.filter(grupo=grupo, nome="Banana Frita").exists())

    def test_logistics_bulk_actions_estafeta_and_entrega(self):
        client = self._login_staff()
        est_user = CustomUser.objects.create_user(
            telemovel="+244923555666",
            email="est.action@angoifood.ao",
            nome="Estafeta Ação",
            tipo_utilizador=CustomUser.TipoUtilizador.ESTAFETA,
        )
        est = Estafeta.objects.create(
            utilizador=est_user,
            tipo_veiculo="MOTA",
            carta_conducao="CC-998877",
            status_onboarding="PENDENTE",
            is_online=False,
        )
        entrega = Entrega.objects.create(
            pedido=self.pedido,
            estafeta=est,
            estado_logistico="A_CAMINHO_ENTREGA",
            pin_entrega="4321",
            eta_estimada=timezone.now(),
        )

        client.post("/painel-admin/m/logistics/estafeta/", {"action": "aprovar_onboarding", "selected_ids": [str(est.pk)]})
        est.refresh_from_db()
        self.assertEqual(est.status_onboarding, "APROVADO")

        client.post("/painel-admin/m/logistics/estafeta/", {"action": "bloquear_estafeta", "selected_ids": [str(est.pk)]})
        est.refresh_from_db()
        est_user.refresh_from_db()
        self.assertEqual(est.status_onboarding, "PENDENTE")
        self.assertFalse(est.is_online)
        self.assertEqual(est_user.estado, CustomUser.EstadoConta.SUSPENSO)
        self.assertFalse(est_user.is_active)

        client.post("/painel-admin/m/logistics/entrega/", {"action": "marcar_entregue_manual", "selected_ids": [str(entrega.pk)]})
        entrega.refresh_from_db()
        self.pedido.refresh_from_db()
        self.assertEqual(entrega.estado_logistico, "ENTREGUE")
        self.assertEqual(entrega.estado_entrega, "ENTREGUE")
        self.assertIsNotNone(entrega.entregue_em)
        self.assertEqual(self.pedido.estado, Pedido.EstadoPedido.ENTREGUE)

    def test_parametro_snapshot_and_1click_rollback_and_banners_inline(self):
        client = self._login_staff()
        param = Parametro.objects.create(
            chave="TAXA_TESTE_CUSTOM",
            nome="Taxa de Teste",
            categoria=Parametro.CategoriaParametro.FINANCAS_TAXAS,
            tipo_dado=Parametro.TipoDado.STRING,
            valor="100",
            ambito=Parametro.AmbitoParametro.GLOBAL,
        )

        # Editar Parametro cria ParametroHistorico + incrementa versao
        r_upd = client.post(
            f"/painel-admin/m/support/parametro/{param.pk}/",
            {
                "chave": "TAXA_TESTE_CUSTOM",
                "nome": "Taxa de Teste",
                "categoria": Parametro.CategoriaParametro.FINANCAS_TAXAS,
                "tipo_dado": Parametro.TipoDado.STRING,
                "ambito": Parametro.AmbitoParametro.GLOBAL,
                "valor": "999",
                "versao": str(param.versao),
            },
        )
        self.assertEqual(r_upd.status_code, 302)
        param.refresh_from_db()
        self.assertEqual(param.valor, "999")
        self.assertGreaterEqual(param.versao, 2)
        hist = ParametroHistorico.objects.filter(parametro=param).first()
        self.assertIsNotNone(hist)

        # Rollback 1-Clique via API
        r_rb = client.post(f"/api/v1/painel-admin/parametros/rollback/{hist.pk}/")
        self.assertEqual(r_rb.status_code, 200)
        param.refresh_from_db()
        self.assertEqual(param.valor, "100")

        # AppBannerDinamico upload + edição rápida inline
        fake_img = SimpleUploadedFile("banner.png", b"\x89PNG\r\n\x1a\n", content_type="image/png")
        r_ban = client.post(
            "/painel-admin/m/support/appbannerdinamico/novo/",
            {
                "titulo": "Promo Verão",
                "subtitulo": "Frete grátis",
                "imagem": fake_img,
                "tipo_banner": "HOME_CAROUSEL",
                "publico_alvo": "TODOS",
                "cor_fundo_hex": "#EA1D2C",
                "cor_texto_hex": "#FFFFFF",
                "ordem": "1",
                "ativo": "on",
                "inicio_vigencia": "2026-12-01T10:00",
            },
        )
        self.assertEqual(r_ban.status_code, 302)
        banner = AppBannerDinamico.objects.get(titulo="Promo Verão")

        r_quick = client.post(
            f"/api/v1/painel-admin/inline-update/support/appbannerdinamico/{banner.pk}/",
            data='{"ativo": false, "ordem": 7}',
            content_type="application/json",
        )
        self.assertEqual(r_quick.status_code, 200)
        banner.refresh_from_db()
        self.assertFalse(banner.ativo)
        self.assertEqual(banner.ordem, 7)

    def test_theme_studio_presets_custom_save_and_audit_logs_explorer(self):
        client = self._login_staff()
        self.assertEqual(client.get("/painel-admin/tema/").status_code, 200)

        r_preset = client.get("/painel-admin/tema/preset/emerald/")
        self.assertEqual(r_preset.status_code, 302)

        r_css = client.get("/painel-admin/tema/dynamic.css")
        self.assertEqual(r_css.status_code, 200)
        self.assertIn("--ca-primary: #10B981", r_css.content.decode("utf-8"))

        r_save = client.post(
            "/painel-admin/tema/guardar/",
            {
                "scope": "global",
                "primary_hex": "#2563EB",
                "primary_contrast": "#FFFFFF",
                "font_color_heading": "#0F172A",
                "font_color_default": "#1E293B",
                "font_color_subtle": "#64748B",
                "background_body": "#F8FAFC",
                "background_sidebar": "#FFFFFF",
                "background_cards": "#FFFFFF",
                "background_header": "#FFFFFF",
                "icons_color": "#2563EB",
                "border_radius": "0.75rem",
            },
        )
        self.assertEqual(r_save.status_code, 302)
        self.assertIn("--ca-primary: #2563EB", client.get("/painel-admin/tema/dynamic.css").content.decode("utf-8"))

        r_aud = client.get("/painel-admin/auditoria/")
        self.assertEqual(r_aud.status_code, 200)
        self.assertIn("THEME_CHANGE", r_aud.content.decode("utf-8"))

        # Confirma descarte 100% do Django Admin e Unfold
        from django.conf import settings as dj_settings
        self.assertNotIn("django.contrib.admin", dj_settings.INSTALLED_APPS)
        self.assertNotIn("unfold", dj_settings.INSTALLED_APPS)
        self.assertEqual(client.get("/admin/").status_code, 404)

    def test_privilege_escalation_and_self_protection_blocked_for_staff(self):
        """Staff não-Superuser não pode escalar privilégios nem alterar/desativar Superuser ou a si próprio."""
        c_staff = self._login_staff(self.staff_user)

        # Criar utilizador com is_superuser=on -> 403
        r_create_sup = c_staff.post(
            "/painel-admin/m/accounts/customuser/novo/",
            {
                "telemovel": "+244923888111",
                "email": "esc@angoifood.ao",
                "nome": "Escalado",
                "password1": "StrongPass@2026!",
                "password2": "StrongPass@2026!",
                "is_staff": "on",
                "is_superuser": "on",
                "is_active": "on",
            },
        )
        self.assertEqual(r_create_sup.status_code, 403)
        self.assertFalse(CustomUser.objects.filter(email="esc@angoifood.ao").exists())

        # Editar Superuser / alterar senha / soft-delete Superuser -> 403
        self.assertEqual(
            c_staff.post(f"/painel-admin/m/accounts/customuser/{self.superuser.pk}/", {"nome": "Hack"}).status_code,
            403,
        )
        self.assertEqual(
            c_staff.post(
                f"/painel-admin/m/accounts/customuser/{self.superuser.pk}/password/",
                {"new_password1": "NewPass@2027", "new_password2": "NewPass@2027"},
            ).status_code,
            403,
        )
        self.assertEqual(
            c_staff.post(f"/painel-admin/m/accounts/customuser/{self.superuser.pk}/eliminar/").status_code,
            403,
        )

        # Auto-desativação individual -> 403 e ação em massa sobre si próprio não desativa
        self.assertEqual(
            c_staff.post(f"/painel-admin/m/accounts/customuser/{self.staff_user.pk}/eliminar/").status_code,
            403,
        )
        c_staff.post(
            "/painel-admin/m/accounts/customuser/",
            {"action": "bloquear_contas", "selected_ids": [str(self.staff_user.pk)]},
        )
        self.staff_user.refresh_from_db()
        self.assertTrue(self.staff_user.is_active)

    def test_positive_big_integer_monetary_fields_and_validation(self):
        """PositiveBigIntegerField (preços) edita normalmente e rejeita negativos no formulário."""
        client = self._login_staff()

        r_ok = client.post(
            f"/painel-admin/m/catalog/itemmenu/{self.item.pk}/",
            {
                "loja": str(self.loja.pk),
                "categoria": str(self.categoria.pk),
                "nome": "Funge Atualizado",
                "descricao": "Com acompanhamento",
                "preco": "420000",
                "alergenos": "[]",
                "is_disponivel": "on",
            },
        )
        self.assertEqual(r_ok.status_code, 302)
        self.item.refresh_from_db()
        self.assertEqual(self.item.preco, 420000)

        r_neg = client.post(
            f"/painel-admin/m/catalog/itemmenu/{self.item.pk}/",
            {
                "loja": str(self.loja.pk),
                "categoria": str(self.categoria.pk),
                "nome": "Funge Negativo",
                "preco": "-50",
                "alergenos": "[]",
                "is_disponivel": "on",
            },
        )
        self.assertEqual(r_neg.status_code, 200)
        self.assertIn("não pode ser negativo", r_neg.content.decode("utf-8"))
        self.item.refresh_from_db()
        self.assertEqual(self.item.preco, 420000)

    def test_theme_css_injection_protection_and_invalid_preset(self):
        """Sanitiza font_family maliciosa no dynamic.css e ignora presets inválidos."""
        import json

        client = self._login_staff()
        client.cookies["custom_admin_theme_config"] = json.dumps(
            {"font_family": "Arial; } body { display: none; } /*"}
        )
        css = client.get("/painel-admin/tema/dynamic.css").content.decode("utf-8")
        self.assertNotIn("display: none", css)
        self.assertIn("Inter", css)

        r_bad = client.post("/painel-admin/tema/preset/invalido_xss/")
        self.assertEqual(r_bad.status_code, 302)
        self.assertNotIn("custom_admin_theme", r_bad.cookies)

    def test_csv_formula_injection_mitigation_and_search_fk_restriction(self):
        """CSV neutraliza fórmulas Excel, preserva filtros e search_fk bloqueia modelos não governados."""
        ItemMenu.objects.create(
            loja=self.loja,
            categoria=self.categoria,
            nome="=CMD|' /C calc'!A0",
            preco=1000,
        )
        client = self._login_staff()
        csv_txt = client.get("/api/v1/painel-admin/export/catalog/itemmenu/").content.decode("utf-8")
        self.assertIn("'=CMD|", csv_txt)

        r_bad_fk = client.get("/api/v1/painel-admin/search-fk/sessions/session/")
        self.assertEqual(r_bad_fk.status_code, 403)

        r_ok_fk = client.get("/api/v1/painel-admin/search-fk/auth/permission/?q=user")
        self.assertEqual(r_ok_fk.status_code, 200)
