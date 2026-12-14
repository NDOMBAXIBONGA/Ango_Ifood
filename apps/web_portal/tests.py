"""
Testes automatizados da Aplicação 100% Web (`apps/web_portal`):
- Renderização HTTP 200 de todos os portais (Cliente, Parceiro, Estafeta, Operações e Autenticação)
- PWA (`/manifest.json`, `/sw.js`)
- Remoção total de rotas mobile/APK/IPA/OTA (HTTP 404)
- Sincronização de Sessão Django via JWT (`/api/v1/web-session/sync/` e `/logout/`)
- RBAC & Persistência Real dos endpoints `/api/v1/ops/risk/*` e `/api/v1/ops/support/*`
"""
from __future__ import annotations

import uuid

from django.test import Client, TestCase
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import CustomUser
from apps.orders.fraud_models import ListaBloqueioImutavel


class WebPortalSmokeAndSecurityTests(TestCase):
    """Garante disponibilidade Web, ausência de rotas mobile e controlo RBAC nas APIs de Operações."""

    def setUp(self) -> None:
        self.client = Client()
        self.customer = CustomUser.objects.create_user(
            email="cliente.web@angoifood.ao",
            telemovel="+244923100100",
            nome="Cliente Web",
            tipo_utilizador=CustomUser.TipoUtilizador.CLIENTE,
        )
        self.ops_admin = CustomUser.objects.create_user(
            email="ops.admin@angoifood.ao",
            telemovel="+244923200200",
            nome="Operacoes Admin",
            tipo_utilizador=CustomUser.TipoUtilizador.ADMIN,
            is_staff=True,
        )

    def test_all_web_portal_routes_return_200(self) -> None:
        sample_uuid = str(uuid.uuid4())
        routes_200 = [
            "/manifest.json",
            "/sw.js",
            "/manutencao/",
            "/entrar/",
            "/registar/",
            "/",
            "/moradas/",
            f"/loja/{sample_uuid}/",
            "/carrinho/",
            "/checkout/",
            "/pedidos/",
            f"/pedidos/{sample_uuid}/rastrear/",
            "/perfil/",
            "/ajuda/",
            "/parceiro/onboarding/",
            "/parceiro/terminal/",
            "/parceiro/cardapio/",
            "/parceiro/vitrine/",
            "/parceiro/horarios/",
            "/parceiro/perfil/",
            "/estafeta/onboarding/",
            "/estafeta/radar/",
            "/estafeta/entregas/",
            "/estafeta/carteira/",
            "/estafeta/perfil/",
            "/operacoes/kpis/",
            "/operacoes/risco/",
            "/operacoes/suporte/",
        ]
        for url in routes_200:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, msg=f"Rota {url} devolveu HTTP {resp.status_code}")

    def test_portal_root_redirects(self) -> None:
        for url in ["/parceiro/", "/estafeta/", "/operacoes/"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302, msg=f"Rota {url} devia redirecionar (302)")

    def test_legacy_mobile_ota_routes_return_404(self) -> None:
        removed_routes = [
            "/apk/",
            "/apk/download/",
            "/ipa/",
            "/ipa/download/",
            "/download/ios/",
            "/api/app/check-update/",
            "/api/v1/app/check-update/",
            "/api/v1/version/",
        ]
        for url in removed_routes:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 404, msg=f"Rota obsoleta {url} devia retornar 404")

    def test_web_session_sync_and_logout(self) -> None:
        access = str(RefreshToken.for_user(self.customer).access_token)
        resp_sync = self.client.post(
            "/api/v1/web-session/sync/",
            data={},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {access}",
        )
        self.assertEqual(resp_sync.status_code, 200)
        payload = resp_sync.json()
        self.assertTrue(payload["sucesso"])
        self.assertEqual(payload["perfil"]["email"], "cliente.web@angoifood.ao")
        self.assertIn("_auth_user_id", self.client.session)

        resp_logout = self.client.post("/api/v1/web-session/logout/")
        self.assertEqual(resp_logout.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_ops_apis_enforce_rbac_and_persist_blacklist(self) -> None:
        cust_token = str(RefreshToken.for_user(self.customer).access_token)
        ops_token = str(RefreshToken.for_user(self.ops_admin).access_token)

        # Cliente comum bloqueado (HTTP 403)
        self.assertEqual(
            self.client.get("/api/v1/ops/risk/overview/", HTTP_AUTHORIZATION=f"Bearer {cust_token}").status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/ops/support/tickets/", HTTP_AUTHORIZATION=f"Bearer {cust_token}").status_code,
            403,
        )

        # Staff / Operacoes autorizado (HTTP 200)
        resp_risk = self.client.get("/api/v1/ops/risk/overview/", HTTP_AUTHORIZATION=f"Bearer {ops_token}")
        self.assertEqual(resp_risk.status_code, 200)
        self.assertIn("alertas", resp_risk.json())

        resp_sup = self.client.get("/api/v1/ops/support/tickets/", HTTP_AUTHORIZATION=f"Bearer {ops_token}")
        self.assertEqual(resp_sup.status_code, 200)
        self.assertIn("tickets", resp_sup.json())

        # Criação real na Blacklist Imutável (RN-135)
        resp_bl = self.client.post(
            "/api/v1/ops/risk/blacklist/",
            data={
                "tipo_identificador": "TELEMOVEL",
                "valor_identificador": "+244999888777",
                "motivo": "Teste automatizado de bloqueio antifraude RN-135",
            },
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {ops_token}",
        )
        self.assertEqual(resp_bl.status_code, 201)
        self.assertTrue(
            ListaBloqueioImutavel.objects.filter(
                tipo_identificador="TELEMOVEL",
                valor_identificador="+244999888777",
            ).exists()
        )

    def test_stale_session_cookie_and_db_failure_do_not_cause_500(self) -> None:
        from unittest.mock import patch
        from django.db import OperationalError

        self.client.cookies["sessionid"] = "stale_invalid_session_pc_browser"
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)

        with patch("core.middleware.get_user", side_effect=OperationalError("DB unreachable")):
            resp_degraded = self.client.get("/")
            self.assertEqual(resp_degraded.status_code, 200)

    def test_public_bootstrap_geo_and_stores_return_200(self) -> None:
        for url in [
            "/api/v1/system/bootstrap/",
            "/api/v1/geo/provincias/",
            "/api/v1/catalog/stores/?lat=-8.8368&lng=13.2343&show_closed=true&page_size=40",
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, msg=f"Endpoint público {url} falhou com HTTP {resp.status_code}")

    def test_health_diagnostics_returns_json_never_500(self) -> None:
        resp = self.client.get("/health/")
        self.assertIn(resp.status_code, (200, 503))
        data = resp.json()
        self.assertIn("checks", data)
        self.assertIn("database", data["checks"])
        self.assertIn("storage", data["checks"])
        resp_legacy = self.client.get("/api/v1/health/?diagnostics=true")
        self.assertIn(resp_legacy.status_code, (200, 503))
        self.assertNotIn("tables", resp_legacy.json())

    def test_drf_database_error_returns_clean_json_503(self) -> None:
        from unittest.mock import patch
        from django.db import OperationalError

        with patch("apps.catalog.models.ParceiroLoja.objects.filter", side_effect=OperationalError("DB down")):
            resp = self.client.get("/api/v1/catalog/stores/?lat=-8.8368&lng=13.2343&show_closed=true")
            self.assertEqual(resp.status_code, 503)
            self.assertEqual(resp.json()["erro"], "base_dados_indisponivel")

    def test_full_e2e_marketplace_lifecycle(self) -> None:
        import json
        from datetime import date

        # 1. Registo Parceiro, Cliente e Estafeta
        r_partner = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Chef Sabores Luanda",
                "email": "e2e.partner@angoifood.ao",
                "telemovel": "+244923400001",
                "data_nascimento": "1989-04-12",
                "password": "Password123!",
                "tipo_utilizador": "PARCEIRO",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_partner.status_code, 201, msg=r_partner.content.decode())
        tok_p = r_partner.json()["tokens"]["access"]

        r_cust = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Cliente E2E",
                "email": "e2e.cliente@angoifood.ao",
                "telemovel": "+244923400002",
                "data_nascimento": "1994-06-20",
                "password": "Password123!",
                "tipo_utilizador": "CLIENTE",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_cust.status_code, 201, msg=r_cust.content.decode())
        tok_c = r_cust.json()["tokens"]["access"]

        r_cour = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Estafeta E2E",
                "email": "e2e.estafeta@angoifood.ao",
                "telemovel": "+244923400003",
                "data_nascimento": "1992-08-15",
                "password": "Password123!",
                "tipo_utilizador": "ESTAFETA",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_cour.status_code, 201, msg=r_cour.content.decode())
        tok_e = r_cour.json()["tokens"]["access"]

        # 2. Parceiro configura categoria, prato (preco em centimos), vitrine CMS e horarios
        r_st = self.client.get("/api/v1/partner/store/status/", HTTP_AUTHORIZATION=f"Bearer {tok_p}")
        self.assertEqual(r_st.status_code, 200)
        store_id = r_st.json()["id"]

        # Aprovação KYC de Parceiro e Estafeta para o fluxo operacional E2E
        from django.contrib.gis.geos import Point
        from apps.catalog.models import ParceiroLoja
        from apps.logistics.models import Estafeta
        ParceiroLoja.objects.filter(pk=store_id).update(
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            status_verificacao=ParceiroLoja.StatusVerificacao.APROVADO,
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
        )
        Estafeta.objects.filter(utilizador__email="e2e.estafeta@angoifood.ao").update(
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
            status_verificacao=Estafeta.StatusVerificacao.APROVADO,
        )

        r_cat = self.client.post(
            "/api/v1/partner/catalog/categories/",
            data=json.dumps({"nome": "Grelhados E2E", "ordem_exibicao": 1}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_p}",
        )
        self.assertEqual(r_cat.status_code, 201, msg=r_cat.content.decode())
        cat_id = r_cat.json()["id"]

        r_item = self.client.post(
            "/api/v1/partner/catalog/items/",
            data=json.dumps({
                "categoria": cat_id,
                "nome": "Mufete Real E2E",
                "descricao": "Peixe grelhado fresco",
                "preco": 450000,
                "alergenos": ["Peixe"],
                "is_disponivel": True,
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_p}",
        )
        self.assertEqual(r_item.status_code, 201, msg=r_item.content.decode())
        self.assertEqual(r_item.json()["preco"], 450000)
        item_id = r_item.json()["id"]

        r_hours = self.client.put(
            "/api/v1/partner/store/hours/",
            data=json.dumps({
                "horarios": [{"dia_semana": i, "hora_abertura": "00:00", "hora_fecho": "23:59"} for i in range(7)]
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_p}",
        )
        self.assertEqual(r_hours.status_code, 200)

        # 3. Cliente descobre loja, abre menu, adiciona ao carrinho e faz checkout
        r_disc = self.client.get("/api/v1/catalog/stores/?lat=-8.8368&lng=13.2343&show_closed=true")
        self.assertEqual(r_disc.status_code, 200)

        r_menu = self.client.get(f"/api/v1/catalog/stores/{store_id}/menu/")
        self.assertEqual(r_menu.status_code, 200)

        # Cliente confirma a sua morada real (desbloqueio imediato de conformidade)
        r_m_create = self.client.post(
            "/api/v1/auth/moradas/",
            data=json.dumps({
                "texto_endereco": "Rua Rainha Ginga 88, Ingombota, Luanda",
                "provincia": "Luanda",
                "municipio": "Ingombota",
                "latitude": -8.8368,
                "longitude": 13.2343,
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_c}",
        )
        self.assertEqual(r_m_create.status_code, 201, msg=r_m_create.content.decode())

        r_moradas = self.client.get("/api/v1/auth/moradas/", HTTP_AUTHORIZATION=f"Bearer {tok_c}")
        self.assertEqual(r_moradas.status_code, 200)
        morada_list = r_moradas.json() if isinstance(r_moradas.json(), list) else r_moradas.json().get("results", [])
        self.assertTrue(len(morada_list) >= 1)
        morada_id = morada_list[0]["id"]

        r_add = self.client.post(
            "/api/v1/cart/items/",
            data=json.dumps({"item_id": item_id, "quantidade": 2}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_c}",
        )
        self.assertIn(r_add.status_code, (200, 201), msg=r_add.content.decode())

        r_prev = self.client.post(
            "/api/v1/orders/checkout/preview/",
            data=json.dumps({
                "loja_id": store_id,
                "itens": [{"item_id": item_id, "quantidade": 2, "opcoes": []}],
                "morada_id": morada_id,
                "gorjeta_estafeta": 0,
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_c}",
        )
        self.assertEqual(r_prev.status_code, 200, msg=r_prev.content.decode())
        cotacao_id = r_prev.json()["id_cotacao"]

        r_conf = self.client.post(
            "/api/v1/orders/checkout/confirm/",
            data=json.dumps({"id_cotacao": cotacao_id, "metodo_pagamento_id": "CARTEIRA_DIGITAL"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_c}",
        )
        self.assertIn(r_conf.status_code, (200, 201), msg=r_conf.content.decode())
        order_id = r_conf.json()["pedido"]["id"]

        # 4. Parceiro KDS aceita e marca como pronto
        r_p_ord = self.client.get("/api/v1/partner/store/orders/", HTTP_AUTHORIZATION=f"Bearer {tok_p}")
        self.assertEqual(r_p_ord.status_code, 200)
        r_acc = self.client.post(
            f"/api/v1/partner/store/orders/{order_id}/accept/",
            data=json.dumps({"tempo_preparacao_minutos": 20}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_p}",
        )
        self.assertEqual(r_acc.status_code, 200, msg=r_acc.content.decode())
        r_rdy = self.client.post(
            f"/api/v1/partner/store/orders/{order_id}/ready/",
            data=json.dumps({}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_p}",
        )
        self.assertEqual(r_rdy.status_code, 200, msg=r_rdy.content.decode())

        # 5. Estafeta fica online, aceita corrida, executa etapas e valida PIN real RN-095
        r_onl = self.client.post(
            "/api/v1/logistics/couriers/availability/",
            data=json.dumps({"is_online": True, "latitude": -8.8368, "longitude": 13.2343}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_e}",
        )
        self.assertEqual(r_onl.status_code, 200)

        r_avail = self.client.get("/api/v1/logistics/trips/available/", HTTP_AUTHORIZATION=f"Bearer {tok_e}")
        self.assertEqual(r_avail.status_code, 200)
        avail_list = r_avail.json() if isinstance(r_avail.json(), list) else r_avail.json().get("results", [])
        self.assertTrue(len(avail_list) >= 1)
        entrega_id = avail_list[0]["entrega_id"]

        r_c_acc = self.client.post(
            f"/api/v1/logistics/trips/{entrega_id}/accept/",
            data=json.dumps({}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_e}",
        )
        self.assertEqual(r_c_acc.status_code, 200, msg=r_c_acc.content.decode())

        r_act = self.client.get("/api/v1/logistics/trips/active/", HTTP_AUTHORIZATION=f"Bearer {tok_e}")
        self.assertEqual(r_act.status_code, 200)
        self.assertNotIn("pin_entrega", r_act.json())

        r_trk_cli = self.client.get(f"/api/v1/logistics/orders/{order_id}/tracking/", HTTP_AUTHORIZATION=f"Bearer {tok_c}")
        self.assertEqual(r_trk_cli.status_code, 200, msg=r_trk_cli.content.decode())
        pin_real = str(r_trk_cli.json()["pin_entrega"])
        self.assertEqual(len(pin_real), 4)

        r_trk_est = self.client.get(f"/api/v1/logistics/orders/{order_id}/tracking/", HTTP_AUTHORIZATION=f"Bearer {tok_e}")
        self.assertEqual(r_trk_est.status_code, 200)
        self.assertIsNone(r_trk_est.json()["pin_entrega"])

        self.assertEqual(
            self.client.post(
                f"/api/v1/logistics/trips/{entrega_id}/arrive-store/",
                data=json.dumps({}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {tok_e}",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/logistics/trips/{entrega_id}/pickup/",
                data=json.dumps({}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {tok_e}",
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/logistics/delivery/arrive/",
                data=json.dumps({"pedido_id": order_id, "latitude": -8.8147, "longitude": 13.2343}),
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {tok_e}",
            ).status_code,
            200,
        )
        r_pin = self.client.post(
            "/api/v1/logistics/delivery/verify-pin/",
            data=json.dumps({
                "pedido_id": order_id,
                "pin_introduzido": pin_real,
                "latitude": -8.8147,
                "longitude": 13.2343,
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok_e}",
        )
        self.assertEqual(r_pin.status_code, 200, msg=r_pin.content.decode())

        r_wal = self.client.get("/api/v1/logistics/couriers/wallet/", HTTP_AUTHORIZATION=f"Bearer {tok_e}")
        self.assertEqual(r_wal.status_code, 200)

        # 6. Operacoes KPIs
        ops_tok = str(RefreshToken.for_user(self.ops_admin).access_token)
        hoje = date.today().isoformat()
        r_kpi = self.client.get(
            f"/api/v1/admin/dashboard/kpis/?data_inicio={hoje}&data_fim={hoje}",
            HTTP_AUTHORIZATION=f"Bearer {ops_tok}",
        )
        self.assertEqual(r_kpi.status_code, 200, msg=r_kpi.content.decode())

    def test_auth_pages_render_new_ux(self) -> None:
        resp_login = self.client.get("/entrar/")
        self.assertEqual(resp_login.status_code, 200)
        html_login = resp_login.content.decode("utf-8")
        self.assertIn("css/auth.css?v=5", html_login)
        self.assertIn("auth_flow.js?v=13", html_login)
        self.assertIn('data-initial-mode="login"', html_login)
        self.assertIn("auth-pane-login", html_login)
        self.assertIn("auth-pane-register", html_login)
        self.assertIn("data-auth-switch", html_login)
        self.assertIn("form-login-password", html_login)
        self.assertIn("view-forgot-password", html_login)
        self.assertNotIn("Enviar Código SMS / OTP", html_login)

        resp_reg = self.client.get("/registar/")
        self.assertEqual(resp_reg.status_code, 200)
        html_reg = resp_reg.content.decode("utf-8")
        self.assertIn("css/auth.css?v=5", html_reg)
        self.assertIn('data-initial-mode="register"', html_reg)
        self.assertIn('data-role-card="CLIENTE"', html_reg)
        self.assertIn('data-role-card="PARCEIRO"', html_reg)
        self.assertIn('data-role-card="ESTAFETA"', html_reg)
        self.assertIn("reg-step-1", html_reg)
        self.assertIn("reg-step-2", html_reg)
        self.assertIn("reg-step-3", html_reg)
        self.assertIn("step-pill-3", html_reg)
        self.assertIn("reg-otp-digits", html_reg)
        self.assertIn("reg-password-confirm", html_reg)

        self.client.force_login(self.ops_admin)
        resp_roles = self.client.get("/escolher-papel/")
        self.assertEqual(resp_roles.status_code, 200)
        self.assertIn("css/auth.css?v=5", resp_roles.content.decode("utf-8"))
        self.client.logout()

        resp_sw = self.client.get("/sw.js")
        self.assertEqual(resp_sw.status_code, 200)
        sw_txt = resp_sw.content.decode("utf-8")
        self.assertIn("ango-ifood-web-v24", sw_txt)
        self.assertIn("fetch(req)", sw_txt)

    def test_register_normalizes_angolan_phone_and_login_multi_format(self) -> None:
        import json

        reg = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Ndombaxi Bonga UX",
                "email": "ndombaxi.ux@angoifood.ao",
                "telemovel": "923 500 600",
                "data_nascimento": "2002-05-26",
                "password": "Password123!",
                "tipo_utilizador": "CLIENTE",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(reg.status_code, 201, msg=reg.content.decode())
        self.assertEqual(reg.json()["perfil"]["telemovel"], "+244923500600")

        for ident in ["923500600", "923 500 600", "+244 923 500 600", "+244923500600", "ndombaxi.ux@angoifood.ao"]:
            r_login = self.client.post(
                "/api/v1/auth/login/",
                data=json.dumps({"identificador": ident, "password": "Password123!"}),
                content_type="application/json",
            )
            self.assertEqual(r_login.status_code, 200, msg=f"Login falhou para '{ident}': {r_login.content.decode()}")
            self.assertIn("access", r_login.json()["tokens"])

    def test_register_duplicate_phone_returns_clean_400(self) -> None:
        import json

        r1 = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Primeiro Utilizador",
                "email": "primeiro.dup@angoifood.ao",
                "telemovel": "+244923777888",
                "data_nascimento": "1995-01-10",
                "password": "Password123!",
                "tipo_utilizador": "CLIENTE",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(r1.status_code, 201, msg=r1.content.decode())

        r2 = self.client.post(
            "/api/v1/auth/complete-registration/",
            data=json.dumps({
                "nome": "Segundo Utilizador",
                "email": "segundo.dup@angoifood.ao",
                "telemovel": "923 777 888",
                "data_nascimento": "1996-03-15",
                "password": "Password123!",
                "tipo_utilizador": "CLIENTE",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            }),
            content_type="application/json",
        )
        self.assertEqual(r2.status_code, 400, msg=r2.content.decode())
        self.assertEqual(r2.json().get("erro"), "telemovel_ja_registado")

    def test_password_reset_via_email_otp_end_to_end(self) -> None:
        import json
        from datetime import timedelta
        from django.utils import timezone
        from apps.accounts.models import RegistoOTPEmail

        user = CustomUser.objects.create_user(
            email="reset.ux@angoifood.ao",
            telemovel="+244923611622",
            nome="Reset UX",
            password="OldPassword123!",
            tipo_utilizador=CustomUser.TipoUtilizador.CLIENTE,
        )
        reg = RegistoOTPEmail(
            email=user.email,
            expira_em=timezone.now() + timedelta(minutes=15),
            tentativas_restantes=5,
        )
        reg.set_codigo("654321")
        reg.save()

        r_bad = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            data=json.dumps({
                "email": user.email,
                "codigo_otp": "000000",
                "nova_senha": "NewPassword456!",
            }),
            content_type="application/json",
        )
        self.assertEqual(r_bad.status_code, 400)
        self.assertEqual(r_bad.json().get("erro"), "codigo_invalido")

        r_ok = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            data=json.dumps({
                "email": user.email,
                "codigo_otp": "654321",
                "nova_senha": "NewPassword456!",
            }),
            content_type="application/json",
        )
        self.assertEqual(r_ok.status_code, 200, msg=r_ok.content.decode())
        self.assertTrue(r_ok.json().get("sucesso"))
        self.assertIn("access", r_ok.json().get("tokens", {}))

        r_new_login = self.client.post(
            "/api/v1/auth/login/",
            data=json.dumps({"identificador": user.email, "password": "NewPassword456!"}),
            content_type="application/json",
        )
        self.assertEqual(r_new_login.status_code, 200, msg=r_new_login.content.decode())

    def test_register_all_account_roles_accessible(self) -> None:
        import json

        for role, phone, expected_field in [
            ("PARCEIRO", "923 811 222", "loja_id"),
            ("ESTAFETA", "923 822 333", "estafeta_id"),
        ]:
            email = f"role.{role.lower()}@angoifood.ao"
            r_reg = self.client.post(
                "/api/v1/auth/complete-registration/",
                data=json.dumps({
                    "nome": f"Utilizador {role}",
                    "email": email,
                    "telemovel": phone,
                    "data_nascimento": "1993-07-10",
                    "password": "Password123!",
                    "tipo_utilizador": role,
                    "termos_utilizacao": True,
                    "politica_privacidade": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(r_reg.status_code, 201, msg=r_reg.content.decode())
            perfil = r_reg.json()["perfil"]
            self.assertEqual(perfil["tipo_utilizador"], role)
            self.assertIsNotNone(perfil.get(expected_field), msg=f"Perfil {role} sem {expected_field}: {perfil}")

            r_log = self.client.post(
                "/api/v1/auth/login/",
                data=json.dumps({"identificador": phone, "password": "Password123!"}),
                content_type="application/json",
            )
            self.assertEqual(r_log.status_code, 200, msg=r_log.content.decode())
            self.assertEqual(r_log.json()["perfil"]["tipo_utilizador"], role)

    def test_portais_restricted_to_staff_and_superuser(self) -> None:
        # 1. Visitante anonimo: oculta botao Portais e redireciona /escolher-papel/ -> /entrar/
        r_home_anon = self.client.get("/")
        self.assertEqual(r_home_anon.status_code, 200)
        self.assertNotIn("/escolher-papel/", r_home_anon.content.decode("utf-8"))
        self.assertNotIn("⇄ Portais", r_home_anon.content.decode("utf-8"))

        r_role_anon = self.client.get("/escolher-papel/")
        self.assertEqual(r_role_anon.status_code, 302)
        self.assertEqual(r_role_anon["Location"], "/entrar/?next=/escolher-papel/")

        # 2. Utilizadores comuns (CLIENTE, PARCEIRO, ESTAFETA sem is_staff/is_superuser)
        partner = CustomUser.objects.create_user(
            email="parceiro.comum@angoifood.ao",
            telemovel="+244923300301",
            nome="Parceiro Comum",
            tipo_utilizador=CustomUser.TipoUtilizador.PARCEIRO,
        )
        courier = CustomUser.objects.create_user(
            email="estafeta.comum@angoifood.ao",
            telemovel="+244923300302",
            nome="Estafeta Comum",
            tipo_utilizador=CustomUser.TipoUtilizador.ESTAFETA,
        )

        for user_obj, check_urls in [
            (self.customer, ["/"]),
            (partner, ["/parceiro/terminal/", "/parceiro/perfil/"]),
            (courier, ["/estafeta/radar/", "/estafeta/perfil/"]),
        ]:
            self.client.force_login(user_obj)
            for u in check_urls:
                r_page = self.client.get(u)
                self.assertEqual(r_page.status_code, 200)
                body = r_page.content.decode("utf-8")
                self.assertNotIn("/escolher-papel/", body, msg=f"Rota {u} expôs /escolher-papel/ para não-staff")
                self.assertNotIn("⇄ Portais", body)
                self.assertNotIn("⇄ Trocar Portal", body)
            r_forbidden = self.client.get("/escolher-papel/")
            self.assertEqual(r_forbidden.status_code, 403, msg=f"Utilizador {user_obj.email} acedeu /escolher-papel/")
            self.assertIn("Acesso Restrito", r_forbidden.content.decode("utf-8"))
            self.client.logout()

        # 3. Utilizador is_staff=True acede e visualiza normalmente
        self.client.force_login(self.ops_admin)
        self.assertIn("/escolher-papel/", self.client.get("/").content.decode("utf-8"))
        self.assertEqual(self.client.get("/escolher-papel/").status_code, 200)
        self.client.logout()

        # 4. Utilizador is_superuser=True (mesmo com is_staff=False) acede e visualiza normalmente
        super_user = CustomUser.objects.create_user(
            email="super.admin@angoifood.ao",
            telemovel="+244923300399",
            nome="Super User",
            tipo_utilizador=CustomUser.TipoUtilizador.ADMIN,
            is_staff=False,
            is_superuser=True,
        )
        self.client.force_login(super_user)
        self.assertIn("/escolher-papel/", self.client.get("/").content.decode("utf-8"))
        self.assertEqual(self.client.get("/escolher-papel/").status_code, 200)

        # 5. API /api/v1/auth/profile/ devolve flags exatas is_staff e is_superuser
        cust_tok = str(RefreshToken.for_user(self.customer).access_token)
        sup_tok = str(RefreshToken.for_user(super_user).access_token)
        r_prof_cust = self.client.get("/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Bearer {cust_tok}")
        self.assertEqual(r_prof_cust.status_code, 200)
        self.assertFalse(r_prof_cust.json()["perfil"]["is_staff"])
        self.assertFalse(r_prof_cust.json()["perfil"]["is_superuser"])

        r_prof_sup = self.client.get("/api/v1/auth/profile/", HTTP_AUTHORIZATION=f"Bearer {sup_tok}")
        self.assertEqual(r_prof_sup.status_code, 200)
        self.assertFalse(r_prof_sup.json()["perfil"]["is_staff"])
        self.assertTrue(r_prof_sup.json()["perfil"]["is_superuser"])

    def test_regular_user_session_and_jwt_are_persistent(self) -> None:
        import json
        import time
        from rest_framework_simplejwt.tokens import AccessToken as SAccessToken, RefreshToken as SRefreshToken

        self.customer.set_password("PersistPass123!")
        self.customer.save(update_fields=["password"])

        r_login = self.client.post(
            "/api/v1/auth/login/",
            data=json.dumps({"identificador": self.customer.email, "password": "PersistPass123!"}),
            content_type="application/json",
        )
        self.assertEqual(r_login.status_code, 200)
        tokens = r_login.json()["tokens"]

        ref_obj = SRefreshToken(tokens["refresh"])
        ttl_seconds = int(ref_obj["exp"]) - int(ref_obj["iat"])
        self.assertGreaterEqual(ttl_seconds, 3600 * 86400)

        # Sincroniza sessao Web Django e confirma persistencia
        r_sync = self.client.post(
            "/api/v1/web-session/sync/",
            data={},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
        )
        self.assertEqual(r_sync.status_code, 200)
        self.assertIsNone(r_sync.json()["inactivity_timeout_seconds"])
        self.assertGreaterEqual(self.client.session.get_expiry_age(), 365 * 86400)
        self.assertNotIn("staff_last_activity_ts", self.client.session)

        # Refresh token devolve novo refresh igualmente persistente (~10 anos)
        r_ref = self.client.post(
            "/api/v1/auth/token/refresh/",
            data=json.dumps({"refresh": tokens["refresh"]}),
            content_type="application/json",
        )
        self.assertEqual(r_ref.status_code, 200, msg=r_ref.content.decode())
        self.assertFalse(r_ref.json()["is_staff_session"])
        new_ref = SRefreshToken(r_ref.json()["refresh"])
        self.assertGreaterEqual(int(new_ref["exp"]) - int(new_ref["iat"]), 3600 * 86400)

        # Simula 10 minutos sem interacao: utilizador comum permanece autenticado
        session = self.client.session
        session["custom_check_ts"] = time.time() - 600
        session.save()
        r_home = self.client.get("/perfil/")
        self.assertEqual(r_home.status_code, 200)
        self.assertIn("_auth_user_id", self.client.session)

    def test_staff_and_superuser_auto_logout_after_5_minutes_inactivity(self) -> None:
        import json
        import time
        from rest_framework_simplejwt.tokens import AccessToken as SAccessToken, RefreshToken as SRefreshToken

        super_user = CustomUser.objects.create_user(
            email="super.timeout@angoifood.ao",
            telemovel="+244923300388",
            nome="Super Timeout",
            tipo_utilizador=CustomUser.TipoUtilizador.ADMIN,
            is_staff=False,
            is_superuser=True,
        )
        for priv_user in (self.ops_admin, super_user):
            priv_user.set_password("AdminPass123!")
            priv_user.save(update_fields=["password"])

            r_login = self.client.post(
                "/api/v1/auth/login/",
                data=json.dumps({"identificador": priv_user.email, "password": "AdminPass123!"}),
                content_type="application/json",
            )
            self.assertEqual(r_login.status_code, 200)
            tokens = r_login.json()["tokens"]

            # JWT de staff/superuser tem vida curta de 5 minutos (300s)
            ref_obj = SRefreshToken(tokens["refresh"])
            acc_obj = SAccessToken(tokens["access"])
            self.assertLessEqual(int(ref_obj["exp"]) - int(ref_obj["iat"]), 310)
            self.assertLessEqual(int(acc_obj["exp"]) - int(acc_obj["iat"]), 310)

            # Sync cria timestamp de atividade e expiracao de 5 minutos
            r_sync = self.client.post(
                "/api/v1/web-session/sync/",
                data={},
                content_type="application/json",
                HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
            )
            self.assertEqual(r_sync.status_code, 200)
            self.assertEqual(r_sync.json()["inactivity_timeout_seconds"], 300)
            self.assertIn("staff_last_activity_ts", self.client.session)
            self.assertLessEqual(self.client.session.get_expiry_age(), 305)

            # Com 4 minutos sem atividade (240s <= 300s): continua ativo e renova timestamp
            sess = self.client.session
            sess["staff_last_activity_ts"] = time.time() - 240
            sess.save()
            r_ok = self.client.get("/escolher-papel/")
            self.assertEqual(r_ok.status_code, 200)
            self.assertGreater(self.client.session["staff_last_activity_ts"], time.time() - 15)

            # Com 5 minutos e 10 segundos sem atividade (310s > 300s):
            # 1) API retorna 401 sessao_expirada_inatividade e limpa sessao
            sess = self.client.session
            sess["staff_last_activity_ts"] = time.time() - 310
            sess.save()
            r_api_expired = self.client.get("/api/v1/auth/profile/")
            self.assertEqual(r_api_expired.status_code, 401)
            self.assertEqual(r_api_expired.json()["erro"], "sessao_expirada_inatividade")
            self.assertNotIn("_auth_user_id", self.client.session)

            # 2) Rota HTML redireciona para /entrar/?reason=staff_timeout quando excede 5 min
            self.client.force_login(priv_user)
            sess = self.client.session
            sess["staff_last_activity_ts"] = time.time() - 310
            sess.save()
            r_html_expired = self.client.get("/escolher-papel/")
            self.assertEqual(r_html_expired.status_code, 302)
            self.assertEqual(r_html_expired["Location"], "/entrar/?reason=staff_timeout")
            self.assertNotIn("_auth_user_id", self.client.session)

    def test_email_otp_survives_secret_key_change_and_verifies_end_to_end(self) -> None:
        import json
        import time
        from unittest.mock import patch
        from django.test import override_settings
        from apps.accounts.models import RegistoOTPEmail

        captured_codes: list[str] = []

        def fake_send(_self, _email: str, codigo: str) -> bool:
            captured_codes.append(str(codigo))
            return True

        with patch("apps.accounts.brevo_service.BrevoEmailService.enviar_email_otp", autospec=True, side_effect=fake_send):
            r_req = self.client.post(
                "/api/v1/auth/email/request/",
                data=json.dumps({"email": self.customer.email}),
                content_type="application/json",
            )
            self.assertEqual(r_req.status_code, 200, msg=r_req.content.decode())

            deadline = time.time() + 2.0
            while not captured_codes and time.time() < deadline:
                time.sleep(0.02)

        self.assertEqual(len(captured_codes), 1)
        codigo_emitido = captured_codes[0]
        self.assertRegex(codigo_emitido, r"^\d{6}$")

        reg = RegistoOTPEmail.objects.filter(email__iexact=self.customer.email).order_by("-criado_em").first()
        self.assertIsNotNone(reg)
        self.assertTrue(reg.codigo_hash.startswith("salted_sha256$"))

        # Mesmo que SECRET_KEY mude noutro worker ou apos reinicio do servidor, o OTP continua valido
        with override_settings(SECRET_KEY="chave-completamente-diferente-outro-worker-render"):
            r_ver = self.client.post(
                "/api/v1/auth/email/verify/",
                data=json.dumps({"email": self.customer.email, "codigo_otp": codigo_emitido}),
                content_type="application/json",
            )
        self.assertEqual(r_ver.status_code, 200, msg=r_ver.content.decode())
        self.assertTrue(r_ver.json().get("sucesso"))
        self.assertIn("access", r_ver.json().get("tokens", {}))

    def test_relogin_and_session_sync_after_staff_timeout_succeeds(self) -> None:
        import json
        import time

        self.ops_admin.set_password("AdminRelogin123!")
        self.ops_admin.save(update_fields=["password"])

        # Simula sessao antiga expirada no navegador de um Staff/Superuser
        self.client.force_login(self.ops_admin)
        sess = self.client.session
        sess["staff_last_activity_ts"] = time.time() - 600
        sess.save()

        # Novo login e imediata sincronizacao /api/v1/web-session/sync/ devem funcionar sem 401
        r_login = self.client.post(
            "/api/v1/auth/login/",
            data=json.dumps({"identificador": self.ops_admin.email, "password": "AdminRelogin123!"}),
            content_type="application/json",
        )
        self.assertEqual(r_login.status_code, 200, msg=r_login.content.decode())
        tokens = r_login.json()["tokens"]

        r_sync = self.client.post(
            "/api/v1/web-session/sync/",
            data={},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
        )
        self.assertEqual(r_sync.status_code, 200, msg=r_sync.content.decode())
        self.assertTrue(r_sync.json()["sucesso"])

        # Acesso imediato a perfil e /escolher-papel/ com nova sessao ativa
        r_prof = self.client.get(
            "/api/v1/auth/profile/",
            HTTP_AUTHORIZATION=f"Bearer {tokens['access']}",
        )
        self.assertEqual(r_prof.status_code, 200, msg=r_prof.content.decode())
        self.assertEqual(self.client.get("/escolher-papel/").status_code, 200)

        # Dois refreshes concorrentes com o mesmo refresh token nao causam 401 falso
        for _ in range(2):
            r_ref = self.client.post(
                "/api/v1/auth/token/refresh/",
                data=json.dumps({"refresh": tokens["refresh"]}),
                content_type="application/json",
            )
            self.assertEqual(r_ref.status_code, 200, msg=r_ref.content.decode())
            self.assertIn("access", r_ref.json())

    def test_pwa_installability_manifest_icons_and_script(self) -> None:
        import json
        import struct
        from pathlib import Path
        from django.conf import settings

        r_man = self.client.get("/manifest.json")
        self.assertEqual(r_man.status_code, 200)
        manifest = json.loads(r_man.content.decode("utf-8"))
        self.assertEqual(manifest["id"], "/")
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(len(manifest.get("shortcuts", [])) >= 2)

        icons = manifest.get("icons", [])
        png_192_any = [i for i in icons if i["src"].endswith("icon-192.png") and i["purpose"] == "any"]
        png_512_any = [i for i in icons if i["src"].endswith("icon-512.png") and i["purpose"] == "any"]
        png_maskable = [i for i in icons if i["purpose"] == "maskable" and i["type"] == "image/png"]
        self.assertTrue(png_192_any and png_512_any and len(png_maskable) >= 2)

        icons_dir = Path(settings.BASE_DIR) / "static" / "icons"
        for fname, expected_px in [
            ("icon-192.png", 192),
            ("icon-512.png", 512),
            ("icon-maskable-192.png", 192),
            ("icon-maskable-512.png", 512),
            ("apple-touch-icon.png", 180),
        ]:
            raw = (icons_dir / fname).read_bytes()
            self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
            w, h = struct.unpack(">II", raw[16:24])
            self.assertEqual((w, h), (expected_px, expected_px), msg=f"Icone {fname} com dimensoes incorretas")

        html = self.client.get("/").content.decode("utf-8")
        self.assertIn("/manifest.json", html)
        self.assertIn("apple-touch-icon.png", html)
        self.assertIn("apple-mobile-web-app-capable", html)
        self.assertIn("pwa_install.js", html)

    def test_mobile_first_zero_overflow_safeguards(self) -> None:
        from pathlib import Path
        from django.conf import settings

        base_dir = Path(settings.BASE_DIR)
        base_css = (base_dir / "static" / "css" / "base.css").read_text(encoding="utf-8")
        comp_css = (base_dir / "static" / "css" / "components.css").read_text(encoding="utf-8")
        admin_css = (base_dir / "static" / "css" / "custom_admin.css").read_text(encoding="utf-8")
        theme_tpl = (base_dir / "templates" / "custom_admin" / "theme_studio.html").read_text(encoding="utf-8")

        self.assertIn("overflow-x: clip;", base_css)
        self.assertIn("safe-area-inset-bottom", base_css)
        self.assertIn("search-filter-bar", base_css)
        self.assertIn("max-width: 165px;", base_css)
        self.assertIn("font-size: 16px;", base_css)
        self.assertIn("minmax(min(270px, 84vw), 1fr)", comp_css)
        self.assertIn("overflow-x: clip;", admin_css)
        self.assertNotIn("minmax(340px, 1fr)", theme_tpl)
        self.assertIn("minmax(min(340px, 100%), 1fr)", theme_tpl)

        home_html = self.client.get("/").content.decode("utf-8")
        self.assertIn("viewport-fit=cover", home_html)
        self.assertIn("search-filter-bar", home_html)
        self.assertNotIn("min-width:220px", home_html)

        self.client.force_login(self.ops_admin)
        admin_html = self.client.get("/painel-admin/").content.decode("utf-8")
        self.assertIn("viewport-fit=cover", admin_html)

    def test_role_based_registration_and_home_redirects(self) -> None:
        import json
        from pathlib import Path
        from django.conf import settings

        cases = [
            ("CLIENTE", "cli.redir@angoifood.ao", "923911001", "/"),
            ("PARCEIRO", "par.redir@angoifood.ao", "923911002", "/parceiro/terminal/"),
            ("ESTAFETA", "est.redir@angoifood.ao", "923911003", "/estafeta/radar/"),
        ]
        for role, email, phone, expected_redirect in cases:
            r = self.client.post(
                "/api/v1/auth/complete-registration/",
                data=json.dumps({
                    "nome": f"Teste {role}",
                    "email": email,
                    "telemovel": phone,
                    "data_nascimento": "1993-04-10",
                    "password": "Password123!",
                    "tipo_utilizador": role,
                    "termos_utilizacao": True,
                    "politica_privacidade": True,
                }),
                content_type="application/json",
            )
            self.assertEqual(r.status_code, 201, msg=r.content.decode())
            data = r.json()
            self.assertEqual(data["perfil"]["tipo_utilizador"], role)
            self.assertEqual(data["redirect_url"], expected_redirect)

        # Acesso direto a '/' autenticado redireciona Parceiro e Estafeta para seus respetivos painéis
        u_partner = CustomUser.objects.get(email="par.redir@angoifood.ao")
        self.client.force_login(u_partner)
        r_home_partner = self.client.get("/")
        self.assertEqual(r_home_partner.status_code, 302)
        self.assertEqual(r_home_partner["Location"], "/parceiro/terminal/")
        self.client.logout()

        u_courier = CustomUser.objects.get(email="est.redir@angoifood.ao")
        self.client.force_login(u_courier)
        r_home_courier = self.client.get("/")
        self.assertEqual(r_home_courier.status_code, 302)
        self.assertEqual(r_home_courier["Location"], "/estafeta/radar/")
        self.client.logout()

        u_cliente = CustomUser.objects.get(email="cli.redir@angoifood.ao")
        self.client.force_login(u_cliente)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.logout()

        self.client.force_login(self.ops_admin)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.logout()

        # Valida salvaguardas no JS contra ?next=/ errado no registo/login
        base_dir = Path(settings.BASE_DIR)
        auth_js = (base_dir / "static" / "js" / "core" / "auth.js").read_text(encoding="utf-8")
        auth_flow_js = (base_dir / "static" / "js" / "modules" / "auth_flow.js").read_text(encoding="utf-8")
        self.assertIn("isUrlCompatibleWithRole", auth_js)
        self.assertIn("getProfileUrlForRole", auth_js)
        self.assertIn("ignoreNext: true", auth_flow_js)

    def _criar_loja_e_item(self):
        from django.contrib.gis.geos import Point
        from apps.catalog.models import CategoriaItem, HorarioFuncionamento, ItemMenu, ParceiroLoja
        from datetime import time

        loja = ParceiroLoja.objects.create(
            nome="Restaurante Teste Cliente",
            nif=f"500{uuid.uuid4().hex[:6].upper()}",
            morada_texto="Ingombota, Luanda",
            contacto="+244923000777",
            licenca_sanitaria="LIC-WP-1",
            alvara="ALV-WP-1",
            geolocalizacao=Point(13.2345, -8.8123, srid=4326),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=loja,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59),
            )
        cat = CategoriaItem.objects.create(loja=loja, nome="Pratos Principais", ordem_exibicao=1)
        item = ItemMenu.objects.create(
            loja=loja,
            categoria=cat,
            nome="Mufete Especial",
            preco=250000,
            is_disponivel=True,
        )
        return loja, item

    def test_customer_coupon_single_use_and_checkout_confirm(self) -> None:
        """Cupão de uso único por cliente não pode ser reutilizado após confirmação do 1.º pedido."""
        import json
        from datetime import timedelta
        from django.utils import timezone
        from apps.promotions.models import CupaoDesconto
        from apps.orders.models import LinhaPedido

        loja, item = self._criar_loja_e_item()
        cupao = CupaoDesconto.objects.create(
            codigo="UNICO10",
            tipo_desconto=CupaoDesconto.TipoDesconto.PERCENTAGEM,
            valor=10,
            validade_inicio=timezone.now() - timedelta(days=1),
            validade_fim=timezone.now() + timedelta(days=30),
            limite_global_uso=50,
            limite_por_utilizador=1,
            montante_minimo_pedido=1000,
        )

        from datetime import date
        from django.contrib.gis.geos import Point
        from apps.accounts.models import Morada, PerfilConsentimento
        self.customer.data_nascimento = date(1995, 5, 10)
        self.customer.save(update_fields=["data_nascimento"])
        PerfilConsentimento.objects.update_or_create(
            utilizador=self.customer,
            defaults={"termos_utilizacao": True, "politica_privacidade": True},
        )
        Morada.objects.create(
            utilizador=self.customer,
            texto_endereco="Rua Rainha Ginga 99, Ingombota, Luanda",
            provincia="Luanda",
            municipio="Ingombota",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
        )

        tok = str(RefreshToken.for_user(self.customer).access_token)
        payload_preview = {
            "loja_id": str(loja.id),
            "itens": [{"item_id": str(item.id), "quantidade": 1, "opcoes": [], "notas": ""}],
            "cupao_codigo": cupao.codigo,
        }
        r_prev1 = self.client.post(
            "/api/v1/orders/checkout/preview/",
            data=json.dumps(payload_preview),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_prev1.status_code, 200, msg=r_prev1.content.decode())
        cot_id = r_prev1.json()["id_cotacao"]

        r_conf1 = self.client.post(
            "/api/v1/orders/checkout/confirm/",
            data=json.dumps({"id_cotacao": cot_id, "metodo_pagamento_id": "CARTEIRA_DIGITAL"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_conf1.status_code, 201, msg=r_conf1.content.decode())
        ped_id = r_conf1.json()["pedido"]["id"]
        linha = LinhaPedido.objects.filter(pedido_id=ped_id).first()
        self.assertIsNotNone(linha)
        self.assertEqual(linha.preco_unitario_historico, linha.preco_unitario_no_momento)

        # 2.º pedido com o mesmo cupão -> deve bloquear por limite_por_utilizador=1
        r_prev2 = self.client.post(
            "/api/v1/orders/checkout/preview/",
            data=json.dumps(payload_preview),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_prev2.status_code, 400, msg=r_prev2.content.decode())

    def test_customer_change_password_and_profile_morada_validation(self) -> None:
        """
        - ChangePasswordView bloqueia senha_atual vazia quando há senha utilizável.
        - CustomerProfileView.patch normaliza telemóvel e valida data_nascimento >= 18 anos.
        - MoradaSerializer rejeita coordenadas fora de limites geográficos e suporta PATCH.
        """
        import json
        from apps.accounts.models import Morada

        self.customer.set_password("CurrentPass123!")
        self.customer.save(update_fields=["password"])
        from datetime import date
        from django.contrib.gis.geos import Point
        from apps.accounts.models import Morada, PerfilConsentimento
        self.customer.data_nascimento = date(1995, 5, 10)
        self.customer.save(update_fields=["data_nascimento"])
        PerfilConsentimento.objects.update_or_create(
            utilizador=self.customer,
            defaults={"termos_utilizacao": True, "politica_privacidade": True},
        )
        Morada.objects.create(
            utilizador=self.customer,
            texto_endereco="Rua Rainha Ginga 99, Ingombota, Luanda",
            provincia="Luanda",
            municipio="Ingombota",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
        )

        tok = str(RefreshToken.for_user(self.customer).access_token)

        # 1. Tentativa sem senha_atual -> 400
        r_bypass = self.client.post(
            "/api/v1/auth/change-password/",
            data=json.dumps({"senha_atual": "", "nova_senha": "HackedPass456!"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_bypass.status_code, 400)
        self.assertEqual(r_bypass.json().get("erro"), "senha_atual_obrigatoria")

        # 2. Tentativa com senha_atual correta -> 200
        r_pw_ok = self.client.post(
            "/api/v1/auth/change-password/",
            data=json.dumps({"senha_atual": "CurrentPass123!", "nova_senha": "NewValidPass456!"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_pw_ok.status_code, 200)

        # 3. Perfil rejeita menor de idade e normaliza telemóvel
        r_minor = self.client.patch(
            "/api/v1/auth/profile/",
            data=json.dumps({"data_nascimento": "2018-01-01"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_minor.status_code, 400)

        r_prof_ok = self.client.patch(
            "/api/v1/auth/profile/",
            data=json.dumps({"telemovel": "923 666 777", "localizacao_segundo_plano": True}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_prof_ok.status_code, 200, msg=r_prof_ok.content.decode())
        self.assertEqual(r_prof_ok.json()["perfil"]["telemovel"], "+244923666777")
        self.assertTrue(r_prof_ok.json()["consentimentos"]["localizacao_segundo_plano"])

        # 4. Morada rejeita lat > 90 e permite criar + editar via PATCH
        r_bad_coord = self.client.post(
            "/api/v1/auth/moradas/",
            data=json.dumps({"texto_endereco": "Morada Inválida", "latitude": 120.0, "longitude": 13.2}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_bad_coord.status_code, 400)

        r_addr = self.client.post(
            "/api/v1/auth/moradas/",
            data=json.dumps({"texto_endereco": "Maianga, Luanda", "latitude": -8.83, "longitude": 13.23}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_addr.status_code, 201)
        addr_id = r_addr.json()["id"]

        r_addr_patch = self.client.patch(
            f"/api/v1/auth/moradas/{addr_id}/",
            data=json.dumps({"texto_endereco": "Maianga Atualizada", "latitude": -8.84, "longitude": 13.24}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_addr_patch.status_code, 200)
        self.assertEqual(r_addr_patch.json()["texto_endereco"], "Maianga Atualizada")

    def test_customer_order_rating_and_cancellation_refund(self) -> None:
        """
        - avaliar rejeita pedido não entregue, aceita 1.ª avaliação (loja + estafeta) e bloqueia duplicada.
        - cancelar pedido pago online regista reembolso idempotente no LivroRazaoLedger e marca Entrega como FALHOU.
        """
        import json
        from apps.finance.models import LivroRazaoLedger
        from apps.logistics.models import Entrega, Estafeta
        from apps.orders.models import Pedido

        loja, _item = self._criar_loja_e_item()
        est_user = CustomUser.objects.create_user(
            email="est.rate@angoifood.ao",
            telemovel="+244923999111",
            nome="Estafeta Avaliado",
            tipo_utilizador=CustomUser.TipoUtilizador.ESTAFETA,
        )
        estafeta = Estafeta.objects.create(
            utilizador=est_user,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            carta_conducao="CC-RATE-1",
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
        )

        ped_cancel = Pedido.objects.create(
            cliente=self.customer,
            loja=loja,
            subtotal=500000,
            taxa_entrega=50000,
            taxa_servico=25000,
            total_cobrado=575000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTEIRA_DIGITAL,
            estado=Pedido.EstadoPedido.AGUARDA_PARCEIRO,
        )
        ent_cancel = Entrega.objects.create(pedido=ped_cancel, distancia_metros=1500)

        from datetime import date
        from django.contrib.gis.geos import Point
        from apps.accounts.models import Morada, PerfilConsentimento
        self.customer.data_nascimento = date(1995, 5, 10)
        self.customer.save(update_fields=["data_nascimento"])
        PerfilConsentimento.objects.update_or_create(
            utilizador=self.customer,
            defaults={"termos_utilizacao": True, "politica_privacidade": True},
        )
        Morada.objects.create(
            utilizador=self.customer,
            texto_endereco="Rua Rainha Ginga 99, Ingombota, Luanda",
            provincia="Luanda",
            municipio="Ingombota",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
        )

        tok = str(RefreshToken.for_user(self.customer).access_token)

        # 1. Não pode avaliar pedido pendente
        r_rate_early = self.client.post(
            f"/api/v1/orders/{ped_cancel.id}/avaliar/",
            data=json.dumps({"estrelas": 5}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_rate_early.status_code, 400)
        self.assertEqual(r_rate_early.json().get("erro"), "ORDER_NOT_DELIVERED")

        # 2. Cancelar pedido pago online cria reembolso no Ledger e atualiza Entrega
        r_canc = self.client.post(
            f"/api/v1/orders/{ped_cancel.id}/cancelar/",
            data=json.dumps({"motivo": "Teste de cancelamento"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_canc.status_code, 200, msg=r_canc.content.decode())
        self.assertTrue(r_canc.json().get("reembolso_registado"))
        ent_cancel.refresh_from_db()
        self.assertEqual(ent_cancel.estado_logistico, Entrega.EstadoEntrega.FALHOU)
        self.assertEqual(
            LivroRazaoLedger.objects.filter(
                referencia_pedido=ped_cancel,
                conta_origem=LivroRazaoLedger.ContaContabil.PLATAFORMA,
                conta_destino=LivroRazaoLedger.ContaContabil.CLIENTE,
            ).count(),
            1,
        )

        # 3. Pedido ENTREGUE aceita 1 avaliação (loja + estafeta) e bloqueia a 2.ª
        ped_entregue = Pedido.objects.create(
            cliente=self.customer,
            loja=loja,
            subtotal=500000,
            taxa_entrega=50000,
            taxa_servico=25000,
            total_cobrado=575000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTEIRA_DIGITAL,
            estado=Pedido.EstadoPedido.ENTREGUE,
        )
        Entrega.objects.create(
            pedido=ped_entregue,
            estafeta=estafeta,
            estado_logistico=Entrega.EstadoEntrega.ENTREGUE,
            distancia_metros=1500,
        )

        r_rate_ok = self.client.post(
            f"/api/v1/orders/{ped_entregue.id}/avaliar/",
            data=json.dumps({"estrelas": 4, "estrelas_estafeta": 3, "comentario": "Bom atendimento"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_rate_ok.status_code, 200, msg=r_rate_ok.content.decode())
        self.assertEqual(r_rate_ok.json().get("estrelas"), 4)
        self.assertEqual(r_rate_ok.json().get("estrelas_estafeta"), 3)
        self.assertIsNotNone(r_rate_ok.json().get("novo_score_estafeta"))

        r_ord_detail = self.client.get(
            f"/api/v1/orders/{ped_entregue.id}/",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_ord_detail.status_code, 200)
        self.assertTrue(r_ord_detail.json().get("ja_avaliado"))

        r_rate_dup = self.client.post(
            f"/api/v1/orders/{ped_entregue.id}/avaliar/",
            data=json.dumps({"estrelas": 1}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {tok}",
        )
        self.assertEqual(r_rate_dup.status_code, 400)
        self.assertEqual(r_rate_dup.json().get("erro"), "ALREADY_RATED")

    def test_ops_risk_hardening_and_audit_log(self) -> None:
        """Centro de Risco impede auto-suspensão, reatribuição de pedido entregue e regista AdminAuditLog."""
        import json
        from core.models import AdminAuditLog
        from apps.logistics.models import Estafeta
        from apps.orders.models import Pedido

        loja, _ = self._criar_loja_e_item()
        est_user = CustomUser.objects.create_user(
            email="est.ops@angoifood.ao",
            telemovel="+244923888999",
            nome="Estafeta Ops",
            tipo_utilizador=CustomUser.TipoUtilizador.ESTAFETA,
        )
        estafeta = Estafeta.objects.create(
            utilizador=est_user,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            carta_conducao="CC-OPS-1",
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
        )
        ped_done = Pedido.objects.create(
            cliente=self.customer,
            loja=loja,
            subtotal=250000,
            taxa_entrega=50000,
            taxa_servico=10000,
            total_cobrado=310000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTAO,
            estado=Pedido.EstadoPedido.ENTREGUE,
        )

        ops_tok = str(RefreshToken.for_user(self.ops_admin).access_token)

        r_self = self.client.post(
            "/api/v1/ops/risk/suspend-account/",
            data=json.dumps({"utilizador_id": str(self.ops_admin.id), "motivo": "Teste de auto-suspensão inválido"}),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {ops_tok}",
        )
        self.assertEqual(r_self.status_code, 400)

        r_term = self.client.post(
            "/api/v1/ops/risk/force-reassign/",
            data=json.dumps({
                "pedido_id": str(ped_done.id),
                "novo_estafeta_id": str(estafeta.id),
                "motivo_auditoria": "Tentativa em pedido entregue",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {ops_tok}",
        )
        self.assertEqual(r_term.status_code, 400)

        r_bl = self.client.post(
            "/api/v1/ops/risk/blacklist/",
            data=json.dumps({
                "tipo_identificador": "IP_ADDRESS",
                "valor_identificador": "203.0.113.99",
                "motivo": "Atividade fraudulenta comprovada em múltiplos pedidos.",
            }),
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {ops_tok}",
        )
        self.assertEqual(r_bl.status_code, 201)
        self.assertTrue(
            AdminAuditLog.objects.filter(app_label="orders", model_name="listabloqueioimutavel", action_type="CREATE").exists()
        )
