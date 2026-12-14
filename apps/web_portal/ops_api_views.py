"""
Endpoints REST reais para o Centro de Operações Web (Gestão de Risco, Antifraude,
Intervenção Manual de Pedidos e Consola CRM de Suporte & Disputas).
Substitui os protótipos mockados por persistência real nos modelos Django.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.accounts.models import CustomUser
from apps.custom_admin.permissions import record_audit_log
from apps.finance.models import EventoPedido
from apps.logistics.models import Entrega, Estafeta
from apps.orders.fraud_models import ListaBloqueioImutavel, RegistoAlertaFraude
from apps.orders.models import Pedido
from apps.support.models import TicketDisputa
from apps.support.services import (
    CompensationLimitExceededError,
    DisputeResolutionService,
    DisputeServiceError,
)

logger = logging.getLogger("web_portal.ops")


class IsOperationsAdminUser(permissions.BasePermission):
    """Permite acesso a Staff/Superusers ou utilizadores ADMIN/OPERACOES/SUPORTE/FINANCEIRO."""

    ALLOWED_ROLES = {"ADMIN", "OPERACOES", "SUPORTE", "FINANCEIRO"}

    def has_permission(self, request: Request, view: Any) -> bool:
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser or user.is_staff:
            return True
        role = (getattr(user, "tipo_utilizador", "") or "").upper()
        return role in self.ALLOWED_ROLES


class OpsRiskOverviewView(APIView):
    """
    GET /api/v1/ops/risk/overview/
    Retorna alertas de fraude reais (`RegistoAlertaFraude`), lista de bloqueio (`ListaBloqueioImutavel`),
    pedidos ativos críticos/em atraso para reatribuição manual (RN-088) e estafetas online.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    def get(self, request: Request) -> Response:
        agora = timezone.now()

        # 1. Alertas de Fraude
        alertas_qs = (
            RegistoAlertaFraude.objects.select_related("utilizador", "estafeta", "estafeta__utilizador", "pedido")
            .order_by("-data_criacao")[:60]
        )
        alertas_data = []
        for a in alertas_qs:
            u = a.utilizador or (a.estafeta.utilizador if a.estafeta else None)
            detalhes = a.detalhes if isinstance(a.detalhes, dict) else {}
            alertas_data.append({
                "id": str(a.id),
                "pedido_id": str(a.pedido_id) if a.pedido_id else None,
                "utilizador_id": str(u.id) if u else None,
                "utilizador_nome": (u.nome or u.email or u.telemovel or "Utilizador") if u else "Desconhecido",
                "utilizador_telemovel": (u.telemovel or "N/A") if u else "N/A",
                "utilizador_tipo": getattr(u, "tipo_utilizador", "CLIENTE") if u else "CLIENTE",
                "estado_conta": getattr(u, "estado", "ATIVO") if u else "ATIVO",
                "tipo_fraude": a.tipo_fraude,
                "tipo_fraude_display": a.get_tipo_fraude_display(),
                "severidade": a.severidade,
                "score_risco": a.score_atribuido,
                "descricao": detalhes.get("descricao") or a.acao_tomada or a.get_tipo_fraude_display(),
                "evidencias": detalhes,
                "acao_tomada": a.acao_tomada,
                "resolvido": bool(u and u.estado == CustomUser.EstadoConta.SUSPENSO) or ("RESOLVIDO" in (a.acao_tomada or "").upper()),
                "data_alerta": a.data_criacao.isoformat() if a.data_criacao else agora.isoformat(),
            })

        # 2. Lista de Bloqueio Imutável (Blacklist RN-135)
        blacklist_qs = ListaBloqueioImutavel.objects.order_by("-data_bloqueio")[:100]
        blacklist_data = [
            {
                "id": str(b.id),
                "tipo_identificador": b.tipo_identificador,
                "valor_identificador": b.valor_identificador,
                "motivo": b.motivo,
                "score_risco": b.score_risco,
                "evidencia": b.evidencia if isinstance(b.evidencia, dict) else {},
                "bloqueado_por": b.bloqueado_por,
                "data_bloqueio": b.data_bloqueio.isoformat() if b.data_bloqueio else agora.isoformat(),
                "is_ativo": b.is_ativo,
            }
            for b in blacklist_qs
        ]

        # 3. Pedidos Ativos para Monitorização & Reatribuição Manual (RN-088)
        estados_ativos = [
            Pedido.EstadoPedido.AGUARDA_PARCEIRO,
            Pedido.EstadoPedido.ACEITE,
            Pedido.EstadoPedido.EM_PREPARACAO,
            Pedido.EstadoPedido.PRONTO,
            Pedido.EstadoPedido.RECOLHIDO,
            Pedido.EstadoPedido.EM_TRANSITO,
        ]
        pedidos_ativos_qs = (
            Pedido.objects.filter(estado__in=estados_ativos)
            .select_related(
                "loja",
                "cliente",
                "entrega_logistica",
                "entrega_logistica__estafeta",
                "entrega_logistica__estafeta__utilizador",
            )
            .defer(
                "loja__poligono_cobertura",
                "loja__dados_bancarios",
            )
            .prefetch_related("cliente__moradas")
            .order_by("data_criacao")[:40]
        )
        pedidos_criticos_data = []
        for p in pedidos_ativos_qs:
            entrega = getattr(p, "entrega_logistica", None)
            est = entrega.estafeta if entrega else None
            u_est = est.utilizador if est else None
            cli = p.cliente
            moradas_cli = list(cli.moradas.all()) if cli and hasattr(cli, "moradas") else []
            morada_cli = max(moradas_cli, key=lambda m: str(m.id)) if moradas_cli else None

            lat_loja = float(p.loja.geolocalizacao.y) if p.loja and p.loja.geolocalizacao else -8.8368
            lng_loja = float(p.loja.geolocalizacao.x) if p.loja and p.loja.geolocalizacao else 13.2343
            lat_cli = float(morada_cli.geolocalizacao.y) if morada_cli and morada_cli.geolocalizacao else -8.8147
            lng_cli = float(morada_cli.geolocalizacao.x) if morada_cli and morada_cli.geolocalizacao else 13.2343

            decorrido_min = max(1, int((agora - p.data_criacao).total_seconds() // 60)) if p.data_criacao else 5
            sem_estafeta = est is None
            alarme_critico = (sem_estafeta and decorrido_min >= 10) or decorrido_min >= 35
            motivo_alarme = ""
            if sem_estafeta and decorrido_min >= 10:
                motivo_alarme = f"Sem estafeta atribuído há {decorrido_min} min (risco de quebra de SLA)."
            elif decorrido_min >= 35:
                motivo_alarme = f"Pedido ativo há {decorrido_min} min — verificar rota/cozinha."

            pedidos_criticos_data.append({
                "id": str(p.id),
                "codigo_display": f"#{str(p.id).replace('-', '')[:8].upper()}",
                "loja_nome": p.loja.nome if p.loja else "Restaurante Parceiro",
                "loja_lat": lat_loja,
                "loja_lng": lng_loja,
                "cliente_nome": (cli.nome or cli.email or "Cliente") if cli else "Cliente",
                "cliente_morada": morada_cli.texto_endereco if morada_cli else "Luanda, Angola",
                "cliente_lat": lat_cli,
                "cliente_lng": lng_cli,
                "estado": p.estado,
                "estado_display": p.get_estado_display(),
                "total_cobrado_centimos": p.total_cobrado,
                "tempo_decorrido_minutos": decorrido_min,
                "alarme_critico": alarme_critico,
                "motivo_alarme": motivo_alarme,
                "estafeta_atual": {
                    "id": str(est.id),
                    "nome": (u_est.nome or u_est.email or "Estafeta") if u_est else "Estafeta",
                    "telemovel": (u_est.telemovel or "") if u_est else "",
                } if est else None,
            })

        # 4. Estafetas Aprovados / Disponíveis para Reatribuição
        estafetas_qs = Estafeta.objects.select_related("utilizador").filter(
            status_onboarding=Estafeta.StatusOnboarding.APROVADO
        ).order_by("-is_online", "-score_reputacao")[:50]
        estafetas_data = []
        for e in estafetas_qs:
            u_e = e.utilizador
            estafetas_data.append({
                "id": str(e.id),
                "nome": (u_e.nome or u_e.email or "Estafeta") if u_e else "Estafeta",
                "telemovel": (u_e.telemovel or "+244 923 000 000") if u_e else "+244 923 000 000",
                "tipo_veiculo": e.tipo_veiculo,
                "matricula": e.matricula_veiculo,
                "is_online": e.is_online,
                "score_reputacao": str(e.score_reputacao),
                "latitude": float(e.ultima_geolocalizacao.y) if e.ultima_geolocalizacao else -8.8368,
                "longitude": float(e.ultima_geolocalizacao.x) if e.ultima_geolocalizacao else 13.2343,
            })

        return Response(
            {
                "sucesso": True,
                "alertas": alertas_data,
                "blacklist": blacklist_data,
                "pedidos_criticos": pedidos_criticos_data,
                "estafetas_disponiveis": estafetas_data,
            },
            status=status.HTTP_200_OK,
        )


class OpsRiskSuspendAccountView(APIView):
    """
    POST /api/v1/ops/risk/suspend-account/
    Suspende a conta de um utilizador (RN-008) e opcionalmente bloqueia o identificador na Blacklist (RN-135).
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        utilizador_id = request.data.get("utilizador_id")
        alerta_id = request.data.get("alerta_id")
        motivo = str(request.data.get("motivo") or "").strip()
        adicionar_blacklist = bool(request.data.get("adicionar_blacklist", True))
        tipo_ident = str(request.data.get("tipo_identificador") or ListaBloqueioImutavel.TipoIdentificador.USER_ID).strip()
        valor_ident = str(request.data.get("valor_identificador") or "").strip()

        if len(motivo) < 10:
            return Response(
                {"erro": "Indique uma justificação com pelo menos 10 caracteres."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_alvo = get_object_or_404(CustomUser, pk=utilizador_id) if utilizador_id else None
        if user_alvo:
            if user_alvo.pk == request.user.pk:
                return Response(
                    {"erro": "Não pode suspender a sua própria conta."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if user_alvo.is_superuser or (user_alvo.is_staff and not request.user.is_superuser):
                return Response(
                    {"erro": "Não tem permissão para suspender uma conta administrativa/Superuser."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            user_alvo.estado = CustomUser.EstadoConta.SUSPENSO
            user_alvo.is_active = False
            user_alvo.save(update_fields=["estado", "is_active"])
            Estafeta.objects.filter(utilizador=user_alvo, is_online=True).update(is_online=False)

        if alerta_id:
            alerta = RegistoAlertaFraude.objects.filter(pk=alerta_id).first()
            if alerta:
                alerta.acao_tomada = f"CONTA_SUSPENSA_RESOLVIDO: {motivo[:70]}"
                alerta.save(update_fields=["acao_tomada"])

        blacklist_criado = None
        if adicionar_blacklist:
            val_final = valor_ident or (str(user_alvo.id) if user_alvo else "")
            if val_final:
                if tipo_ident not in ListaBloqueioImutavel.TipoIdentificador.values:
                    tipo_ident = ListaBloqueioImutavel.TipoIdentificador.USER_ID
                blacklist_criado = ListaBloqueioImutavel.objects.create(
                    tipo_identificador=tipo_ident,
                    valor_identificador=val_final,
                    motivo=motivo,
                    score_risco=100,
                    bloqueado_por=request.user.email or request.user.telemovel or str(request.user.id),
                    is_ativo=True,
                )

        record_audit_log(
            request,
            app_label="accounts",
            model_name="customuser",
            object_id=user_alvo.pk if user_alvo else (alerta_id or ""),
            object_repr=str(user_alvo) if user_alvo else "Blacklist Risk",
            action_type="UPDATE",
            message=f"Suspensão via Centro de Risco: {motivo[:120]}",
            changes={"blacklist_id": str(blacklist_criado.id) if blacklist_criado else None},
        )

        return Response(
            {
                "sucesso": True,
                "mensagem": "Conta suspensa com sucesso (RN-008)"
                + (" e adicionada à Lista de Bloqueio (RN-135)." if blacklist_criado else "."),
            },
            status=status.HTTP_200_OK,
        )


class OpsRiskBlacklistView(APIView):
    """
    POST /api/v1/ops/risk/blacklist/
    Insere manualmente um identificador na Lista de Bloqueio Imutável (RN-135).
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        tipo = str(request.data.get("tipo_identificador") or "").strip().upper()
        valor = str(request.data.get("valor_identificador") or "").strip()
        motivo = str(request.data.get("motivo") or "").strip()

        if tipo not in ListaBloqueioImutavel.TipoIdentificador.values:
            return Response(
                {"erro": "Tipo de identificador inválido para Blacklist."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not valor:
            return Response(
                {"erro": "O valor do identificador a bloquear é obrigatório."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(motivo) < 10:
            return Response(
                {"erro": "O motivo circunstanciado é obrigatório (mínimo 10 caracteres)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        entry = ListaBloqueioImutavel.objects.create(
            tipo_identificador=tipo,
            valor_identificador=valor,
            motivo=motivo,
            score_risco=int(request.data.get("score_risco") or 100),
            bloqueado_por=request.user.email or request.user.telemovel or str(request.user.id),
            is_ativo=True,
        )
        record_audit_log(
            request,
            app_label="orders",
            model_name="listabloqueioimutavel",
            object_id=entry.pk,
            object_repr=str(entry),
            action_type="CREATE",
            message=f"Bloqueio na Blacklist Imutável ({tipo}): {motivo[:100]}",
        )
        return Response(
            {
                "sucesso": True,
                "mensagem": f"Identificador '{valor}' bloqueado na Blacklist Imutável (RN-135).",
                "id": str(entry.id),
            },
            status=status.HTTP_201_CREATED,
        )


class OpsRiskForceReassignView(APIView):
    """
    POST /api/v1/ops/risk/force-reassign/
    Reatribui manualmente um estafeta a um pedido crítico/atrasado com auditoria no EventoPedido (RN-088).
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        pedido_id = request.data.get("pedido_id")
        novo_estafeta_id = request.data.get("novo_estafeta_id")
        motivo = str(request.data.get("motivo_auditoria") or "").strip()

        if len(motivo) < 10:
            return Response(
                {"erro": "Registo de motivo de auditoria obrigatório (mínimo 10 caracteres)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pedido = get_object_or_404(Pedido, pk=pedido_id)
        estados_terminais = {
            Pedido.EstadoPedido.ENTREGUE,
            Pedido.EstadoPedido.CONCLUIDO,
            Pedido.EstadoPedido.CANCELADO,
            Pedido.EstadoPedido.REJEITADO,
            Pedido.EstadoPedido.REEMBOLSADO,
        }
        if pedido.estado in estados_terminais:
            return Response(
                {"erro": f"Não é possível reatribuir um pedido no estado terminal '{pedido.estado}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        estafeta = get_object_or_404(Estafeta.objects.select_related("utilizador"), pk=novo_estafeta_id)
        if estafeta.status_onboarding != Estafeta.StatusOnboarding.APROVADO or (
            estafeta.utilizador
            and (
                estafeta.utilizador.estado == CustomUser.EstadoConta.SUSPENSO
                or not estafeta.utilizador.is_active
            )
        ):
            return Response(
                {"erro": "O estafeta selecionado não está aprovado ou encontra-se suspenso."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        entrega, _ = Entrega.objects.get_or_create(pedido=pedido)
        entrega.estafeta = estafeta
        entrega.estado_logistico = Entrega.EstadoEntrega.ATRIBUIDO
        entrega.estado_entrega = Entrega.EstadoEntrega.ATRIBUIDO
        entrega.save(update_fields=["estafeta", "estado_logistico", "estado_entrega"])

        EventoPedido.objects.create(
            pedido=pedido,
            tipo_evento=EventoPedido.TipoEvento.DELIVERY_ASSIGNED,
            autor=f"operacoes:{request.user.id}",
            dados_adicionais={
                "acao": "reatribuicao_manual_forcada_rn088",
                "novo_estafeta_id": str(estafeta.id),
                "novo_estafeta_nome": estafeta.utilizador.nome if estafeta.utilizador else "Estafeta",
                "motivo_auditoria": motivo,
            },
        )
        record_audit_log(
            request,
            app_label="logistics",
            model_name="entrega",
            object_id=entrega.pk,
            object_repr=str(entrega),
            action_type="UPDATE",
            message=f"Reatribuição manual RN-088 do pedido {pedido.pk}: {motivo[:120]}",
            changes={"estafeta_id": str(estafeta.id)},
        )

        return Response(
            {
                "sucesso": True,
                "mensagem": f"Pedido reatribuído manualmente a {estafeta.utilizador.nome if estafeta.utilizador else 'Estafeta'} com auditoria registada (RN-088).",
            },
            status=status.HTTP_200_OK,
        )


class OpsSupportTicketsView(APIView):
    """
    GET /api/v1/ops/support/tickets/
    Retorna a fila completa de Tickets/Disputas com dados ricos do pedido, timeline OMS e SLA restante.
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    def get(self, request: Request) -> Response:
        agora = timezone.now()
        tickets = (
            TicketDisputa.objects.select_related(
                "pedido",
                "pedido__loja",
                "pedido__cliente",
                "autor_decisao",
                "supervisor_aprovador",
            )
            .defer(
                "pedido__loja__poligono_cobertura",
                "pedido__loja__dados_bancarios",
            )
            .prefetch_related("pedido__linhas__item", "pedido__eventos")
            .order_by("-data_criacao")[:80]
        )

        resultado = []
        for t in tickets:
            ped = t.pedido
            cli = ped.cliente if ped else None
            loja = ped.loja if ped else None
            sla_min = 5 if (t.prioridade in ("CRITICA", "ALTA") or t.tipo_incidente in ("REACAO_ALERGICA", "INTOXICACAO_ALIMENTAR")) else 30
            deadline = t.data_criacao + timedelta(minutes=sla_min)
            restante_seg = max(0, int((deadline - agora).total_seconds())) if t.estado != TicketDisputa.EstadoTicket.RESOLVIDO else 0

            itens_resumo = []
            if ped:
                for l in ped.linhas.all():
                    itens_resumo.append(f"{l.quantidade}x {l.item.nome if l.item else 'Artigo'}")

            timeline = []
            if ped:
                for ev in sorted(ped.eventos.all(), key=lambda x: x.timestamp or agora):
                    timeline.append({
                        "estado": ev.tipo_evento,
                        "autor": ev.autor,
                        "timestamp": ev.timestamp.strftime("%H:%M:%S") if ev.timestamp else "",
                    })

            tel_raw = (cli.telemovel or "") if cli else ""
            tel_mask = f"{tel_raw[:7]} *** {tel_raw[-3:]}" if len(tel_raw) >= 10 else tel_raw

            resultado.append({
                "id": str(t.id),
                "pedido_id": str(ped.id) if ped else "",
                "codigo_display": f"#{str(ped.id).replace('-', '')[:8].upper()}" if ped else str(t.id)[:8],
                "cliente_nome": (cli.nome or cli.email or "Cliente") if cli else "Cliente",
                "cliente_telemovel_mascarado": tel_mask or "N/A",
                "loja_nome": loja.nome if loja else "Loja Parceira",
                "loja_nif": loja.nif if loja else "",
                "total_centimos": ped.total_cobrado if ped else 0,
                "itens_resumo": ", ".join(itens_resumo) or "Pedido completo",
                "tipo_incidente": t.tipo_incidente,
                "tipo_incidente_display": t.get_tipo_incidente_display(),
                "prioridade": t.prioridade,
                "estado": t.estado,
                "motivo": t.motivo,
                "tempo_restante_sla_segundos": restante_seg,
                "sla_critico_minutos": sla_min,
                "timeline_pedido": timeline,
                "decisao": t.decisao,
                "motivo_justificacao": t.motivo_justificacao,
                "compensacao_valor": t.compensacao_valor,
                "autor_decisao_email": t.autor_decisao.email if t.autor_decisao else None,
                "data_criacao": t.data_criacao.isoformat() if t.data_criacao else agora.isoformat(),
                "data_resolucao": t.data_resolucao.isoformat() if t.data_resolucao else None,
            })

        return Response(
            {
                "sucesso": True,
                "limite_alcada_agente_centimos": DisputeResolutionService.obter_limite_compensacao_agente(),
                "eh_supervisor_atual": DisputeResolutionService.verificar_eh_supervisor(request.user),
                "tickets": resultado,
            },
            status=status.HTTP_200_OK,
        )


class OpsSupportResolveTicketView(APIView):
    """
    POST /api/v1/ops/support/tickets/<uuid:pk>/resolve/
    Resolve formalmente uma disputa usando `DisputeResolutionService` (RN-106, RN-141, RN-142).
    """

    authentication_classes = [JWTAuthentication]
    permission_classes = [permissions.IsAuthenticated, IsOperationsAdminUser]

    def post(self, request: Request, pk: str) -> Response:
        ticket = get_object_or_404(TicketDisputa, pk=pk)
        decisao = str(request.data.get("decisao") or "").strip()
        motivo = str(request.data.get("motivo_justificacao") or "").strip()
        try:
            compensacao = int(request.data.get("compensacao_valor") or 0)
        except (TypeError, ValueError):
            compensacao = 0

        supervisor = request.user if DisputeResolutionService.verificar_eh_supervisor(request.user) else None
        try:
            res = DisputeResolutionService.resolver_disputa(
                pedido_id=ticket.pedido_id,
                decisao=decisao,
                motivo_justificacao=motivo,
                compensacao_valor=max(0, compensacao),
                autor=request.user,
                supervisor_aprovador=supervisor,
                tipo_incidente=ticket.tipo_incidente,
                prioridade=ticket.prioridade,
                ticket_id=ticket.id,
            )
            record_audit_log(
                request,
                app_label="support",
                model_name="ticketdisputa",
                object_id=ticket.pk,
                object_repr=str(ticket),
                action_type="UPDATE",
                message=f"Disputa arbitrada ({decisao}, compensação={max(0, compensacao)} cêntimos): {motivo[:100]}",
                changes={"decisao": decisao, "compensacao_valor": max(0, compensacao)},
            )
            return Response(res, status=status.HTTP_200_OK)
        except CompensationLimitExceededError as exc:
            return Response({"erro": exc.mensagem, "codigo": exc.codigo}, status=status.HTTP_403_FORBIDDEN)
        except DisputeServiceError as exc:
            return Response({"erro": exc.mensagem, "codigo": exc.codigo}, status=status.HTTP_400_BAD_REQUEST)
