"""
Testes Unitários e de Integração para Verificação de PIN e Ausência de Cliente ('logistics').
Valida as regras de negócio:
- RN-095: Verificação criptográfica do PIN de 4 dígitos e registo de prova GPS PostGIS;
- RN-096: Tolerância de espera de 7 minutos (420s) antes de permitir reporte de ausência;
- RN-097: Encerramento como FALHA_ENTREGA por culpa do cliente, retenção de valor e pagamento ao estafeta.
"""
from decimal import Decimal
import uuid

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.catalog.models import ParceiroLoja
from apps.finance.models import LivroRazaoLedger
from apps.logistics.models import Entrega, Estafeta
from apps.orders.models import EventoPedido, Pedido

User = get_user_model()


class DeliveryPinAndAbsenceTests(TestCase):
    """Testa os fluxos de sucesso e exceção no encerramento da última milha."""

    def setUp(self) -> None:
        self.client = APIClient()

        # 1. Utilizador Cliente
        self.cliente = User.objects.create_user(
            telemovel="+244923111001",
            email="cliente.entrega@delivery.ao",
            nome="Cliente Prova",
            estado=User.EstadoConta.ATIVO,
        )

        # 2. Utilizador e Perfil de Estafeta
        self.user_estafeta = User.objects.create_user(
            telemovel="+244923111002",
            email="estafeta.entrega@delivery.ao",
            nome="Estafeta Prova",
            estado=User.EstadoConta.ATIVO,
        )
        self.estafeta = Estafeta.objects.create(
            utilizador=self.user_estafeta,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            carta_conducao="CC-LUANDA-TEST",
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
            is_online=True,
            ultima_geolocalizacao=Point(13.2345, -8.8123, srid=4326),
            saldo_carteira=0,
        )

        # 3. Loja Parceira
        self.loja = ParceiroLoja.objects.create(
            proprietario=self.cliente,
            nome="Restaurante Teste",
            nif="540998877",
            morada_texto="Rua Direita de Luanda",
            contacto="+244923111000",
            licenca_sanitaria="LIC-TEST",
            alvara="ALV-TEST",
            geolocalizacao=Point(13.2345, -8.8123, srid=4326),
            comissao_percentagem=Decimal("20.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )

        # 4. Pedido em Trânsito
        self.pedido = Pedido.objects.create(
            cliente=self.cliente,
            loja=self.loja,
            estado=Pedido.EstadoPedido.EM_TRANSITO,
            subtotal=850000,
            taxa_entrega=120000,
            taxa_servico=42500,
            total_cobrado=942500,
            metodo_pagamento=Pedido.MetodoPagamento.CARTAO,
        )

        # 5. Entrega associada
        self.entrega = Entrega.objects.create(
            pedido=self.pedido,
            estafeta=self.estafeta,
            estado_entrega=Entrega.EstadoEntrega.EM_TRANSITO,
            estado_logistico=Entrega.EstadoEntrega.EM_TRANSITO,
            pin_entrega="4819",
        )

        # Autentica cliente de testes como o estafeta condutor
        self.client.force_authenticate(user=self.user_estafeta)

    def test_verificar_pin_sucesso_rn095(self) -> None:
        """Cenário A: PIN correto encerra entrega com sucesso (RN-095)."""
        url = reverse("logistics:delivery-verify-pin")
        payload = {
            "pedido_id": str(self.pedido.id),
            "pin_introduzido": "4819",
            "latitude": -8.8150,
            "longitude": 13.2350,
        }

        response = self.client.post(url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["sucesso"])
        self.assertTrue(response.data["pin_validado"])

        # Valida atualização do Pedido e Entrega
        self.pedido.refresh_from_db()
        self.entrega.refresh_from_db()

        self.assertEqual(self.pedido.estado, Pedido.EstadoPedido.ENTREGUE)
        self.assertEqual(self.entrega.estado_entrega, Entrega.EstadoEntrega.ENTREGUE)
        self.assertIsNotNone(self.entrega.prova_geolocalizacao)

        # Valida emissão de evento de auditoria
        evento = EventoPedido.objects.filter(
            pedido=self.pedido,
            tipo_evento=EventoPedido.TipoEvento.ORDER_DELIVERED,
        ).first()
        self.assertIsNotNone(evento)

    def test_verificar_pin_invalido_rejeita(self) -> None:
        """PIN incorreto retorna HTTP 400 com tentativas restantes."""
        url = reverse("logistics:delivery-verify-pin")
        payload = {
            "pedido_id": str(self.pedido.id),
            "pin_introduzido": "0000",
        }

        response = self.client.post(url, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["codigo"], "INVALID_PIN")
        self.assertEqual(response.data["tentativas_restantes"], 4)

    def test_reportar_ausencia_bloqueada_antes_dos_7_minutos_rn096(self) -> None:
        """Tentar reportar ausência antes de cumprir 7 minutos deve ser rejeitado (RN-096)."""
        # Estafeta marca chegada agora
        url_arrive = reverse("logistics:delivery-arrive")
        self.client.post(url_arrive, {"pedido_id": str(self.pedido.id)}, format="json")

        # Tenta imediatamente reportar ausência
        url_absence = reverse("logistics:delivery-report-absence")
        payload = {
            "pedido_id": str(self.pedido.id),
            "latitude": -8.8150,
            "longitude": 13.2350,
            "tentativas_contacto": 2,
        }
        response = self.client.post(url_absence, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.data["codigo"], "WAIT_TIME_NOT_MET")

    def test_reportar_ausencia_sucesso_apos_7_minutos_rn097(self) -> None:
        """Cenário B: Após 7 minutos de espera, permite FALHA_ENTREGA e credita estafeta (RN-097)."""
        # Simula chegada há mais de 430 segundos (7m10s)
        cache_key = f"delivery:arrived_at:{self.pedido.id}"
        passado_ts = int(timezone.now().timestamp()) - 430
        cache.set(cache_key, passado_ts, timeout=7200)

        url_absence = reverse("logistics:delivery-report-absence")
        payload = {
            "pedido_id": str(self.pedido.id),
            "latitude": -8.8150,
            "longitude": 13.2350,
            "tentativas_contacto": 2,
            "motivo": "Cliente não atendeu o interfone.",
        }

        response = self.client.post(url_absence, data=payload, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["status_encerramento"], "FALHA_ENTREGA_CLIENTE_AUSENTE")

        self.pedido.refresh_from_db()
        self.entrega.refresh_from_db()
        self.estafeta.refresh_from_db()

        self.assertEqual(self.pedido.estado, Pedido.EstadoPedido.FALHA_ENTREGA)
        self.assertEqual(self.entrega.estado_entrega, Entrega.EstadoEntrega.FALHOU)
        # Remuneração da entrega creditada na carteira do estafeta (120000 cêntimos)
        self.assertEqual(self.estafeta.saldo_carteira, 120000)

    def test_rbac_estafeta_endpoints_bloqueiam_anonimos_e_clientes(self) -> None:
        anon = APIClient()
        endpoints_get = [
            "/api/v1/logistics/couriers/me/",
            "/api/v1/logistics/couriers/wallet/",
            "/api/v1/logistics/trips/active/",
            "/api/v1/logistics/trips/available/",
            f"/api/v1/logistics/orders/{self.pedido.id}/tracking/",
        ]
        for ep in endpoints_get:
            self.assertEqual(anon.get(ep).status_code, status.HTTP_401_UNAUTHORIZED, msg=ep)

        self.client.force_authenticate(user=self.cliente)
        for ep in endpoints_get[:4]:
            self.assertEqual(self.client.get(ep).status_code, status.HTTP_403_FORBIDDEN, msg=ep)

        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/availability/", {"is_online": True}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_isolamento_entre_estafetas_nao_permite_sequestro_de_corrida(self) -> None:
        user_b = User.objects.create_user(
            telemovel="+244923111099",
            email="estafeta.b@delivery.ao",
            nome="Estafeta B",
            tipo_utilizador=User.TipoUtilizador.ESTAFETA,
            estado=User.EstadoConta.ATIVO,
        )
        Estafeta.objects.create(
            utilizador=user_b,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
            is_online=True,
            ultima_geolocalizacao=Point(13.2345, -8.8123, srid=4326),
        )
        client_b = APIClient()
        client_b.force_authenticate(user=user_b)

        # Não pode aceitar corrida já atribuída ao estafeta A -> 409
        r_acc = client_b.post(f"/api/v1/logistics/trips/{self.entrega.id}/accept/", {}, format="json")
        self.assertEqual(r_acc.status_code, status.HTTP_409_CONFLICT)

        # Não pode operar nas etapas de outro estafeta
        for act in ("arrive-store", "pickup", "incident"):
            r_act = client_b.post(f"/api/v1/logistics/trips/{self.entrega.id}/{act}/", {}, format="json")
            self.assertEqual(r_act.status_code, status.HTTP_403_FORBIDDEN, msg=act)

        self.assertEqual(
            client_b.post("/api/v1/logistics/delivery/arrive/", {"pedido_id": str(self.pedido.id)}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            client_b.post(
                "/api/v1/logistics/delivery/verify-pin/",
                {"pedido_id": str(self.pedido.id), "pin_introduzido": "4819"},
                format="json",
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            client_b.post(
                "/api/v1/logistics/delivery/report-absence/",
                {"pedido_id": str(self.pedido.id), "tentativas_contacto": 2},
                format="json",
            ).status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_estafeta_suspenso_e_autoaprovacao_bloqueados(self) -> None:
        self.user_estafeta.estado = User.EstadoConta.SUSPENSO
        self.user_estafeta.save(update_fields=["estado"])

        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/availability/", {"is_online": True}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.get("/api/v1/logistics/trips/available/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/onboarding/", {"tipo_veiculo": "MOTA"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        r_patch = self.client.patch(
            "/api/v1/logistics/couriers/me/",
            {"status_onboarding": "APROVADO"},
            format="json",
        )
        self.assertEqual(r_patch.status_code, status.HTTP_403_FORBIDDEN)

        # Restaura utilizador ativo mas estafeta PENDENTE: não pode ficar online nem auto-aprovar
        self.user_estafeta.estado = User.EstadoConta.ATIVO
        self.user_estafeta.save(update_fields=["estado"])
        self.estafeta.status_onboarding = Estafeta.StatusOnboarding.PENDENTE
        self.estafeta.save(update_fields=["status_onboarding"])
        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/availability/", {"is_online": True}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        r_patch2 = self.client.patch(
            "/api/v1/logistics/couriers/me/",
            {"status_onboarding": "APROVADO"},
            format="json",
        )
        self.assertEqual(r_patch2.status_code, status.HTTP_403_FORBIDDEN)

    def test_seguranca_pin_rejeita_bypass_nao_vaza_hint_e_bloqueia_apos_5_tentativas(self) -> None:
        cache.delete(f"delivery:pin_attempts:{self.pedido.id}")

        # trips/active e accept nunca devem expor pin_entrega
        r_active = self.client.get("/api/v1/logistics/trips/active/")
        self.assertEqual(r_active.status_code, status.HTTP_200_OK)
        self.assertNotIn("pin_entrega", r_active.json())

        # PINs bypass antigos ("4829", "7429") devem ser rejeitados e não vazar o PIN esperado ("4819")
        for idx, wrong_pin in enumerate(["4829", "7429", "1111", "2222", "3333"], start=1):
            r = self.client.post(
                "/api/v1/logistics/delivery/verify-pin/",
                {"pedido_id": str(self.pedido.id), "pin_introduzido": wrong_pin},
                format="json",
            )
            self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertEqual(r.data["codigo"], "INVALID_PIN")
            self.assertEqual(r.data["tentativas_restantes"], 5 - idx)
            self.assertNotIn("pin_esperado_hint", r.data)
            self.assertNotIn("4819", str(r.data))

        # 6ª tentativa deve retornar HTTP 429 PIN_LOCKED
        r_lock = self.client.post(
            "/api/v1/logistics/delivery/verify-pin/",
            {"pedido_id": str(self.pedido.id), "pin_introduzido": "4819"},
            format="json",
        )
        self.assertEqual(r_lock.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertEqual(r_lock.data["codigo"], "PIN_LOCKED")

    def test_reportar_ausencia_exige_contacto_e_impede_duplo_credito(self) -> None:
        cache_key = f"delivery:arrived_at:{self.pedido.id}"
        cache.set(cache_key, int(timezone.now().timestamp()) - 450, timeout=7200)

        # tentativas_contacto = 0 deve falhar (RN-096)
        r_no_contact = self.client.post(
            "/api/v1/logistics/delivery/report-absence/",
            {"pedido_id": str(self.pedido.id), "tentativas_contacto": 0},
            format="json",
        )
        self.assertEqual(r_no_contact.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(r_no_contact.data["codigo"], "CONTACT_ATTEMPT_REQUIRED")

        # Primeira submissão válida credita 120000
        r_ok = self.client.post(
            "/api/v1/logistics/delivery/report-absence/",
            {"pedido_id": str(self.pedido.id), "tentativas_contacto": 2},
            format="json",
        )
        self.assertEqual(r_ok.status_code, status.HTTP_200_OK)
        self.estafeta.refresh_from_db()
        self.assertEqual(self.estafeta.saldo_carteira, 120000)

        # Segunda tentativa duplicada deve devolver 400 ALREADY_CLOSED sem duplicar saldo
        r_dup = self.client.post(
            "/api/v1/logistics/delivery/report-absence/",
            {"pedido_id": str(self.pedido.id), "tentativas_contacto": 2},
            format="json",
        )
        self.assertEqual(r_dup.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(r_dup.data["codigo"], "ALREADY_CLOSED")
        self.estafeta.refresh_from_db()
        self.assertEqual(self.estafeta.saldo_carteira, 120000)

    def test_radar_carteira_incidente_tracking_e_frete(self) -> None:
        # 1. Pedido em PAGAMENTO e pedido AGUARDA_PARCEIRO não aparecem no radar; apenas PRONTO aparece
        ped_pag = Pedido.objects.create(
            cliente=self.cliente,
            loja=self.loja,
            estado=Pedido.EstadoPedido.PAGAMENTO,
            subtotal=100000,
            taxa_entrega=50000,
            total_cobrado=150000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTAO,
        )
        ped_pronto = Pedido.objects.create(
            cliente=self.cliente,
            loja=self.loja,
            estado=Pedido.EstadoPedido.PRONTO,
            subtotal=200000,
            taxa_entrega=50000,
            total_cobrado=250000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTAO,
        )
        Entrega.objects.create(pedido=ped_pronto)

        # Estafeta offline recebe lista vazia
        self.estafeta.is_online = False
        self.estafeta.save(update_fields=["is_online"])
        r_off = self.client.get("/api/v1/logistics/trips/available/")
        self.assertEqual(r_off.status_code, status.HTTP_200_OK)
        self.assertEqual(r_off.json(), [])

        # Estafeta online vê apenas ped_pronto
        self.estafeta.is_online = True
        self.estafeta.save(update_fields=["is_online"])
        r_on = self.client.get("/api/v1/logistics/trips/available/")
        self.assertEqual(r_on.status_code, status.HTTP_200_OK)
        ids = [t["pedido_id"] for t in r_on.json()]
        self.assertIn(str(ped_pronto.id), ids)
        self.assertNotIn(str(ped_pag.id), ids)

        # Ao rejeitar ped_pronto, sai do radar para este estafeta
        ent_pronto = Entrega.objects.get(pedido=ped_pronto)
        r_rej = self.client.post(f"/api/v1/logistics/trips/{ent_pronto.id}/reject/", {}, format="json")
        self.assertEqual(r_rej.status_code, status.HTTP_200_OK)
        r_after_rej = self.client.get("/api/v1/logistics/trips/available/")
        self.assertNotIn(str(ped_pronto.id), [t["pedido_id"] for t in r_after_rej.json()])

        # 2. Aceita outra entrega PRONTO e reporta incidente/SOS -> grava motivo e liberta para PENDENTE
        ped_inc = Pedido.objects.create(
            cliente=self.cliente,
            loja=self.loja,
            estado=Pedido.EstadoPedido.PRONTO,
            subtotal=200000,
            taxa_entrega=50000,
            total_cobrado=250000,
            metodo_pagamento=Pedido.MetodoPagamento.CARTAO,
        )
        ent_inc = Entrega.objects.create(pedido=ped_inc)
        r_accept_inc = self.client.post(f"/api/v1/logistics/trips/{ent_inc.id}/accept/", {}, format="json")
        self.assertEqual(r_accept_inc.status_code, status.HTTP_200_OK)
        self.assertNotIn("pin_entrega", r_accept_inc.data)

        r_sos = self.client.post(
            f"/api/v1/logistics/trips/{ent_inc.id}/incident/",
            {"tipo_incidente": "ACIDENTE", "descricao": "Pneu furado", "libertar_corrida": True},
            format="json",
        )
        self.assertEqual(r_sos.status_code, status.HTTP_200_OK)
        self.assertTrue(r_sos.data["corrida_libertada"])
        ent_inc.refresh_from_db()
        self.assertIsNone(ent_inc.estafeta_id)
        self.assertEqual(ent_inc.estado_logistico, Entrega.EstadoEntrega.PENDENTE)
        self.assertIn("ACIDENTE", ent_inc.motivo_incidente)
        self.assertIn("Pneu furado", ent_inc.motivo_incidente)

        # 3. Carteira: rejeita levantamento > saldo e <= 0; permite levantamento parcial exato
        self.estafeta.saldo_carteira = 500000
        self.estafeta.iban = "AO06.0040.0000.1111.2222.3333.4"
        self.estafeta.save(update_fields=["saldo_carteira", "iban"])

        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/wallet/", {"valor_centimos": 600000}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(
            self.client.post("/api/v1/logistics/couriers/wallet/", {"valor_centimos": -100}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        r_wd = self.client.post("/api/v1/logistics/couriers/wallet/", {"valor_centimos": 200000}, format="json")
        self.assertEqual(r_wd.status_code, status.HTTP_200_OK)
        self.assertEqual(r_wd.data["valor_solicitado_centimos"], 200000)
        self.assertEqual(r_wd.data["saldo_restante_centimos"], 300000)
        self.assertTrue(
            LivroRazaoLedger.objects.filter(
                conta_origem=LivroRazaoLedger.ContaContabil.ESTAFETA,
                conta_destino=LivroRazaoLedger.ContaContabil.GATEWAY,
            ).exists()
        )

        # 4. Tracking Telemetry RBAC: estafeta não vê PIN; cliente vê PIN; terceiro recebe 403
        r_trk_est = self.client.get(f"/api/v1/logistics/orders/{self.pedido.id}/tracking/")
        self.assertEqual(r_trk_est.status_code, status.HTTP_200_OK)
        self.assertIsNone(r_trk_est.data["pin_entrega"])

        cli_client = APIClient()
        cli_client.force_authenticate(user=self.cliente)
        r_trk_cli = cli_client.get(f"/api/v1/logistics/orders/{self.pedido.id}/tracking/")
        self.assertEqual(r_trk_cli.status_code, status.HTTP_200_OK)
        self.assertEqual(r_trk_cli.data["pin_entrega"], "4819")

        terceiro = User.objects.create_user(
            telemovel="+244923111888",
            email="terceiro@delivery.ao",
            nome="Terceiro",
            estado=User.EstadoConta.ATIVO,
        )
        terc_client = APIClient()
        terc_client.force_authenticate(user=terceiro)
        self.assertEqual(
            terc_client.get(f"/api/v1/logistics/orders/{self.pedido.id}/tracking/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # 5. CalcularFreteView retorna geometria e geometria_rota.coordinates
        r_frete = APIClient().post(
            "/api/v1/logistics/calcular-frete/",
            {"lat_origem": -8.8368, "lon_origem": 13.2343, "lat_destino": -8.8147, "lon_destino": 13.2350},
            format="json",
        )
        self.assertEqual(r_frete.status_code, status.HTTP_200_OK)
        self.assertTrue(r_frete.data["sucesso"])
        self.assertIn("geometria", r_frete.data)
        self.assertIn("geometria_rota", r_frete.data)
        self.assertIn("coordinates", r_frete.data["geometria_rota"])

