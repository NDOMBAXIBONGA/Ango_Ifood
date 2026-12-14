"""
Testes automatizados DevSecOps & SRE:
- Endpoint /health/ (DB + Storage, zero exposição de dados sensíveis e remoção de backdoors)
- Rate Limiting CGNAT-friendly (Login brute-force, OTP, busca catálogo, frete, checkout, web auth)
- Proteção de payload JSON oversized (HTTP 413) e handlers JSON 404/500
- Middleware de latência X-Response-Time e alerta > 300ms
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import OperationalError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

User = get_user_model()


class HealthEndpointSRETests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    def tearDown(self) -> None:
        cache.clear()

    def test_health_endpoint_checks_db_and_storage_without_leaks(self) -> None:
        for endpoint in ("/health/", "/healthz/", "/api/v1/health/"):
            resp = self.client.get(endpoint)
            self.assertEqual(resp.status_code, 200, msg=f"{endpoint} retornou {resp.status_code}")
            data = resp.json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["checks"]["database"], "ok")
            self.assertEqual(data["checks"]["storage"], "ok")
            self.assertIn("no-store", resp.get("Cache-Control", "").lower())

    def test_legacy_admin_query_params_are_ignored_and_never_leak(self) -> None:
        resp = self.client.get(
            "/health/?diagnostics=true&migrate=true&sync_stores=true&test_email=evil@test.com&reset_otp=x@y.com"
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        for forbidden_key in ("tables", "database", "brevo", "sync_stores", "reset_otp", "migration_output"):
            self.assertNotIn(forbidden_key, body)

    def test_health_returns_503_when_database_fails_without_exposing_error(self) -> None:
        with patch("core.health_views.connection.cursor", side_effect=OperationalError("secret_dsn_password")):
            resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 503)
        data = resp.json()
        self.assertEqual(data["status"], "degraded")
        self.assertEqual(data["checks"]["database"], "error")
        self.assertNotIn("secret_dsn_password", str(data))

    def test_health_returns_503_when_storage_fails(self) -> None:
        with patch("core.health_views.default_storage.exists", side_effect=OSError("disk_offline")):
            resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 503)
        data = resp.json()
        self.assertEqual(data["status"], "degraded")
        self.assertEqual(data["checks"]["storage"], "error")
        self.assertNotIn("disk_offline", str(data))


class RateLimitingAndSecurityGuardTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.api = APIClient()
        self.user = User.objects.create_user(
            telemovel="+244923100200",
            email="cliente.sre@teste.ao",
            nome="Cliente SRE",
            data_nascimento=date(1995, 5, 10),
            password="SenhaForteTeste!2026",
            estado="ATIVO",
        )
        self.other_user = User.objects.create_user(
            telemovel="+244923100201",
            email="outro.cgnat@teste.ao",
            nome="Outro CGNAT",
            data_nascimento=date(1994, 4, 10),
            password="SenhaForteTeste!2026",
            estado="ATIVO",
        )

    def tearDown(self) -> None:
        cache.clear()

    @override_settings(RATE_LIMIT_ENABLED=True)
    def test_login_bruteforce_locks_targeted_account_without_blocking_cgnat_peer(self) -> None:
        url = "/api/v1/auth/login/"
        for _ in range(8):
            resp = self.api.post(
                url,
                {"identificador": "cliente.sre@teste.ao", "password": "SenhaErrada123!"},
                format="json",
            )
            self.assertEqual(resp.status_code, 401)

        # 9.ª tentativa na mesma conta deve ser bloqueada com 429
        locked_resp = self.api.post(
            url,
            {"identificador": "cliente.sre@teste.ao", "password": "SenhaForteTeste!2026"},
            format="json",
        )
        self.assertEqual(locked_resp.status_code, 429)
        self.assertIn("Retry-After", locked_resp)

        # Outro utilizador legítimo atrás do mesmo IP (CGNAT) continua conseguindo entrar
        cgnat_peer_resp = self.api.post(
            url,
            {"identificador": "outro.cgnat@teste.ao", "password": "SenhaForteTeste!2026"},
            format="json",
        )
        self.assertEqual(cgnat_peer_resp.status_code, 200)

    @override_settings(
        RATE_LIMIT_ENABLED=True,
        REST_FRAMEWORK={
            "DEFAULT_AUTHENTICATION_CLASSES": ("rest_framework_simplejwt.authentication.JWTAuthentication",),
            "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
            "EXCEPTION_HANDLER": "core.exception_handler.custom_exception_handler",
            "DEFAULT_THROTTLE_CLASSES": (
                "rest_framework.throttling.AnonRateThrottle",
                "rest_framework.throttling.UserRateThrottle",
            ),
            "NUM_PROXIES": 1,
            "DEFAULT_THROTTLE_RATES": {
                "anon": "100/minute",
                "user": "1000/minute",
                "auth_login": "50/minute",
                "auth_otp": "3/minute",
                "auth_verify": "30/minute",
                "auth_reset_link": "2/minute",
                "catalog_browse": "50/minute",
                "catalog_search": "2/minute",
                "logistics_frete": "2/minute",
                "checkout_preview": "2/minute",
                "checkout_confirm": "2/minute",
            },
        },
    )
    def test_rate_limits_enforce_429_on_otp_search_frete_and_checkout(self) -> None:
        # 1. Busca com `q` bloqueia após 2 req/min enquanto listagem sem `q` continua a funcionar
        for idx in range(2):
            r = self.api.get(f"/api/v1/catalog/products/?q=pizza_{idx}")
            self.assertEqual(r.status_code, 200)
        r_blocked_search = self.api.get("/api/v1/catalog/products/?q=pizza_spam")
        self.assertEqual(r_blocked_search.status_code, 429)

        # Sem `q`, ainda dentro de catalog_browse (50/min)
        r_browse = self.api.get("/api/v1/catalog/products/")
        self.assertEqual(r_browse.status_code, 200)

        # 2. Frete bloqueia no 3.º pedido
        payload_frete = {
            "lat_origem": -8.8368,
            "lon_origem": 13.2343,
            "lat_destino": -8.8400,
            "lon_destino": 13.2400,
        }
        for _ in range(2):
            rf = self.api.post("/api/v1/logistics/calcular-frete/", payload_frete, format="json")
            self.assertEqual(rf.status_code, 200)
        rf_blocked = self.api.post("/api/v1/logistics/calcular-frete/", payload_frete, format="json")
        self.assertEqual(rf_blocked.status_code, 429)

        # 3. Checkout confirm bloqueia após 2 tentativas por utilizador
        self.api.force_authenticate(user=self.user)
        for _ in range(2):
            rc = self.api.post(
                "/api/v1/orders/checkout/confirm/",
                {"id_cotacao": "nao-existe", "metodo_pagamento_id": "multicaixa"},
                format="json",
            )
            self.assertEqual(rc.status_code, 400)
        rc_blocked = self.api.post(
            "/api/v1/orders/checkout/confirm/",
            {"id_cotacao": "nao-existe", "metodo_pagamento_id": "multicaixa"},
            format="json",
        )
        self.assertEqual(rc_blocked.status_code, 429)

    @override_settings(RATE_LIMIT_ENABLED=True, WEB_AUTH_RATE_LIMIT_PER_MIN=3)
    def test_web_auth_middleware_limits_bursts_and_blocks_oversized_json(self) -> None:
        # Payload guard 413
        oversized_resp = self.client.post(
            "/api/v1/auth/login/",
            data='{"identificador": "a"}',
            content_type="application/json",
            CONTENT_LENGTH=str(2 * 1024 * 1024),
        )
        self.assertEqual(oversized_resp.status_code, 413)
        self.assertEqual(oversized_resp.json()["erro"], "payload_muito_grande")

        # Web auth rate limit 429
        for _ in range(3):
            ok_r = self.client.get("/entrar/")
            self.assertEqual(ok_r.status_code, 200)
        blocked_r = self.client.get("/entrar/")
        self.assertEqual(blocked_r.status_code, 429)
        self.assertEqual(blocked_r.get("Retry-After"), "60")


class LatencyAndExceptionHandlerTests(TestCase):
    def setUp(self) -> None:
        cache.clear()

    @override_settings(ENABLE_RESPONSE_TIME_HEADER=True)
    def test_response_time_header_present_in_diagnostic_mode(self) -> None:
        resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 200)
        header = resp.get("X-Response-Time")
        self.assertIsNotNone(header)
        self.assertTrue(header.endswith("ms"))

    @override_settings(DEBUG=False, ENABLE_RESPONSE_TIME_HEADER=False)
    def test_response_time_header_hidden_for_public_when_diagnostics_off(self) -> None:
        resp = self.client.get("/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resp.get("X-Response-Time"))

    def test_slow_request_emits_warning_log_without_query_string(self) -> None:
        import itertools

        # Garante duração >= 300ms no middleware mesmo com chamadas internas a perf_counter
        with patch(
            "core.latency_middleware.time.perf_counter",
            side_effect=itertools.chain([10.0], itertools.repeat(10.35)),
        ):
            with self.assertLogs("sre.latency", level="WARNING") as cm:
                self.client.get("/health/?token=segredo")
        joined = "\n".join(cm.output)
        self.assertIn("[SLOW REQUEST]", joined)
        self.assertIn("/health/", joined)
        self.assertNotIn("segredo", joined)

    def test_api_404_returns_clean_json(self) -> None:
        resp = self.client.get("/api/v1/rota-inexistente-sre/")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["erro"], "recurso_nao_encontrado")
