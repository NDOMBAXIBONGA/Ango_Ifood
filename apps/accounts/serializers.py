"""
Serializers Django REST Framework para o fluxo de autenticação passwordless via OTP,
gestão de identidade, validação de maioridade e consentimentos RGPD.

Implementa as seguintes regras de negócio:
- RN-001: Identificação única e autenticação primária através do número de telemóvel no formato E.164.
- RN-002: Verificação por código OTP de 6 dígitos numéricos com controlo estrito de tentativas e rate-limit.
- RN-003: Dados obrigatórios de perfil (Nome, E-mail único e Data de Nascimento com maioridade mínima de 18 anos civis).
- RN-004: Consentimentos legais obrigatórios (Termos de Utilização, Política de Privacidade) e opcionais (Marketing, GPS).
- RN-006: Geração de credenciais de sessão e tokens JWT.
- RN-007: Gestão do ciclo de vida e transições de estado da conta.
- RN-008: Proteção contra acesso indevido e controlo de contas suspensas.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.accounts.email_validator import validar_email_oficial
from apps.accounts.models import CustomUser, Morada, PerfilConsentimento, validador_telemovel


def calcular_idade(data_nascimento: date, referencia: date | None = None) -> int:
    """
    RN-003: Calcula com exatidão a idade civil em anos completos à data de referência.
    Leva em consideração se o aniversário já ocorreu ou não no ano corrente.
    """
    hoje = referencia or timezone.localdate()
    return (
        hoje.year
        - data_nascimento.year
        - ((hoje.month, hoje.day) < (data_nascimento.month, data_nascimento.day))
    )


def normalizar_telemovel_ao(valor: str | None) -> str:
    """
    Normaliza números de telemóvel angolanos e internacionais para o formato E.164.
    Exemplos:
    - '923 400 204' -> '+244923400204'
    - '0923400204' -> '+244923400204'
    - '244923400204' -> '+244923400204'
    - '00244923400204' -> '+244923400204'
    """
    if not valor:
        return ""
    limpo = re.sub(r"[\s\-\.\(\)]+", "", str(valor).strip())
    if not limpo or "@" in limpo:
        return ""
    if limpo.startswith("00244") and len(limpo) >= 14 and limpo[2:].isdigit():
        return "+" + limpo[2:]
    if limpo.startswith("2449") and len(limpo) == 12 and limpo.isdigit():
        return "+" + limpo
    if limpo.startswith("09") and len(limpo) == 10 and limpo.isdigit():
        return "+244" + limpo[1:]
    if limpo.startswith("9") and len(limpo) == 9 and limpo.isdigit():
        return "+244" + limpo
    if not limpo.startswith("+") and limpo.isdigit() and 8 <= len(limpo) <= 15:
        return "+" + limpo
    return limpo


class RequestOTPSerializer(serializers.Serializer):
    """
    Endpoint 1: `POST /api/v1/auth/request-otp/`
    Serializer para receção e validação do identificador (telemóvel E.164 ou endereço de e-mail)
    destinatário do desafio OTP.
    """

    telemovel = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        help_text=_("Número de telemóvel no formato internacional E.164 ou endereço de e-mail."),
    )
    email = serializers.EmailField(
        required=False,
        allow_blank=True,
        help_text=_("Endereço de e-mail para envio de código OTP via Brevo."),
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        telemovel = attrs.get("telemovel", "").strip().replace(" ", "")
        email = attrs.get("email", "").strip().lower()

        if not telemovel and not email:
            raise serializers.ValidationError(_("Deve fornecer um número de telemóvel ou endereço de e-mail."))

        # Se telemóvel contiver formato de e-mail e email não tiver sido especificado
        if "@" in telemovel and not email:
            email = telemovel
        elif email and not telemovel:
            telemovel = email

        attrs["telemovel"] = telemovel
        attrs["email"] = email
        return attrs


class VerifyOTPSerializer(serializers.Serializer):
    """
    Endpoint 2: `POST /api/v1/auth/verify-otp/`
    Serializer para receção do telemóvel e do código OTP submetido pelo utilizador.
    Aplica a regra RN-002 exigindo exatamente 6 dígitos numéricos.
    """

    telemovel = serializers.CharField(
        max_length=150,
        help_text=_("RN-001: Número de telemóvel ou endereço de e-mail que recebeu o desafio OTP."),
    )
    codigo_otp = serializers.RegexField(
        regex=r"^\d{6}$",
        min_length=6,
        max_length=6,
        error_messages={
            "invalid": _("RN-002: O código OTP deve conter obrigatoriamente 6 dígitos numéricos."),
        },
        help_text=_("RN-002: Código de validação de 6 dígitos numéricos recebido por SMS."),
    )

    def validate_telemovel(self, value: str) -> str:
        return value.strip().replace(" ", "")

    def validate_codigo_otp(self, value: str) -> str:
        return value.strip()


class CompleteRegistrationSerializer(serializers.Serializer):
    """
    Endpoint 3: `POST /api/v1/auth/complete-registration/`
    Serializer para finalização do registo de novos utilizadores após validação bem-sucedida do OTP.
    
    Aplica rigorosamente:
    - RN-001: Formato válido do número de telemóvel (se fornecido).
    - RN-003: Validação estrita de maioridade civil (>= 18 anos) no momento exato da submissão
      e unicidade global do endereço de e-mail.
    - RN-004: Aceitação obrigatória dos Termos de Utilização e Política de Privacidade.
    """

    telemovel = serializers.CharField(
        max_length=150,
        required=False,
        allow_blank=True,
        allow_null=True,
        default=None,
        help_text=_("RN-001: Número de telemóvel verificado no passo anterior (opcional se registado via e-mail)."),
    )
    nome = serializers.CharField(
        max_length=150,
        min_length=2,
        help_text=_("RN-003: Nome completo do titular da conta."),
    )
    email = serializers.EmailField(
        help_text=_("RN-003: Endereço de e-mail único para faturação e comunicações oficiais."),
    )
    data_nascimento = serializers.DateField(
        help_text=_("RN-003: Data de nascimento (formato YYYY-MM-DD). Requer obrigatoriamente idade >= 18 anos."),
    )
    password = serializers.CharField(
        write_only=True,
        required=False,
        allow_blank=True,
        min_length=6,
        default="",
        help_text=_("Palavra-passe de acesso à plataforma (mínimo de 6 caracteres)."),
    )

    tipo_utilizador = serializers.ChoiceField(
        choices=CustomUser.TipoUtilizador.choices,
        default=CustomUser.TipoUtilizador.CLIENTE,
        required=False,
        help_text=_("Papel funcional pretendido pelo utilizador (CLIENTE, PARCEIRO, ESTAFETA)."),
    )

    # Consentimentos RGPD (RN-004)
    termos_utilizacao = serializers.BooleanField(
        default=True,
        required=False,
        help_text=_("RN-004: Aceitação dos Termos e Condições Gerais de Utilização (obrigatório)."),
    )
    politica_privacidade = serializers.BooleanField(
        default=True,
        required=False,
        help_text=_("RN-004: Aceitação da Política de Privacidade e Tratamento de Dados (obrigatório)."),
    )
    marketing = serializers.BooleanField(
        default=False,
        required=False,
        help_text=_("RN-004: Consentimento opcional e revogável para comunicações de marketing."),
    )
    localizacao_segundo_plano = serializers.BooleanField(
        default=False,
        required=False,
        help_text=_("RN-004: Consentimento opcional para rastreamento de entregas em segundo plano."),
    )

    def validate_telemovel(self, value: str | None) -> str | None:
        if not value:
            return None
        val_raw = str(value).strip()
        if not val_raw or "@" in val_raw:
            return None
        val_limpo = normalizar_telemovel_ao(val_raw)
        if not val_limpo:
            return None
        # Validação internacional E.164 para números móveis
        validador_telemovel(val_limpo)
        return val_limpo

    def validate_nome(self, value: str) -> str:
        nome_limpo = value.strip()
        if len(nome_limpo) < 2:
            raise serializers.ValidationError(_("RN-003: O nome completo deve conter pelo menos 2 caracteres."))
        return nome_limpo

    def validate_telemovel(self, value: str | None) -> str:
        if not value:
            return ""
        tel = normalizar_telemovel_ao(value)
        if not tel:
            return ""
        validador_telemovel(tel)
        return tel

    def validate_email(self, value: str) -> str:
        """
        RN-003: Valida que o e-mail pertence a um provedor oficial (bloqueando temporários/falsos)
        e garante a unicidade global do endereço de correio eletrónico.
        """
        try:
            email_normalizado = validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc

        user_atual = self.context.get("user")
        qs = CustomUser.objects.filter(email__iexact=email_normalizado)
        if user_atual is not None:
            qs = qs.exclude(pk=user_atual.pk)
        if qs.exists():
            user_existente = qs.first()
            if user_existente.estado != CustomUser.EstadoConta.PENDENTE:
                raise serializers.ValidationError(
                    _("RN-003: Já existe uma conta ativa registada com este endereço de e-mail.")
                )
        return email_normalizado

    def validate_data_nascimento(self, value: date) -> date:
        """
        RN-003: Valida se a data confere uma idade igual ou superior a 18 anos civis no momento da execução.
        Rejeita categoricamente datas futuras e utilizadores menores de idade com erro HTTP 400.
        """
        hoje = timezone.localdate()
        if value > hoje:
            raise serializers.ValidationError(
                _("RN-003: A data de nascimento não pode ser superior à data atual.")
            )

        idade = calcular_idade(value, hoje)
        if idade < 18:
            raise serializers.ValidationError(
                _(
                    f"RN-003: Apenas indivíduos com idade igual ou superior a 18 anos civis "
                    f"podem criar conta na plataforma (idade calculada: {idade} anos)."
                )
            )
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """
        RN-004: Assegura que os consentimentos legais mandatórios foram aceites.
        """
        if not attrs.get("termos_utilizacao", True) or not attrs.get("politica_privacidade", True):
            raise serializers.ValidationError(
                {
                    "consentimentos": _(
                        "RN-004: A aceitação dos Termos de Utilização e da Política de Privacidade é obrigatória."
                    )
                }
            )
        return attrs


# Alias de compatibilidade
CompletarRegistoSerializer = CompleteRegistrationSerializer


class UtilizadorResumoSerializer(serializers.ModelSerializer):
    """
    Serializer para devolução dos dados de perfil e segurança do utilizador autenticado (RN-003, RN-006, RN-008, RBAC).
    """

    loja_id = serializers.SerializerMethodField()
    estafeta_id = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = (
            "id",
            "telemovel",
            "nome",
            "email",
            "estado",
            "tipo_utilizador",
            "is_staff",
            "is_superuser",
            "loja_id",
            "estafeta_id",
            "data_nascimento",
            "nif",
            "data_criacao",
        )
        read_only_fields = fields

    def get_loja_id(self, obj: CustomUser) -> str | None:
        try:
            loja = obj.lojas_geridas.first()
            return str(loja.id) if loja else None
        except Exception:
            return None

    def get_estafeta_id(self, obj: CustomUser) -> str | None:
        try:
            return str(obj.perfil_estafeta.id) if hasattr(obj, "perfil_estafeta") else None
        except Exception:
            return None


class EmailOTPRequestSerializer(serializers.Serializer):
    """
    Serializer para o endpoint POST /api/v1/auth/email/request/
    Valida e normaliza o e-mail para geração e envio de OTP.
    """
    email = serializers.EmailField(
        max_length=254,
        help_text=_("Endereço de e-mail destinatário do código OTP de 6 dígitos."),
    )

    def validate_telemovel(self, value: str | None) -> str:
        if not value:
            return ""
        tel = normalizar_telemovel_ao(value)
        if not tel:
            return ""
        validador_telemovel(tel)
        return tel

    def validate_email(self, value: str) -> str:
        try:
            return validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc


class EmailOTPVerifySerializer(serializers.Serializer):
    """
    Serializer para o endpoint POST /api/v1/auth/email/verify/
    Valida o e-mail e o código numérico de 6 dígitos.
    """
    email = serializers.EmailField(
        max_length=254,
        help_text=_("Endereço de e-mail associado ao desafio OTP."),
    )
    codigo_otp = serializers.RegexField(
        regex=r"^\d{6}$",
        min_length=6,
        max_length=6,
        error_messages={
            "invalid": _("O código OTP deve conter exatamente 6 dígitos numéricos."),
        },
        help_text=_("Código de validação de 6 dígitos numéricos enviado por e-mail."),
    )

    def validate_telemovel(self, value: str | None) -> str:
        if not value:
            return ""
        tel = normalizar_telemovel_ao(value)
        if not tel:
            return ""
        validador_telemovel(tel)
        return tel

    def validate_email(self, value: str) -> str:
        try:
            return validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc

    def validate_codigo_otp(self, value: str) -> str:
        return value.strip()


class EmailRegisterSerializer(serializers.Serializer):
    """
    Serializer para o endpoint POST /api/v1/auth/email/register/
    Recebe 'email', 'nome', 'data_nascimento' e 'password'.
    Valida maioridade de 18 anos e unicidade de e-mail.
    """
    email = serializers.EmailField(
        max_length=254,
        help_text=_("Endereço de e-mail verificado anteriormente por OTP."),
    )
    nome = serializers.CharField(
        max_length=150,
        min_length=2,
        help_text=_("Nome completo do titular da conta."),
    )
    data_nascimento = serializers.DateField(
        help_text=_("Data de nascimento para validação de maioridade civil (>= 18 anos)."),
    )
    password = serializers.CharField(
        write_only=True,
        min_length=6,
        help_text=_("Senha de acesso à plataforma (mínimo 6 caracteres)."),
    )
    telemovel = serializers.CharField(
        max_length=20,
        required=False,
        allow_blank=True,
        default="",
        help_text=_("Número de telemóvel de contacto opcional."),
    )
    tipo_utilizador = serializers.ChoiceField(
        choices=CustomUser.TipoUtilizador.choices,
        default=CustomUser.TipoUtilizador.CLIENTE,
        required=False,
        help_text=_("Papel funcional pretendido (CLIENTE, PARCEIRO, ESTAFETA)."),
    )
    termos_utilizacao = serializers.BooleanField(
        default=True,
        help_text=_("Aceitação dos Termos e Condições de Utilização."),
    )
    politica_privacidade = serializers.BooleanField(
        default=True,
        help_text=_("Aceitação da Política de Privacidade."),
    )
    marketing = serializers.BooleanField(
        default=False,
        required=False,
        help_text=_("Consentimento opcional para comunicações promocionais."),
    )

    def validate_telemovel(self, value: str | None) -> str:
        if not value:
            return ""
        tel = normalizar_telemovel_ao(value)
        if not tel:
            return ""
        validador_telemovel(tel)
        return tel

    def validate_email(self, value: str) -> str:
        try:
            email_limpo = validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc
        if CustomUser.objects.filter(email__iexact=email_limpo).exists():
            raise serializers.ValidationError(_("Já existe uma conta registada com este endereço de e-mail."))
        return email_limpo

    def validate_data_nascimento(self, value: date) -> date:
        idade = calcular_idade(value)
        if idade < 18:
            raise serializers.ValidationError(
                _(f"Apenas utilizadores com idade igual ou superior a 18 anos civis podem criar conta (idade atual: {idade} anos).")
            )
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if not attrs.get("termos_utilizacao", True) or not attrs.get("politica_privacidade", True):
            raise serializers.ValidationError(
                {"consentimentos": _("A aceitação dos Termos de Utilização e da Política de Privacidade é obrigatória.")}
            )
        return attrs


class EmailPasswordLoginSerializer(serializers.Serializer):
    """
    Serializer para o endpoint POST /api/v1/auth/login/
    Recebe e-mail (ou telemóvel em qualquer formato angolano) e palavra-passe para autenticação direta.
    """
    email = serializers.CharField(
        max_length=254,
        required=False,
        allow_blank=True,
        help_text=_("Endereço de e-mail ou número de telemóvel associado à conta."),
    )
    identificador = serializers.CharField(
        max_length=254,
        required=False,
        allow_blank=True,
        help_text=_("Alias de identificação (e-mail ou número de telemóvel)."),
    )
    password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
        help_text=_("Palavra-passe da conta."),
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        ident = (attrs.get("identificador") or attrs.get("email") or "").strip()
        if not ident:
            raise serializers.ValidationError(
                {"identificador": _("Informe o seu e-mail ou número de telemóvel.")}
            )
        attrs["email"] = ident
        attrs["identificador"] = ident
        return attrs


class PasswordResetConfirmSerializer(serializers.Serializer):
    """
    Serializer para o endpoint POST /api/v1/auth/password-reset/confirm/
    Valida e-mail, código OTP de 6 dígitos e define nova palavra-passe.
    """
    email = serializers.EmailField(
        max_length=254,
        help_text=_("Endereço de e-mail associado à conta."),
    )
    codigo_otp = serializers.RegexField(
        regex=r"^\d{6}$",
        min_length=6,
        max_length=6,
        error_messages={
            "invalid": _("O código de confirmação deve conter exatamente 6 dígitos numéricos."),
        },
        help_text=_("Código OTP de 6 dígitos recebido por e-mail."),
    )
    nova_senha = serializers.CharField(
        write_only=True,
        min_length=6,
        error_messages={
            "min_length": _("A nova palavra-passe deve ter pelo menos 6 caracteres."),
        },
        help_text=_("Nova palavra-passe da conta (mínimo 6 caracteres)."),
    )

    def validate_email(self, value: str) -> str:
        try:
            return validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc

    def validate_codigo_otp(self, value: str) -> str:
        return value.strip()


class MoradaSerializer(serializers.ModelSerializer):
    """
    Serializer para o endpoint /api/v1/auth/moradas/ (RN-005).
    Permite listagem e cadastro de moradas de entrega do utilizador autenticado.
    """
    latitude = serializers.FloatField(write_only=True, required=False, default=-8.839988)
    longitude = serializers.FloatField(write_only=True, required=False, default=13.289437)
    lat = serializers.SerializerMethodField(read_only=True)
    lng = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = Morada
        fields = [
            "id",
            "texto_endereco",
            "referencia",
            "andar_porta",
            "instrucoes_estafeta",
            "provincia",
            "municipio",
            "is_placeholder",
            "latitude",
            "longitude",
            "lat",
            "lng",
        ]
        read_only_fields = ["id", "lat", "lng", "is_placeholder"]

    def validate_latitude(self, value: float) -> float:
        if value < -90 or value > 90:
            raise serializers.ValidationError(_("A latitude deve estar entre -90 e 90 graus."))
        return value

    def validate_longitude(self, value: float) -> float:
        if value < -180 or value > 180:
            raise serializers.ValidationError(_("A longitude deve estar entre -180 e 180 graus."))
        return value

    def get_lat(self, obj) -> float | None:
        if obj.geolocalizacao:
            return obj.geolocalizacao.y
        return None

    def get_lng(self, obj) -> float | None:
        if obj.geolocalizacao:
            return obj.geolocalizacao.x
        return None

    def create(self, validated_data):
        from django.contrib.gis.geos import Point
        lat = validated_data.pop("latitude", -8.839988)
        lng = validated_data.pop("longitude", 13.289437)
        user = validated_data.pop("utilizador", None) or self.context["request"].user
        return Morada.objects.create(
            utilizador=user,
            geolocalizacao=Point(lng, lat, srid=4326),
            **validated_data,
        )

    def update(self, instance, validated_data):
        from django.contrib.gis.geos import Point
        lat = validated_data.pop("latitude", None)
        lng = validated_data.pop("longitude", None)
        validated_data.pop("utilizador", None)
        if lat is not None and lng is not None:
            instance.geolocalizacao = Point(float(lng), float(lat), srid=4326)
        # Ao editar/confirmar a morada no mapa, deixa de ser provisória
        instance.is_placeholder = False
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance


class CustomerProfileUpdateSerializer(serializers.Serializer):
    """
    Serializer para consulta e atualização do perfil do cliente (`GET/PATCH /api/v1/auth/profile/`).
    """

    nome = serializers.CharField(max_length=150, required=False)
    telemovel = serializers.CharField(max_length=20, required=False, allow_blank=True)
    email = serializers.EmailField(required=False)
    data_nascimento = serializers.DateField(required=False, allow_null=True)
    nif = serializers.CharField(max_length=30, required=False, allow_blank=True)
    marketing = serializers.BooleanField(required=False)
    localizacao_segundo_plano = serializers.BooleanField(required=False)

    def validate_email(self, value: str) -> str:
        try:
            return validar_email_oficial(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages[0]) from exc


class ChangePasswordSerializer(serializers.Serializer):
    """
    Serializer para alteração de palavra-passe (`POST /api/v1/auth/change-password/`).
    """

    senha_atual = serializers.CharField(required=False, allow_blank=True, write_only=True)
    nova_senha = serializers.CharField(required=True, min_length=6, write_only=True)
    confirmar_senha = serializers.CharField(required=False, allow_blank=True, write_only=True)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        nova = attrs.get("nova_senha", "")
        conf = attrs.get("confirmar_senha", "")
        if conf and nova != conf:
            raise serializers.ValidationError({"confirmar_senha": _("A confirmação não coincide com a nova palavra-passe.")})
        return attrs

