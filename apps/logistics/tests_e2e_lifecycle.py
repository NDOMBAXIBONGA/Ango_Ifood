"""
Testes End-to-End do Ciclo Completo de Entrega e Atualização em Tempo Real.
Valida toda a cadeia ponta a ponta:
  Cliente (Checkout) -> Parceiro (KDS Accept & Ready) -> Despacho/Radar ->
  Estafeta (Accept, Concorrência 409, Arrive Store, Pickup, GPS, Arrive Client, Verify PIN) ->
  Liquidação Financeira (Carteira + Ledger) -> Rastreio Dinâmico (ETA/Distância) ->
  WebSockets em Tempo Real (ASGI JwtAuthMiddlewareStack + broadcast_order_realtime).
"""
from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import TransactionTestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import Morada, PerfilConsentimento
from apps.catalog.models import CategoriaItem, HorarioFuncionamento, ItemMenu, ParceiroLoja
from apps.finance.models import LivroRazaoLedger
from apps.logistics.models import Entrega, Estafeta
from apps.logistics.realtime import broadcast_order_realtime
from apps.orders.models import EventoPedido, Pedido
from config.asgi import application as asgi_application

User = get_user_model()


class EndToEndDeliveryLifecycleTest(TransactionTestCase):
    """Testa o fluxo completo de entrega de ponta a ponta sem erros, atrasos ou inconsistências."""

    def setUp(self) -> None:
        cache.clear()
        self.cliente = User.objects.create_user(
            email="cliente.e2e@angola.ao",
            telemovel="+244923100001",
            password="Password123!",
            nome="Cliente E2E",
            data_nascimento=date(1995, 5, 15),
            tipo_utilizador="CLIENTE",
        )
        PerfilConsentimento.objects.create(
            utilizador=self.cliente,
            termos_utilizacao=True,
            politica_privacidade=True,
        )
        self.morada = Morada.objects.create(
            utilizador=self.cliente,
            texto_endereco="Rua Rainha Ginga 100, Ingombota, Luanda",
            geolocalizacao=Point(13.2350, -8.8150, srid=4326),
        )

        self.parceiro_user = User.objects.create_user(
            email="parceiro.e2e@angola.ao",
            telemovel="+244923100002",
            password="Password123!",
            nome="Dono Restaurante E2E",
            tipo_utilizador="PARCEIRO",
        )
        self.loja = ParceiroLoja.objects.create(
            proprietario=self.parceiro_user,
            nome="Churrasqueira Luanda E2E",
            nif="5401999888",
            morada_texto="Av. 4 de Fevereiro, Marginal, Luanda",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            raio_entrega_km=Decimal("10.00"),
            comissao_percentagem=Decimal("20.00"),
        )
        self.categoria = CategoriaItem.objects.create(loja=self.loja, nome="Grelhados")
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=self.loja,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59),
            )
        self.item = ItemMenu.objects.create(
            categoria=self.categoria,
            nome="Frango no Churrasco",
            preco=350000,
        )

        self.estafeta1_user = User.objects.create_user(
            email="estafeta1.e2e@angola.ao",
            telemovel="+244923100003",
            password="Password123!",
            nome="Estafeta Rápido",
            tipo_utilizador="ESTAFETA",
        )
        self.estafeta1 = Estafeta.objects.create(
            utilizador=self.estafeta1_user,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
            is_online=True,
            ultima_geolocalizacao=Point(13.2340, -8.8360, srid=4326),
            saldo_carteira=0,
        )

        self.estafeta2_user = User.objects.create_user(
            email="estafeta2.e2e@angola.ao",
            telemovel="+244923100004",
            password="Password123!",
            nome="Estafeta Concorrente",
            tipo_utilizador="ESTAFETA",
        )
        self.estafeta2 = Estafeta.objects.create(
            utilizador=self.estafeta2_user,
            tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
            status_onboarding=Estafeta.StatusOnboarding.APROVADO,
            is_online=True,
            ultima_geolocalizacao=Point(13.2345, -8.8365, srid=4326),
            saldo_carteira=0,
        )

        self.client_api = APIClient()
        self.partner_api = APIClient()
        self.courier1_api = APIClient()
        self.courier2_api = APIClient()
        self.client_api.force_authenticate(user=self.cliente)
        self.partner_api.force_authenticate(user=self.parceiro_user)
        self.courier1_api.force_authenticate(user=self.estafeta1_user)
        self.courier2_api.force_authenticate(user=self.estafeta2_user)

    def _criar_pedido_via_checkout(self) -> tuple[Pedido, Entrega]:
        prev_resp = self.client_api.post(
            "/api/v1/orders/checkout/preview/",
            {
                "loja_id": str(self.loja.id),
                "morada_id": str(self.morada.id),
                "itens": [{"item_id": str(self.item.id), "quantidade": 2}],
                "gorjeta_estafeta": 50000,
            },
            format="json",
        )
        self.assertEqual(prev_resp.status_code, 200, prev_resp.content)
        id_cotacao = prev_resp.data["id_cotacao"]

        conf_resp = self.client_api.post(
            "/api/v1/orders/checkout/confirm/",
            {
                "id_cotacao": id_cotacao,
                "metodo_pagamento_id": "CARTEIRA_DIGITAL",
            },
            format="json",
        )
        self.assertEqual(conf_resp.status_code, 201, conf_resp.content)
        pedido_id = conf_resp.data["pedido"]["id"]
        pedido = Pedido.objects.get(pk=pedido_id)
        entrega = Entrega.objects.get(pedido=pedido)
        return pedido, entrega

    def test_ciclo_completo_entrega_cliente_parceiro_estafeta_ledger(self) -> None:
        # 1. Cliente faz o pedido no Checkout
        pedido, entrega = self._criar_pedido_via_checkout()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.AGUARDA_PARCEIRO)
        self.assertEqual(entrega.estado_logistico, Entrega.EstadoEntrega.PENDENTE)
        self.assertEqual(len(entrega.pin_entrega), 4)

        # 2. Parceiro vê o pedido no Terminal KDS
        kds_resp = self.partner_api.get("/api/v1/partner/store/orders/")
        self.assertEqual(kds_resp.status_code, 200)
        kds_ids = [o["pedido_id"] for o in kds_resp.data]
        self.assertIn(str(pedido.id), kds_ids)
        kds_item = next(o for o in kds_resp.data if o["pedido_id"] == str(pedido.id))
        self.assertIn("entrega", kds_item)
        self.assertFalse(kds_item["entrega"]["estafeta_atribuido"])

        # 3. Parceiro aceita o pedido -> EM_PREPARACAO
        acc_resp = self.partner_api.post(
            f"/api/v1/partner/store/orders/{pedido.id}/accept/",
            {"tempo_preparacao_minutos": 20},
            format="json",
        )
        self.assertEqual(acc_resp.status_code, 200, acc_resp.content)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.EM_PREPARACAO)

        # Enquanto está EM_PREPARACAO, o estafeta NÃO vê a corrida no Radar e NÃO pode aceitá-la
        radar_prep = self.courier1_api.get("/api/v1/logistics/trips/available/")
        self.assertEqual(radar_prep.status_code, 200)
        self.assertNotIn(str(pedido.id), [t["pedido_id"] for t in radar_prep.data])

        acc_prep = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(acc_prep.status_code, 400)
        self.assertEqual(acc_prep.data["codigo"], "ORDER_NOT_READY_FOR_DISPATCH")

        # 4. Parceiro marca pedido como PRONTO para recolha
        ready_resp = self.partner_api.post(
            f"/api/v1/partner/store/orders/{pedido.id}/ready/",
            {},
            format="json",
        )
        self.assertEqual(ready_resp.status_code, 200, ready_resp.content)
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.PRONTO)

        # Pedido PRONTO permanece na aba Prontos do KDS e ainda NÃO vai para Histórico
        kds_pronto = self.partner_api.get("/api/v1/partner/store/orders/")
        self.assertEqual(kds_pronto.status_code, 200)
        pronto_item = next(
            (o for o in kds_pronto.data if o["pedido_id"] == str(pedido.id)),
            None,
        )
        self.assertIsNotNone(pronto_item)
        self.assertTrue(pronto_item["is_pronto"])
        self.assertFalse(pronto_item["is_em_transito"])

        kds_hist_pronto = self.partner_api.get("/api/v1/partner/store/orders/?historico=true")
        self.assertEqual(kds_hist_pronto.status_code, 200)
        self.assertNotIn(str(pedido.id), [o["pedido_id"] for o in kds_hist_pronto.data])

        # 5. Estafeta 1 vê a corrida disponível no Radar (apenas após PRONTO)
        radar_resp = self.courier1_api.get("/api/v1/logistics/trips/available/")
        self.assertEqual(radar_resp.status_code, 200)
        self.assertGreaterEqual(len(radar_resp.data), 1)
        self.assertEqual(radar_resp.data[0]["pedido_id"], str(pedido.id))
        self.assertEqual(radar_resp.data[0]["estado_pedido"], Pedido.EstadoPedido.PRONTO)

        # 6. Estafeta 1 aceita a corrida atomicamente
        trip_acc = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(trip_acc.status_code, 200, trip_acc.content)
        self.assertTrue(trip_acc.data["sucesso"])

        # Estafeta 2 tenta aceitar a mesma corrida -> 409 CONFLICT (proteção anti-corrida)
        trip_acc_dup = self.courier2_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(trip_acc_dup.status_code, 409)
        self.assertEqual(trip_acc_dup.data["codigo"], "TRIP_ALREADY_TAKEN")

        # 7. Estafeta 1 chega ao restaurante (RN-089)
        arr_store = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/arrive-store/", {}, format="json")
        self.assertEqual(arr_store.status_code, 200)
        self.assertIsNotNone(arr_store.data["chegada_loja_em"])

        # 8. Estafeta 1 confirma recolha (RN-093) -> EM_TRANSITO
        pickup_resp = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/pickup/", {}, format="json")
        self.assertEqual(pickup_resp.status_code, 200, pickup_resp.content)
        pedido.refresh_from_db()
        entrega.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.EM_TRANSITO)
        self.assertEqual(entrega.estado_logistico, Entrega.EstadoEntrega.EM_TRANSITO)

        # Enquanto EM_TRANSITO, pedido CONTINUA em Prontos no KDS (não no Histórico) até entrega ao cliente
        kds_transito = self.partner_api.get("/api/v1/partner/store/orders/")
        self.assertEqual(kds_transito.status_code, 200)
        transito_item = next(
            (o for o in kds_transito.data if o["pedido_id"] == str(pedido.id)),
            None,
        )
        self.assertIsNotNone(transito_item)
        self.assertTrue(transito_item["is_em_transito"])
        self.assertEqual(transito_item["entrega"]["estafeta_nome"], "Estafeta Rápido")
        self.assertIsNotNone(transito_item["entrega"]["recolhido_em"])

        kds_hist_transito = self.partner_api.get("/api/v1/partner/store/orders/?historico=true")
        self.assertNotIn(str(pedido.id), [o["pedido_id"] for o in kds_hist_transito.data])

        # 9. Cliente consulta telemetria de rastreamento em tempo real (ETA dinâmico + PIN)
        track_resp = self.client_api.get(f"/api/v1/logistics/orders/{pedido.id}/tracking/")
        self.assertEqual(track_resp.status_code, 200)
        self.assertTrue(track_resp.data["estafeta"]["atribuido"])
        self.assertEqual(track_resp.data["pin_entrega"], entrega.pin_entrega)
        self.assertGreater(track_resp.data["distancia_km"], 0)
        self.assertGreaterEqual(track_resp.data["eta_minutos"], 2)

        # 10. Estafeta 1 chega ao endereço do cliente (RN-096)
        arr_cli = self.courier1_api.post(
            "/api/v1/logistics/delivery/arrive/",
            {"pedido_id": str(pedido.id), "latitude": -8.8150, "longitude": 13.2350},
            format="json",
        )
        self.assertEqual(arr_cli.status_code, 200)
        self.assertEqual(arr_cli.data["tolerancia_total_segundos"], 420)

        # ETA dinâmico cai para 1 min à porta do cliente
        track_at_door = self.client_api.get(f"/api/v1/logistics/orders/{pedido.id}/tracking/")
        self.assertEqual(track_at_door.data["eta_minutos"], 1)

        # 11. Validação de PIN errado é rejeitada
        wrong_pin = "0000" if entrega.pin_entrega != "0000" else "9999"
        bad_pin_resp = self.courier1_api.post(
            "/api/v1/logistics/delivery/verify-pin/",
            {"pedido_id": str(pedido.id), "pin_introduzido": wrong_pin},
            format="json",
        )
        self.assertEqual(bad_pin_resp.status_code, 400)
        self.assertEqual(bad_pin_resp.data["codigo"], "INVALID_PIN")

        # 12. Validação do PIN correto conclui a entrega e liquida carteira + Ledger
        ok_pin_resp = self.courier1_api.post(
            "/api/v1/logistics/delivery/verify-pin/",
            {
                "pedido_id": str(pedido.id),
                "pin_introduzido": entrega.pin_entrega,
                "latitude": -8.8150,
                "longitude": 13.2350,
            },
            format="json",
        )
        self.assertEqual(ok_pin_resp.status_code, 200, ok_pin_resp.content)
        self.assertTrue(ok_pin_resp.data["pin_validado"])

        pedido.refresh_from_db()
        entrega.refresh_from_db()
        self.estafeta1.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.ENTREGUE)
        self.assertEqual(entrega.estado_logistico, Entrega.EstadoEntrega.ENTREGUE)

        # Após entrega ao cliente, o pedido SAI de Prontos (KDS ativo) e APARECE no Histórico
        kds_pos_entrega = self.partner_api.get("/api/v1/partner/store/orders/")
        self.assertEqual(kds_pos_entrega.status_code, 200)
        self.assertNotIn(str(pedido.id), [o["pedido_id"] for o in kds_pos_entrega.data])

        kds_hist_entregue = self.partner_api.get("/api/v1/partner/store/orders/?historico=true")
        self.assertEqual(kds_hist_entregue.status_code, 200)
        hist_item = next(
            (o for o in kds_hist_entregue.data if o["pedido_id"] == str(pedido.id)),
            None,
        )
        self.assertIsNotNone(hist_item)
        self.assertTrue(hist_item["is_entregue"])
        self.assertIsNotNone(hist_item["entrega"]["entregue_em"])
        esperado_estafeta = (pedido.taxa_entrega or 60000) + (pedido.gorjeta_estafeta or 0)
        self.assertEqual(self.estafeta1.saldo_carteira, esperado_estafeta)
        self.assertTrue(
            LivroRazaoLedger.objects.filter(
                referencia_pedido=pedido,
                conta_destino=LivroRazaoLedger.ContaContabil.ESTAFETA,
            ).exists()
        )
        self.assertTrue(
            LivroRazaoLedger.objects.filter(
                referencia_pedido=pedido,
                conta_destino=LivroRazaoLedger.ContaContabil.PARCEIRO,
            ).exists()
        )

        # Telemetria após entrega indica concluído com ETA 0
        track_done = self.client_api.get(f"/api/v1/logistics/orders/{pedido.id}/tracking/")
        self.assertEqual(track_done.data["eta_minutos"], 0)
        self.assertEqual(track_done.data["distancia_km"], 0.0)

        # Re-submissão de PIN após entrega é bloqueada (idempotência)
        dup_pin_resp = self.courier1_api.post(
            "/api/v1/logistics/delivery/verify-pin/",
            {"pedido_id": str(pedido.id), "pin_introduzido": entrega.pin_entrega},
            format="json",
        )
        self.assertEqual(dup_pin_resp.status_code, 400)
        self.assertEqual(dup_pin_resp.data["codigo"], "ALREADY_DELIVERED")

    def test_estafeta_so_alertado_e_aceita_quando_pedido_pronto(self) -> None:
        """
        Certifica que em AGUARDA_PARCEIRO e EM_PREPARACAO o estafeta NÃO vê nem é notificado
        da corrida, e que a corrida só é alertada/despachada/aceite quando o pedido entra em PRONTO.
        """
        from apps.logistics.tasks import executar_algoritmo_despacho_logistico

        pedido, entrega = self._criar_pedido_via_checkout()

        # Fase 1: AGUARDA_PARCEIRO -> Radar vazio, accept rejeita 400, despacho bloqueado
        radar_ag = self.courier1_api.get("/api/v1/logistics/trips/available/")
        self.assertEqual(radar_ag.status_code, 200)
        self.assertNotIn(str(pedido.id), [t["pedido_id"] for t in radar_ag.data])
        acc_ag = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(acc_ag.status_code, 400)
        self.assertEqual(acc_ag.data["codigo"], "ORDER_NOT_READY_FOR_DISPATCH")
        disp_ag = executar_algoritmo_despacho_logistico(pedido_id=str(pedido.id), tentativa_raio_index=0)
        self.assertEqual(disp_ag["status"], "pedido_ainda_nao_pronto")
        self.assertFalse(
            EventoPedido.objects.filter(pedido=pedido, tipo_evento=EventoPedido.TipoEvento.DELIVERY_OFFERED).exists()
        )

        # Fase 2: Parceiro aceita -> EM_PREPARACAO -> continua bloqueado ao estafeta
        self.partner_api.post(
            f"/api/v1/partner/store/orders/{pedido.id}/accept/",
            {"tempo_preparacao_minutos": 15},
            format="json",
        )
        radar_prep = self.courier1_api.get("/api/v1/logistics/trips/available/")
        self.assertEqual(radar_prep.status_code, 200)
        self.assertNotIn(str(pedido.id), [t["pedido_id"] for t in radar_prep.data])
        acc_prep = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(acc_prep.status_code, 400)
        self.assertEqual(acc_prep.data["codigo"], "ORDER_NOT_READY_FOR_DISPATCH")
        disp_prep = executar_algoritmo_despacho_logistico(pedido_id=str(pedido.id), tentativa_raio_index=0)
        self.assertEqual(disp_prep["status"], "pedido_ainda_nao_pronto")
        self.assertFalse(
            EventoPedido.objects.filter(pedido=pedido, tipo_evento=EventoPedido.TipoEvento.DELIVERY_OFFERED).exists()
        )

        # Fase 3: Parceiro marca como PRONTO -> aparece no Radar, motor despacha oferta e estafeta aceita
        self.partner_api.post(f"/api/v1/partner/store/orders/{pedido.id}/ready/", {}, format="json")
        radar_ready = self.courier1_api.get("/api/v1/logistics/trips/available/")
        self.assertEqual(radar_ready.status_code, 200)
        self.assertIn(str(pedido.id), [t["pedido_id"] for t in radar_ready.data])

        with patch("apps.logistics.tasks.task_timeout_oferta_estafeta.apply_async"):
            disp_ready = executar_algoritmo_despacho_logistico(pedido_id=str(pedido.id), tentativa_raio_index=0)
        self.assertEqual(disp_ready["status"], "oferta_enviada")
        self.assertTrue(
            EventoPedido.objects.filter(pedido=pedido, tipo_evento=EventoPedido.TipoEvento.DELIVERY_OFFERED).exists()
        )

        acc_ready = self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.assertEqual(acc_ready.status_code, 200, acc_ready.content)
        self.assertTrue(acc_ready.data["sucesso"])

    def test_websocket_jwt_auth_e_broadcast_status_tempo_real(self) -> None:
        """Valida que JwtAuthMiddlewareStack autentica JWT e que broadcast_order_realtime entrega eventos instantaneamente."""
        pedido, _entrega = self._criar_pedido_via_checkout()
        token = str(RefreshToken.for_user(self.cliente).access_token)

        async def _fluxo_ws() -> dict:
            communicator = WebsocketCommunicator(
                asgi_application,
                f"/ws/v1/orders/tracking/{pedido.id}/?token={token}",
            )
            connected, _ = await communicator.connect()
            self.assertTrue(connected, "Cliente autenticado via JWT deve conectar ao WebSocket de rastreio")

            # Consome mensagem inicial de confirmação de conexão
            first_msg = await communicator.receive_json_from(timeout=3)
            self.assertEqual(first_msg.get("event"), "connection_established")

            # Emite broadcast de transição de estado
            from channels.layers import get_channel_layer
            layer = get_channel_layer()
            await layer.group_send(
                f"group_order_tracking_{pedido.id}",
                {
                    "type": "order_status_updated",
                    "data": {
                        "event": "order.status_updated",
                        "pedido_id": str(pedido.id),
                        "estado": Pedido.EstadoPedido.PRONTO,
                    },
                },
            )
            msg = await communicator.receive_json_from(timeout=3)
            await communicator.disconnect()
            return msg

        received = async_to_sync(_fluxo_ws)()
        self.assertEqual(received["event"], "order.status_updated")
        self.assertEqual(received["pedido_id"], str(pedido.id))
        self.assertEqual(received["estado"], Pedido.EstadoPedido.PRONTO)

    def test_verify_pin_resiliente_postgres_sem_outer_join_for_update_e_savepoints(self) -> None:
        """
        Garante que:
        1. DeliveryVerifyPinView, DeliveryReportAbsenceView e OrderViewSet.cancel_order
           não combinam select_for_update() com joins nullable (estafeta / entrega_logistica).
        2. Mesmo se o Ledger ou gateway lançar DatabaseError dentro do bloco atómico,
           os savepoints impedem InFailedSqlTransaction/503 e concluem a entrega.
        """
        import inspect
        from django.db import DatabaseError
        from apps.logistics.views import DeliveryReportAbsenceView, DeliveryVerifyPinView
        from apps.orders.views import CustomerOrderViewSet

        src_pin = inspect.getsource(DeliveryVerifyPinView.post)
        src_abs = inspect.getsource(DeliveryReportAbsenceView.post)
        src_cancel = inspect.getsource(CustomerOrderViewSet.cancelar)
        self.assertNotIn('.select_for_update()\n                .select_related("estafeta")', src_pin)
        self.assertNotIn('.select_for_update().select_related("estafeta")', src_pin)
        self.assertNotIn('.select_for_update()\n                .select_related("estafeta")', src_abs)
        self.assertNotIn('.select_for_update().select_related("estafeta")', src_abs)
        self.assertNotIn('"entrega_logistica"', src_cancel.split("if pedido.cliente_id")[0])

        pedido, entrega = self._criar_pedido_via_checkout()
        self.partner_api.post(
            f"/api/v1/partner/store/orders/{pedido.id}/accept/",
            {"tempo_preparacao_minutos": 15},
            format="json",
        )
        self.partner_api.post(f"/api/v1/partner/store/orders/{pedido.id}/ready/", {}, format="json")
        self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/accept/", {}, format="json")
        self.courier1_api.post(f"/api/v1/logistics/trips/{entrega.id}/pickup/", {}, format="json")

        with (
            patch(
                "apps.finance.payment_service.PaymentGatewayIntegrationService.capturar_pagamento_final",
                side_effect=DatabaseError("simulated pg error"),
            ),
            patch(
                "apps.finance.models.LivroRazaoLedger.objects.create",
                side_effect=DatabaseError("simulated ledger pg error"),
            ),
        ):
            resp = self.courier1_api.post(
                "/api/v1/logistics/delivery/verify-pin/",
                {
                    "pedido_id": str(pedido.id),
                    "pin_introduzido": entrega.pin_entrega,
                    "latitude": -8.8150,
                    "longitude": 13.2350,
                },
                format="json",
            )

        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.data["pin_validado"])
        pedido.refresh_from_db()
        entrega.refresh_from_db()
        self.estafeta1.refresh_from_db()
        self.assertEqual(pedido.estado, Pedido.EstadoPedido.ENTREGUE)
        self.assertEqual(entrega.estado_logistico, Entrega.EstadoEntrega.ENTREGUE)

        # Após entrega ao cliente, o pedido SAI de Prontos (KDS ativo) e APARECE no Histórico
        kds_pos_entrega = self.partner_api.get("/api/v1/partner/store/orders/")
        self.assertEqual(kds_pos_entrega.status_code, 200)
        self.assertNotIn(str(pedido.id), [o["pedido_id"] for o in kds_pos_entrega.data])

        kds_hist_entregue = self.partner_api.get("/api/v1/partner/store/orders/?historico=true")
        self.assertEqual(kds_hist_entregue.status_code, 200)
        hist_item = next(
            (o for o in kds_hist_entregue.data if o["pedido_id"] == str(pedido.id)),
            None,
        )
        self.assertIsNotNone(hist_item)
        self.assertTrue(hist_item["is_entregue"])
        self.assertIsNotNone(hist_item["entrega"]["entregue_em"])
        esperado = (pedido.taxa_entrega or 60000) + (pedido.gorjeta_estafeta or 0)
        self.assertEqual(self.estafeta1.saldo_carteira, esperado)
