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
            "/escolher-papel/",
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
        resp = self.client.get("/api/v1/health/?diagnostics=true")
        self.assertIn(resp.status_code, (200, 503))
        data = resp.json()
        self.assertIn("database", data)
        self.assertIn("engine", data["database"])
