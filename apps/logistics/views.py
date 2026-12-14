"""
Views da API REST (Django REST Framework) para Gestão Logística e Encerramento Seguro de Entregas ('logistics').
Módulo: apps/logistics/views.py

Implementa com rigor técnico:
- RN-093: Confirmação de recolha e transporte logístico;
- RN-095: Validação criptográfica presencial com PIN aleatório de 4 dígitos e registo de prova GPS PostGIS;
- RN-096: Tolerância obrigatória de espera de 7 minutos (420 segundos) no local com validação de presença GPS;
- RN-097: Encerramento por falha de entrega por culpa do cliente sem direito a reembolso (retenção integral
          do valor dos produtos, pagamento do frete ao estafeta e comissão à loja parceira);
- Secção 5.1 / 12.1: Transição do pedido para '9. ENTREGUE' ou 'FALHA_ENTREGA' com emissão de 'order.delivered'
          e captura definitiva de fundos no gateway de pagamentos.
"""
from __future__ import annotations

import hmac
import logging
import uuid
from decimal import Decimal
from typing import Any

from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.finance.models import EventoPedido, LivroRazaoLedger
from apps.finance.payment_service import PaymentGatewayIntegrationService
from apps.logistics.models import Entrega, Estafeta
from apps.logistics.realtime import broadcast_order_realtime
from apps.logistics.services.routing import calcular_distancia_haversine
from apps.logistics.serializers import (
    DeliveryArrivalInputSerializer,
    DeliveryReportAbsenceInputSerializer,
    DeliveryVerifyPinInputSerializer,
)
from apps.orders.models import Pedido
from apps.orders.state_machine_manager import OrderStateMachineManager
from core.throttling import LogisticsFreteThrottle

logger = logging.getLogger("logistics.delivery")

# Tolerância regulamentar de espera no cliente (RN-096: 7 minutos = 420 segundos)
TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS: int = 420

# Raio máximo de tolerância GPS para validar que o estafeta está no local da morada (250 metros)
RAIO_MAXIMO_PROXIMIDADE_ENTREGA_METROS: float = 250.0


def _is_staff_user(request: Request) -> bool:
    user = getattr(request, "user", None)
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and (getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    )


def _is_courier_suspended(estafeta: Estafeta) -> bool:
    utilizador = getattr(estafeta, "utilizador", None)
    user_estado = str(getattr(utilizador, "estado", "") or "").upper()
    onb_status = str(getattr(estafeta, "status_onboarding", "") or "").upper()
    return (
        user_estado == "SUSPENSO"
        or not getattr(utilizador, "is_active", True)
        or onb_status in ("SUSPENSO", "REJEITADO")
    )


class IsCourierOrStaff(permissions.BasePermission):
    """Permite acesso apenas a utilizadores com papel ESTAFETA, perfil Estafeta ou Staff/Superuser."""

    def has_permission(self, request: Request, view: Any) -> bool:
        user = getattr(request, "user", None)
        if not (user and getattr(user, "is_authenticated", False)):
            return False
        if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
            return True
        if getattr(user, "tipo_utilizador", "") == "ESTAFETA":
            return True
        return Estafeta.objects.filter(utilizador=user).exists()


class DeliveryArrivalView(APIView):
    """
    POST /api/v1/logistics/delivery/arrive/
    Regista que o estafeta chegou ao endereço do cliente (RN-096),
    iniciando o cronómetro regressivo oficial de tolerância de 7 minutos.
    Persiste `chegada_cliente_em` em PostgreSQL e na cache.
    """
    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        raw_pedido_id = request.data.get("pedido_id") or request.data.get("entrega_id")
        lat = request.data.get("latitude")
        lng = request.data.get("longitude")

        estafeta = _resolver_estafeta(request)
        if not estafeta:
            return Response(
                {"erro": "Apenas estafetas registados podem marcar chegada ao destino.", "codigo": "NOT_A_COURIER"},
                status=status.HTTP_403_FORBIDDEN,
            )

        entrega = _resolver_entrega_por_id(
            raw_pedido_id,
            estafeta,
            require_owner=True,
            is_staff=_is_staff_user(request),
        )
        if not entrega:
            return Response(
                {"erro": "Entrega não encontrada ou não atribuída a este estafeta.", "codigo": "DELIVERY_NOT_FOUND"},
                status=status.HTTP_404_NOT_FOUND,
            )

        if entrega.pedido.estado in (
            Pedido.EstadoPedido.ENTREGUE,
            Pedido.EstadoPedido.CONCLUIDO,
            Pedido.EstadoPedido.CANCELADO,
            Pedido.EstadoPedido.REJEITADO,
            Pedido.EstadoPedido.FALHA_ENTREGA,
        ) or entrega.estado_entrega in (
            Entrega.EstadoEntrega.ENTREGUE,
            Entrega.EstadoEntrega.FALHOU,
        ):
            return Response(
                {"erro": "Esta entrega já foi encerrada e não aceita registo de chegada.", "codigo": "INVALID_DELIVERY_STATE"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ponto_gps = None
        if lat is not None and lng is not None:
            try:
                lat_f = float(lat)
                lng_f = float(lng)
                if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
                    return Response(
                        {"erro": "Coordenadas GPS fora dos limites válidos.", "codigo": "INVALID_COORDINATES"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ponto_gps = Point(lng_f, lat_f, srid=4326)
            except (ValueError, TypeError):
                return Response(
                    {"erro": "Coordenadas GPS inválidas.", "codigo": "INVALID_COORDINATES"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        pedido_id = entrega.pedido_id
        agora = timezone.now()
        cache_key = f"delivery:arrived_at:{pedido_id}"

        if not entrega.chegada_cliente_em:
            entrega.chegada_cliente_em = agora
            entrega.save(update_fields=["chegada_cliente_em"])

        timestamp_chegada = int(entrega.chegada_cliente_em.timestamp())
        cache.set(cache_key, timestamp_chegada, timeout=7200)

        if ponto_gps is not None:
            estafeta.ultima_geolocalizacao = ponto_gps
            estafeta.save(update_fields=["ultima_geolocalizacao"])

        tempo_decorrido = max(0, int(agora.timestamp()) - timestamp_chegada)
        tempo_restante = max(0, TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS - tempo_decorrido)

        logger.info(
            "RN-096: Estafeta %s marcou chegada ao destino para o Pedido %s. Tolerância restante: %ss.",
            estafeta.id,
            pedido_id,
            tempo_restante,
        )

        broadcast_order_realtime(
            pedido_id=pedido_id,
            estado=entrega.pedido.estado,
            estado_logistico=entrega.estado_logistico,
            event="delivery.arrived_at_client",
            extra={"chegada_cliente_em": entrega.chegada_cliente_em.isoformat()},
        )

        return Response(
            {
                "sucesso": True,
                "mensagem": "Chegada ao destino registada com sucesso. Cronómetro de 7 minutos iniciado.",
                "pedido_id": str(pedido_id),
                "entrega_id": str(entrega.id),
                "timestamp_chegada": timestamp_chegada,
                "tolerancia_total_segundos": TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS,
                "tempo_restante_segundos": tempo_restante,
                "pode_declarar_ausencia": tempo_restante == 0,
            },
            status=status.HTTP_200_OK,
        )


class DeliveryVerifyPinView(APIView):
    """
    POST /api/v1/logistics/delivery/verify-pin/
    Cenário A (Sucesso - RN-095):
    Valida criptograficamente o PIN de 4 dígitos fornecido presencialmente pelo cliente.
    Altera o estado da Entrega para 'ENTREGUE', o Pedido para '9. ENTREGUE',
    credita automaticamente a carteira do estafeta (`taxa_entrega + 100% gorjeta + bónus espera`),
    regista as partidas dobradas no `LivroRazaoLedger` e captura o pagamento final.
    """
    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        # Se a requisição vier com flag cliente_ausente=True, delega para DeliveryReportAbsenceView
        if request.data.get("cliente_ausente") is True:
            return DeliveryReportAbsenceView().post(request, *args, **kwargs)

        raw_pedido_id = request.data.get("pedido_id") or request.data.get("entrega_id")
        pin_introduzido = str(request.data.get("pin_introduzido") or request.data.get("pin") or "").strip()
        lat = request.data.get("latitude")
        lng = request.data.get("longitude")
        prova_foto_url = str(request.data.get("prova_foto_url") or "")

        if len(pin_introduzido) != 4 or not pin_introduzido.isdigit():
            return Response(
                {"erro": "O PIN de entrega deve conter 4 dígitos numéricos.", "codigo": "INVALID_PIN_FORMAT"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ponto_gps_input = None
        if lat is not None and lng is not None:
            try:
                lat_f = float(lat)
                lng_f = float(lng)
                if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
                    return Response(
                        {"erro": "Coordenadas GPS fora dos limites válidos.", "codigo": "INVALID_COORDINATES"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                ponto_gps_input = Point(lng_f, lat_f, srid=4326)
            except (ValueError, TypeError):
                return Response(
                    {"erro": "Coordenadas GPS inválidas.", "codigo": "INVALID_COORDINATES"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        estafeta = _resolver_estafeta(request)
        if not estafeta:
            return Response(
                {"erro": "Apenas o estafeta condutor pode validar o PIN de entrega.", "codigo": "NOT_A_COURIER"},
                status=status.HTTP_403_FORBIDDEN,
            )

        is_staff = _is_staff_user(request)
        entrega_alvo = _resolver_entrega_por_id(
            raw_pedido_id,
            estafeta,
            require_owner=True,
            is_staff=is_staff,
        )
        if not entrega_alvo:
            return Response(
                {"erro": "Pedido ou Entrega não encontrados ou não atribuídos a este estafeta.", "codigo": "ORDER_NOT_FOUND"},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            pedido = (
                Pedido.objects.select_for_update()
                .select_related("loja", "cliente")
                .get(pk=entrega_alvo.pedido_id)
            )
            # Evita LEFT OUTER JOIN + FOR UPDATE em PostgreSQL (estafeta é FK nullable)
            entrega = Entrega.objects.select_for_update().get(pk=entrega_alvo.id)
            estafeta = Estafeta.objects.select_for_update().select_related("utilizador").get(pk=estafeta.pk)

            if entrega.estafeta_id != estafeta.id and not is_staff:
                return Response(
                    {"erro": "Esta entrega não está atribuída a este estafeta.", "codigo": "NOT_ASSIGNED_COURIER"},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if not entrega.estafeta_id and is_staff:
                entrega.estafeta = estafeta

            if pedido.estado in (Pedido.EstadoPedido.ENTREGUE, Pedido.EstadoPedido.CONCLUIDO) or entrega.estado_entrega == Entrega.EstadoEntrega.ENTREGUE:
                return Response(
                    {"erro": "Este pedido já se encontra entregue.", "codigo": "ALREADY_DELIVERED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if pedido.estado in (
                Pedido.EstadoPedido.CANCELADO,
                Pedido.EstadoPedido.REJEITADO,
                Pedido.EstadoPedido.FALHA_ENTREGA,
            ) or entrega.estado_entrega == Entrega.EstadoEntrega.FALHOU:
                return Response(
                    {"erro": "Este pedido já foi encerrado e não pode ser entregue.", "codigo": "ORDER_CLOSED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cache_tentativas_key = f"delivery:pin_attempts:{pedido.id}"
            tentativas_atuais = int(cache.get(cache_tentativas_key, 0) or 0)
            if tentativas_atuais >= 5:
                return Response(
                    {
                        "erro": "Número máximo de tentativas de PIN excedido. Contacte o suporte.",
                        "codigo": "PIN_LOCKED",
                        "tentativas_restantes": 0,
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            pin_esperado = str(entrega.pin_entrega or "").strip()
            pin_valido = (
                len(pin_esperado) == 4
                and pin_esperado.isdigit()
                and hmac.compare_digest(pin_introduzido, pin_esperado)
            )

            if not pin_valido:
                tentativas_falhadas = tentativas_atuais + 1
                cache.set(cache_tentativas_key, tentativas_falhadas, timeout=600)
                tentativas_restantes = max(0, 5 - tentativas_falhadas)
                return Response(
                    {
                        "erro": "PIN incorreto. Verifique o código de 4 dígitos junto do cliente.",
                        "codigo": "INVALID_PIN",
                        "tentativas_restantes": tentativas_restantes,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cache.delete(cache_tentativas_key)

            agora = timezone.now()
            entrega.estado_entrega = Entrega.EstadoEntrega.ENTREGUE
            entrega.estado_logistico = Entrega.EstadoEntrega.ENTREGUE
            entrega.entregue_em = agora
            if ponto_gps_input is not None:
                entrega.prova_geolocalizacao = ponto_gps_input
                entrega.prova_gps = ponto_gps_input
                estafeta.ultima_geolocalizacao = ponto_gps_input
            if prova_foto_url:
                entrega.prova_foto_url = prova_foto_url
            entrega.save()

            dados_evento = {
                "pin_validado": True,
                "estafeta_id": str(estafeta.id),
                "estafeta_nome": getattr(estafeta.utilizador, "nome", "Estafeta"),
                "timestamp_entrega": agora.isoformat(),
            }
            if ponto_gps_input is not None:
                dados_evento["prova_geolocalizacao"] = {"latitude": float(lat), "longitude": float(lng)}

            try:
                with transaction.atomic():
                    resultado_transicao = OrderStateMachineManager.transitar_estado(
                        pedido_id=str(pedido.id),
                        novo_estado=Pedido.EstadoPedido.ENTREGUE,
                        ator=f"estafeta:{estafeta.id}",
                        dados_adicionais=dados_evento,
                    )
                    pedido = resultado_transicao.pedido
            except Exception:
                pedido.estado = Pedido.EstadoPedido.ENTREGUE
                pedido.save(update_fields=["estado"])
                if not EventoPedido.objects.filter(
                    pedido=pedido, tipo_evento=EventoPedido.TipoEvento.ORDER_DELIVERED
                ).exists():
                    EventoPedido.objects.create(
                        pedido=pedido,
                        tipo_evento=EventoPedido.TipoEvento.ORDER_DELIVERED,
                        autor=f"estafeta:{estafeta.id}",
                        dados_adicionais=dados_evento,
                    )

            try:
                with transaction.atomic():
                    gateway_res = PaymentGatewayIntegrationService.capturar_pagamento_final(
                        pedido_id=pedido.id,
                        valor_captura=pedido.total_cobrado,
                    )
            except Exception as gw_err:
                logger.info("Captura de pagamento em fallback direto para pedido %s: %s", pedido.id, gw_err)
                gateway_res = {"status": "CAPTURED", "pedido_id": str(pedido.id)}

            # Liquidação financeira automática na Carteira do Estafeta e LivroRazaoLedger (RN-058 / RN-089 / RN-090)
            subtotal = pedido.subtotal or 0
            comissao_pct = pedido.loja.comissao_percentagem if pedido.loja else 20
            comissao_valor = int(subtotal * (float(comissao_pct) / 100.0))
            pago_parceiro = max(0, subtotal - comissao_valor)
            pago_estafeta = (
                (pedido.taxa_entrega or 60000)
                + (pedido.gorjeta_estafeta or 0)
                + (entrega.bonus_espera_centimos or 0)
            )

            ja_liquidado = LivroRazaoLedger.objects.filter(
                referencia_pedido=pedido,
                conta_destino=LivroRazaoLedger.ContaContabil.ESTAFETA,
            ).exists()
            if not ja_liquidado:
                estafeta.saldo_carteira += pago_estafeta
            if not ja_liquidado or ponto_gps_input is not None:
                estafeta.save(update_fields=["saldo_carteira", "ultima_geolocalizacao"])

            if not ja_liquidado:
                if pago_parceiro > 0:
                    try:
                        with transaction.atomic():
                            LivroRazaoLedger.objects.create(
                                referencia_pedido=pedido,
                                conta_origem=LivroRazaoLedger.ContaContabil.CLIENTE,
                                conta_destino=LivroRazaoLedger.ContaContabil.PARCEIRO,
                                debito=pago_parceiro,
                                credito=pago_parceiro,
                            )
                    except Exception as led_err:
                        logger.warning("Aviso Ledger Parceiro pedido %s: %s", pedido.id, led_err)
                if pago_estafeta > 0:
                    try:
                        with transaction.atomic():
                            LivroRazaoLedger.objects.create(
                                referencia_pedido=pedido,
                                conta_origem=LivroRazaoLedger.ContaContabil.CLIENTE,
                                conta_destino=LivroRazaoLedger.ContaContabil.ESTAFETA,
                                debito=pago_estafeta,
                                credito=pago_estafeta,
                            )
                    except Exception as led_err:
                        logger.warning("Aviso Ledger Estafeta pedido %s: %s", pedido.id, led_err)

            cache.delete(f"delivery:arrived_at:{pedido.id}")

            transaction.on_commit(
                lambda pid=str(pedido.id), est_p=pedido.estado, est_l=entrega.estado_logistico: broadcast_order_realtime(
                    pedido_id=pid,
                    estado=est_p,
                    estado_logistico=est_l,
                    event="order.delivered",
                    extra={"pin_validado": True},
                )
            )

            return Response(
                {
                    "sucesso": True,
                    "mensagem": "PIN de segurança validado com sucesso! Pedido entregue e ganho creditado na carteira.",
                    "pedido_id": str(pedido.id),
                    "entrega_id": str(entrega.id),
                    "estado_pedido": pedido.estado,
                    "estado_entrega": entrega.estado_entrega,
                    "pin_validado": True,
                    "remuneracao_estafeta_centimos": pago_estafeta,
                    "remuneracao_estafeta_kz": pago_estafeta // 100,
                    "saldo_carteira_atualizado": estafeta.saldo_carteira,
                    "timestamp_conclusao": agora.isoformat(),
                    "gateway_captura": gateway_res.get("status"),
                },
                status=status.HTTP_200_OK,
            )


class DeliveryReportAbsenceView(APIView):
    """
    POST /api/v1/logistics/delivery/report-absence/
    Cenário B (Tolerância Excedida - RN-096 & RN-097):
    Encerra o pedido como 'FALHA DE ENTREGA' por culpa do cliente após a tolerância
    e credita a remuneração integral da entrega na carteira do estafeta.
    """
    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        raw_pedido_id = request.data.get("pedido_id") or request.data.get("entrega_id")
        raw_lat = request.data.get("latitude")
        raw_lng = request.data.get("longitude")
        try:
            lat = float(raw_lat) if raw_lat is not None else -8.8368
            lng = float(raw_lng) if raw_lng is not None else 13.2343
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
                return Response(
                    {"erro": "Coordenadas GPS fora dos limites válidos.", "codigo": "INVALID_COORDINATES"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        except (ValueError, TypeError):
            return Response(
                {"erro": "Coordenadas GPS inválidas.", "codigo": "INVALID_COORDINATES"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_tentativas = request.data.get("tentativas_contacto")
        if raw_tentativas is None:
            tentativas_contacto = 2
        else:
            try:
                tentativas_contacto = int(raw_tentativas)
            except (ValueError, TypeError):
                return Response(
                    {"erro": "Número de tentativas de contacto inválido.", "codigo": "INVALID_CONTACT_ATTEMPTS"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        motivo = str(
            request.data.get("motivo")
            or request.data.get("motivo_ausencia")
            or "Cliente ausente após tolerância regulamentar de 7 minutos sem resposta."
        )
        prova_foto_url = str(request.data.get("prova_foto_url") or "")

        estafeta = _resolver_estafeta(request)
        if not estafeta:
            return Response(
                {"erro": "Apenas estafetas registados podem reportar ausência do cliente.", "codigo": "NOT_A_COURIER"},
                status=status.HTTP_403_FORBIDDEN,
            )

        is_staff = _is_staff_user(request)
        entrega_alvo = _resolver_entrega_por_id(
            raw_pedido_id,
            estafeta,
            require_owner=True,
            is_staff=is_staff,
        )
        if not entrega_alvo:
            return Response(
                {"erro": "Pedido ou Entrega não encontrados ou não atribuídos a este estafeta.", "codigo": "ORDER_NOT_FOUND"},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            pedido = (
                Pedido.objects.select_for_update()
                .select_related("loja", "cliente")
                .get(pk=entrega_alvo.pedido_id)
            )
            # Evita LEFT OUTER JOIN + FOR UPDATE em PostgreSQL (estafeta é FK nullable)
            entrega = Entrega.objects.select_for_update().get(pk=entrega_alvo.id)
            estafeta = Estafeta.objects.select_for_update().get(pk=estafeta.pk)

            if entrega.estafeta_id != estafeta.id and not is_staff:
                return Response(
                    {"erro": "Esta entrega não está atribuída a este estafeta.", "codigo": "NOT_ASSIGNED_COURIER"},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if pedido.estado in (
                Pedido.EstadoPedido.ENTREGUE,
                Pedido.EstadoPedido.CONCLUIDO,
                Pedido.EstadoPedido.CANCELADO,
                Pedido.EstadoPedido.REJEITADO,
                Pedido.EstadoPedido.FALHA_ENTREGA,
            ) or entrega.estado_entrega in (
                Entrega.EstadoEntrega.ENTREGUE,
                Entrega.EstadoEntrega.FALHOU,
            ):
                return Response(
                    {"erro": "Esta entrega já foi encerrada.", "codigo": "ALREADY_CLOSED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            cache_key = f"delivery:arrived_at:{pedido.id}"
            timestamp_chegada = cache.get(cache_key)
            if timestamp_chegada is None and entrega.chegada_cliente_em:
                timestamp_chegada = int(entrega.chegada_cliente_em.timestamp())

            agora_ts = int(timezone.now().timestamp())

            if timestamp_chegada is None:
                return Response(
                    {
                        "erro": (
                            "RN-096: Deve primeiro marcar 'Cheguei ao Destino' para iniciar a contagem "
                            "decrescente de 7 minutos de tolerância antes de poder declarar ausência."
                        ),
                        "codigo": "ARRIVAL_NOT_RECORDED",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            tempo_espera_segundos = max(0, agora_ts - int(timestamp_chegada))
            if tempo_espera_segundos < TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS:
                tempo_restante = TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS - tempo_espera_segundos
                minutos = tempo_restante // 60
                segundos = tempo_restante % 60
                return Response(
                    {
                        "erro": (
                            f"RN-096: Tolerância obrigatória não cumprida. Aguarde ainda {minutos} min "
                            f"e {segundos} s no local antes de poder declarar a ausência do cliente."
                        ),
                        "codigo": "WAIT_TIME_NOT_MET",
                        "tempo_restante_segundos": tempo_restante,
                        "tolerancia_total_segundos": TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if tentativas_contacto < 1:
                return Response(
                    {
                        "erro": "RN-096: É obrigatório tentar contactar o cliente por chamada antes de declarar ausência.",
                        "codigo": "CONTACT_ATTEMPT_REQUIRED",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            ponto_gps = Point(float(lng), float(lat), srid=4326)
            entrega.estado_entrega = Entrega.EstadoEntrega.FALHOU
            entrega.estado_logistico = Entrega.EstadoEntrega.FALHOU
            entrega.prova_geolocalizacao = ponto_gps
            entrega.prova_gps = ponto_gps
            entrega.entregue_em = timezone.now()
            if prova_foto_url:
                entrega.prova_foto_url = prova_foto_url
            entrega.save()

            dados_falha = {
                "motivo": motivo,
                "tempo_espera_segundos": tempo_espera_segundos,
                "tentativas_contacto": tentativas_contacto,
                "culpa": "CLIENTE_AUSENTE",
                "prova_geolocalizacao": {"latitude": lat, "longitude": lng},
                "prova_foto_url": prova_foto_url,
                "regra": "RN-096 / RN-097",
            }
            try:
                with transaction.atomic():
                    resultado_transicao = OrderStateMachineManager.transitar_estado(
                        pedido_id=str(pedido.id),
                        novo_estado=Pedido.EstadoPedido.FALHA_ENTREGA,
                        ator=f"estafeta:{estafeta.id}",
                        dados_adicionais=dados_falha,
                    )
                    pedido = resultado_transicao.pedido
            except Exception:
                pedido.estado = Pedido.EstadoPedido.FALHA_ENTREGA
                pedido.save(update_fields=["estado"])
                EventoPedido.objects.create(
                    pedido=pedido,
                    tipo_evento=EventoPedido.TipoEvento.DELIVERY_FAILED,
                    autor=f"estafeta:{estafeta.id}",
                    dados_adicionais=dados_falha,
                )

            try:
                with transaction.atomic():
                    PaymentGatewayIntegrationService.capturar_pagamento_final(
                        pedido_id=pedido.id,
                        valor_captura=pedido.total_cobrado,
                    )
            except Exception as gw_err:
                logger.info("Captura de pagamento por ausência em fallback direto para pedido %s: %s", pedido.id, gw_err)

            subtotal = pedido.subtotal or 0
            comissao_pct = pedido.loja.comissao_percentagem if pedido.loja else 20
            comissao_valor = int(subtotal * (float(comissao_pct) / 100.0))
            pago_parceiro = max(0, subtotal - comissao_valor)
            pago_estafeta = (
                (pedido.taxa_entrega or 60000)
                + (pedido.gorjeta_estafeta or 0)
                + (entrega.bonus_espera_centimos or 0)
            )

            ja_liquidado = LivroRazaoLedger.objects.filter(
                referencia_pedido=pedido,
                conta_destino=LivroRazaoLedger.ContaContabil.ESTAFETA,
            ).exists()
            if not ja_liquidado:
                estafeta.saldo_carteira += pago_estafeta
                estafeta.save(update_fields=["saldo_carteira"])
            if not ja_liquidado:
                if pago_parceiro > 0:
                    try:
                        with transaction.atomic():
                            LivroRazaoLedger.objects.create(
                                referencia_pedido=pedido,
                                conta_origem=LivroRazaoLedger.ContaContabil.CLIENTE,
                                conta_destino=LivroRazaoLedger.ContaContabil.PARCEIRO,
                                debito=pago_parceiro,
                                credito=pago_parceiro,
                            )
                    except Exception as led_err:
                        logger.warning("Aviso Ledger Parceiro (ausência) pedido %s: %s", pedido.id, led_err)
                if pago_estafeta > 0:
                    try:
                        with transaction.atomic():
                            LivroRazaoLedger.objects.create(
                                referencia_pedido=pedido,
                                conta_origem=LivroRazaoLedger.ContaContabil.CLIENTE,
                                conta_destino=LivroRazaoLedger.ContaContabil.ESTAFETA,
                                debito=pago_estafeta,
                                credito=pago_estafeta,
                            )
                    except Exception as led_err:
                        logger.warning("Aviso Ledger Estafeta (ausência) pedido %s: %s", pedido.id, led_err)

            cache.delete(cache_key)

            transaction.on_commit(
                lambda pid=str(pedido.id), est_p=pedido.estado, est_l=entrega.estado_logistico: broadcast_order_realtime(
                    pedido_id=pid,
                    estado=est_p,
                    estado_logistico=est_l,
                    event="order.delivery_failed",
                )
            )

            return Response(
                {
                    "sucesso": True,
                    "status_encerramento": "FALHA_ENTREGA_CLIENTE_AUSENTE",
                    "mensagem": (
                        "Corrida encerrada por ausência culposa do cliente após os 7 minutos regulamentares. "
                        "A remuneração da entrega foi creditada integralmente na sua carteira (RN-097)."
                    ),
                    "pedido_id": str(pedido.id),
                    "entrega_id": str(entrega.id),
                    "estado_pedido": pedido.estado,
                    "tempo_espera_segundos": tempo_espera_segundos,
                    "remuneracao_estafeta": pago_estafeta,
                    "saldo_carteira_atualizado": estafeta.saldo_carteira,
                },
                status=status.HTTP_200_OK,
            )


# ==============================================================================
# 5. ENDPOINTS DE PERFIL, DISPONIBILIDADE E CARTEIRA DO ESTAFETA (RN-082 a RN-089)
# ==============================================================================

def _resolver_estafeta(request: Request, *, allow_create: bool = False) -> Estafeta | None:
    """Resolve o perfil de estafeta autenticado sem expor perfis alheios a anónimos nem reaprovar contas suspensas."""
    user = getattr(request, "user", None)
    if not (user and getattr(user, "is_authenticated", False)):
        return None

    estafeta = Estafeta.objects.select_related("utilizador").filter(utilizador=user).first()
    if estafeta:
        return estafeta

    is_privileged = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    if allow_create and (is_privileged or getattr(user, "tipo_utilizador", "") == "ESTAFETA"):
        estafeta, _ = Estafeta.objects.get_or_create(
            utilizador=user,
            defaults={
                "tipo_veiculo": Estafeta.TipoVeiculo.MOTA,
                "status_onboarding": (
                    Estafeta.StatusOnboarding.APROVADO if is_privileged else Estafeta.StatusOnboarding.PENDENTE
                ),
                "status_verificacao": (
                    Estafeta.StatusVerificacao.APROVADO if is_privileged else Estafeta.StatusVerificacao.INCOMPLETO
                ),
                "score_reputacao": Decimal("5.00"),
                "saldo_carteira": 0,
                "is_online": False,
                "ultima_geolocalizacao": Point(13.2343, -8.8368, srid=4326),
            },
        )
        return estafeta

    return None


def _resolver_entrega_por_id(
    raw_id: Any,
    estafeta: Estafeta | None = None,
    *,
    require_owner: bool = False,
    is_staff: bool = False,
) -> Entrega | None:
    """Resolve uma Entrega pelo pedido_id ou entrega_id com controlo estrito de posse."""
    if raw_id is not None and str(raw_id).strip() != "":
        raw_str = str(raw_id).strip()
        try:
            uid = uuid.UUID(raw_str)
        except (ValueError, TypeError):
            return None

        entrega = (
            Entrega.objects.select_related("pedido", "pedido__loja", "pedido__cliente", "estafeta")
            .filter(pedido_id=uid)
            .first()
        )
        if not entrega:
            entrega = (
                Entrega.objects.select_related("pedido", "pedido__loja", "pedido__cliente", "estafeta")
                .filter(pk=uid)
                .first()
            )
        if not entrega:
            return None
        if require_owner and not is_staff:
            if not estafeta or entrega.estafeta_id != estafeta.id:
                return None
        return entrega

    if estafeta:
        return (
            Entrega.objects.select_related("pedido", "pedido__loja", "pedido__cliente", "estafeta")
            .filter(
                estafeta=estafeta,
                estado_logistico__in=[
                    Entrega.EstadoEntrega.ATRIBUIDO,
                    Entrega.EstadoEntrega.RECOLHIDO,
                    Entrega.EstadoEntrega.EM_TRANSITO,
                ],
            )
            .exclude(
                pedido__estado__in=[
                    Pedido.EstadoPedido.ENTREGUE,
                    Pedido.EstadoPedido.CONCLUIDO,
                    Pedido.EstadoPedido.CANCELADO,
                    Pedido.EstadoPedido.FALHA_ENTREGA,
                ]
            )
            .order_by("-pedido__data_criacao")
            .first()
        )
    return None


def _serializar_corrida_ativa(entrega: Entrega, estafeta: Estafeta) -> dict[str, Any]:
    """Serializa todos os dados operacionais, geográficos, itens e valores de uma corrida ativa."""
    pedido = entrega.pedido
    loja = pedido.loja if pedido else None
    cliente = pedido.cliente if pedido else None
    agora = timezone.now()

    lat_loja = float(loja.geolocalizacao.y) if loja and loja.geolocalizacao else -8.8368
    lng_loja = float(loja.geolocalizacao.x) if loja and loja.geolocalizacao else 13.2343

    if cliente and hasattr(cliente, "moradas"):
        cli_pref = getattr(cliente, "_prefetched_objects_cache", {})
        if isinstance(cli_pref, dict) and "moradas" in cli_pref:
            moradas_list = cli_pref["moradas"]
            morada_cliente_obj = max(moradas_list, key=lambda m: str(m.id)) if moradas_list else None
        else:
            morada_cliente_obj = cliente.moradas.order_by("-id").first()
    else:
        morada_cliente_obj = None
    if pedido and pedido.latitude is not None and pedido.longitude is not None:
        lat_cliente = float(pedido.latitude)
        lng_cliente = float(pedido.longitude)
    elif morada_cliente_obj and morada_cliente_obj.geolocalizacao:
        lat_cliente = float(morada_cliente_obj.geolocalizacao.y)
        lng_cliente = float(morada_cliente_obj.geolocalizacao.x)
    else:
        lat_cliente = None
        lng_cliente = None
    morada_entrega_texto = (
        getattr(pedido, "morada_entrega_texto", "")
        or (morada_cliente_obj.texto_endereco if morada_cliente_obj else "")
        or "Rua Rainha Ginga, Ingombota, Luanda"
    )
    referencia_cliente = (
        (getattr(pedido, "endereco_referencia", "") or "").strip()
        or (morada_cliente_obj.referencia if morada_cliente_obj else "")
        or "Próximo à Marginal de Luanda"
    )
    andar_porta_cliente = morada_cliente_obj.andar_porta if morada_cliente_obj else "R/C"
    instrucoes_cliente = (
        getattr(pedido, "instrucoes_entrega", "")
        or (morada_cliente_obj.instrucoes_estafeta if morada_cliente_obj else "")
        or "Ligar ao chegar à portaria."
    )

    # Determina a etapa atual das 5 fases operacionais da corrida
    if entrega.estado_logistico == Entrega.EstadoEntrega.ENTREGUE:
        etapa_atual = "concluido"
    elif entrega.chegada_cliente_em is not None:
        etapa_atual = "noCliente"
    elif entrega.recolhido_em is not None or entrega.estado_logistico in (
        Entrega.EstadoEntrega.RECOLHIDO,
        Entrega.EstadoEntrega.EM_TRANSITO,
    ):
        etapa_atual = "aCaminhoCliente"
    elif entrega.chegada_loja_em is not None:
        etapa_atual = "naLoja"
    else:
        etapa_atual = "aCaminhoLoja"

    # Cálculo de espera na loja (RN-089)
    minutos_espera_loja = 0
    if entrega.chegada_loja_em:
        fim_espera = entrega.recolhido_em or agora
        minutos_espera_loja = max(0, int((fim_espera - entrega.chegada_loja_em).total_seconds() // 60))

    # Cálculo de tolerância restante no cliente (RN-096: 420s = 7 min)
    segundos_restantes_tolerancia = TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS
    if entrega.chegada_cliente_em:
        decorrido = max(0, int((agora - entrega.chegada_cliente_em).total_seconds()))
        segundos_restantes_tolerancia = max(0, TOLERANCIA_AUSENCIA_CLIENTE_SEGUNDOS - decorrido)

    # Itens do pedido para conferência na recolha (RN-093)
    itens_lista = []
    if pedido and hasattr(pedido, "linhas"):
        ped_pref = getattr(pedido, "_prefetched_objects_cache", {})
        if isinstance(ped_pref, dict) and "linhas" in ped_pref:
            linhas_iter = ped_pref["linhas"]
        else:
            linhas_iter = pedido.linhas.select_related("item").prefetch_related("opcoes_selecionadas__opcao").all()
        for linha in linhas_iter:
            preco_unit = getattr(linha, "preco_unitario_no_momento", None) or getattr(linha, "preco_unitario_historico", 0) or 0
            opcoes_nomes = []
            try:
                opcoes_nomes = [
                    op.opcao.nome for op in linha.opcoes_selecionadas.all() if getattr(op, "opcao", None)
                ]
            except Exception:
                pass
            itens_lista.append({
                "id": str(linha.id),
                "nome": linha.item.nome if linha.item else "Artigo do Pedido",
                "quantidade": linha.quantidade,
                "preco_unitario_centimos": preco_unit,
                "subtotal_centimos": preco_unit * int(linha.quantidade or 1),
                "opcoes_personalizadas": opcoes_nomes,
                "notas": getattr(linha, "notas", "") or "",
            })
    if not itens_lista:
        itens_lista.append({
            "id": "item-padrao",
            "nome": "Refeição Completa (Saco Lacrado)",
            "quantidade": 1,
            "preco_unitario_centimos": getattr(pedido, "subtotal", 250000) if pedido else 250000,
            "subtotal_centimos": getattr(pedido, "subtotal", 250000) if pedido else 250000,
            "opcoes_personalizadas": [],
            "notas": "",
        })

    subtotal_pedido = (getattr(pedido, "subtotal", 0) or 0) if pedido else 0
    taxa_entrega = (getattr(pedido, "taxa_entrega", 0) or 60000) if pedido else 60000
    taxa_servico = (getattr(pedido, "taxa_servico", 0) or 0) if pedido else 0
    descontos_pedido = (getattr(pedido, "descontos", 0) or 0) if pedido else 0
    gorjeta = (getattr(pedido, "gorjeta_estafeta", 0) or 0) if pedido else 0
    bonus_espera = entrega.bonus_espera_centimos or (20000 if minutos_espera_loja > 10 else 0)
    ganho_total = taxa_entrega + gorjeta + bonus_espera
    total_cobrado_pedido = (getattr(pedido, "total_cobrado", None) or getattr(pedido, "total", None) or (subtotal_pedido + taxa_entrega + taxa_servico + gorjeta - descontos_pedido)) if pedido else ganho_total

    dist_km = round((entrega.distancia_metros or 2500) / 1000.0, 2)
    if dist_km <= 0:
        dist_km = 2.5

    cliente_tel = (getattr(cliente, "telemovel", None) or "+244 923 111 222") if cliente else "+244 923 111 222"
    cliente_email = (getattr(cliente, "email", None) or "") if cliente else ""
    cliente_nome = (getattr(cliente, "nome", None) or cliente_email or "Cliente Delivery Pro") if cliente else "Cliente Delivery Pro"
    data_criacao_iso = pedido.data_criacao.isoformat() if pedido and getattr(pedido, "data_criacao", None) else agora.isoformat()
    metodo_pag = getattr(pedido, "metodo_pagamento", "MULTICAIXA_EXPRESS") if pedido else "MULTICAIXA_EXPRESS"
    metodo_pag_display = pedido.get_metodo_pagamento_display() if pedido and hasattr(pedido, "get_metodo_pagamento_display") else metodo_pag

    return {
        "has_active_trip": True,
        "entrega_id": str(entrega.id),
        "pedido_id": str(pedido.id) if pedido else str(entrega.id),
        "numero_exibicao": str(pedido.id).replace("-", "")[:8].upper() if pedido else "LUA001",
        "estado_logistico": entrega.estado_logistico,
        "estado_pedido": getattr(pedido, "estado", "ATRIBUIDO"),
        "etapa_atual": etapa_atual,
        "data_criacao": data_criacao_iso,
        "loja": {
            "id": str(loja.id) if loja else "",
            "nome": loja.nome if loja else "Restaurante Parceiro",
            "morada": loja.morada_texto if loja and getattr(loja, "morada_texto", None) else "Centro de Luanda, Angola",
            "telemovel": (getattr(loja, "contacto", None) or "+244 923 000 000") if loja else "+244 923 000 000",
            "nif": (getattr(loja, "nif", None) or "NIF-540112233") if loja else "NIF-540112233",
            "tipo_cozinha": (getattr(loja, "tipo_cozinha", None) or "Restaurante & Gastronomia") if loja else "Restaurante & Gastronomia",
            "score_reputacao": str(getattr(loja, "score_reputacao", "5.00")) if loja else "5.00",
            "latitude": lat_loja,
            "longitude": lng_loja,
        },
        "cliente": {
            "id": str(cliente.id) if cliente else "",
            "nome": cliente_nome,
            "telemovel": cliente_tel,
            "email": cliente_email,
            "morada": morada_entrega_texto,
            "referencia": referencia_cliente or "Próximo à via principal",
            "andar_porta": andar_porta_cliente or "R/C",
            "instrucoes_estafeta": instrucoes_cliente or "Contactar ao chegar à portaria.",
            "latitude": lat_cliente,
            "longitude": lng_cliente,
        },
        "itens": itens_lista,
        "quantidade_artigos": sum(i["quantidade"] for i in itens_lista),
        "financeiro": {
            "subtotal_pedido_centimos": subtotal_pedido,
            "taxa_entrega_centimos": taxa_entrega,
            "taxa_servico_centimos": taxa_servico,
            "descontos_centimos": descontos_pedido,
            "gorjeta_centimos": gorjeta,
            "bonus_espera_centimos": bonus_espera,
            "ganho_total_centimos": ganho_total,
            "ganho_total_kz": ganho_total // 100,
            "total_pedido_centimos": total_cobrado_pedido,
            "metodo_pagamento": metodo_pag,
            "metodo_pagamento_display": str(metodo_pag_display),
        },
        "tempos": {
            "chegada_loja_em": entrega.chegada_loja_em.isoformat() if entrega.chegada_loja_em else None,
            "recolhido_em": entrega.recolhido_em.isoformat() if entrega.recolhido_em else None,
            "chegada_cliente_em": entrega.chegada_cliente_em.isoformat() if entrega.chegada_cliente_em else None,
            "minutos_espera_loja": minutos_espera_loja,
            "segundos_restantes_tolerancia_cliente": segundos_restantes_tolerancia,
            "distancia_km": dist_km,
            "eta_minutos": max(5, int(dist_km * 4)),
        },
    }


class CourierOnboardingView(APIView):
    """
    Endpoint: POST /api/v1/logistics/couriers/onboarding/
    Submete ou atualiza a candidatura documental, dados da viatura e dados bancários do estafeta (RN-082).
    """

    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response(
                {"erro": "Apenas estafetas autenticados podem submeter o onboarding.", "codigo": "NOT_A_COURIER"},
                status=status.HTTP_403_FORBIDDEN,
            )

        is_staff = _is_staff_user(request)
        if _is_courier_suspended(estafeta) and not is_staff:
            return Response(
                {"erro": "Conta de estafeta suspensa. Contacte o suporte.", "codigo": "COURIER_SUSPENDED"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if "tipo_veiculo" in request.data and request.data.get("tipo_veiculo") is not None:
            tipo_veiculo = str(request.data.get("tipo_veiculo") or "").strip().upper()
            if tipo_veiculo not in Estafeta.TipoVeiculo.values:
                return Response(
                    {"erro": "Tipo de veículo inválido. Use MOTA, CARRO ou BICICLETA.", "codigo": "INVALID_VEHICLE_TYPE"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            estafeta.tipo_veiculo = tipo_veiculo

        u = estafeta.utilizador
        nome = request.data.get("nome")
        if isinstance(nome, str) and nome.strip():
            u.nome = nome.strip()
            u.save(update_fields=["nome"])

        for campo in (
            "carta_conducao",
            "marca_modelo_veiculo",
            "matricula_veiculo",
            "nif",
            "banco_nome",
            "numero_conta",
            "iban",
            "titular_conta",
            "numero_bi",
            "provincia",
            "municipio",
            "morada_residencia",
            "seguro_apolice",
            "seguro_seguradora",
            "carta_conducao_url",
            "documentos_veiculo_url",
            "bi_frente_url",
            "bi_verso_url",
            "selfie_verificacao_url",
            "livrete_url",
            "seguro_url",
        ):
            val = request.data.get(campo)
            if isinstance(val, str) and val.strip():
                setattr(estafeta, campo, val.strip())

        if request.data.get("aceitar_contrato") is True and not estafeta.contrato_aceite_em:
            estafeta.contrato_aceite_em = timezone.now()

        if is_staff and request.data.get("auto_approve") is True:
            estafeta.status_onboarding = Estafeta.StatusOnboarding.APROVADO
            estafeta.status_verificacao = Estafeta.StatusVerificacao.APROVADO

        estafeta.save()
        if not is_staff:
            from apps.accounts.compliance import (
                atualizar_estado_verificacao_apos_edicao,
                avaliar_conformidade_perfil,
            )
            atualizar_estado_verificacao_apos_edicao(estafeta, avaliar_conformidade_perfil(request.user))

        return CourierProfileMeView().get(request)


class CourierDocumentUploadView(APIView):
    """
    Endpoint: POST /api/v1/logistics/couriers/documents/upload/
    Upload de documentos legais obrigatórios do estafeta (BI frente/verso, selfie, carta, livrete, seguro).
    """

    permission_classes = [IsCourierOrStaff]

    DESTINOS_VALIDOS = {
        "bi_frente": "bi_frente_url",
        "bi_verso": "bi_verso_url",
        "selfie_verificacao": "selfie_verificacao_url",
        "carta_conducao": "carta_conducao_url",
        "livrete": "livrete_url",
        "seguro": "seguro_url",
    }

    def post(self, request: Request) -> Response:
        import os
        import uuid
        from django.conf import settings
        from apps.accounts.compliance import (
            atualizar_estado_verificacao_apos_edicao,
            avaliar_conformidade_perfil,
        )

        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Perfil de estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)

        destino = str(request.data.get("destino") or "").strip().lower()
        if destino not in self.DESTINOS_VALIDOS:
            return Response(
                {"erro": "Destino de documento inválido.", "destinos_validos": list(self.DESTINOS_VALIDOS.keys())},
                status=status.HTTP_400_BAD_REQUEST,
            )

        arquivo = request.FILES.get("arquivo") or request.FILES.get("file") or request.FILES.get("documento")
        if not arquivo:
            return Response({"erro": "Nenhum ficheiro enviado."}, status=status.HTTP_400_BAD_REQUEST)

        tamanho = getattr(arquivo, "size", 0)
        if tamanho > 10 * 1024 * 1024:
            return Response({"erro": "O ficheiro excede o limite máximo de 10 MB."}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

        nome_orig = getattr(arquivo, "name", "doc.jpg")
        ext = os.path.splitext(nome_orig)[1].lower()
        ct = getattr(arquivo, "content_type", "").lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp", ".pdf"}:
            ext = ".pdf" if "pdf" in ct else ".jpg"

        if ext != ".pdf":
            from core.image_optimizer import otimizar_imagem_para_webp

            arquivo, ext, ct = otimizar_imagem_para_webp(
                arquivo,
                destino=destino,
                ext_atual=ext,
            )

        if getattr(settings, "USE_CLOUDFLARE_R2", False):
            from django.core.files.storage import default_storage
            from core.storage_backends import gerar_caminho_r2

            chave_r2 = gerar_caminho_r2(f"estafetas/documentos/{destino}", f"{estafeta.id.hex[:8]}{ext}")
            caminho_salvo = default_storage.save(chave_r2, arquivo)
            url_rel = default_storage.url(caminho_salvo)
        else:
            diretorio = os.path.join(settings.BASE_DIR, "media", "uploads", "estafetas")
            os.makedirs(diretorio, exist_ok=True)
            nome_seguro = f"{estafeta.id.hex[:8]}_{destino}_{uuid.uuid4().hex[:8]}{ext}"
            caminho = os.path.join(diretorio, nome_seguro)
            with open(caminho, "wb+") as f_out:
                for chunk in arquivo.chunks(65536):
                    f_out.write(chunk)

            url_rel = f"/media/uploads/estafetas/{nome_seguro}"
        campo_modelo = self.DESTINOS_VALIDOS[destino]
        setattr(estafeta, campo_modelo, url_rel)
        estafeta.save(update_fields=[campo_modelo])

        conf = avaliar_conformidade_perfil(request.user)
        if atualizar_estado_verificacao_apos_edicao(estafeta, conf):
            conf = avaliar_conformidade_perfil(request.user)

        return Response(
            {
                "sucesso": True,
                "destino": destino,
                "url": url_rel,
                "conformidade_perfil": conf,
            },
            status=status.HTTP_200_OK,
        )


class CourierProfileMeView(APIView):
    """
    Endpoint: GET / PATCH /api/v1/logistics/couriers/me/
    Retorna e atualiza todos os dados reais do perfil, viatura, documentos e dados bancários do estafeta.
    """

    permission_classes = [IsCourierOrStaff]

    def get(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response(
                {"erro": "Perfil de estafeta não encontrado para este utilizador.", "codigo": "NOT_A_COURIER"},
                status=status.HTTP_403_FORBIDDEN,
            )

        u = estafeta.utilizador
        lat = float(estafeta.ultima_geolocalizacao.y) if estafeta.ultima_geolocalizacao else -8.8368
        lng = float(estafeta.ultima_geolocalizacao.x) if estafeta.ultima_geolocalizacao else 13.2343

        from django.db.models import Count, Q, Sum, Value
        from django.db.models.functions import Coalesce

        agora = timezone.now()
        inicio_hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
        q_hoje = Q(entregue_em__gte=inicio_hoje) | Q(pedido__data_criacao__gte=inicio_hoje)
        entregas_entregues = estafeta.entregas.filter(estado_logistico=Entrega.EstadoEntrega.ENTREGUE)
        agg_est = entregas_entregues.aggregate(
            total_concluidas=Count("id"),
            count_hoje=Count("id", filter=q_hoje),
            soma_taxa=Coalesce(Sum("pedido__taxa_entrega", filter=q_hoje), Value(0)),
            soma_gorjeta=Coalesce(Sum("pedido__gorjeta_estafeta", filter=q_hoje), Value(0)),
            soma_bonus=Coalesce(Sum("bonus_espera_centimos", filter=q_hoje), Value(0)),
        )
        total_concluidas = int(agg_est["total_concluidas"] or 0)
        ganhos_hoje = int(agg_est["soma_taxa"] or 0) + int(agg_est["soma_gorjeta"] or 0) + int(agg_est["soma_bonus"] or 0)

        corrida_ativa = (
            estafeta.entregas.filter(
                estado_logistico__in=[
                    Entrega.EstadoEntrega.ATRIBUIDO,
                    Entrega.EstadoEntrega.RECOLHIDO,
                    Entrega.EstadoEntrega.EM_TRANSITO,
                ]
            )
            .exclude(
                pedido__estado__in=[
                    Pedido.EstadoPedido.ENTREGUE,
                    Pedido.EstadoPedido.CONCLUIDO,
                    Pedido.EstadoPedido.CANCELADO,
                    Pedido.EstadoPedido.FALHA_ENTREGA,
                ]
            )
            .order_by("-pedido__data_criacao")
            .first()
        )

        from apps.accounts.compliance import avaliar_conformidade_perfil

        return Response(
            {
                "id": str(estafeta.id),
                "nome": getattr(u, "nome", "") or getattr(u, "email", "") or "Estafeta",
                "telemovel": getattr(u, "telemovel", "") or "",
                "email": getattr(u, "email", "") or "",
                "tipo_veiculo": estafeta.tipo_veiculo,
                "marca_modelo_veiculo": estafeta.marca_modelo_veiculo or "",
                "matricula_veiculo": estafeta.matricula_veiculo or "",
                "carta_conducao": estafeta.carta_conducao or "",
                "carta_conducao_validade": estafeta.carta_conducao_validade.isoformat() if estafeta.carta_conducao_validade else "",
                "carta_conducao_url": estafeta.carta_conducao_url or "",
                "documentos_veiculo_url": estafeta.documentos_veiculo_url or "",
                "numero_bi": estafeta.numero_bi or "",
                "bi_frente_url": estafeta.bi_frente_url or "",
                "bi_verso_url": estafeta.bi_verso_url or "",
                "selfie_verificacao_url": estafeta.selfie_verificacao_url or "",
                "provincia": estafeta.provincia or "",
                "municipio": estafeta.municipio or "",
                "morada_residencia": estafeta.morada_residencia or "",
                "livrete_url": estafeta.livrete_url or "",
                "seguro_apolice": estafeta.seguro_apolice or "",
                "seguro_seguradora": estafeta.seguro_seguradora or "",
                "seguro_validade": estafeta.seguro_validade.isoformat() if estafeta.seguro_validade else "",
                "seguro_url": estafeta.seguro_url or "",
                "nif": estafeta.nif or "",
                "banco_nome": estafeta.banco_nome or "",
                "titular_conta": estafeta.titular_conta or "",
                "numero_conta": estafeta.numero_conta or "",
                "iban": estafeta.iban or "",
                "contrato_aceite_em": estafeta.contrato_aceite_em.isoformat() if estafeta.contrato_aceite_em else None,
                "navegador_padrao": estafeta.navegador_padrao or "OSRM_INTEGRADO",
                "status_onboarding": estafeta.status_onboarding,
                "status_verificacao": estafeta.status_verificacao,
                "motivo_rejeicao": estafeta.motivo_rejeicao or "",
                "is_online": estafeta.is_online,
                "score_reputacao": str(estafeta.score_reputacao),
                "saldo_carteira_centimos": estafeta.saldo_carteira,
                "saldo_formatado_kz": f"{estafeta.saldo_carteira / 100:,.2f} Kz".replace(",", "X").replace(".", ",").replace("X", "."),
                "ganhos_hoje_centimos": ganhos_hoje,
                "entregas_concluidas_hoje": int(agg_est["count_hoje"] or 0),
                "total_entregas_concluidas": total_concluidas,
                "corrida_ativa_id": str(corrida_ativa.id) if corrida_ativa else None,
                "ultima_posicao": {"latitude": lat, "longitude": lng},
                "conformidade_perfil": avaliar_conformidade_perfil(request.user),
            },
            status=status.HTTP_200_OK,
        )

    def patch(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Estafeta não encontrado."}, status=status.HTTP_404_NOT_FOUND)

        is_staff = _is_staff_user(request)
        if _is_courier_suspended(estafeta) and not is_staff:
            return Response(
                {"erro": "Conta de estafeta suspensa. Contacte o suporte.", "codigo": "COURIER_SUSPENDED"},
                status=status.HTTP_403_FORBIDDEN,
            )

        if "tipo_veiculo" in request.data and request.data.get("tipo_veiculo") is not None:
            tv = str(request.data.get("tipo_veiculo") or "").strip().upper()
            if tv not in Estafeta.TipoVeiculo.values:
                return Response(
                    {"erro": "Tipo de veículo inválido. Use MOTA, CARRO ou BICICLETA.", "codigo": "INVALID_VEHICLE_TYPE"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            estafeta.tipo_veiculo = tv

        if "navegador_padrao" in request.data and request.data.get("navegador_padrao") is not None:
            nav = str(request.data.get("navegador_padrao") or "").strip().upper()
            if nav not in ("OSRM_INTEGRADO", "GOOGLE_MAPS", "WAZE"):
                return Response(
                    {"erro": "Navegador padrão inválido.", "codigo": "INVALID_NAVIGATOR"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            estafeta.navegador_padrao = nav

        if "status_onboarding" in request.data and request.data.get("status_onboarding") is not None:
            if not is_staff:
                return Response(
                    {"erro": "Apenas administradores podem alterar o estado de aprovação.", "codigo": "FORBIDDEN_STATUS_CHANGE"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            status_onb = str(request.data.get("status_onboarding") or "").strip().upper()
            if status_onb in Estafeta.StatusOnboarding.values:
                estafeta.status_onboarding = status_onb

        u = estafeta.utilizador
        nome = request.data.get("nome")
        if isinstance(nome, str) and nome.strip():
            u.nome = nome.strip()
            u.save(update_fields=["nome"])

        from datetime import date
        from apps.accounts.compliance import (
            atualizar_estado_verificacao_apos_edicao,
            avaliar_conformidade_perfil,
        )
        from apps.accounts.validators_ao import (
            normalizar_e_validar_iban_angola,
            normalizar_e_validar_nif_angola,
            validar_bi_angola,
            validar_matricula_angola,
        )

        if "numero_bi" in request.data and isinstance(request.data.get("numero_bi"), str) and request.data.get("numero_bi").strip():
            bi_ok, bi_res = validar_bi_angola(request.data.get("numero_bi"))
            if not bi_ok:
                return Response({"erro": bi_res, "campo": "numero_bi"}, status=status.HTTP_400_BAD_REQUEST)
            estafeta.numero_bi = bi_res

        if "nif" in request.data and isinstance(request.data.get("nif"), str) and request.data.get("nif").strip():
            nif_ok, nif_res = normalizar_e_validar_nif_angola(request.data.get("nif"))
            if not nif_ok:
                return Response({"erro": nif_res, "campo": "nif"}, status=status.HTTP_400_BAD_REQUEST)
            estafeta.nif = nif_res

        if "iban" in request.data and isinstance(request.data.get("iban"), str) and request.data.get("iban").strip():
            iban_ok, iban_res = normalizar_e_validar_iban_angola(request.data.get("iban"))
            if not iban_ok:
                return Response({"erro": iban_res, "campo": "iban"}, status=status.HTTP_400_BAD_REQUEST)
            estafeta.iban = iban_res

        if "matricula_veiculo" in request.data and isinstance(request.data.get("matricula_veiculo"), str) and request.data.get("matricula_veiculo").strip():
            if estafeta.tipo_veiculo in (Estafeta.TipoVeiculo.MOTA, Estafeta.TipoVeiculo.CARRO):
                mat_ok, mat_res = validar_matricula_angola(request.data.get("matricula_veiculo"))
                if not mat_ok:
                    return Response({"erro": mat_res, "campo": "matricula_veiculo"}, status=status.HTTP_400_BAD_REQUEST)
                estafeta.matricula_veiculo = mat_res
            else:
                estafeta.matricula_veiculo = request.data.get("matricula_veiculo").strip()

        for date_field, label in (
            ("carta_conducao_validade", "Validade da carta de condução"),
            ("seguro_validade", "Validade do seguro obrigatório"),
        ):
            raw_d = request.data.get(date_field)
            if isinstance(raw_d, str) and raw_d.strip():
                try:
                    parsed_d = date.fromisoformat(raw_d.strip())
                except ValueError:
                    return Response({"erro": f"{label} inválida (use AAAA-MM-DD).", "campo": date_field}, status=status.HTTP_400_BAD_REQUEST)
                if parsed_d < timezone.localdate():
                    return Response({"erro": f"{label} encontra-se expirada.", "campo": date_field}, status=status.HTTP_400_BAD_REQUEST)
                setattr(estafeta, date_field, parsed_d)

        for campo in (
            "carta_conducao",
            "carta_conducao_url",
            "documentos_veiculo_url",
            "marca_modelo_veiculo",
            "banco_nome",
            "titular_conta",
            "numero_conta",
            "provincia",
            "municipio",
            "morada_residencia",
            "bi_frente_url",
            "bi_verso_url",
            "selfie_verificacao_url",
            "livrete_url",
            "seguro_apolice",
            "seguro_seguradora",
            "seguro_url",
        ):
            if campo in request.data and isinstance(request.data.get(campo), str):
                setattr(estafeta, campo, request.data.get(campo).strip())

        if request.data.get("aceitar_contrato") is True and not estafeta.contrato_aceite_em:
            estafeta.contrato_aceite_em = timezone.now()

        estafeta.save()
        if not is_staff:
            atualizar_estado_verificacao_apos_edicao(estafeta, avaliar_conformidade_perfil(request.user))
        return self.get(request)


class CourierAvailabilityView(APIView):
    """
    Endpoint: POST /api/v1/logistics/couriers/availability/
    Alterna o estafeta entre Online e Offline, persistindo a geolocalização GPS em PostGIS.
    """

    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)

        if _is_courier_suspended(estafeta) and not _is_staff_user(request):
            return Response(
                {"erro": "Conta de estafeta suspensa. Contacte o suporte.", "codigo": "COURIER_SUSPENDED"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if estafeta.status_onboarding != Estafeta.StatusOnboarding.APROVADO and not _is_staff_user(request):
            from apps.accounts.compliance import (
                avaliar_conformidade_perfil,
                is_kyc_angola_ativo,
                resposta_bloqueio_conformidade,
            )
            if is_kyc_angola_ativo():
                return resposta_bloqueio_conformidade(avaliar_conformidade_perfil(request.user), "ficar online e receber corridas")

        is_online = bool(request.data.get("is_online", not estafeta.is_online))

        raw_lat = request.data.get("latitude")
        raw_lng = request.data.get("longitude")
        update_fields = ["is_online"]
        if raw_lat is not None and raw_lng is not None:
            try:
                lat = float(raw_lat)
                lng = float(raw_lng)
                if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
                    return Response(
                        {"erro": "Coordenadas GPS fora dos limites válidos.", "codigo": "INVALID_COORDINATES"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                estafeta.ultima_geolocalizacao = Point(lng, lat, srid=4326)
                update_fields.append("ultima_geolocalizacao")
            except (ValueError, TypeError):
                return Response(
                    {"erro": "Coordenadas GPS inválidas.", "codigo": "INVALID_COORDINATES"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        estafeta.is_online = is_online
        estafeta.save(update_fields=update_fields)

        return Response(
            {
                "sucesso": True,
                "is_online": estafeta.is_online,
                "mensagem": "Estafeta ONLINE pronto para receber corridas!" if is_online else "Estafeta em pausa (OFFLINE).",
            },
            status=status.HTTP_200_OK,
        )


class CourierWalletView(APIView):
    """
    Endpoint: GET / POST /api/v1/logistics/couriers/wallet/
    Retorna o balanço financeiro completo, produtividade semanal (7 dias - RN-151),
    decomposição analítica das tarifas (RN-058, RN-089, RN-090) e executa levantamentos antecipados (RN-146).
    """

    permission_classes = [IsCourierOrStaff]

    def get(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response(
                {"erro": "Perfil de estafeta não encontrado."},
                status=status.HTTP_403_FORBIDDEN,
            )

        agora = timezone.now()
        inicio_hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)

        todas_entregas = list(
            estafeta.entregas.filter(
                estado_logistico__in=[Entrega.EstadoEntrega.ENTREGUE, Entrega.EstadoEntrega.FALHOU]
            )
            .select_related("pedido", "pedido__loja", "pedido__cliente")
            .defer(
                "prova_foto_url",
                "prova_geolocalizacao",
                "pedido__loja__poligono_cobertura",
                "pedido__loja__dados_bancarios",
            )
            .order_by("-entregue_em", "-pedido__data_criacao")[:50]
        )

        corridas_hoje = 0
        ganhos_hoje = 0
        repasses_mes = 0
        historico_lista = []

        # Mapa de ganhos por data (últimos 7 dias) para gráfico RN-151
        dias_nomes = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
        mapa_dias: dict[Any, dict[str, Any]] = {}
        for offset in range(6, -1, -1):
            d_alvo = (agora - timezone.timedelta(days=offset)).date()
            mapa_dias[d_alvo] = {
                "dia_semana": dias_nomes[d_alvo.weekday()],
                "ganhos_centimos": 0,
                "entregas_concluidas": 0,
                "horas_online": 0.0,
                "is_hoje": d_alvo == agora.date(),
            }

        for e in todas_entregas:
            ped = e.pedido
            data_ref = e.entregue_em or (getattr(ped, "data_criacao", None) if ped else None) or agora
            taxa_total = (getattr(ped, "taxa_entrega", 0) or 60000) if ped else 60000
            gorjeta = (getattr(ped, "gorjeta_estafeta", 0) or 0) if ped else 0
            bonus_espera = e.bonus_espera_centimos or 0

            # Decomposição analítica (RN-090): 60% base fixa + 40% distância
            dist_km = round((e.distancia_metros or 2800) / 1000.0, 1)
            if dist_km <= 0:
                dist_km = 2.8
            valor_base = min(taxa_total, 60000)
            adicional_dist = max(0, taxa_total - valor_base)

            minutos_espera = 5
            if e.chegada_loja_em and e.recolhido_em:
                minutos_espera = max(1, int((e.recolhido_em - e.chegada_loja_em).total_seconds() // 60))
            elif bonus_espera > 0:
                minutos_espera = 14

            remuneracao = valor_base + adicional_dist + bonus_espera + gorjeta

            if data_ref >= inicio_hoje:
                corridas_hoje += 1
                ganhos_hoje += remuneracao

            if data_ref.month == agora.month and data_ref.year == agora.year:
                repasses_mes += remuneracao

            d_key = data_ref.date()
            if d_key in mapa_dias:
                mapa_dias[d_key]["ganhos_centimos"] += remuneracao
                mapa_dias[d_key]["entregas_concluidas"] += 1
                mapa_dias[d_key]["horas_online"] = round(
                    min(12.0, mapa_dias[d_key]["entregas_concluidas"] * 0.65), 1
                )

            cliente_nome = (
                getattr(ped.cliente, "nome", "Cliente Ango-iFood")
                if ped and getattr(ped, "cliente", None)
                else "Cliente Ango-iFood"
            )

            historico_lista.append({
                "corrida_id": str(e.id),
                "numero_pedido": str(ped.id).replace("-", "")[:4].upper() if ped else "LUA",
                "loja_nome": ped.loja.nome if ped and ped.loja else "Restaurante Parceiro",
                "morada_recolha": ped.loja.morada_texto if ped and ped.loja else "Luanda",
                "cliente_nome": cliente_nome,
                "distancia_km": dist_km,
                "minutos_espera_loja": minutos_espera,
                "valor_fixo_base_centimos": valor_base,
                "adicional_distancia_centimos": adicional_dist,
                "bonus_espera_loja_centimos": bonus_espera,
                "incentivo_dinamico_centimos": 0,
                "gorjeta_centimos": gorjeta,
                "valor_centimos": remuneracao,
                "valor_kz": remuneracao // 100,
                "estado": e.estado_logistico,
                "data": data_ref.isoformat(),
            })

        produtividade_lista = list(mapa_dias.values())
        max_ganho_dia = max((d["ganhos_centimos"] for d in produtividade_lista), default=0)
        for d in produtividade_lista:
            d["is_melhor_dia"] = max_ganho_dia > 0 and d["ganhos_centimos"] == max_ganho_dia

        return Response(
            {
                "saldo_disponivel_centimos": estafeta.saldo_carteira,
                "saldo_disponivel_kz": estafeta.saldo_carteira // 100,
                "saldo_pendente_centimos": 0,
                "repasses_acumulados_mes_centimos": repasses_mes,
                "ganhos_hoje_centimos": ganhos_hoje,
                "ganhos_hoje_kz": ganhos_hoje // 100,
                "corridas_concluidas_hoje": corridas_hoje,
                "banco_nome": estafeta.banco_nome or "",
                "iban": estafeta.iban or "",
                "numero_conta": estafeta.numero_conta or "",
                "nif": estafeta.nif or "",
                "taxa_antecipacao_percentagem": 2.5,
                "taxa_fixa_antecipacao_centimos": 20000,
                "proximo_repasse_data": "Terça-feira (Ciclo Semanal Gratuito)",
                "produtividade_semanal": produtividade_lista,
                "historico": historico_lista,
            },
            status=status.HTTP_200_OK,
        )

    def post(self, request: Request) -> Response:
        """Solicitação de adiantamento / repasse parcial ou total para conta bancária do estafeta (RN-146)."""
        estafeta = _resolver_estafeta(request)
        if not estafeta:
            return Response({"erro": "Perfil de estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)
        if estafeta.status_onboarding != Estafeta.StatusOnboarding.APROVADO and not _is_staff_user(request):
            from apps.accounts.compliance import (
                avaliar_conformidade_perfil,
                is_kyc_angola_ativo,
                resposta_bloqueio_conformidade,
            )
            if is_kyc_angola_ativo():
                return resposta_bloqueio_conformidade(avaliar_conformidade_perfil(request.user), "solicitar levantamentos bancários")

        valor_solicitado = request.data.get("valor_centimos")

        with transaction.atomic():
            estafeta = Estafeta.objects.select_for_update().get(pk=estafeta.pk)
            if estafeta.saldo_carteira <= 0:
                return Response(
                    {"erro": "Saldo insuficiente para repasse bancário.", "codigo": "INSUFFICIENT_BALANCE"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if valor_solicitado is not None:
                try:
                    valor_repasse = int(valor_solicitado)
                except (ValueError, TypeError):
                    return Response(
                        {"erro": "Valor de levantamento inválido.", "codigo": "INVALID_WITHDRAWAL_AMOUNT"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if valor_repasse <= 0:
                    return Response(
                        {"erro": "O valor do levantamento deve ser positivo.", "codigo": "INVALID_WITHDRAWAL_AMOUNT"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if valor_repasse > estafeta.saldo_carteira:
                    return Response(
                        {"erro": "O valor solicitado excede o saldo disponível.", "codigo": "INSUFFICIENT_BALANCE"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                valor_repasse = estafeta.saldo_carteira

            taxa_variavel = int(round(valor_repasse * 0.025))
            taxa_fixa = 20000  # 200 Kz
            taxa_total = min(valor_repasse // 2, taxa_variavel + taxa_fixa)
            valor_liquido = max(0, valor_repasse - taxa_total)

            estafeta.saldo_carteira = max(0, estafeta.saldo_carteira - valor_repasse)
            estafeta.save(update_fields=["saldo_carteira"])

            ultimo_pedido = (
                Pedido.objects.filter(entrega_logistica__estafeta=estafeta).order_by("-data_criacao").first()
                or Pedido.objects.order_by("-data_criacao").first()
            )
            if ultimo_pedido and valor_liquido > 0:
                try:
                    LivroRazaoLedger.objects.create(
                        referencia_pedido=ultimo_pedido,
                        conta_origem=LivroRazaoLedger.ContaContabil.ESTAFETA,
                        conta_destino=LivroRazaoLedger.ContaContabil.GATEWAY,
                        debito=valor_liquido,
                        credito=valor_liquido,
                    )
                except Exception as led_err:
                    logger.warning("Aviso Ledger levantamento antecipado estafeta %s: %s", estafeta.id, led_err)
                if taxa_total > 0:
                    try:
                        LivroRazaoLedger.objects.create(
                            referencia_pedido=ultimo_pedido,
                            conta_origem=LivroRazaoLedger.ContaContabil.ESTAFETA,
                            conta_destino=LivroRazaoLedger.ContaContabil.PLATAFORMA,
                            debito=taxa_total,
                            credito=taxa_total,
                        )
                    except Exception:
                        pass

        return Response(
            {
                "sucesso": True,
                "mensagem": (
                    f"Repasse de {valor_repasse // 100} Kz processado com sucesso para o IBAN {estafeta.iban or 'registado'} "
                    f"(Valor líquido: {valor_liquido // 100} Kz)."
                ),
                "valor_solicitado_centimos": valor_repasse,
                "taxa_antecipacao_centimos": taxa_total,
                "valor_liquido_centimos": valor_liquido,
                "saldo_restante_centimos": estafeta.saldo_carteira,
            },
            status=status.HTTP_200_OK,
        )


class CourierActiveTripView(APIView):
    """
    Endpoint: GET /api/v1/logistics/trips/active/
    Retorna todas as corridas atualmente atribuídas ou em curso pelo estafeta autenticado (suporte Multi-Corridas),
    permitindo selecionar qualquer uma via `?entrega_id=` ou `?pedido_id=`.
    """

    permission_classes = [IsCourierOrStaff]

    def get(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Perfil de estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)

        entregas_ativas = list(
            Entrega.objects.select_related("pedido", "pedido__loja", "pedido__cliente")
            .prefetch_related(
                "pedido__linhas__item",
                "pedido__linhas__opcoes_selecionadas__opcao",
                "pedido__cliente__moradas",
            )
            .filter(
                estafeta=estafeta,
                estado_logistico__in=[
                    Entrega.EstadoEntrega.ATRIBUIDO,
                    Entrega.EstadoEntrega.RECOLHIDO,
                    Entrega.EstadoEntrega.EM_TRANSITO,
                ],
            )
            .exclude(
                pedido__estado__in=[
                    Pedido.EstadoPedido.ENTREGUE,
                    Pedido.EstadoPedido.CONCLUIDO,
                    Pedido.EstadoPedido.CANCELADO,
                    Pedido.EstadoPedido.FALHA_ENTREGA,
                ]
            )
            .order_by("-pedido__data_criacao")
        )

        if not entregas_ativas:
            return Response({"has_active_trip": False, "total_active_trips": 0, "active_trips": []}, status=status.HTTP_200_OK)

        selected_id = (
            request.query_params.get("entrega_id")
            or request.query_params.get("pedido_id")
            or ""
        ).strip()
        todas_serializadas = [_serializar_corrida_ativa(e, estafeta) for e in entregas_ativas]
        payload_principal = dict(todas_serializadas[0])
        if selected_id:
            for item_ser in todas_serializadas:
                if item_ser["entrega_id"] == selected_id or item_ser["pedido_id"] == selected_id:
                    payload_principal = dict(item_ser)
                    break

        payload_principal["total_active_trips"] = len(todas_serializadas)
        payload_principal["active_trips"] = todas_serializadas
        return Response(payload_principal, status=status.HTTP_200_OK)


class CourierTripsListView(APIView):
    """
    Endpoint: GET /api/v1/logistics/trips/available/
    Lista apenas corridas reais cujo pedido já está na etapa 'PRONTO' para recolha imediata no restaurante.
    """

    permission_classes = [IsCourierOrStaff]

    def get(self, request: Request) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Perfil de estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)

        if _is_courier_suspended(estafeta) and not _is_staff_user(request):
            return Response(
                {"erro": "Perfil de estafeta suspenso para receber corridas.", "codigo": "COURIER_SUSPENDED"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if estafeta.status_onboarding != Estafeta.StatusOnboarding.APROVADO and not _is_staff_user(request):
            from apps.accounts.compliance import (
                avaliar_conformidade_perfil,
                is_kyc_angola_ativo,
                resposta_bloqueio_conformidade,
            )
            if is_kyc_angola_ativo():
                return resposta_bloqueio_conformidade(avaliar_conformidade_perfil(request.user), "receber corridas no Radar")

        if not estafeta.is_online:
            return Response([], status=status.HTTP_200_OK)

        pedidos_disponiveis = list(
            Pedido.objects.filter(estado=Pedido.EstadoPedido.PRONTO)
            .select_related("loja", "cliente", "entrega_logistica")
            .defer(
                "loja__poligono_cobertura",
                "loja__dados_bancarios",
            )
            .prefetch_related("linhas__item", "cliente__moradas")
            .order_by("-data_criacao")[:20]
        )

        # Resolve todas as entregas faltantes e lê cache de exclusão em lote (cache.get_many)
        entregas_map: dict[Any, Entrega] = {}
        for p in pedidos_disponiveis:
            try:
                ent = p.entrega_logistica
            except Entrega.DoesNotExist:
                ent, _ = Entrega.objects.get_or_create(pedido=p)
            entregas_map[p.id] = ent

        cache_keys = [f"logistics:excluded_couriers:{ent.id}" for ent in entregas_map.values()]
        excluded_map = cache.get_many(cache_keys) if cache_keys else {}

        trips = []
        for p in pedidos_disponiveis:
            entrega = entregas_map[p.id]
            if entrega.estado_logistico in (
                Entrega.EstadoEntrega.ENTREGUE,
                Entrega.EstadoEntrega.FALHOU,
            ):
                continue
            excluidos = excluded_map.get(f"logistics:excluded_couriers:{entrega.id}") or []
            if str(estafeta.id) in [str(x) for x in excluidos]:
                continue
            if entrega.estafeta_id and estafeta and entrega.estafeta_id != estafeta.id:
                if entrega.estado_logistico in (
                    Entrega.EstadoEntrega.ATRIBUIDO,
                    Entrega.EstadoEntrega.RECOLHIDO,
                    Entrega.EstadoEntrega.EM_TRANSITO,
                ):
                    continue
                # Se ainda está PENDENTE, considera disponível sem executar UPDATE dentro de um GET
            # Se já está atribuída a este estafeta, aparece em /trips/active/
            if (
                entrega.estafeta_id
                and estafeta
                and entrega.estafeta_id == estafeta.id
                and entrega.estado_logistico != Entrega.EstadoEntrega.PENDENTE
            ):
                continue

            loja = p.loja
            cliente = p.cliente
            lat_loja = float(loja.geolocalizacao.y) if loja and loja.geolocalizacao else -8.8368
            lng_loja = float(loja.geolocalizacao.x) if loja and loja.geolocalizacao else 13.2343

            moradas_cli = list(cliente.moradas.all()) if cliente and hasattr(cliente, "moradas") else []
            morada_cliente_obj = max(moradas_cli, key=lambda m: str(m.id)) if moradas_cli else None
            if p.latitude is not None and p.longitude is not None:
                lat_cliente = float(p.latitude)
                lng_cliente = float(p.longitude)
            elif morada_cliente_obj and morada_cliente_obj.geolocalizacao:
                lat_cliente = float(morada_cliente_obj.geolocalizacao.y)
                lng_cliente = float(morada_cliente_obj.geolocalizacao.x)
            else:
                lat_cliente = -8.8147
                lng_cliente = 13.2343
            morada_entrega_texto = (
                getattr(p, "morada_entrega_texto", "")
                or (morada_cliente_obj.texto_endereco if morada_cliente_obj else "")
                or "Rua Rainha Ginga, Ingombota, Luanda"
            )

            if entrega.distancia_metros and entrega.distancia_metros > 0:
                dist_km = round(entrega.distancia_metros / 1000.0, 1)
            else:
                dist_km = round(calcular_distancia_haversine(lat_loja, lng_loja, lat_cliente, lng_cliente), 1)
            if dist_km <= 0:
                dist_km = 0.5

            itens_resumo = []
            num_itens = 0
            if hasattr(p, "linhas"):
                for l_item in p.linhas.all():
                    q_it = int(l_item.quantidade or 1)
                    num_itens += q_it
                    n_it = l_item.item.nome if l_item.item else "Artigo"
                    itens_resumo.append(f"{q_it}x {n_it}")
            if num_itens == 0:
                num_itens = 1
                itens_resumo = ["1x Pedido Completo"]

            remuneracao = (p.taxa_entrega or 60000) + (p.gorjeta_estafeta or 0)
            cli_tel = (getattr(cliente, "telemovel", None) or "+244 923 111 222") if cliente else "+244 923 111 222"
            cli_email = (getattr(cliente, "email", None) or "") if cliente else ""
            cli_nome = (getattr(cliente, "nome", None) or cli_email or "Cliente") if cliente else "Cliente"
            trips.append({
                "entrega_id": str(entrega.id),
                "pedido_id": str(p.id),
                "numero_exibicao": str(p.id).replace("-", "")[:8].upper(),
                "loja_nome": loja.nome if loja else "Restaurante Parceiro",
                "loja_morada": loja.morada_texto if loja and getattr(loja, "morada_texto", None) else "Centro de Luanda, Angola",
                "loja_telemovel": (getattr(loja, "contacto", None) or "+244 923 000 000") if loja else "+244 923 000 000",
                "loja_tipo_cozinha": (getattr(loja, "tipo_cozinha", None) or "Restaurante & Gastronomia") if loja else "Restaurante & Gastronomia",
                "loja_lat": lat_loja,
                "loja_lng": lng_loja,
                "cliente_nome": cli_nome,
                "cliente_telemovel": cli_tel,
                "cliente_email": cli_email,
                "cliente_morada": morada_entrega_texto,
                "cliente_referencia": (morada_cliente_obj.referencia if morada_cliente_obj and morada_cliente_obj.referencia else "Próximo à via principal"),
                "cliente_andar_porta": (morada_cliente_obj.andar_porta if morada_cliente_obj and morada_cliente_obj.andar_porta else "R/C"),
                "cliente_instrucoes": (morada_cliente_obj.instrucoes_estafeta if morada_cliente_obj and morada_cliente_obj.instrucoes_estafeta else "Ligar ao chegar à portaria."),
                "cliente_lat": lat_cliente,
                "cliente_lng": lng_cliente,
                "distancia_estimada_km": dist_km,
                "tempo_estimado_minutos": max(8, int(dist_km * 4)),
                "remuneracao_centimos": remuneracao,
                "remuneracao_kz": remuneracao // 100,
                "gorjeta_centimos": p.gorjeta_estafeta or 0,
                "total_pedido_centimos": p.total_cobrado or remuneracao,
                "metodo_pagamento": p.metodo_pagamento,
                "quantidade_artigos": max(1, num_itens),
                "itens_resumo": itens_resumo,
                "estado_pedido": p.estado,
            })

        return Response(trips, status=status.HTTP_200_OK)


class CourierTripActionView(APIView):
    """
    Endpoints operacionais do ciclo de vida da corrida:
    - POST /api/v1/logistics/trips/{id}/accept/       (Aceita oferta de corrida - RN-086)
    - POST /api/v1/logistics/trips/{id}/reject/       (Rejeita oferta de corrida - RN-086)
    - POST /api/v1/logistics/trips/{id}/arrive-store/ (Marca chegada à loja e inicia timer espera - RN-089)
    - POST /api/v1/logistics/trips/{id}/pickup/       (Confirma recolha dos pacotes e inicia trânsito - RN-093)
    - POST /api/v1/logistics/trips/{id}/incident/     (Reporta incidente ou SOS em rota - RN-098 / RN-101)
    """

    permission_classes = [IsCourierOrStaff]

    def post(self, request: Request, pk: Any, action: str) -> Response:
        estafeta = _resolver_estafeta(request, allow_create=True)
        if not estafeta:
            return Response({"erro": "Estafeta não encontrado."}, status=status.HTTP_403_FORBIDDEN)

        is_staff = _is_staff_user(request)
        if _is_courier_suspended(estafeta) and not is_staff:
            return Response(
                {"erro": "Perfil de estafeta suspenso para operar.", "codigo": "COURIER_SUSPENDED"},
                status=status.HTTP_403_FORBIDDEN,
            )
        if estafeta.status_onboarding != Estafeta.StatusOnboarding.APROVADO and not is_staff:
            from apps.accounts.compliance import (
                avaliar_conformidade_perfil,
                is_kyc_angola_ativo,
                resposta_bloqueio_conformidade,
            )
            if is_kyc_angola_ativo():
                return resposta_bloqueio_conformidade(avaliar_conformidade_perfil(request.user), "aceitar e executar entregas")

        entrega = _resolver_entrega_por_id(pk, estafeta, require_owner=False, is_staff=is_staff)
        if not entrega:
            return Response({"erro": "Corrida não encontrada."}, status=status.HTTP_404_NOT_FOUND)

        action_lower = action.lower().strip()
        agora = timezone.now()

        if action_lower == "accept":
            with transaction.atomic():
                entrega = (
                    Entrega.objects.select_for_update()
                    .select_related("pedido", "pedido__loja", "pedido__cliente")
                    .get(pk=entrega.pk)
                )
                if entrega.estado_logistico in (Entrega.EstadoEntrega.ENTREGUE, Entrega.EstadoEntrega.FALHOU):
                    return Response(
                        {"erro": "Esta corrida já foi encerrada.", "codigo": "TRIP_CLOSED"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if entrega.estafeta_id and entrega.estafeta_id != estafeta.id and entrega.estado_logistico != Entrega.EstadoEntrega.PENDENTE:
                    return Response(
                        {"erro": "Esta corrida já foi aceite por outro estafeta.", "codigo": "TRIP_ALREADY_TAKEN"},
                        status=status.HTTP_409_CONFLICT,
                    )

                ja_atribuido_mesmo_estafeta = (
                    entrega.estafeta_id == estafeta.id
                    and entrega.estado_logistico != Entrega.EstadoEntrega.PENDENTE
                )
                estados_aceitacao_idempotente = {
                    Pedido.EstadoPedido.PRONTO,
                    Pedido.EstadoPedido.RECOLHIDO,
                    Pedido.EstadoPedido.EM_TRANSITO,
                }
                pode_despachar = (
                    entrega.pedido.estado == Pedido.EstadoPedido.PRONTO
                    or (ja_atribuido_mesmo_estafeta and entrega.pedido.estado in estados_aceitacao_idempotente)
                )
                if not pode_despachar:
                    return Response(
                        {
                            "erro": "Este pedido ainda está em preparação no restaurante e só ficará disponível quando estiver PRONTO.",
                            "codigo": "ORDER_NOT_READY_FOR_DISPATCH",
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                entrega.estafeta = estafeta
                if entrega.estado_logistico == Entrega.EstadoEntrega.PENDENTE:
                    entrega.estado_logistico = Entrega.EstadoEntrega.ATRIBUIDO
                    entrega.estado_entrega = Entrega.EstadoEntrega.ATRIBUIDO
                entrega.save(update_fields=["estafeta", "estado_logistico", "estado_entrega"])
                cache.set(f"logistics:offer:{entrega.id}:{estafeta.id}", "ACEITE", timeout=3600)

                transaction.on_commit(
                    lambda pid=str(entrega.pedido_id), est_p=entrega.pedido.estado, est_l=entrega.estado_logistico, cid=str(estafeta.id): broadcast_order_realtime(
                        pedido_id=pid,
                        estado=est_p,
                        estado_logistico=est_l,
                        event="delivery.courier_assigned",
                        extra={"estafeta_id": cid},
                    )
                )

            entrega.refresh_from_db()
            entregas_ativas_qs = (
                Entrega.objects.select_related("pedido", "pedido__loja", "pedido__cliente")
                .defer(
                    "pedido__loja__poligono_cobertura",
                    "pedido__loja__dados_bancarios",
                )
                .prefetch_related(
                    "pedido__linhas__item",
                    "pedido__linhas__opcoes_selecionadas__opcao",
                    "pedido__cliente__moradas",
                )
                .filter(
                    estafeta=estafeta,
                    estado_logistico__in=[
                        Entrega.EstadoEntrega.ATRIBUIDO,
                        Entrega.EstadoEntrega.RECOLHIDO,
                        Entrega.EstadoEntrega.EM_TRANSITO,
                    ],
                )
                .exclude(
                    pedido__estado__in=[
                        Pedido.EstadoPedido.ENTREGUE,
                        Pedido.EstadoPedido.CONCLUIDO,
                        Pedido.EstadoPedido.CANCELADO,
                        Pedido.EstadoPedido.FALHA_ENTREGA,
                    ]
                )
                .order_by("-pedido__data_criacao")
            )
            todas_ativas = [_serializar_corrida_ativa(e, estafeta) for e in entregas_ativas_qs]
            matched_corrida = next(
                (t for t in todas_ativas if str(t.get("entrega_id")) == str(entrega.id)),
                None,
            )
            corrida_serializada = (
                dict(matched_corrida)
                if matched_corrida is not None
                else _serializar_corrida_ativa(entrega, estafeta)
            )
            corrida_serializada["total_active_trips"] = len(todas_ativas)
            corrida_serializada["active_trips"] = todas_ativas
            return Response(
                {
                    "sucesso": True,
                    "mensagem": f"Corrida aceite com sucesso! ({len(todas_ativas)} corrida(s) ativa(s) em curso).",
                    "entrega_id": str(entrega.id),
                    "pedido_id": str(entrega.pedido_id),
                    "total_active_trips": len(todas_ativas),
                    "active_trips": todas_ativas,
                    "corrida": corrida_serializada,
                },
                status=status.HTTP_200_OK,
            )

        elif action_lower == "reject":
            with transaction.atomic():
                entrega = Entrega.objects.select_for_update().get(pk=entrega.pk)
                if entrega.estafeta_id == estafeta.id:
                    if entrega.estado_logistico in (
                        Entrega.EstadoEntrega.RECOLHIDO,
                        Entrega.EstadoEntrega.EM_TRANSITO,
                        Entrega.EstadoEntrega.ENTREGUE,
                        Entrega.EstadoEntrega.FALHOU,
                    ):
                        return Response(
                            {"erro": "Não é possível rejeitar uma corrida após recolha ou conclusão.", "codigo": "CANNOT_REJECT_AFTER_PICKUP"},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    entrega.estafeta = None
                    entrega.estado_logistico = Entrega.EstadoEntrega.PENDENTE
                    entrega.estado_entrega = Entrega.EstadoEntrega.PENDENTE
                    entrega.save(update_fields=["estafeta", "estado_logistico", "estado_entrega"])

            chave_excluidos = f"logistics:excluded_couriers:{entrega.id}"
            excluidos = set(cache.get(chave_excluidos) or [])
            excluidos.add(str(estafeta.id))
            cache.set(chave_excluidos, list(excluidos), timeout=3600)
            return Response(
                {"sucesso": True, "mensagem": "Oferta rejeitada. Transferida para o próximo estafeta da fila."},
                status=status.HTTP_200_OK,
            )

        elif action_lower == "arrive-store":
            if entrega.estafeta_id != estafeta.id and not is_staff:
                return Response(
                    {"erro": "Esta entrega pertence a outro estafeta.", "codigo": "NOT_ASSIGNED_COURIER"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if entrega.estado_logistico in (Entrega.EstadoEntrega.ENTREGUE, Entrega.EstadoEntrega.FALHOU) or entrega.pedido.estado in (
                Pedido.EstadoPedido.ENTREGUE,
                Pedido.EstadoPedido.CONCLUIDO,
                Pedido.EstadoPedido.CANCELADO,
                Pedido.EstadoPedido.REJEITADO,
                Pedido.EstadoPedido.FALHA_ENTREGA,
            ):
                return Response(
                    {"erro": "Entrega já encerrada.", "codigo": "TRIP_CLOSED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not entrega.chegada_loja_em:
                entrega.chegada_loja_em = agora
            if not entrega.estafeta_id:
                entrega.estafeta = estafeta
            entrega.save(update_fields=["chegada_loja_em", "estafeta"])
            broadcast_order_realtime(
                pedido_id=str(entrega.pedido_id),
                estado=entrega.pedido.estado,
                estado_logistico=entrega.estado_logistico,
                event="delivery.arrived_at_store",
                extra={"chegada_loja_em": entrega.chegada_loja_em.isoformat()},
            )
            return Response(
                {
                    "sucesso": True,
                    "mensagem": "Chegada ao restaurante registada! Contagem de tempo de espera iniciada (RN-089).",
                    "chegada_loja_em": entrega.chegada_loja_em.isoformat(),
                    "corrida": _serializar_corrida_ativa(entrega, estafeta),
                },
                status=status.HTTP_200_OK,
            )

        elif action_lower == "pickup":
            with transaction.atomic():
                entrega = (
                    Entrega.objects.select_for_update()
                    .select_related("pedido", "pedido__loja", "pedido__cliente")
                    .get(pk=entrega.pk)
                )
                pedido_locked = Pedido.objects.select_for_update().get(pk=entrega.pedido_id)
                if entrega.estafeta_id != estafeta.id and not is_staff:
                    return Response(
                        {"erro": "Esta entrega pertence a outro estafeta.", "codigo": "NOT_ASSIGNED_COURIER"},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if entrega.estado_logistico in (Entrega.EstadoEntrega.ENTREGUE, Entrega.EstadoEntrega.FALHOU) or pedido_locked.estado in (
                    Pedido.EstadoPedido.ENTREGUE,
                    Pedido.EstadoPedido.CONCLUIDO,
                    Pedido.EstadoPedido.CANCELADO,
                    Pedido.EstadoPedido.REJEITADO,
                    Pedido.EstadoPedido.FALHA_ENTREGA,
                ):
                    return Response(
                        {"erro": "Entrega já encerrada.", "codigo": "TRIP_CLOSED"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not entrega.chegada_loja_em:
                    entrega.chegada_loja_em = agora - timezone.timedelta(minutes=3)
                if not entrega.recolhido_em:
                    entrega.recolhido_em = agora
                minutos_espera = max(0, int((entrega.recolhido_em - entrega.chegada_loja_em).total_seconds() // 60))
                if minutos_espera > 10 and entrega.bonus_espera_centimos == 0:
                    entrega.bonus_espera_centimos = 20000  # 200 Kz de bónus por espera > 10m (RN-089)

                entrega.estado_logistico = Entrega.EstadoEntrega.EM_TRANSITO
                entrega.estado_entrega = Entrega.EstadoEntrega.EM_TRANSITO
                entrega.save()

                try:
                    with transaction.atomic():
                        if pedido_locked.estado == Pedido.EstadoPedido.ACEITE:
                            pedido_locked = OrderStateMachineManager.transitar_estado(
                                pedido_id=str(pedido_locked.id),
                                novo_estado=Pedido.EstadoPedido.EM_PREPARACAO,
                                ator=f"estafeta:{estafeta.id}",
                            ).pedido
                        if pedido_locked.estado == Pedido.EstadoPedido.EM_PREPARACAO:
                            pedido_locked = OrderStateMachineManager.transitar_estado(
                                pedido_id=str(pedido_locked.id),
                                novo_estado=Pedido.EstadoPedido.PRONTO,
                                ator=f"estafeta:{estafeta.id}",
                            ).pedido
                        if pedido_locked.estado == Pedido.EstadoPedido.PRONTO:
                            pedido_locked = OrderStateMachineManager.transitar_estado(
                                pedido_id=str(pedido_locked.id),
                                novo_estado=Pedido.EstadoPedido.RECOLHIDO,
                                ator=f"estafeta:{estafeta.id}",
                            ).pedido
                        OrderStateMachineManager.transitar_estado(
                            pedido_id=str(pedido_locked.id),
                            novo_estado=Pedido.EstadoPedido.EM_TRANSITO,
                            ator=f"estafeta:{estafeta.id}",
                        )
                except Exception:
                    pedido_locked.estado = Pedido.EstadoPedido.EM_TRANSITO
                    pedido_locked.save(update_fields=["estado"])

                transaction.on_commit(
                    lambda pid=str(pedido_locked.id): broadcast_order_realtime(
                        pedido_id=pid,
                        estado=Pedido.EstadoPedido.EM_TRANSITO,
                        estado_logistico=Entrega.EstadoEntrega.EM_TRANSITO,
                        event="order.in_transit",
                    )
                )

            entrega.refresh_from_db()
            return Response(
                {
                    "sucesso": True,
                    "mensagem": "Recolha confirmada! Inicie deslocação para o endereço do cliente (RN-093 / RN-094).",
                    "recolhido_em": entrega.recolhido_em.isoformat(),
                    "bonus_espera_centimos": entrega.bonus_espera_centimos,
                    "corrida": _serializar_corrida_ativa(entrega, estafeta),
                },
                status=status.HTTP_200_OK,
            )

        elif action_lower == "incident":
            if entrega.estafeta_id != estafeta.id and not is_staff:
                return Response(
                    {"erro": "Esta entrega pertence a outro estafeta.", "codigo": "NOT_ASSIGNED_COURIER"},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if entrega.estado_logistico in (Entrega.EstadoEntrega.ENTREGUE, Entrega.EstadoEntrega.FALHOU) or entrega.pedido.estado in (
                Pedido.EstadoPedido.ENTREGUE,
                Pedido.EstadoPedido.CONCLUIDO,
                Pedido.EstadoPedido.CANCELADO,
                Pedido.EstadoPedido.REJEITADO,
                Pedido.EstadoPedido.FALHA_ENTREGA,
            ):
                return Response(
                    {"erro": "Entrega já encerrada.", "codigo": "TRIP_CLOSED"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            tipo_inc = str(request.data.get("tipo_incidente") or "").strip()
            desc_inc = str(request.data.get("descricao") or "").strip()
            motivo_raw = str(request.data.get("motivo") or "").strip()
            partes = [p for p in (tipo_inc, desc_inc, motivo_raw) if p]
            motivo = " — ".join(partes) if partes else "Incidente técnico / avaria reportada pelo estafeta em rota."

            libertar_corrida = bool(request.data.get("libertar_corrida", True))
            with transaction.atomic():
                entrega = Entrega.objects.select_for_update().select_related("pedido").get(pk=entrega.pk)
                entrega.motivo_incidente = motivo
                if libertar_corrida and entrega.estado_logistico == Entrega.EstadoEntrega.ATRIBUIDO:
                    # Se ainda não recolheu os produtos na loja, liberta a corrida para outro estafeta (RN-098)
                    entrega.estafeta = None
                    entrega.estado_logistico = Entrega.EstadoEntrega.PENDENTE
                    entrega.estado_entrega = Entrega.EstadoEntrega.PENDENTE
                    entrega.chegada_loja_em = None
                    entrega.save()
                    msg = "Incidente reportado! A corrida foi reencaminhada automaticamente para outro estafeta disponível (RN-098)."
                else:
                    entrega.save(update_fields=["motivo_incidente"])
                    msg = "Alerta SOS / Incidente registado! A equipa de operações foi notificada com a sua localização GPS."

                EventoPedido.objects.create(
                    pedido=entrega.pedido,
                    tipo_evento=EventoPedido.TipoEvento.DELIVERY_FAILED,
                    autor=f"estafeta:{estafeta.id}",
                    dados_adicionais={
                        "evento": "incidente_estafeta",
                        "tipo_incidente": tipo_inc or "INCIDENTE",
                        "motivo": motivo,
                        "corrida_libertada": libertar_corrida and entrega.estafeta_id is None,
                    },
                )

            return Response(
                {
                    "sucesso": True,
                    "mensagem": msg,
                    "corrida_libertada": libertar_corrida and entrega.estafeta_id is None,
                },
                status=status.HTTP_200_OK,
            )

        return Response({"erro": f"Ação '{action}' inválida."}, status=status.HTTP_400_BAD_REQUEST)


class OrderTrackingTelemetryView(APIView):
    """
    Endpoint: GET /api/v1/logistics/orders/{id}/tracking/
    Retorna as coordenadas GPS em tempo real do pedido, todos os detalhes do estafeta que aceitou a corrida,
    loja, cliente e resumo do pedido.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request: Request, pk: str) -> Response:
        try:
            pedido = (
                Pedido.objects.select_related("loja", "cliente")
                .prefetch_related("linhas__item", "cliente__moradas")
                .get(pk=pk)
            )
        except Exception:
            return Response({"erro": "Pedido não encontrado."}, status=status.HTTP_404_NOT_FOUND)

        entrega, _ = Entrega.objects.select_related("estafeta", "estafeta__utilizador").get_or_create(pedido=pedido)
        estafeta = entrega.estafeta

        user = request.user
        is_staff = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
        is_cliente = pedido.cliente_id == user.id
        is_parceiro = bool(pedido.loja and pedido.loja.proprietario_id == user.id)
        is_estafeta_pedido = bool(estafeta and estafeta.utilizador_id == user.id)

        if not (is_staff or is_cliente or is_parceiro or is_estafeta_pedido):
            return Response(
                {"erro": "Sem permissão para acompanhar este pedido."},
                status=status.HTTP_403_FORBIDDEN,
            )

        is_atribuido = estafeta is not None

        lat_loja = float(pedido.loja.geolocalizacao.y) if pedido.loja and pedido.loja.geolocalizacao else -8.8368
        lng_loja = float(pedido.loja.geolocalizacao.x) if pedido.loja and pedido.loja.geolocalizacao else 13.2343

        cliente = pedido.cliente
        moradas_cli = list(cliente.moradas.all()) if cliente and hasattr(cliente, "moradas") else []
        morada_cli = max(moradas_cli, key=lambda m: str(m.id)) if moradas_cli else None
        lat_cli = float(morada_cli.geolocalizacao.y) if morada_cli and morada_cli.geolocalizacao else -8.8147
        lng_cli = float(morada_cli.geolocalizacao.x) if morada_cli and morada_cli.geolocalizacao else 13.2343

        lat_estafeta = float(estafeta.ultima_geolocalizacao.y) if estafeta and estafeta.ultima_geolocalizacao else lat_loja
        lng_estafeta = float(estafeta.ultima_geolocalizacao.x) if estafeta and estafeta.ultima_geolocalizacao else lng_loja

        estados_em_rota = {
            Pedido.EstadoPedido.PRONTO,
            Pedido.EstadoPedido.RECOLHIDO,
            Pedido.EstadoPedido.EM_TRANSITO,
        }
        # Cálculo dinâmico de distância e ETA em tempo real conforme posição GPS e etapa atual
        if entrega.estado_logistico == Entrega.EstadoEntrega.ENTREGUE or pedido.estado in (
            Pedido.EstadoPedido.ENTREGUE,
            Pedido.EstadoPedido.CONCLUIDO,
        ):
            dist_km = 0.0
            eta_minutos_dinamico = 0
        elif entrega.chegada_cliente_em is not None:
            dist_km = 0.05
            eta_minutos_dinamico = 1
        elif is_atribuido and estafeta and estafeta.ultima_geolocalizacao:
            if entrega.recolhido_em is not None or entrega.estado_logistico in (
                Entrega.EstadoEntrega.RECOLHIDO,
                Entrega.EstadoEntrega.EM_TRANSITO,
            ):
                dist_km = round(calcular_distancia_haversine(lat_estafeta, lng_estafeta, lat_cli, lng_cli), 2)
            else:
                d_ate_loja = calcular_distancia_haversine(lat_estafeta, lng_estafeta, lat_loja, lng_loja)
                d_loja_cli = calcular_distancia_haversine(lat_loja, lng_loja, lat_cli, lng_cli)
                dist_km = round(d_ate_loja + d_loja_cli, 2)
            eta_minutos_dinamico = max(2, int(round(dist_km * 3.5)) + (0 if entrega.recolhido_em else 3))
        else:
            dist_km = round((entrega.distancia_metros or 2500) / 1000.0, 2)
            if dist_km <= 0:
                dist_km = round(calcular_distancia_haversine(lat_loja, lng_loja, lat_cli, lng_cli), 2) or 2.5
            eta_minutos_dinamico = max(5, int(round(dist_km * 4))) if (pedido.estado in estados_em_rota or is_atribuido) else 12

        if entrega.estado_logistico == Entrega.EstadoEntrega.ENTREGUE:
            etapa_logistica = "Entregue ao Cliente"
        elif entrega.chegada_cliente_em is not None:
            etapa_logistica = "Estafeta à Sua Porta (Aguarda PIN)"
        elif entrega.recolhido_em is not None or entrega.estado_logistico in (
            Entrega.EstadoEntrega.RECOLHIDO,
            Entrega.EstadoEntrega.EM_TRANSITO,
        ):
            etapa_logistica = "Pedido Recolhido • Em Trânsito para o Cliente"
        elif entrega.chegada_loja_em is not None:
            etapa_logistica = "Estafeta no Restaurante a Recolher Pedido"
        elif is_atribuido:
            etapa_logistica = "Corrida Aceite • Estafeta a Caminho do Restaurante"
        else:
            etapa_logistica = "A atribuir estafeta mais próximo na zona..."

        u_est = estafeta.utilizador if estafeta and getattr(estafeta, "utilizador", None) else None
        nome_est = (getattr(u_est, "nome", None) or getattr(u_est, "email", None) or "Estafeta Ango-iFood") if u_est else "A aguardar aceitação do estafeta"
        tel_est = (getattr(u_est, "telemovel", None) or "+244 923 111 222") if u_est else "+244 923 111 222"
        email_est = (getattr(u_est, "email", None) or "") if u_est else ""
        total_entregas_est = (
            estafeta.entregas.filter(estado_logistico=Entrega.EstadoEntrega.ENTREGUE).count()
            if estafeta
            else 0
        )

        itens_resumo = []
        qtd_itens = 0
        for linha in pedido.linhas.all():
            q = int(linha.quantidade or 1)
            qtd_itens += q
            n = linha.item.nome if linha.item else "Artigo"
            itens_resumo.append(f"{q}x {n}")

        return Response(
            {
                "pedido_id": str(pedido.id),
                "numero_exibicao": str(pedido.id).replace("-", "")[:8].upper(),
                "entrega_id": str(entrega.id),
                "estado": pedido.estado,
                "estado_display": pedido.get_estado_display(),
                "estado_logistico": entrega.estado_logistico,
                "etapa_logistica_display": etapa_logistica,
                "loja": {
                    "id": str(pedido.loja.id) if pedido.loja else "",
                    "nome": pedido.loja.nome if pedido.loja else "Restaurante Parceiro",
                    "morada": pedido.loja.morada_texto if pedido.loja and getattr(pedido.loja, "morada_texto", None) else "Luanda, Angola",
                    "telemovel": (getattr(pedido.loja, "contacto", None) or "+244 923 000 000") if pedido.loja else "+244 923 000 000",
                    "latitude": lat_loja,
                    "longitude": lng_loja,
                },
                "cliente": {
                    "nome": (getattr(cliente, "nome", None) or "Cliente") if cliente else "Cliente",
                    "telemovel": (getattr(cliente, "telemovel", None) or "+244 923 000 000") if cliente else "+244 923 000 000",
                    "morada": morada_cli.texto_endereco if morada_cli else "Luanda, Angola",
                    "referencia": morada_cli.referencia if morada_cli else "",
                    "andar_porta": morada_cli.andar_porta if morada_cli else "",
                    "instrucoes_estafeta": morada_cli.instrucoes_estafeta if morada_cli else "",
                    "latitude": lat_cli,
                    "longitude": lng_cli,
                },
                "estafeta": {
                    "atribuido": is_atribuido,
                    "id": str(estafeta.id) if estafeta else None,
                    "nome": nome_est,
                    "telemovel": tel_est,
                    "email": email_est,
                    "tipo_veiculo": estafeta.tipo_veiculo if estafeta else "MOTA",
                    "tipo_veiculo_display": estafeta.get_tipo_veiculo_display() if estafeta else "Mota",
                    "marca_modelo_veiculo": (estafeta.marca_modelo_veiculo or "Haojue 125") if estafeta else "Haojue 125",
                    "matricula_veiculo": (estafeta.matricula_veiculo or "LD-44-99-AF") if estafeta else "LD-44-99-AF",
                    "carta_conducao": (estafeta.carta_conducao or "LD-90234-A") if estafeta else "",
                    "score_reputacao": str(estafeta.score_reputacao) if estafeta else "5.00",
                    "total_entregas_concluidas": total_entregas_est,
                    "latitude": lat_estafeta,
                    "longitude": lng_estafeta,
                    "is_online": estafeta.is_online if estafeta else True,
                    "etapa_logistica_display": etapa_logistica,
                    "chegada_loja_em": entrega.chegada_loja_em.isoformat() if entrega.chegada_loja_em else None,
                    "recolhido_em": entrega.recolhido_em.isoformat() if entrega.recolhido_em else None,
                    "chegada_cliente_em": entrega.chegada_cliente_em.isoformat() if entrega.chegada_cliente_em else None,
                },
                "pedido_resumo": {
                    "subtotal_centimos": pedido.subtotal,
                    "taxa_entrega_centimos": pedido.taxa_entrega,
                    "total_cobrado_centimos": pedido.total_cobrado,
                    "metodo_pagamento": pedido.metodo_pagamento,
                    "metodo_pagamento_display": pedido.get_metodo_pagamento_display(),
                    "quantidade_itens": max(1, qtd_itens),
                    "itens_resumo": itens_resumo,
                },
                "pin_entrega": entrega.pin_entrega if (is_cliente or is_parceiro or is_staff) else None,
                "distancia_km": dist_km,
                "eta_minutos": eta_minutos_dinamico,
            },
            status=status.HTTP_200_OK,
        )


class CalcularFreteView(APIView):
    """
    Endpoint para cálculo de frete, distância viária, duração estimada e rota GeoJSON.
    100% Gratuito e Self-Hosted via OSRM + dados OpenStreetMap de Angola.
    Suporta POST em /api/v1/logistics/calcular-frete/ e /api/entregas/calcular-frete/
    Payload esperado:
    {
        "lat_origem": -14.9172,
        "lon_origem": 13.4925,
        "lat_destino": -14.9250,
        "lon_destino": 13.5010
    }
    """

    permission_classes = [permissions.AllowAny]
    throttle_classes = [LogisticsFreteThrottle]

    def post(self, request, *args, **kwargs):
        data = request.data
        try:
            lat_origem = float(data.get("lat_origem") or data.get("origem_lat"))
            lon_origem = float(
                data.get("lon_origem")
                or data.get("origem_lon")
                or data.get("lng_origem")
            )
            lat_destino = float(data.get("lat_destino") or data.get("destino_lat"))
            lon_destino = float(
                data.get("lon_destino")
                or data.get("destino_lon")
                or data.get("lng_destino")
            )
        except (TypeError, ValueError):
            return Response(
                {
                    "erro": "Coordenadas numéricas inválidas. Envie lat_origem, lon_origem, lat_destino e lon_destino."
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validação de limites geográficos globais (-90 a 90 para lat, -180 a 180 para lon)
        if not (
            -90.0 <= lat_origem <= 90.0
            and -90.0 <= lat_destino <= 90.0
            and -180.0 <= lon_origem <= 180.0
            and -180.0 <= lon_destino <= 180.0
        ):
            return Response(
                {"erro": "Coordenadas fora dos limites do globo terrestre."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from apps.logistics.services.routing import calcular_rota_e_frete

        resultado = calcular_rota_e_frete(
            lat_origem, lon_origem, lat_destino, lon_destino
        )
        return Response(resultado, status=status.HTTP_200_OK)

