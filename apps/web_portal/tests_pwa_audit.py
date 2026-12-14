import json
import os
import re
import glob
from django.conf import settings
from django.test import TestCase, Client


class PWAAuditSmokeTest(TestCase):
    """Testes automatizados de auditoria PWA, rotas, templates e estáticos."""

    def setUp(self):
        self.client = Client()

    def test_pwa_manifest_and_service_worker(self):
        resp_m = self.client.get("/manifest.json")
        self.assertEqual(resp_m.status_code, 200)
        data = json.loads(resp_m.content)
        self.assertEqual(data.get("display"), "standalone")
        self.assertEqual(data.get("theme_color"), "#FF7622")
        self.assertTrue(len(data.get("icons", [])) >= 4)

        resp_sw = self.client.get("/sw.js")
        self.assertEqual(resp_sw.status_code, 200)
        self.assertIn(b"CACHE_NAME", resp_sw.content)

    def test_all_portal_routes_return_200(self):
        routes = [
            "/entrar/",
            "/registar/",
            "/redefinir-senha/",
            "/",
            "/moradas/",
            "/carrinho/",
            "/checkout/",
            "/pedidos/",
            "/perfil/",
            "/ajuda/",
            "/parceiro/terminal/",
            "/parceiro/cardapio/",
            "/parceiro/vitrine/",
            "/parceiro/horarios/",
            "/parceiro/perfil/",
            "/estafeta/radar/",
            "/estafeta/entregas/",
            "/estafeta/carteira/",
            "/estafeta/perfil/",
        ]
        for route in routes:
            with self.subTest(route=route):
                resp = self.client.get(route)
                self.assertIn(resp.status_code, (200, 302), f"Rota {route} retornou {resp.status_code}")

    def test_public_catalog_and_geo_apis(self):
        for url in [
            "/api/v1/catalog/stores/?lat=-8.8368&lng=13.2343&provincia=TODAS",
            "/api/v1/catalog/products/?provincia=TODAS",
            "/api/v1/geo/provincias/",
        ]:
            with self.subTest(url=url):
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200, f"API {url} retornou {resp.status_code}")

    def test_no_missing_static_assets_in_templates(self):
        base_dir = str(settings.BASE_DIR)
        missing = []
        for tpl in glob.glob(os.path.join(base_dir, "templates", "web_portal", "**", "*.html"), recursive=True):
            content = open(tpl, encoding="utf-8").read()
            for asset in re.findall(r"static\s+['\"]([^'\"]+)['\"]", content):
                if not os.path.exists(os.path.join(base_dir, "static", asset)):
                    missing.append((os.path.relpath(tpl, base_dir), asset))
        self.assertEqual(missing, [], f"Ficheiros estáticos em falta: {missing}")

    def test_orm_query_budgets_eliminated_n_plus_one(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        # 1. /api/v1/geo/provincias/ deve fazer <= 4 queries (antes fazia 20+)
        with CaptureQueriesContext(connection) as ctx_prov:
            resp = self.client.get("/api/v1/geo/provincias/")
            self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(len(ctx_prov), 4, f"Excesso de queries em provincias: {len(ctx_prov)}")

        # 2. /api/v1/catalog/products/ deve usar <= 5 queries constantes
        with CaptureQueriesContext(connection) as ctx_prod:
            resp = self.client.get("/api/v1/catalog/products/?provincia=TODAS&limit=60")
            self.assertEqual(resp.status_code, 200)
        self.assertLessEqual(len(ctx_prod), 5, f"Excesso de queries em products: {len(ctx_prod)}")

        # 3. Bootstrap cacheado na segunda chamada HTML usa 0 queries no context processor
        with CaptureQueriesContext(connection) as ctx_html1:
            self.client.get("/")
        with CaptureQueriesContext(connection) as ctx_html2:
            self.client.get("/entrar/")
        self.assertLessEqual(len(ctx_html2), 2, f"Bootstrap não reutilizou cache: {len(ctx_html2)} queries")
