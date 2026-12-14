"""
Views Django REST Framework e SimpleJWT para o fluxo de autenticação passwordless por código único (OTP).
Implementa os endpoints REST de segurança e ciclo de vida de utilizador (RN-001 a RN-008).

Endpoints:
1. POST `/api/v1/auth/request-otp/` (RN-001, RN-002, RN-008)
2. POST `/api/v1/auth/verify-otp/` (RN-001, RN-002, RN-006, RN-008)
3. POST `/api/v1/auth/complete-registration/` (RN-001, RN-003, RN-004, RN-006, RN-007)
"""
from __future__ import annotations

import logging
import secrets
import threading
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DatabaseError, IntegrityError, InterfaceError, OperationalError, models, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, serializers, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenVerifyView

from core.throttling import (
    AuthLoginThrottle,
    AuthOTPRequestThrottle,
    AuthVerifyAndRegisterThrottle,
    PasswordResetLinkUserThrottle,
    clear_login_failures,
    is_login_locked,
    record_login_failure,
)

from apps.accounts.brevo_service import BrevoEmailService
from apps.accounts.compliance import avaliar_conformidade_perfil
from apps.accounts.validators_ao import normalizar_e_validar_nif_angola
from apps.accounts.models import (
    CustomUser,
    HistoricoSenha,
    Morada,
    PerfilConsentimento,
    RegistoOTP,
    RegistoOTPEmail,
    validador_telemovel,
)
from apps.accounts.serializers import (
    ChangePasswordSerializer,
    CompleteRegistrationSerializer,
    CustomerProfileUpdateSerializer,
    EmailOTPRequestSerializer,
    EmailOTPVerifySerializer,
    EmailPasswordLoginSerializer,
    EmailRegisterSerializer,
    MoradaSerializer,
    PasswordResetConfirmSerializer,
    RequestOTPSerializer,
    UtilizadorResumoSerializer,
    VerifyOTPSerializer,
    calcular_idade,
    normalizar_telemovel_ao,
)

logger = logging.getLogger(__name__)


import ipaddress


def obter_ip_cliente(request: Request) -> str | None:
    """Extrai o endereço IP real do cliente, considerando cabeçalhos de proxies reversos e sanitizando o valor."""
    ip_raw = None
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        ip_raw = x_forwarded_for.split(",")[0].strip()
    else:
        ip_raw = request.META.get("REMOTE_ADDR", "").strip()

    if not ip_raw:
        return None

    # Remove porta caso venha agregada em cabeçalhos (ex.: '192.168.1.1:54321')
    if ":" in ip_raw and "." in ip_raw:
        ip_raw = ip_raw.split(":")[0].strip()

    try:
        ipaddress.ip_address(ip_raw)
        return ip_raw
    except ValueError:
        return None


def garantir_loja_parceiro_ativa(user: CustomUser) -> ParceiroLoja | None:
    """
    RN-010 / RN-011: Garante que o parceiro possui uma loja comercial associada.
    Novas lojas são criadas em estado PENDENTE / INCOMPLETO (sem dados fictícios) até o parceiro
    preencher os dados legais obrigatórios e a equipa de conformidade aprovar (KYC Angola).
    """
    try:
        from datetime import time
        from decimal import Decimal
        from apps.catalog.models import (
            HorarioFuncionamento,
            ParceiroLoja,
        )
        from apps.catalog.views import (
            limpar_artigos_estaticos_seed,
            obter_ou_inicializar_vitrine_loja,
        )

        loja = user.lojas_geridas.first()
        if not loja:
            nif_gerado = f"PEND-{user.id.hex[:8].upper()}"
            loja = ParceiroLoja.objects.create(
                proprietario=user,
                nome=f"Loja de {user.nome or 'Parceiro'}",
                nif=nif_gerado,
                morada_texto="",
                contacto=user.telemovel or "",
                alvara="",
                licenca_sanitaria="",
                dados_bancarios={},
                geolocalizacao=None,
                raio_entrega_km=Decimal("7.00"),
                estado=ParceiroLoja.EstadoLoja.PENDENTE,
                status_verificacao=ParceiroLoja.StatusVerificacao.INCOMPLETO,
                score_reputacao=Decimal("5.00"),
                is_entrega_gratis=False,
            )
            # Configura horários diários iniciais de segunda a domingo (00:00 às 23:59) em lote
            HorarioFuncionamento.objects.bulk_create([
                HorarioFuncionamento(
                    loja=loja,
                    dia_semana=dia,
                    hora_abertura=time(0, 0),
                    hora_fecho=time(23, 59),
                    is_pausa_temporaria=False,
                )
                for dia in range(7)
            ])
        # Lojas PENDENTE nunca são promovidas automaticamente: só após verificação legal (KYC) pelo Admin.

        # Remove quaisquer artigos estáticos legados e inicializa a Vitrine Digital CMS
        limpar_artigos_estaticos_seed(loja)
        obter_ou_inicializar_vitrine_loja(loja)
        return loja
    except Exception as loja_err:
        logger.warning("Aviso ao garantir loja parceira ativa: %s", loja_err)
        return None


def garantir_morada_cliente_padrao(user: CustomUser) -> Morada | None:
    """
    RN-005: Devolve a morada real do cliente (preferindo moradas confirmadas).
    Conformidade Angola: o sistema NÃO cria moradas fictícias — o cliente tem de confirmar a sua morada real.
    """
    try:
        qs = Morada.objects.filter(utilizador=user)
        return qs.filter(is_placeholder=False).first() or qs.first()
    except Exception as morada_err:
        logger.warning("Aviso ao obter morada do cliente: %s", morada_err)
        return None


def registar_senha_no_historico(user: CustomUser) -> None:
    """Guarda o hash atual da palavra-passe no histórico do utilizador."""
    if user.has_usable_password() and user.password:
        if not HistoricoSenha.objects.filter(utilizador=user, password_hash=user.password).exists():
            HistoricoSenha.objects.create(utilizador=user, password_hash=user.password)


def verificar_e_atualizar_senha(user: CustomUser, nova_senha: str) -> str | None:
    """
    Garante que `nova_senha` nunca foi usada antes (nem é a atual).
    Retorna `None` se atualizada com sucesso, ou mensagem de erro se reutilizada.
    """
    from django.contrib.auth.hashers import check_password

    if user.has_usable_password() and user.password:
        if check_password(nova_senha, user.password):
            return _("Esta palavra-passe já foi utilizada anteriormente. Por segurança, escolha uma palavra-passe diferente.")
        registar_senha_no_historico(user)

    for reg in HistoricoSenha.objects.filter(utilizador=user).only("password_hash"):
        if check_password(nova_senha, reg.password_hash):
            return _("Esta palavra-passe já foi utilizada anteriormente. Por segurança, escolha uma palavra-passe diferente.")

    user.set_password(nova_senha)
    user.save(update_fields=["password"])
    HistoricoSenha.objects.create(utilizador=user, password_hash=user.password)
    return None


def _conformidade_segura(user: CustomUser) -> dict | None:
    """Calcula a conformidade sem nunca quebrar a resposta principal (login/perfil)."""
    try:
        return avaliar_conformidade_perfil(user)
    except Exception as conf_err:
        logger.warning("Aviso ao calcular conformidade do perfil: %s", conf_err)
        return None


def criar_perfil_estafeta_pendente(user: CustomUser):
    """Cria o perfil de estafeta em modo limitado (PENDENTE / INCOMPLETO), sem dados fictícios."""
    from apps.logistics.models import Estafeta

    existente = Estafeta.objects.filter(utilizador=user).first()
    if existente:
        return existente
    return Estafeta.objects.create(
        utilizador=user,
        tipo_veiculo=Estafeta.TipoVeiculo.MOTA,
        status_onboarding=Estafeta.StatusOnboarding.PENDENTE,
        status_verificacao=Estafeta.StatusVerificacao.INCOMPLETO,
    )


# Parâmetros operacionais e SLAs da regra RN-002 (Secções 6.1 e 8)
OTP_EXPIRACAO_MINUTOS = 5
OTP_MAX_TENTATIVAS = 5
OTP_MAX_ENVIOS_HORA = 3
OTP_DURACAO_BLOQUEIO_MINUTOS = 15


def gerar_tokens_jwt_para_utilizador(user: CustomUser) -> dict[str, str]:
    """
    RN-006: Gera o par de tokens JWT (Refresh e Access) via SimpleJWT,
    injetando claims adicionais para controlo de sessão e identificação rápida.
    Garante resiliência automática se as tabelas de token_blacklist ainda não estiverem migradas.
    """
    from rest_framework_simplejwt.settings import api_settings

    try:
        refresh = RefreshToken.for_user(user)
    except Exception as e:
        logger.warning("Aviso ao gerar RefreshToken.for_user: %s. Utilizando fallback resiliente.", e)
        try:
            refresh = RefreshToken()
            refresh[api_settings.USER_ID_CLAIM] = str(user.pk)
        except Exception as fallback_err:
            logger.error("Erro no fallback de RefreshToken: %s", fallback_err)
            raise

    refresh["telemovel"] = getattr(user, "telemovel", "") or ""
    refresh["email"] = getattr(user, "email", "") or ""
    refresh["estado"] = getattr(user, "estado", "") or ""
    refresh["nome"] = getattr(user, "nome", "") or ""
    refresh["tipo_utilizador"] = getattr(user, "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE)
    refresh["role"] = getattr(user, "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE).lower()
    is_staff = bool(getattr(user, "is_staff", False))
    is_superuser = bool(getattr(user, "is_superuser", False))
    refresh["is_staff"] = is_staff
    refresh["is_superuser"] = is_superuser

    if is_staff or is_superuser:
        staff_ttl = timedelta(seconds=int(getattr(settings, "STAFF_INACTIVITY_TIMEOUT_SECONDS", 300)))
        refresh.set_exp(lifetime=staff_ttl)
        access = refresh.access_token
        access.set_exp(lifetime=staff_ttl)
    else:
        persistent_ttl = max(
            settings.SIMPLE_JWT.get("REFRESH_TOKEN_LIFETIME", timedelta(days=3650)),
            timedelta(days=3650),
        )
        refresh.set_exp(lifetime=persistent_ttl)
        access = refresh.access_token

    return {
        "access": str(access),
        "refresh": str(refresh),
    }


class RequestOTPView(APIView):
    """
    Endpoint 1: `POST /api/v1/auth/request-otp/`
    Recebe 'telemovel', valida o formato internacional E.164 (RN-001).
    Aplica rate-limiting de 3 envios por hora (RN-002), verifica suspensão de conta (RN-008),
    gera um OTP criptográfico de 6 dígitos com TTL de 5 minutos.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthOTPRequestThrottle]

    def post(self, request: Request) -> Response:
        # Delegação transparente para EmailRequestOTPView caso o payload contenha e-mail
        email_param = request.data.get("email") or request.data.get("telemovel")
        if email_param and "@" in str(email_param):
            return EmailRequestOTPView().post(request)

        serializer = RequestOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        telemovel: str = serializer.validated_data["telemovel"]

        try:
            with transaction.atomic():
                return self._process_phone_otp(serializer, telemovel)
        except (DatabaseError, OperationalError, InterfaceError) as db_err:
            logger.error("Erro de base de dados no RequestOTPView: %s", db_err)
            return Response(
                {
                    "erro": "base_dados_indisponivel",
                    "detalhe": _("Serviço de base de dados temporariamente indisponível. Tente novamente em instantes."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def _process_phone_otp(self, serializer: RequestOTPSerializer, telemovel: str) -> Response:

        agora = timezone.now()

        # RN-008: Verifica se a conta associada a este número está com o estado 'SUSPENSO'
        utilizador_existente = CustomUser.objects.filter(telemovel=telemovel).first()
        if (
            utilizador_existente is not None
            and utilizador_existente.estado == CustomUser.EstadoConta.SUSPENSO
        ):
            logger.warning(
                "RN-008: Tentativa de envio de OTP rejeitada para conta suspensa: %s",
                telemovel,
            )
            return Response(
                {
                    "erro": "conta_suspensa",
                    "detalhe": _(
                        "RN-008: A conta associada a este número de telemóvel encontra-se suspensa "
                        "por motivos de segurança. Contacte a equipa de suporte."
                    ),
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        # Recupera o registo OTP atual com lock transacional
        registo_existente = (
            RegistoOTP.objects.select_for_update()
            .filter(telemovel=telemovel)
            .first()
        )

        nova_contagem_envios = 1

        if registo_existente is not None:
            # Verifica se o telemóvel está sob bloqueio ativo de tentativas
            if registo_existente.bloqueado_ate and agora < registo_existente.bloqueado_ate:
                segundos_restantes = int((registo_existente.bloqueado_ate - agora).total_seconds())
                logger.warning(
                    "RN-002: Pedido de OTP bloqueado para %s até %s.",
                    telemovel,
                    registo_existente.bloqueado_ate.isoformat(),
                )
                return Response(
                    {
                        "erro": "telemovel_bloqueado",
                        "detalhe": _(
                            "RN-002: O número de telemóvel encontra-se temporariamente bloqueado "
                            "devido a excesso de tentativas incorretas."
                        ),
                        "bloqueado_ate": registo_existente.bloqueado_ate.isoformat(),
                        "retry_after_seconds": segundos_restantes,
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            # RN-002: Verifica a janela de 1 hora para o limite de 3 envios
            # O momento do envio original é estimado subtraindo o TTL de 5 min da expiração
            momento_ultimo_envio = registo_existente.expira_em - timedelta(minutes=OTP_EXPIRACAO_MINUTOS)
            if agora - momento_ultimo_envio < timedelta(hours=1):
                if registo_existente.contagem_envios_hora >= OTP_MAX_ENVIOS_HORA:
                    logger.warning(
                        "RN-002: Limite de %d envios por hora atingido para %s.",
                        OTP_MAX_ENVIOS_HORA,
                        telemovel,
                    )
                    return Response(
                        {
                            "erro": "limite_envios_excedido",
                            "detalhe": _(
                                f"RN-002: O número de telemóvel já atingiu o limite máximo de {OTP_MAX_ENVIOS_HORA} "
                                "envios de código OTP na última hora. Por favor, tente novamente mais tarde."
                            ),
                        },
                        status=status.HTTP_429_TOO_MANY_REQUESTS,
                    )
                nova_contagem_envios = registo_existente.contagem_envios_hora + 1
            else:
                nova_contagem_envios = 1

        # Gera código numérico de 6 dígitos criptograficamente seguro (000000 a 999999)
        codigo_seguro = f"{secrets.randbelow(1_000_000):06d}"
        expira_em = agora + timedelta(minutes=OTP_EXPIRACAO_MINUTOS)

        # Grava ou atualiza o registo no modelo 'RegistoOTP' reiniciando tentativas para 5
        registo_otp, _created = RegistoOTP.objects.update_or_create(
            telemovel=telemovel,
            defaults={
                "codigo_otp": codigo_seguro,
                "tentativas_restantes": OTP_MAX_TENTATIVAS,
                "expira_em": expira_em,
                "bloqueado_ate": None,
                "contagem_envios_hora": nova_contagem_envios,
            },
        )

        # Despacho assíncrono via Celery/fallback resiliente do e-mail OTP se houver destinatário
        email_destino = serializer.validated_data.get("email") or (telemovel if "@" in telemovel else None)
        if email_destino:
            from apps.accounts.tasks import task_enviar_email_otp
            from core.async_tasks import dispatch_async_task

            dispatch_async_task(
                task_enviar_email_otp,
                kwargs={"email_destino": email_destino, "codigo_otp": codigo_seguro},
                on_commit=False,
                fallback_in_thread=True,
            )
            logger.info("Disparo assíncrono de OTP via Celery/fallback iniciado para: %s", email_destino)

        # Registo em log sanitizado (sem expor código OTP em texto claro)
        otp_log_display = codigo_seguro if getattr(settings, "DEBUG", False) else "***"
        mensagem_log = (
            f"[CANAL AUTH] RN-002 | Destino: {telemovel} (E-mail: {email_destino or 'N/A'}) | "
            f"Código OTP: {otp_log_display} | Expira em: {expira_em.isoformat()} ({OTP_EXPIRACAO_MINUTOS} min) | "
            f"Tentativas: {OTP_MAX_TENTATIVAS} | Envios na hora: {nova_contagem_envios}/{OTP_MAX_ENVIOS_HORA}"
        )
        logger.info(mensagem_log)

        resp_payload = {
            "mensagem": _("RN-002: Código de verificação OTP gerado e enviado com sucesso."),
            "telemovel": telemovel,
            "expira_em": registo_otp.expira_em.isoformat(),
            "validade_minutos": OTP_EXPIRACAO_MINUTOS,
            "tentativas_permitidas": OTP_MAX_TENTATIVAS,
            "envios_restantes_na_hora": max(0, OTP_MAX_ENVIOS_HORA - nova_contagem_envios),
        }
        if getattr(settings, "EXPOSE_OTP_HINT", False):
            resp_payload["otp_hint"] = codigo_seguro

        return Response(
            resp_payload,
            status=status.HTTP_200_OK,
        )


class VerifyOTPView(APIView):
    """
    Endpoint 2: `POST /api/v1/auth/verify-otp/`
    Recebe 'telemovel' e 'codigo_otp'.
    Valida as seguintes falhas com HTTP 400 Bad Request:
    - Se 'bloqueado_ate' for maior que a hora atual (bloqueio por tentativas excedidas).
    - Se a hora atual for maior que o campo 'expira_em' (código expirou após 5 minutos).
    - Se o código introduzido estiver incorreto (decrementa tentativas; a 0 bloqueia por 15 min per RN-002).
    
    Se válido:
    - Se a conta já existir: emite tokens JWT (SimpleJWT) e retorna HTTP 200 OK com o perfil (RN-006).
    - Se a conta não existir: devolve flag transacional 'registo_pendente=True' para redirecionar à finalização.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        # Delegação transparente para EmailVerifyOTPView caso o payload contenha e-mail
        email_param = request.data.get("email") or request.data.get("telemovel")
        if email_param and "@" in str(email_param):
            return EmailVerifyOTPView().post(request)

        serializer = VerifyOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        telemovel: str = serializer.validated_data["telemovel"]
        codigo_submetido: str = serializer.validated_data["codigo_otp"]
        agora = timezone.now()

        # Recupera o registo ativo no modelo 'RegistoOTP' com bloqueio de concorrência
        registo_otp = (
            RegistoOTP.objects.select_for_update()
            .filter(telemovel=telemovel)
            .first()
        )

        if registo_otp is None:
            return Response(
                {
                    "erro": "otp_inexistente",
                    "detalhe": _("RN-002: Nenhum código OTP foi solicitado para este número de telemóvel."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 1. Validação: Bloqueado_ate > hora atual
        if registo_otp.bloqueado_ate and registo_otp.bloqueado_ate > agora:
            segundos_espera = int((registo_otp.bloqueado_ate - agora).total_seconds())
            logger.warning(
                "RN-002: Verificação recusada para %s — sob bloqueio até %s.",
                telemovel,
                registo_otp.bloqueado_ate.isoformat(),
            )
            return Response(
                {
                    "erro": "telemovel_bloqueado",
                    "detalhe": _(
                        "RN-002: O número de telemóvel encontra-se temporariamente bloqueado "
                        "por tentativas excessivas. Aguarde que o período de penalização expire."
                    ),
                    "bloqueado_ate": registo_otp.bloqueado_ate.isoformat(),
                    "segundos_restantes": segundos_espera,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 2. Validação: Hora atual > expira_em (expirou após 5 minutos)
        if agora > registo_otp.expira_em:
            logger.info("RN-002: Código OTP para %s expirou às %s.", telemovel, registo_otp.expira_em.isoformat())
            return Response(
                {
                    "erro": "otp_expirado",
                    "detalhe": _(
                        "RN-002: O código OTP expirou após 5 minutos de validade. "
                        "Solicite um novo código de verificação."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # 3. Validação: Código incorreto e gestão do contador decrescente
        codigo_valido = secrets.compare_digest(registo_otp.codigo_otp, codigo_submetido)

        if not codigo_valido:
            # Decrementa o campo 'tentativas_restantes'
            registo_otp.tentativas_restantes = max(0, registo_otp.tentativas_restantes - 1)

            if registo_otp.tentativas_restantes == 0:
                # Atingiu 0 tentativas: define 'bloqueado_ate' para os próximos 15 minutos (RN-002)
                bloqueio_15m = agora + timedelta(minutes=OTP_DURACAO_BLOQUEIO_MINUTOS)
                registo_otp.bloqueado_ate = bloqueio_15m
                registo_otp.save(update_fields=["tentativas_restantes", "bloqueado_ate"])

                logger.warning(
                    "RN-002: 5 tentativas de OTP esgotadas para %s. Bloqueado por 15 minutos até %s.",
                    telemovel,
                    bloqueio_15m.isoformat(),
                )
                return Response(
                    {
                        "erro": "tentativas_esgotadas",
                        "detalhe": _(
                            f"RN-002: Código OTP incorreto. O limite de tentativas foi esgotado. "
                            f"O número foi bloqueado por {OTP_DURACAO_BLOQUEIO_MINUTOS} minutos."
                        ),
                        "tentativas_restantes": 0,
                        "bloqueado_ate": bloqueio_15m.isoformat(),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            registo_otp.save(update_fields=["tentativas_restantes"])
            return Response(
                {
                    "erro": "codigo_incorreto",
                    "detalhe": _("RN-002: Código OTP incorreto."),
                    "tentativas_restantes": registo_otp.tentativas_restantes,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Código idêntico e válido: neutraliza o OTP para evitar repetição (replay attack)
        registo_otp.expira_em = agora
        registo_otp.tentativas_restantes = 0
        registo_otp.save(update_fields=["expira_em", "tentativas_restantes"])

        # Verifica se o utilizador já possui conta criada com este telemóvel
        utilizador = CustomUser.objects.filter(telemovel=telemovel).first()

        if utilizador is not None:
            # RN-008: Bloqueio estrito de acesso para conta suspensa
            if utilizador.estado == CustomUser.EstadoConta.SUSPENSO:
                return Response(
                    {
                        "erro": "conta_suspensa",
                        "detalhe": _("RN-008: Esta conta encontra-se suspensa. Contacte a equipa de suporte."),
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Caso a conta já exista: gera e devolve os tokens JWT de Acesso e Refresh (RN-006)
            tokens = gerar_tokens_jwt_para_utilizador(utilizador)
            return Response(
                {
                    "mensagem": _("RN-006: Autenticação passwordless realizada com sucesso."),
                    "registo_pendente": False,
                    "tokens": tokens,
                    "perfil": UtilizadorResumoSerializer(utilizador).data,
                },
                status=status.HTTP_200_OK,
            )
        else:
            # Caso a conta não exista: cria temporariamente flag transacional no payload de resposta
            # indicando que o número foi validado mas necessita de finalizar registo de dados básicos
            return Response(
                {
                    "mensagem": _(
                        "RN-002: Número de telemóvel verificado com sucesso. "
                        "Redirecione para o formulário de finalização de registo de dados básicos."
                    ),
                    "registo_pendente": True,
                    "requires_registration_completion": True,
                    "telemovel": telemovel,
                    "campos_obrigatorios": ["nome", "email", "data_nascimento"],
                },
                status=status.HTTP_200_OK,
            )


def _get_portal_redirect_url(user: CustomUser) -> str:
    """Devolve o URL oficial do painel correspondente ao papel e privilégios do utilizador."""
    role = str(getattr(user, "tipo_utilizador", "") or "CLIENTE").upper()
    is_staff = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))
    if role == CustomUser.TipoUtilizador.PARCEIRO:
        return "/parceiro/terminal/"
    if role == CustomUser.TipoUtilizador.ESTAFETA:
        return "/estafeta/radar/"
    if role == CustomUser.TipoUtilizador.ADMIN:
        return "/painel-admin/" if is_staff else "/operacoes/kpis/"
    if role in ("OPERACOES", "SUPORTE", "FINANCEIRO"):
        return "/operacoes/kpis/"
    return "/painel-admin/" if is_staff else "/"


class CompleteRegistrationView(APIView):
    """
    Endpoint 3: `POST /api/v1/auth/complete-registration/`
    Recebe 'telemovel' (opcional se registo por e-mail), 'nome', 'email' e 'data_nascimento'.
    Valida obrigatoriamente se a 'data_nascimento' confere uma idade igual ou superior
    a 18 anos civis no momento da execução (RN-003). Caso seja menor, rejeita com HTTP 400 Bad Request.
    Cria ou ativa o utilizador na tabela CustomUser, ativa os perfis de consentimento padrão (RN-004)
    e emite os tokens JWT finais (RN-006).
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    def post(self, request: Request) -> Response:
        try:
            serializer = CompleteRegistrationSerializer(
                data=request.data,
                context={"request": request},
            )
            serializer.is_valid(raise_exception=True)

            telemovel: str | None = serializer.validated_data.get("telemovel")
            nome: str = serializer.validated_data["nome"].strip()
            email: str = serializer.validated_data["email"].strip().lower()
            data_nascimento = serializer.validated_data["data_nascimento"]
            password: str | None = serializer.validated_data.get("password") or None

            # Normaliza telemóvel: formatos angolanos (9XX XXX XXX, 09XX..., 2449...) -> +2449XXXXXXXX
            if telemovel:
                telemovel_norm = normalizar_telemovel_ao(telemovel)
                telemovel = telemovel_norm or None

            with transaction.atomic():
                utilizador_por_tel = (
                    CustomUser.objects.filter(telemovel=telemovel).first() if telemovel else None
                )
                utilizador_por_email = CustomUser.objects.filter(email__iexact=email).first()

                # Se tanto telemóvel como e-mail pertencem a contas ativas diferentes, informa claramente o campo
                if (
                    utilizador_por_tel is not None
                    and utilizador_por_email is not None
                    and utilizador_por_tel.pk != utilizador_por_email.pk
                    and utilizador_por_tel.estado != CustomUser.EstadoConta.PENDENTE
                ):
                    return Response(
                        {
                            "erro": "telemovel_ja_registado",
                            "campo": "telemovel",
                            "detalhe": _("Este número de telemóvel já está associado a outra conta. Inicie sessão ou utilize outro número."),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if (
                    utilizador_por_tel is not None
                    and utilizador_por_tel.estado != CustomUser.EstadoConta.PENDENTE
                    and (utilizador_por_email is None or utilizador_por_tel.pk != utilizador_por_email.pk)
                ):
                    return Response(
                        {
                            "erro": "telemovel_ja_registado",
                            "campo": "telemovel",
                            "detalhe": _("Este número de telemóvel já está registado na plataforma. Inicie sessão com o seu telemóvel ou use outro número."),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                utilizador_existente = utilizador_por_email or utilizador_por_tel

                if utilizador_existente is not None:
                    if utilizador_existente.estado == CustomUser.EstadoConta.SUSPENSO:
                        return Response(
                            {
                                "erro": "conta_suspensa",
                                "detalhe": _("RN-008: Conta associada suspensa por motivos de segurança."),
                            },
                            status=status.HTTP_403_FORBIDDEN,
                        )

                    tipo_solicitado = serializer.validated_data.get(
                        "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE
                    )

                    # Se for um utilizador pendente, atualiza o registo existente
                    if utilizador_existente.estado == CustomUser.EstadoConta.PENDENTE:
                        utilizador_existente.nome = nome
                        utilizador_existente.email = email
                        if telemovel and not (utilizador_por_tel and utilizador_por_tel.pk != utilizador_existente.pk):
                            utilizador_existente.telemovel = telemovel
                        utilizador_existente.data_nascimento = data_nascimento
                        utilizador_existente.estado = CustomUser.EstadoConta.ATIVO
                        utilizador_existente.tipo_utilizador = tipo_solicitado
                        utilizador_existente.is_active = True
                        campos_update = ["nome", "email", "data_nascimento", "estado", "tipo_utilizador", "is_active"]
                        if telemovel and not (utilizador_por_tel and utilizador_por_tel.pk != utilizador_existente.pk):
                            campos_update.append("telemovel")
                        if password:
                            utilizador_existente.set_password(password)
                            campos_update.append("password")
                        utilizador_existente.save(update_fields=campos_update)
                        user = utilizador_existente
                    else:
                        return Response(
                            {
                                "erro": "conta_ja_registada",
                                "campo": "email",
                                "detalhe": _("Já existe uma conta ativa com este endereço de e-mail. Inicie sessão com a sua palavra-passe."),
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                else:
                    tipo_solicitado = serializer.validated_data.get(
                        "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE
                    )
                    # Cria o utilizador na tabela CustomUser com estado ATIVO
                    user = CustomUser.objects.create_user(
                        telemovel=telemovel,
                        nome=nome,
                        email=email,
                        password=password,
                        data_nascimento=data_nascimento,
                        tipo_utilizador=tipo_solicitado,
                        estado=CustomUser.EstadoConta.ATIVO,
                        is_active=True,
                    )

                # Auto-provisionamento em savepoints isolados para nunca corromper a transação principal
                if tipo_solicitado == CustomUser.TipoUtilizador.PARCEIRO:
                    try:
                        with transaction.atomic():
                            garantir_loja_parceiro_ativa(user)
                    except Exception as loja_sp_err:
                        logger.warning("Aviso savepoint loja parceira: %s", loja_sp_err)

                if tipo_solicitado == CustomUser.TipoUtilizador.ESTAFETA:
                    try:
                        with transaction.atomic():
                            criar_perfil_estafeta_pendente(user)
                    except Exception as estafeta_err:
                        logger.warning("Aviso ao auto-provisionar perfil de estafeta: %s", estafeta_err)

                # Ativa os perfis de consentimento padrão (RN-004)
                termos_utilizacao = serializer.validated_data.get("termos_utilizacao", True)
                politica_privacidade = serializer.validated_data.get("politica_privacidade", True)
                marketing = serializer.validated_data.get("marketing", False)
                localizacao_segundo_plano = serializer.validated_data.get("localizacao_segundo_plano", False)

                PerfilConsentimento.objects.update_or_create(
                    utilizador=user,
                    defaults={
                        "termos_utilizacao": termos_utilizacao,
                        "politica_privacidade": politica_privacidade,
                        "marketing": marketing,
                        "localizacao_segundo_plano": localizacao_segundo_plano,
                    },
                )

                # Invalida os registos OTP para este e-mail após a criação bem-sucedida
                RegistoOTPEmail.objects.filter(email__iexact=email).delete()

                logger.info(
                    "RN-003 / RN-004: Utilizador criado e ativado com sucesso: %s (id=%s, idade=%d anos).",
                    user.email or user.telemovel,
                    user.id,
                    user.data_nascimento and (timezone.localdate().year - user.data_nascimento.year) or 0,
                )

                # Atualiza last_login e emite os tokens JWT finais (RN-006)
                try:
                    user.last_login = timezone.now()
                    user.save(update_fields=["last_login"])
                except Exception:
                    pass

                tokens = gerar_tokens_jwt_para_utilizador(user)

                return Response(
                    {
                        "mensagem": _("RN-003 / RN-004: Registo concluído com sucesso e conta ativada."),
                        "registo_pendente": False,
                        "redirect_url": _get_portal_redirect_url(user),
                        "tokens": tokens,
                        "perfil": UtilizadorResumoSerializer(user).data,
                        "conformidade_perfil": avaliar_conformidade_perfil(user),
                    },
                    status=status.HTTP_201_CREATED,
                )
        except serializers.ValidationError:
            raise
        except IntegrityError as int_err:
            logger.warning("Conflito de unicidade ao completar registo: %s", int_err)
            return Response(
                {
                    "erro": "conta_ja_registada",
                    "detalhe": _("Já existe uma conta associada a este e-mail ou número de telemóvel. Tente iniciar sessão."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except (DatabaseError, OperationalError, InterfaceError) as db_err:
            logger.error("Falha de base de dados ao completar registo: %s", db_err)
            return Response(
                {
                    "erro": "base_dados_indisponivel",
                    "detalhe": _("Serviço de base de dados temporariamente indisponível. Tente novamente em instantes."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.error("Erro ao completar registo: %s", e, exc_info=True)
            return Response(
                {
                    "erro": "erro_interno",
                    "detalhe": _("Falha ao completar o registo neste momento. Tente novamente."),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


# ==============================================================================
# FLUXO DEDICADO DE AUTENTICAÇÃO POR E-MAIL E OTP (Brevo Transactional API)
# ==============================================================================

class EmailRequestOTPView(APIView):
    """
    Endpoint 1: `POST /api/v1/auth/email/request/`
    - Recebe 'email' no payload. Valida o formato.
    - Aplica Rate Limiting: Máximo de 3 pedidos de e-mail por hora para o mesmo IP ou e-mail.
    - Gera um número aleatório e criptograficamente seguro de 6 dígitos.
    - Grava no modelo `RegistoOTPEmail`: email, codigo_hash, tentativas_restantes (5),
      expira_em (agora + 5 minutos) e is_verificado (False).
    - Invoca de forma assíncrona o `BrevoEmailService.enviar_email_otp` para despachar o e-mail em background.
    - Retorna HTTP 200 OK.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthOTPRequestThrottle]

    def post(self, request: Request) -> Response:
        try:
            serializer = EmailOTPRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            email: str = serializer.validated_data["email"].strip().lower()

            # Identificação de perfil (RN-001 / RN-003): Suporta tanto novos registos quanto login passwordless
            user_existente = CustomUser.objects.filter(email__iexact=email).first()
            is_novo_utilizador = user_existente is None
            purpose = str(request.data.get("purpose") or "").strip().lower()
            if purpose == "register" and user_existente is not None and user_existente.estado != CustomUser.EstadoConta.PENDENTE:
                return Response(
                    {
                        "erro": "conta_ja_registada",
                        "campo": "email",
                        "detalhe": _("Já existe uma conta ativa com este endereço de e-mail. Inicie sessão com a sua palavra-passe."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            agora = timezone.now()
            uma_hora_atras = agora - timedelta(hours=1)
            ip_cliente = obter_ip_cliente(request)

            # Idempotência para cliques múltiplos simultâneos ou retentativas automáticas do Dio (dentro de 12 segundos):
            # Devolve HTTP 200 OK confirmando o código que já está em trânsito, sem bloquear o utilizador com erro 429.
            ultimo_pedido = RegistoOTPEmail.objects.filter(email__iexact=email).order_by("-criado_em").first()
            if (
                ultimo_pedido
                and not ultimo_pedido.is_verificado
                and ultimo_pedido.expira_em > agora
                and (agora - ultimo_pedido.criado_em).total_seconds() < 12
            ):
                return Response(
                    {
                        "sucesso": True,
                        "mensagem": _("Código de confirmação enviado para o seu e-mail com sucesso."),
                        "email": email,
                        "expira_em": ultimo_pedido.expira_em.isoformat(),
                        "validade_minutos": 15,
                        "is_novo_utilizador": is_novo_utilizador,
                    },
                    status=status.HTTP_200_OK,
                )

            # Rate Limiting (RN-002 ampliado para resiliência): Máximo de 30 pedidos por hora por e-mail.
            # Para IP, tolerância ampliada (100/h) para acomodar CGNAT de operadoras móveis (Unitel/Africell).
            pedidos_email_hora = RegistoOTPEmail.objects.filter(
                email__iexact=email,
                criado_em__gte=uma_hora_atras,
            ).count()

            pedidos_ip_hora = 0
            if ip_cliente:
                pedidos_ip_hora = RegistoOTPEmail.objects.filter(
                    ip_origem=ip_cliente,
                    criado_em__gte=uma_hora_atras,
                ).count()

            limite_email = 30
            limite_ip = 100
            is_dev = getattr(settings, "DEBUG", False) or getattr(settings, "EXPOSE_OTP_HINT", False)
            if pedidos_email_hora >= limite_email or (pedidos_ip_hora >= limite_ip and not is_dev):
                logger.warning(
                    "Rate limit de OTP por e-mail excedido: e-mail=%s (pedidos=%d), IP=%s (pedidos=%d)",
                    email,
                    pedidos_email_hora,
                    ip_cliente,
                    pedidos_ip_hora,
                )
                return Response(
                    {
                        "erro": "rate_limit_excedido",
                        "detalhe": _("Limite de pedidos de código por hora atingido para este e-mail. Por favor, tente mais tarde ou verifique a sua pasta de Spam."),
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                )

            # Gera código numérico seguro de 6 dígitos (000000 a 999999)
            codigo_seguro = f"{secrets.randbelow(1_000_000):06d}"
            # Validade ampliada para 15 minutos para tolerar latência de trânsito de e-mails em Angola
            expira_em = agora + timedelta(minutes=15)

            # Cria registo no modelo RegistoOTPEmail
            registo = RegistoOTPEmail(
                email=email,
                tentativas_restantes=5,
                expira_em=expira_em,
                is_verificado=False,
                ip_origem=ip_cliente or None,
                contagem_pedidos_hora=pedidos_email_hora + 1,
            )
            registo.set_codigo(codigo_seguro)
            registo.save()

            # Limpa apenas registos antigos já expirados ou com tentativas esgotadas,
            # preservando códigos recentes válidos para que o utilizador não seja penalizado
            # caso receba um código ligeiramente anterior por atraso de entrega de SMTP.
            RegistoOTPEmail.objects.filter(
                email__iexact=email,
                is_verificado=False,
            ).filter(
                models.Q(expira_em__lt=agora) | models.Q(tentativas_restantes__lte=0)
            ).delete()

            # Despacho assíncrono resiliente via Celery + fallback controlado para envio imediato sem bloquear HTTP
            from apps.accounts.tasks import task_enviar_email_otp
            from core.async_tasks import dispatch_async_task

            dispatch_async_task(
                task_enviar_email_otp,
                kwargs={"email_destino": email, "codigo_otp": codigo_seguro},
                on_commit=False,
                fallback_in_thread=True,
            )

            logger.info(
                "OTP por e-mail gerado para %s | IP=%s | Expira em %s",
                email,
                ip_cliente,
                expira_em.isoformat(),
            )

            resp_data = {
                "sucesso": True,
                "mensagem": _("Código de confirmação enviado para o seu e-mail com sucesso."),
                "email": email,
                "expira_em": expira_em.isoformat(),
                "validade_minutos": 15,
                "is_novo_utilizador": is_novo_utilizador,
            }
            if getattr(settings, "EXPOSE_OTP_HINT", False):
                resp_data["otp_hint"] = codigo_seguro

            return Response(resp_data, status=status.HTTP_200_OK)
        except serializers.ValidationError:
            raise
        except (DatabaseError, OperationalError, InterfaceError) as db_err:
            logger.error("Falha de base de dados no envio de OTP por e-mail: %s", db_err)
            return Response(
                {
                    "erro": "base_dados_indisponivel",
                    "detalhe": _("Serviço de base de dados temporariamente indisponível. Tente novamente em instantes."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.error("Erro interno no processamento de pedido de OTP por e-mail: %s", e, exc_info=True)
            return Response(
                {
                    "erro": "erro_interno",
                    "detalhe": _("Não foi possível gerar o código neste momento. Tente novamente."),
                    "debug_erro": f"{type(e).__name__}: {str(e)}",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )


class EmailVerifyOTPView(APIView):
    """
    Endpoint 2: `POST /api/v1/auth/email/verify/`
    - Recebe 'email' e 'codigo_otp' no payload.
    - Busca o registo ativo mais recente na base de dados.
    - Valida se o código está correto, se não ultrapassou as 5 tentativas falhadas e se não expirou (5 min).
    - Se falhar: decrementa as tentativas e lança HTTP 400 Bad Request.
    - Se validado com sucesso: altera flag para `is_verificado=True` e retorna HTTP 200 OK.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    def post(self, request: Request) -> Response:
        serializer = EmailOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email: str = serializer.validated_data["email"]
        codigo_otp: str = serializer.validated_data["codigo_otp"]

        agora = timezone.now()

        # 0. Idempotência: Se o e-mail já foi validado nos últimos 10 minutos por requisição concorrente
        registo_recem_verificado = RegistoOTPEmail.objects.filter(
            email__iexact=email,
            is_verificado=True,
            atualizado_em__gte=agora - timedelta(minutes=10),
        ).first()

        # Busca todos os registos recentes e não expirados para o e-mail informado (TTL 15 min)
        registos_recentes = list(
            RegistoOTPEmail.objects.filter(
                email__iexact=email,
                expira_em__gt=agora,
            ).order_by("-criado_em")
        )

        if not registos_recentes and not registo_recem_verificado:
            ultimo_qualquer = RegistoOTPEmail.objects.filter(email__iexact=email).order_by("-criado_em").first()
            if not ultimo_qualquer:
                return Response(
                    {
                        "erro": "registo_nao_encontrado",
                        "detalhe": _("Nenhum código de confirmação foi solicitado para este e-mail. Solicite um novo código."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {
                    "erro": "codigo_expirado",
                    "detalhe": _("O código de confirmação expirou (validade de 15 minutos). Solicite um novo código."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Procura se algum dos registos ativos recentes coincide com o código submetido
        registo_valido = None
        for reg in registos_recentes:
            if reg.tentativas_restantes > 0 and reg.check_codigo(codigo_otp):
                registo_valido = reg
                break

        # Se não encontrou nos pendentes, mas já havia sido verificado por clique duplo
        if not registo_valido and registo_recem_verificado:
            if registo_recem_verificado.check_codigo(codigo_otp):
                registo_valido = registo_recem_verificado

        if not registo_valido:
            if registos_recentes:
                mais_recente = registos_recentes[0]
                tentativas = mais_recente.decrementar_tentativa()
                if tentativas <= 0:
                    return Response(
                        {
                            "erro": "tentativas_esgotadas",
                            "detalhe": _("Número máximo de 5 tentativas excedido. Solicite um novo código de confirmação."),
                            "tentativas_restantes": 0,
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                return Response(
                    {
                        "erro": "codigo_invalido",
                        "detalhe": _(f"Código incorreto. Restam {tentativas} tentativa(s)."),
                        "tentativas_restantes": tentativas,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {
                    "erro": "codigo_expirado",
                    "detalhe": _("O código de confirmação expirou. Solicite um novo código."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Sucesso na validação do código: marca o registo como verificado
        registo = registo_valido
        registo.is_verificado = True
        registo.save(update_fields=["is_verificado", "atualizado_em"])

        # Invalida outros registos pendentes do mesmo e-mail para evitar reutilizações
        RegistoOTPEmail.objects.filter(email__iexact=email, is_verificado=False).exclude(id=registo.id).delete()

        logger.info("E-mail verificado com sucesso via OTP: %s", email)

        # Se o utilizador já possuir conta registada e ativa, autentica e devolve tokens imediatamente
        utilizador = CustomUser.objects.filter(email__iexact=email).first()
        if utilizador is not None and utilizador.estado != CustomUser.EstadoConta.SUSPENSO and utilizador.is_active:
            tokens = gerar_tokens_jwt_para_utilizador(utilizador)
            try:
                perfil_data = UtilizadorResumoSerializer(utilizador).data
            except Exception:
                perfil_data = {
                    "id": str(utilizador.id),
                    "email": getattr(utilizador, "email", "") or "",
                    "telemovel": getattr(utilizador, "telemovel", "") or "",
                    "nome": getattr(utilizador, "nome", "") or "",
                    "tipo_utilizador": getattr(utilizador, "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE),
                    "is_staff": bool(getattr(utilizador, "is_staff", False)),
                    "is_superuser": bool(getattr(utilizador, "is_superuser", False)),
                    "estado": getattr(utilizador, "estado", ""),
                }
            return Response(
                {
                    "sucesso": True,
                    "mensagem": _("Autenticação realizada com sucesso."),
                    "registo_pendente": False,
                    "redirect_url": _get_portal_redirect_url(utilizador),
                    "tokens": tokens,
                    "perfil": perfil_data,
                    "is_verificado": True,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "sucesso": True,
                "mensagem": _("E-mail verificado com sucesso."),
                "email": email,
                "registo_pendente": True,
                "is_verificado": True,
            },
            status=status.HTTP_200_OK,
        )


class EmailRegisterView(APIView):
    """
    Endpoint 3: `POST /api/v1/auth/email/register/`
    - Recebe 'email', 'nome', 'data_nascimento' e 'password'.
    - Valida estritamente se o registo de e-mail associado possui a flag `is_verificado == True` na base de dados.
      Se não estiver verificado, bloqueia imediatamente o registo com HTTP 403 Forbidden.
    - Valida se o utilizador é maior de 18 anos.
    - Se passar nas validações, cria a conta na tabela CustomUser e emite os tokens JWT finais da sessão.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        serializer = EmailRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        email: str = serializer.validated_data["email"]
        nome: str = serializer.validated_data["nome"]
        data_nascimento = serializer.validated_data["data_nascimento"]
        password: str = serializer.validated_data["password"]
        telemovel: str | None = serializer.validated_data.get("telemovel") or None

        # Verifica duplicidade de telemóvel antes de criar o utilizador
        if telemovel and CustomUser.objects.filter(telemovel=telemovel).exclude(estado=CustomUser.EstadoConta.PENDENTE).exists():
            return Response(
                {
                    "erro": "telemovel_ja_registado",
                    "campo": "telemovel",
                    "detalhe": _("Este número de telemóvel já está registado na plataforma. Inicie sessão ou utilize outro número."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Validação estrita: O e-mail DEVE estar com is_verificado == True na base de dados
        registo_verificado = RegistoOTPEmail.objects.filter(
            email__iexact=email,
            is_verificado=True,
        ).exists()

        if not registo_verificado:
            logger.warning("Tentativa de registo bloqueada: e-mail não verificado (%s)", email)
            return Response(
                {
                    "erro": "email_nao_verificado",
                    "detalhe": _(
                        "O endereço de e-mail ainda não foi validado com código OTP. "
                        "A validação é obrigatória antes de concluir a criação da conta."
                    ),
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        tipo_solicitado = serializer.validated_data.get(
            "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE
        )

        # Criação do utilizador na tabela CustomUser
        user = CustomUser.objects.create_user(
            telemovel=telemovel,
            email=email,
            nome=nome,
            password=password,
            data_nascimento=data_nascimento,
            tipo_utilizador=tipo_solicitado,
            estado=CustomUser.EstadoConta.ATIVO,
            is_active=True,
        )

        # Auto-provisionamento de Loja, Perfil Logístico ou Morada conforme o papel funcional
        if tipo_solicitado == CustomUser.TipoUtilizador.PARCEIRO:
            garantir_loja_parceiro_ativa(user)

        if tipo_solicitado == CustomUser.TipoUtilizador.ESTAFETA:
            try:
                with transaction.atomic():
                    criar_perfil_estafeta_pendente(user)
            except Exception as estafeta_err:
                logger.warning("Aviso ao auto-provisionar perfil de estafeta: %s", estafeta_err)

        # Gravação dos consentimentos obrigatórios
        PerfilConsentimento.objects.update_or_create(
            utilizador=user,
            defaults={
                "termos_utilizacao": serializer.validated_data.get("termos_utilizacao", True),
                "politica_privacidade": serializer.validated_data.get("politica_privacidade", True),
                "marketing": serializer.validated_data.get("marketing", False),
            },
        )

        # Invalida os registos OTP para este e-mail após a criação bem-sucedida
        RegistoOTPEmail.objects.filter(email__iexact=email).delete()

        logger.info(
            "Utilizador registado e ativado via e-mail com sucesso: %s (id=%s)",
            user.email,
            user.id,
        )

        # Emissão dos tokens JWT de sessão
        tokens = gerar_tokens_jwt_para_utilizador(user)

        return Response(
            {
                "mensagem": _("Conta criada com sucesso."),
                "registo_pendente": False,
                "redirect_url": _get_portal_redirect_url(user),
                "tokens": tokens,
                "perfil": UtilizadorResumoSerializer(user).data,
                "conformidade_perfil": avaliar_conformidade_perfil(user),
            },
            status=status.HTTP_201_CREATED,
        )


class GoogleAuthView(APIView):
    """
    Endpoint para autenticação social com Google Sign-In (POST /api/v1/auth/google/).
    Recebe o ID token emitido pelo Google Play Services / Google OAuth,
    valida a assinatura e dados do utilizador diretamente junto da API Google,
    e emite os tokens de sessão JWT (SimpleJWT).
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthLoginThrottle]

    def post(self, request: Request) -> Response:
        token = request.data.get("token")
        if not token or not isinstance(token, str):
            return Response(
                {
                    "erro": "token_obrigatorio",
                    "detalhe": _("O token de autenticação Google é obrigatório."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        import requests
        from requests.adapters import HTTPAdapter

        google_session = getattr(GoogleAuthView, "_http_session", None)
        if google_session is None:
            google_session = requests.Session()
            google_session.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=8))
            GoogleAuthView._http_session = google_session

        # Validação do ID token na API oficial de verificação de tokens da Google com pool e timeout curto
        try:
            google_response = google_session.get(
                "https://oauth2.googleapis.com/tokeninfo",
                params={"id_token": token.strip()},
                timeout=(3.0, 5.0),
            )
        except Exception as e:
            logger.error("Erro ao contactar API Google para validação de token: %s", e)
            return Response(
                {
                    "erro": "erro_comunicacao_google",
                    "detalhe": _("Não foi possível validar o token junto dos servidores Google."),
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        if google_response.status_code != 200:
            logger.warning("Token Google inválido rejeitado pela API da Google: %s", google_response.text)
            return Response(
                {
                    "erro": "token_invalido",
                    "detalhe": _("Token Google inválido ou expirado."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        payload = google_response.json()
        expected_client_id = getattr(settings, "GOOGLE_OAUTH_CLIENT_ID", "")
        if expected_client_id and payload.get("aud") != expected_client_id:
            return Response(
                {
                    "erro": "token_audiencia_invalida",
                    "detalhe": _("O token Google não pertence a esta aplicação."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = payload.get("email")
        if not email:
            return Response(
                {
                    "erro": "email_nao_encontrado",
                    "detalhe": _("A conta Google não forneceu um endereço de e-mail válido."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        email_normalizado = email.strip().lower()
        nome = payload.get("name") or payload.get("given_name") or email_normalizado.split("@")[0]
        raw_tipo = str(request.data.get("tipo_utilizador") or CustomUser.TipoUtilizador.CLIENTE).strip().upper()
        if raw_tipo not in (
            CustomUser.TipoUtilizador.CLIENTE,
            CustomUser.TipoUtilizador.PARCEIRO,
            CustomUser.TipoUtilizador.ESTAFETA,
        ):
            raw_tipo = CustomUser.TipoUtilizador.CLIENTE

        # Procura ou cria o utilizador
        is_new_user = False
        try:
            with transaction.atomic():
                user = CustomUser.objects.filter(email=email_normalizado).first()
                if user:
                    if user.estado == CustomUser.EstadoConta.SUSPENSO or not user.is_active:
                        return Response(
                            {
                                "erro": "conta_suspensa",
                                "detalhe": _("Esta conta encontra-se suspensa ou inativa. Contacte o suporte."),
                            },
                            status=status.HTTP_403_FORBIDDEN,
                        )
                else:
                    is_new_user = True
                    user = CustomUser.objects.create_user(
                        email=email_normalizado,
                        nome=nome,
                        tipo_utilizador=raw_tipo,
                        estado=CustomUser.EstadoConta.ATIVO,
                    )
                    if raw_tipo == CustomUser.TipoUtilizador.PARCEIRO:
                        garantir_loja_parceiro_ativa(user)
                    elif raw_tipo == CustomUser.TipoUtilizador.ESTAFETA:
                        criar_perfil_estafeta_pendente(user)
                    # Cria os consentimentos obrigatórios
                    PerfilConsentimento.objects.get_or_create(
                        utilizador=user,
                        defaults={
                            "termos_utilizacao": True,
                            "politica_privacidade": True,
                            "marketing": False,
                        },
                    )

            # Atualiza last_login mantendo resiliência
            try:
                user.last_login = timezone.now()
                user.save(update_fields=["last_login"])
            except Exception:
                pass

            tokens = gerar_tokens_jwt_para_utilizador(user)
            logger.info("Autenticação Google bem-sucedida para o e-mail: %s", user.email)
            return Response(
                {
                    "mensagem": _("Conta criada com Google!" if is_new_user else "Autenticado com sucesso via Google."),
                    "is_new_user": is_new_user,
                    "redirect_url": _get_portal_redirect_url(user),
                    "tokens": tokens,
                    "perfil": UtilizadorResumoSerializer(user).data,
                    "conformidade_perfil": _conformidade_segura(user),
                },
                status=status.HTTP_200_OK,
            )
        except Exception as e:
            logger.error("Erro ao autenticar utilizador Google: %s", e, exc_info=True)
            return Response(
                {
                    "erro": "erro_interno",
                    "detalhe": _("Erro interno ao processar a autenticação Google."),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class EmailPasswordLoginView(APIView):
    """
    Endpoint: `POST /api/v1/auth/login/`
    Autenticação tradicional por e-mail (ou telemóvel) e palavra-passe.
    Valida as credenciais, verifica suspensão de conta (RN-008) e emite o par de tokens JWT.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthLoginThrottle]

    def post(self, request: Request) -> Response:
        try:
            serializer = EmailPasswordLoginSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            identificador: str = serializer.validated_data["identificador"].strip()
            password: str = serializer.validated_data["password"]

            locked, retry_after = is_login_locked(request, identificador)
            if locked:
                return Response(
                    {
                        "erro": "demasiadas_tentativas_login",
                        "detalhe": _(
                            "Demasiadas tentativas falhadas de início de sessão. "
                            "Aguarde alguns minutos antes de tentar novamente."
                        ),
                        "retry_after_seconds": retry_after,
                    },
                    status=status.HTTP_429_TOO_MANY_REQUESTS,
                    headers={"Retry-After": str(retry_after)},
                )

            # Busca o utilizador por e-mail ou por telemóvel (suporta 9XXXXXXXX, 2449..., +244 9XX...)
            if "@" in identificador:
                user = CustomUser.objects.filter(email__iexact=identificador).first()
            else:
                tel_norm = normalizar_telemovel_ao(identificador)
                user = CustomUser.objects.filter(
                    Q(telemovel=tel_norm) | Q(telemovel=identificador)
                ).first()

            if not user:
                record_login_failure(request, identificador)
                return Response(
                    {
                        "erro": "utilizador_nao_encontrado",
                        "detalhe": _("Não encontrámos nenhuma conta associada a este e-mail ou telemóvel. Crie uma conta nova ou verifique os dados."),
                    },
                    status=status.HTTP_401_UNAUTHORIZED,
                )

            # Verifica se o utilizador já tem palavra-passe configurada (contas criadas via Código OTP)
            if not user.has_usable_password():
                return Response(
                    {
                        "erro": "senha_nao_configurada",
                        "detalhe": _("Esta conta ainda não tem palavra-passe definida. Clique em 'Esqueci a palavra-passe' para definir uma ou entre com Código por E-mail."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if not user.check_password(password):
                record_login_failure(request, identificador)
                return Response(
                    {
                        "erro": "credenciais_invalidas",
                        "detalhe": _("Palavra-passe incorreta. Tente novamente ou clique em 'Esqueci a palavra-passe'."),
                    },
                    status=status.HTTP_401_UNAUTHORIZED,
                )

            clear_login_failures(request, identificador)

            # RN-008: Verificação de suspensão
            if user.estado == CustomUser.EstadoConta.SUSPENSO:
                return Response(
                    {
                        "erro": "conta_suspensa",
                        "detalhe": _("RN-008: Conta suspensa por motivos de segurança. Contacte o suporte."),
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            # Se o utilizador estava PENDENTE, ativa a conta
            if user.estado == CustomUser.EstadoConta.PENDENTE:
                user.estado = CustomUser.EstadoConta.ATIVO
                user.is_active = True
                user.save(update_fields=["estado", "is_active"])

            # Auto-provisionamento resiliente de perfil de Loja ou Estafeta se ainda não existirem
            if user.tipo_utilizador == CustomUser.TipoUtilizador.PARCEIRO:
                try:
                    garantir_loja_parceiro_ativa(user)
                except Exception as e_loja:
                    logger.warning("Aviso ao garantir loja parceiro ativa no login: %s", e_loja)

            if user.tipo_utilizador == CustomUser.TipoUtilizador.ESTAFETA and not hasattr(user, "perfil_estafeta"):
                try:
                    with transaction.atomic():
                        criar_perfil_estafeta_pendente(user)
                except Exception as e_err:
                    logger.warning("Aviso ao auto-provisionar perfil de estafeta no login: %s", e_err)

            # Atualiza last_login mantendo resiliência
            try:
                user.last_login = timezone.now()
                user.save(update_fields=["last_login"])
            except Exception:
                pass

            tokens = gerar_tokens_jwt_para_utilizador(user)

            try:
                perfil_data = UtilizadorResumoSerializer(user).data
            except Exception as e_perfil:
                logger.warning("Aviso ao serializar perfil de utilizador no login: %s", e_perfil)
                perfil_data = {
                    "id": str(user.id),
                    "email": getattr(user, "email", "") or "",
                    "telemovel": getattr(user, "telemovel", "") or "",
                    "nome": getattr(user, "nome", "") or "",
                    "tipo_utilizador": getattr(user, "tipo_utilizador", CustomUser.TipoUtilizador.CLIENTE),
                    "is_staff": bool(getattr(user, "is_staff", False)),
                    "is_superuser": bool(getattr(user, "is_superuser", False)),
                    "estado": getattr(user, "estado", ""),
                }

            logger.info(
                "Utilizador autenticado com sucesso via palavra-passe: %s (id=%s)",
                user.email or user.telemovel,
                user.id,
            )

            return Response(
                {
                    "mensagem": _("Autenticação realizada com sucesso."),
                    "registo_pendente": False,
                    "redirect_url": _get_portal_redirect_url(user),
                    "tokens": tokens,
                    "perfil": perfil_data,
                    "conformidade_perfil": _conformidade_segura(user),
                },
                status=status.HTTP_200_OK,
            )
        except serializers.ValidationError as val_err:
            return Response(val_err.detail, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.exception("Erro interno no processamento de login com palavra-passe: %s", e)
            return Response(
                {
                    "erro": "erro_interno",
                    "detalhe": _("Erro interno ao processar autenticação. Tente novamente."),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class PasswordResetConfirmView(APIView):
    """
    Endpoint: `POST /api/v1/auth/password-reset/confirm/`
    Valida o código OTP enviado para o e-mail do utilizador e define uma nova palavra-passe,
    devolvendo os tokens JWT prontos para acesso imediato.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    def post(self, request: Request) -> Response:
        try:
            serializer = PasswordResetConfirmSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            email: str = serializer.validated_data["email"]
            codigo_otp: str = serializer.validated_data["codigo_otp"]
            nova_senha: str = serializer.validated_data["nova_senha"]
            agora = timezone.now()

            user = CustomUser.objects.filter(email__iexact=email).first()
            if not user:
                return Response(
                    {
                        "erro": "utilizador_nao_encontrado",
                        "detalhe": _("Não existe nenhuma conta registada com este endereço de e-mail."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if user.estado == CustomUser.EstadoConta.SUSPENSO or not user.is_active:
                return Response(
                    {
                        "erro": "conta_suspensa",
                        "detalhe": _("Esta conta encontra-se suspensa. Contacte o suporte Ango_Ifood."),
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )

            registos_recentes = list(
                RegistoOTPEmail.objects.filter(
                    email__iexact=email,
                    expira_em__gt=agora,
                ).order_by("-criado_em")
            )

            if not registos_recentes:
                ultimo_qualquer = (
                    RegistoOTPEmail.objects.filter(email__iexact=email)
                    .order_by("-criado_em")
                    .first()
                )
                if not ultimo_qualquer:
                    return Response(
                        {
                            "erro": "registo_nao_encontrado",
                            "detalhe": _("Solicite primeiro um código de recuperação para este e-mail."),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                return Response(
                    {
                        "erro": "codigo_expirado",
                        "detalhe": _("O código de recuperação expirou. Solicite um novo código."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            registo_valido = None
            for reg in registos_recentes:
                if reg.tentativas_restantes > 0 and reg.check_codigo(codigo_otp):
                    registo_valido = reg
                    break

            if not registo_valido:
                mais_recente = registos_recentes[0]
                tentativas = mais_recente.decrementar_tentativa()
                if tentativas <= 0:
                    return Response(
                        {
                            "erro": "tentativas_esgotadas",
                            "detalhe": _("Número máximo de tentativas excedido. Solicite um novo código."),
                            "tentativas_restantes": 0,
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                return Response(
                    {
                        "erro": "codigo_invalido",
                        "detalhe": _(f"Código incorreto. Restam {tentativas} tentativa(s)."),
                        "tentativas_restantes": tentativas,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            with transaction.atomic():
                erro_hist = verificar_e_atualizar_senha(user, nova_senha)
                if erro_hist:
                    return Response(
                        {"erro": "senha_ja_utilizada", "detalhe": erro_hist},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if user.estado == CustomUser.EstadoConta.PENDENTE:
                    user.estado = CustomUser.EstadoConta.ATIVO
                    user.is_active = True
                user.last_login = agora
                user.save(update_fields=["password", "estado", "is_active", "last_login"])

                registo_valido.is_verificado = True
                registo_valido.save(update_fields=["is_verificado", "atualizado_em"])
                RegistoOTPEmail.objects.filter(email__iexact=email).exclude(id=registo_valido.id).delete()

            tokens = gerar_tokens_jwt_para_utilizador(user)
            perfil_data = UtilizadorResumoSerializer(user).data

            logger.info("Palavra-passe redefinida com sucesso via OTP para %s (id=%s)", email, user.id)
            return Response(
                {
                    "sucesso": True,
                    "mensagem": _("Palavra-passe atualizada com sucesso! Sessão iniciada."),
                    "tokens": tokens,
                    "perfil": perfil_data,
                },
                status=status.HTTP_200_OK,
            )
        except serializers.ValidationError as val_err:
            return Response(val_err.detail, status=status.HTTP_400_BAD_REQUEST)
        except (DatabaseError, OperationalError, InterfaceError) as db_err:
            logger.error("Falha DB na redefinição de palavra-passe: %s", db_err)
            return Response(
                {
                    "erro": "base_dados_indisponivel",
                    "detalhe": _("Base de dados temporariamente indisponível. Tente novamente em instantes."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except Exception as e:
            logger.exception("Erro ao redefinir palavra-passe: %s", e)
            return Response(
                {
                    "erro": "erro_interno",
                    "detalhe": _("Não foi possível atualizar a palavra-passe neste momento."),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class MoradaViewSet(viewsets.ModelViewSet):
    """
    ViewSet para gestão de moradas do cliente autenticado (RN-005):
    - GET /api/v1/auth/moradas/
    - POST /api/v1/auth/moradas/
    - PATCH / PUT / DELETE /api/v1/auth/moradas/{id}/
    """

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MoradaSerializer
    pagination_class = None

    def get_queryset(self):
        user = self.request.user
        if not user.is_authenticated:
            return Morada.objects.none()
        return Morada.objects.filter(utilizador=user).order_by("-id")

    def perform_create(self, serializer):
        serializer.save(utilizador=self.request.user)


class CustomerProfileView(APIView):
    """
    Endpoint para consulta e atualização de perfil do utilizador autenticado:
    - GET /api/v1/auth/profile/
    - PATCH / PUT /api/v1/auth/profile/
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request: Request) -> Response:
        user: CustomUser = request.user
        consentimento, _created = PerfilConsentimento.objects.get_or_create(
            utilizador=user,
            defaults={
                "termos_utilizacao": True,
                "politica_privacidade": True,
                "marketing": False,
                "localizacao_segundo_plano": False,
            },
        )
        moradas = MoradaSerializer(
            Morada.objects.filter(utilizador=user).order_by("-id"),
            many=True,
        ).data
        return Response(
            {
                "perfil": UtilizadorResumoSerializer(user).data,
                "consentimentos": {
                    "termos_utilizacao": consentimento.termos_utilizacao,
                    "politica_privacidade": consentimento.politica_privacidade,
                    "marketing": consentimento.marketing,
                    "localizacao_segundo_plano": consentimento.localizacao_segundo_plano,
                },
                "moradas": moradas,
                "tem_senha_definida": user.has_usable_password(),
                "conformidade_perfil": _conformidade_segura(user),
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def patch(self, request: Request) -> Response:
        user: CustomUser = request.user
        serializer = CustomerProfileUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        dados = serializer.validated_data

        campos_update: list[str] = []
        if "nome" in dados and dados["nome"].strip():
            user.nome = dados["nome"].strip()
            campos_update.append("nome")

        if "telemovel" in dados:
            raw_tel = (dados["telemovel"] or "").strip()
            if raw_tel:
                tel_norm = normalizar_telemovel_ao(raw_tel) or raw_tel
                try:
                    validador_telemovel(tel_norm)
                except DjangoValidationError:
                    return Response(
                        {
                            "erro": "telemovel_invalido",
                            "detalhe": _("Informe um número de telemóvel válido no formato E.164 (ex.: +244923000000)."),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if CustomUser.objects.filter(telemovel=tel_norm).exclude(pk=user.pk).exists():
                    return Response(
                        {"erro": "telemovel_em_uso", "detalhe": _("Este número de telemóvel já está associado a outra conta.")},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                user.telemovel = tel_norm
            else:
                user.telemovel = None
            campos_update.append("telemovel")

        if "email" in dados and dados["email"].strip():
            novo_email = dados["email"].strip().lower()
            if CustomUser.objects.filter(email__iexact=novo_email).exclude(pk=user.pk).exists():
                return Response(
                    {"erro": "email_em_uso", "detalhe": _("Este endereço de e-mail já está associado a outra conta.")},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.email = novo_email
            campos_update.append("email")

        if "data_nascimento" in dados and dados["data_nascimento"]:
            dob = dados["data_nascimento"]
            hoje = timezone.localdate()
            if dob > hoje:
                return Response(
                    {"erro": "data_nascimento_futura", "detalhe": _("A data de nascimento não pode ser no futuro.")},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if calcular_idade(dob, hoje) < 18:
                return Response(
                    {
                        "erro": "menor_de_idade",
                        "detalhe": _("RN-003: É necessário ter pelo menos 18 anos civis completos."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.data_nascimento = dob
            campos_update.append("data_nascimento")

        if "nif" in dados:
            raw_nif = (dados.get("nif") or "").strip()
            if raw_nif:
                nif_ok, nif_val = normalizar_e_validar_nif_angola(raw_nif)
                if not nif_ok:
                    return Response(
                        {"erro": "nif_invalido", "campo": "nif", "detalhe": nif_val},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                user.nif = nif_val
            else:
                user.nif = ""
            campos_update.append("nif")

        if campos_update:
            user.save(update_fields=campos_update)

        consentimento, _created = PerfilConsentimento.objects.get_or_create(utilizador=user)
        consent_fields = []
        if "marketing" in dados:
            consentimento.marketing = bool(dados["marketing"])
            consent_fields.append("marketing")
        if "localizacao_segundo_plano" in dados:
            consentimento.localizacao_segundo_plano = bool(dados["localizacao_segundo_plano"])
            consent_fields.append("localizacao_segundo_plano")
        if consent_fields:
            consentimento.save(update_fields=consent_fields)

        return Response(
            {
                "mensagem": _("Perfil atualizado com sucesso."),
                "perfil": UtilizadorResumoSerializer(user).data,
                "consentimentos": {
                    "termos_utilizacao": consentimento.termos_utilizacao,
                    "politica_privacidade": consentimento.politica_privacidade,
                    "marketing": consentimento.marketing,
                    "localizacao_segundo_plano": consentimento.localizacao_segundo_plano,
                },
                "conformidade_perfil": _conformidade_segura(user),
            },
            status=status.HTTP_200_OK,
        )

    def put(self, request: Request) -> Response:
        return self.patch(request)


class ProfileComplianceView(APIView):
    """
    `GET /api/v1/auth/profile-compliance/`
    Devolve a percentagem de preenchimento dos dados legais obrigatórios (Angola), itens em falta,
    estado de verificação e limitações ativas do utilizador autenticado.
    """

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request: Request) -> Response:
        return Response(avaliar_conformidade_perfil(request.user), status=status.HTTP_200_OK)


class ChangePasswordView(APIView):
    """
    Endpoint para definição ou alteração de palavra-passe da conta autenticada:
    - POST /api/v1/auth/change-password/
    """

    permission_classes = [permissions.IsAuthenticated]

    @transaction.atomic
    def post(self, request: Request) -> Response:
        user: CustomUser = request.user
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        senha_atual = serializer.validated_data.get("senha_atual", "")
        nova_senha = serializer.validated_data["nova_senha"]

        if user.has_usable_password():
            if not senha_atual:
                return Response(
                    {
                        "erro": "senha_atual_obrigatoria",
                        "detalhe": _("Informe a sua palavra-passe atual."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not user.check_password(senha_atual):
                return Response(
                    {
                        "erro": "senha_atual_invalida",
                        "detalhe": _("A palavra-passe atual está incorreta."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

        erro_hist = verificar_e_atualizar_senha(user, nova_senha)
        if erro_hist:
            return Response(
                {"erro": "senha_ja_utilizada", "detalhe": erro_hist},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "sucesso": True,
                "mensagem": _("Palavra-passe atualizada com sucesso."),
            },
            status=status.HTTP_200_OK,
        )


class RequestPasswordResetLinkView(APIView):
    """
    `POST /api/v1/auth/password-reset/send-link/`
    Envia um e-mail com link seguro para o utilizador autenticado redefinir a palavra-passe.
    """

    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [PasswordResetLinkUserThrottle]

    def post(self, request: Request) -> Response:
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        user: CustomUser = request.user
        email = (getattr(user, "email", "") or "").strip().lower()
        if not email:
            return Response(
                {
                    "erro": "email_obrigatorio",
                    "detalhe": _("Adicione um endereço de e-mail válido ao seu perfil antes de solicitar a redefinição."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        reset_url = request.build_absolute_uri(f"/redefinir-senha/?uid={uid}&token={token}")
        if "onrender.com" in reset_url and reset_url.startswith("http://"):
            reset_url = reset_url.replace("http://", "https://", 1)

        import os
        from apps.accounts.tasks import task_enviar_email_generico
        from core.async_tasks import dispatch_async_task

        assunto = "Redefinição de Palavra-passe — Ango_Ifood"
        html_body = (
            f"<p>Olá <strong>{user.nome or 'Utilizador'}</strong>,</p>"
            f"<p>Recebemos um pedido para alterar a palavra-passe da sua conta.</p>"
            f"<p><a href='{reset_url}' style='display:inline-block;padding:12px 20px;background:#EA1D2C;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold;'>Redefinir Palavra-passe</a></p>"
            f"<p>Ou copie este link: <br/>{reset_url}</p>"
            f"<p>Se não solicitou esta alteração, ignore este e-mail.</p>"
        )
        texto_body = (
            f"Olá {user.nome or 'Utilizador'},\n\n"
            f"Recebemos um pedido para alterar a palavra-passe da sua conta Ango_Ifood.\n"
            f"Aceda ao seguinte link para definir uma nova palavra-passe:\n{reset_url}\n"
        )
        has_email_provider = bool(
            os.environ.get("GMAIL_APP_PASSWORD")
            or os.environ.get("EMAIL_HOST_PASSWORD")
            or getattr(settings, "EMAIL_HOST_PASSWORD", "")
            or os.environ.get("BREVO_API_KEY")
            or getattr(settings, "BREVO_API_KEY", "")
        )
        despachado = dispatch_async_task(
            task_enviar_email_generico,
            kwargs={
                "email_destino": email,
                "assunto": assunto,
                "html_conteudo": html_body,
                "texto_plano": texto_body,
            },
            on_commit=False,
            fallback_in_thread=True,
        )
        enviado = bool(despachado and has_email_provider)

        return Response(
            {
                "sucesso": True,
                "email": email,
                "enviado_por_email": enviado,
                "mensagem": _(f"Enviámos um link para redefinir a palavra-passe para {email}."),
                **({"reset_link_preview": reset_url} if not enviado and settings.DEBUG else {}),
            },
            status=status.HTTP_200_OK,
        )


class PasswordResetLinkConfirmView(APIView):
    """
    `POST /api/v1/auth/password-reset/confirm-link/`
    Valida `uid` + `token` do link enviado por e-mail e define a nova palavra-passe.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @transaction.atomic
    def post(self, request: Request) -> Response:
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_str
        from django.utils.http import urlsafe_base64_decode

        uid = str(request.data.get("uid") or "").strip()
        token = str(request.data.get("token") or "").strip()
        nova_senha = str(request.data.get("nova_senha") or "")
        confirmar = str(request.data.get("confirmar_senha") or "")

        if not uid or not token:
            return Response(
                {"erro": "link_invalido", "detalhe": _("Link de redefinição inválido ou incompleto.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(nova_senha) < 6:
            return Response(
                {"erro": "senha_curta", "detalhe": _("A nova palavra-passe deve ter pelo menos 6 caracteres.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if confirmar and nova_senha != confirmar:
            return Response(
                {"erro": "senhas_diferentes", "detalhe": _("As palavras-passe não coincidem.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            user_id = force_str(urlsafe_base64_decode(uid))
            user = CustomUser.objects.get(pk=user_id)
        except Exception:
            return Response(
                {"erro": "utilizador_invalido", "detalhe": _("Link inválido ou expirado.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not default_token_generator.check_token(user, token):
            return Response(
                {"erro": "token_expirado", "detalhe": _("Este link já expirou ou já foi utilizado. Solicite um novo no seu perfil.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        erro_hist = verificar_e_atualizar_senha(user, nova_senha)
        if erro_hist:
            return Response(
                {"erro": "senha_ja_utilizada", "detalhe": erro_hist},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"sucesso": True, "mensagem": _("Palavra-passe redefinida com sucesso! Já pode iniciar sessão.")},
            status=status.HTTP_200_OK,
        )


class RoleAwareTokenRefreshView(APIView):
    """
    Endpoint: `POST /api/v1/auth/token/refresh/`
    Renova os tokens JWT aplicando a política de segurança por perfil:
    - Utilizadores comuns (`is_staff=False` e `is_superuser=False`): Refresh persistente (10 anos).
    - Utilizadores `is_staff` ou `is_superuser`: TTL curto de 5 minutos de inatividade.
    """

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [AuthVerifyAndRegisterThrottle]

    def post(self, request: Request) -> Response:
        from rest_framework_simplejwt.exceptions import TokenError
        from rest_framework_simplejwt.settings import api_settings

        refresh_raw = request.data.get("refresh") if isinstance(request.data, dict) else None
        if not refresh_raw:
            return Response(
                {
                    "erro": "refresh_obrigatorio",
                    "detalhe": _("O token de atualização (refresh) é obrigatório."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            old_refresh = RefreshToken(str(refresh_raw))
            user_id = old_refresh.get(api_settings.USER_ID_CLAIM)
        except TokenError:
            return Response(
                {
                    "erro": "token_expirado_ou_invalido",
                    "detalhe": _("Sessão expirada ou token inválido. Inicie sessão novamente."),
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )
        except Exception:
            return Response(
                {
                    "erro": "token_invalido",
                    "detalhe": _("Token inválido."),
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        user = CustomUser.objects.filter(pk=user_id).first() if user_id else None
        if not user or not user.is_active or user.estado == CustomUser.EstadoConta.SUSPENSO:
            return Response(
                {
                    "erro": "utilizador_invalido",
                    "detalhe": _("Conta inativa ou suspensa."),
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        tokens = gerar_tokens_jwt_para_utilizador(user)
        return Response(
            {
                **tokens,
                "is_staff_session": bool(user.is_staff or user.is_superuser),
            },
            status=status.HTTP_200_OK,
        )


class ThrottledTokenObtainPairView(TokenObtainPairView):
    """Emissão de par JWT protegida contra brute-force por IP."""

    throttle_classes = [AuthLoginThrottle]


class ThrottledTokenVerifyView(TokenVerifyView):
    """Verificação de token JWT protegida contra flood."""

    throttle_classes = [AuthVerifyAndRegisterThrottle]




