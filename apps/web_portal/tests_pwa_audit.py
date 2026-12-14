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

        # 3. Bootstrap cacheado na segunda chamada HTML usa <= 2 queries
        with CaptureQueriesContext(connection) as ctx_html1:
            self.client.get("/")
        with CaptureQueriesContext(connection) as ctx_html2:
            self.client.get("/entrar/")
        self.assertLessEqual(len(ctx_html2), 2, f"Bootstrap não reutilizou cache: {len(ctx_html2)} queries")

    def test_smart_cache_signal_invalidation_and_compression_headers(self):
        from decimal import Decimal
        from django.contrib.gis.geos import Point
        from django.core.cache import cache
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from apps.accounts.models import CustomUser
        from apps.catalog.models import CategoriaItem, ItemMenu, ParceiroLoja

        cache.clear()

        user_p = CustomUser.objects.create_user(
            telemovel="+244923888999",
            email="cache.signal@angoifood.ao",
            nome="Restaurante Cache Signal",
            estado=CustomUser.EstadoConta.ATIVO,
        )
        loja = ParceiroLoja.objects.create(
            nome="Restaurante Sabor Cache",
            proprietario=user_p,
            nif="5001122334",
            morada_texto="Luanda, Angola",
            provincia="Luanda",
            contacto="+244923888999",
            licenca_sanitaria="LIC-CACHE-01",
            alvara="ALV-CACHE-01",
            geolocalizacao=Point(13.2345, -8.8123, srid=4326),
            raio_entrega_km=Decimal("8.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )
        cat = CategoriaItem.objects.create(loja=loja, nome="Pratos Quentes", ordem_exibicao=1)
        item = ItemMenu.objects.create(
            loja=loja,
            categoria=cat,
            nome="Mufete Cache Especial",
            descricao="Peixe grelhado",
            preco=350000,
            is_disponivel=True,
        )

        # 1. Cache Hit no /menu/ (segunda chamada usa <= 2 queries: apenas lookup da loja + horarios)
        import gzip

        menu_url = f"/api/v1/catalog/stores/{loja.id}/menu/"
        r1 = self.client.get(menu_url, HTTP_ACCEPT_ENCODING="gzip, deflate, br")
        self.assertEqual(r1.status_code, 200)
        self.assertIn("public", r1.get("Cache-Control", ""))
        self.assertEqual(r1.get("Content-Encoding"), "gzip")
        r1_data = json.loads(gzip.decompress(r1.content).decode("utf-8"))
        self.assertEqual(r1_data["categorias"][0]["itens"][0]["preco"], 350000)

        with CaptureQueriesContext(connection) as ctx_menu_hit:
            r2 = self.client.get(menu_url)
            self.assertEqual(r2.status_code, 200)
        self.assertLessEqual(len(ctx_menu_hit), 2, f"Menu não leu cache: {len(ctx_menu_hit)} queries")

        # 2. Alterar preço via ORM dispara Django Signal e invalida cache instantaneamente
        item.preco = 420000
        item.save(update_fields=["preco"])

        r3 = self.client.get(menu_url)
        self.assertEqual(r3.status_code, 200)
        self.assertEqual(r3.json()["categorias"][0]["itens"][0]["preco"], 420000)

        # 3. Indisponibilidade via Signal remove imediatamente de /api/v1/catalog/products/
        r_prod1 = self.client.get("/api/v1/catalog/products/?provincia=TODAS")
        self.assertEqual(r_prod1.status_code, 200)
        self.assertTrue(any(p["id"] == str(item.id) for p in r_prod1.json()["results"]))

        item.is_disponivel = False
        item.save(update_fields=["is_disponivel"])

        r_prod2 = self.client.get("/api/v1/catalog/products/?provincia=TODAS")
        self.assertEqual(r_prod2.status_code, 200)
        self.assertFalse(any(p["id"] == str(item.id) for p in r_prod2.json()["results"]))

        # 4. Cache Hit em /stores/ (descoberta) e /geo/provincias/ (com redução de queries)
        stores_url = "/api/v1/catalog/stores/?lat=-8.8123&lng=13.2345&provincia=Luanda"
        rs1 = self.client.get(stores_url)
        self.assertEqual(rs1.status_code, 200)
        self.assertIn("public", rs1.get("Cache-Control", ""))
        with CaptureQueriesContext(connection) as ctx_stores_hit:
            rs2 = self.client.get(stores_url)
            self.assertEqual(rs2.status_code, 200)
        self.assertEqual(len(ctx_stores_hit), 0, f"Stores não leu cache: {len(ctx_stores_hit)} queries")

        # 5. Cache-Control: rotas públicas vs rotas transacionais privadas vs PWA
        r_geo = self.client.get("/api/v1/geo/provincias/", HTTP_ACCEPT_ENCODING="gzip")
        self.assertEqual(r_geo.status_code, 200)
        self.assertIn("public", r_geo.get("Cache-Control", ""))
        self.assertEqual(r_geo.get("Content-Encoding"), "gzip")
        with CaptureQueriesContext(connection) as ctx_geo_hit:
            r_geo2 = self.client.get("/api/v1/geo/provincias/")
            self.assertEqual(r_geo2.status_code, 200)
        self.assertEqual(len(ctx_geo_hit), 0, f"Provincias não leu cache: {len(ctx_geo_hit)} queries")

        r_cart = self.client.get("/api/v1/cart/")
        self.assertIn("no-store", r_cart.get("Cache-Control", ""))

        r_home = self.client.get("/")
        self.assertIn("no-store", r_home.get("Cache-Control", ""))

        r_sw = self.client.get("/sw.js")
        self.assertIn("no-store", r_sw.get("Cache-Control", ""))
        r_manifest = self.client.get("/manifest.json")
        self.assertEqual(r_manifest.get("Cache-Control"), "no-cache")

    def test_async_task_dispatcher_fallback_and_retry_policies(self):
        import tempfile
        import time
        from unittest.mock import patch
        from django.test import override_settings
        from core.async_tasks import dispatch_async_task
        from apps.accounts.tasks import task_enviar_email_generico, task_enviar_email_otp
        from apps.catalog.tasks import task_apagar_ficheiro_r2_por_url, task_persistir_backup_midia_bd
        from apps.orders.tasks import task_notificar_novo_pedido_restaurante_email
        from apps.accounts.models import CustomUser

        # 1. Políticas de retry automático em todas as novas @shared_task
        for t in (
            task_enviar_email_otp,
            task_enviar_email_generico,
            task_notificar_novo_pedido_restaurante_email,
            task_apagar_ficheiro_r2_por_url,
            task_persistir_backup_midia_bd,
        ):
            self.assertTrue(getattr(t, "autoretry_for", None), f"{t.name} sem autoretry_for")
            self.assertTrue(getattr(t, "retry_backoff", False), f"{t.name} sem retry_backoff")

        # 2. Fallback seguro sem Redis / com erro de broker não gera exceção HTTP 500
        chamados: list[str] = []

        def _fake_io_task(*, msg: str) -> None:
            chamados.append(msg)

        with override_settings(CELERY_BROKER_AVAILABLE=False):
            ok = dispatch_async_task(
                _fake_io_task,
                kwargs={"msg": "fallback_ok"},
                on_commit=False,
                fallback_in_thread=True,
            )
            self.assertTrue(ok)
            deadline = time.time() + 2.0
            while not chamados and time.time() < deadline:
                time.sleep(0.02)
            self.assertEqual(chamados, ["fallback_ok"])

        # 3. RequestPasswordResetLinkView despacha e-mail assíncrono sem AttributeError
        from rest_framework.test import APIClient

        u = CustomUser.objects.create_user(
            telemovel="+244923444555",
            email="reset.async@angoifood.ao",
            nome="Utilizador Reset Async",
            estado=CustomUser.EstadoConta.ATIVO,
        )
        api_cli = APIClient()
        api_cli.force_authenticate(user=u)
        with patch("apps.accounts.brevo_service.BrevoEmailService.enviar_email_generico", return_value=True) as mock_gen:
            r_reset = api_cli.post(
                "/api/v1/auth/password-reset/send-link/",
                {},
                format="json",
            )
            self.assertEqual(r_reset.status_code, 200)
            self.assertTrue(r_reset.json().get("sucesso"))
            deadline = time.time() + 2.0
            while not mock_gen.called and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(mock_gen.called)

        # 4. MediaStreamView serve via FileResponse (full) e StreamingHttpResponse (206 Range)
        with tempfile.TemporaryDirectory() as tmp_base:
            full_dir = os.path.join(tmp_base, "media", "test_stream")
            os.makedirs(full_dir, exist_ok=True)
            full_file = os.path.join(full_dir, "sample.mp4")
            with open(full_file, "wb") as f:
                f.write(b"0123456789ABCDEF")
            with override_settings(BASE_DIR=tmp_base):
                r_full = self.client.get("/media/test_stream/sample.mp4")
                self.assertEqual(r_full.status_code, 200)
                self.assertEqual(b"".join(r_full.streaming_content), b"0123456789ABCDEF")
                r_full.close()

                r_range = self.client.get("/media/test_stream/sample.mp4", HTTP_RANGE="bytes=0-3")
                self.assertEqual(r_range.status_code, 206)
                self.assertEqual(b"".join(r_range.streaming_content), b"0123")
                self.assertEqual(r_range.get("Content-Range"), "bytes 0-3/16")
                r_range.close()

    def test_frontend_webp_pipeline_non_blocking_head_and_sw_swr(self):
        import io
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from core.image_optimizer import otimizar_imagem_para_webp

        # 1. Pipeline automático converte PNG/JPEG grande para WebP redimensionado
        buf = io.BytesIO()
        img = Image.new("RGB", (2400, 1800), color=(255, 118, 34))
        for x in range(0, 2400, 40):
            img.putpixel((x, x % 1800), (24, 28, 46))
        img.save(buf, format="PNG")
        orig_bytes = buf.getvalue()
        up = SimpleUploadedFile("prato.png", orig_bytes, content_type="image/png")

        opt_file, ext, ct = otimizar_imagem_para_webp(up, destino="catalogo", ext_atual=".png")
        self.assertEqual(ext, ".webp")
        self.assertEqual(ct, "image/webp")
        self.assertLess(opt_file.size, len(orig_bytes))
        with Image.open(opt_file) as out_img:
            self.assertLessEqual(max(out_img.size), 1200)

        # PDF não é convertido
        pdf = SimpleUploadedFile("alvara.pdf", b"%PDF-1.4 sample", content_type="application/pdf")
        same_f, same_ext, same_ct = otimizar_imagem_para_webp(pdf, destino="alvara", ext_atual=".pdf")
        self.assertEqual(same_ext, ".pdf")
        self.assertEqual(same_ct, "application/pdf")
        self.assertEqual(same_f, pdf)

        # 2. Templates base usam defer em Leaflet + scripts core (sem JS bloqueante no <head>)
        r_home = self.client.get("/")
        self.assertEqual(r_home.status_code, 200)
        html_home = r_home.content.decode("utf-8")
        self.assertIn('leaflet.js" crossorigin="" defer', html_home)
        self.assertIn('loading="lazy" decoding="async"', html_home)
        self.assertNotIn("@import url(", open(
            os.path.join(settings.BASE_DIR, "static", "css", "pwa_tokens.css"), encoding="utf-8"
        ).read())

        # 3. Service Worker usa Stale-While-Revalidate + ignoreSearch e inclui ícones maskable
        r_sw = self.client.get("/sw.js")
        self.assertEqual(r_sw.status_code, 200)
        sw_txt = r_sw.content.decode("utf-8")
        self.assertIn("ango-ifood-web-v29", sw_txt)
        self.assertIn("staleWhileRevalidate", sw_txt)
        self.assertIn("ignoreSearch: true", sw_txt)
        self.assertIn("/static/icons/icon-maskable-192.png", sw_txt)
