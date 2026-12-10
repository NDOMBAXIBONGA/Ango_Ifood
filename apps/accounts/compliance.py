"""
Motor Central de Conformidade Legal de Perfis (Angola).

Calcula, para cada papel (Cliente, Parceiro/Loja, Estafeta), a percentagem de preenchimento
dos dados legalmente obrigatórios em Angola, os itens em falta e se o utilizador pode operar
a 100% na plataforma (acesso limitado enquanto incompleto / não aprovado).
"""
from __future__ import annotations

from typing import Any

from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.validators_ao import (
    is_placeholder_texto,
    normalizar_e_validar_iban_angola,
    normalizar_e_validar_nif_angola,
    validar_bi_angola,
    validar_matricula_angola,
    validar_telemovel_angola,
)

ESTADO_INCOMPLETO = "INCOMPLETO"
ESTADO_EM_ANALISE = "EM_ANALISE"
ESTADO_APROVADO = "APROVADO"
ESTADO_REJEITADO = "REJEITADO"

CODIGOS_BLOQUEIO = ("PROFILE_INCOMPLETE", "VERIFICATION_PENDING", "VERIFICATION_REJECTED")


def _nome_completo_valido(nome: str | None) -> bool:
    if not nome or is_placeholder_texto(nome):
        return False
    partes = [p for p in str(nome).strip().split() if len(p) >= 2]
    return len(partes) >= 2


def _idade(data_nascimento) -> int:
    if not data_nascimento:
        return 0
    hoje = timezone.localdate()
    return hoje.year - data_nascimento.year - (
        (hoje.month, hoje.day) < (data_nascimento.month, data_nascimento.day)
    )


def _item(chave: str, rotulo: str, seccao: str, ok: bool, documento: bool = False) -> dict[str, Any]:
    return {"chave": chave, "rotulo": rotulo, "seccao": seccao, "ok": bool(ok), "documento": documento}


def _montar_resultado(
    papel: str,
    itens: list[dict[str, Any]],
    aprovado_operacao: bool,
    status_verificacao_modelo: str | None,
    exige_aprovacao_admin: bool,
    url_completar: str,
    limitacoes: list[str],
    motivo_rejeicao: str = "",
) -> dict[str, Any]:
    total = len(itens) or 1
    ok_count = sum(1 for i in itens if i["ok"])
    percentagem = int(round(ok_count * 100 / total))
    completo = ok_count == len(itens)

    if exige_aprovacao_admin:
        aprovado_operacao = bool(completo and aprovado_operacao)
        if aprovado_operacao and status_verificacao_modelo in (None, "", ESTADO_APROVADO):
            estado = ESTADO_APROVADO
        elif aprovado_operacao:
            estado = ESTADO_APROVADO
        elif status_verificacao_modelo == ESTADO_REJEITADO:
            estado = ESTADO_REJEITADO
        elif completo:
            estado = ESTADO_EM_ANALISE
        else:
            estado = ESTADO_INCOMPLETO
    else:
        aprovado_operacao = completo
        estado = ESTADO_APROVADO if completo else ESTADO_INCOMPLETO

    em_falta = [i for i in itens if not i["ok"]]
    return {
        "papel": papel,
        "percentagem": percentagem,
        "completo": completo,
        "aprovado_operacao": bool(aprovado_operacao),
        "exige_aprovacao_admin": exige_aprovacao_admin,
        "estado_verificacao": estado,
        "motivo_rejeicao": motivo_rejeicao or "",
        "itens": itens,
        "campos_em_falta": [{"chave": i["chave"], "rotulo": i["rotulo"], "seccao": i["seccao"]} for i in em_falta if not i["documento"]],
        "documentos_em_falta": [{"chave": i["chave"], "rotulo": i["rotulo"], "seccao": i["seccao"]} for i in em_falta if i["documento"]],
        "total_itens": len(itens),
        "itens_concluidos": ok_count,
        "limitacoes_ativas": [] if aprovado_operacao else limitacoes,
        "url_completar": url_completar,
    }


def _avaliar_cliente(user) -> dict[str, Any]:
    from apps.accounts.models import Morada, PerfilConsentimento

    tel_ok, _ = validar_telemovel_angola(getattr(user, "telemovel", "") or "")
    email = (getattr(user, "email", "") or "").strip()

    morada_ok = False
    for m in Morada.objects.filter(utilizador=user).only(
        "texto_endereco", "geolocalizacao", "is_placeholder"
    ):
        if not m.is_placeholder and not is_placeholder_texto(m.texto_endereco) and m.geolocalizacao is not None:
            morada_ok = True
            break

    cons = PerfilConsentimento.objects.filter(utilizador=user).first()
    cons_ok = bool(cons and cons.termos_utilizacao and cons.politica_privacidade)

    itens = [
        _item("nome", "Nome completo (nome e apelido)", "Dados Pessoais", _nome_completo_valido(user.nome)),
        _item("telemovel", "Telemóvel angolano (+244 9XX XXX XXX)", "Dados Pessoais", tel_ok),
        _item("email", "E-mail verificado", "Dados Pessoais", bool(email and "@" in email)),
        _item("data_nascimento", "Data de nascimento (maior de 18 anos)", "Dados Pessoais", _idade(user.data_nascimento) >= 18),
        _item("morada_entrega", "Morada de entrega real confirmada no mapa", "Morada", morada_ok),
        _item("consentimentos", "Termos de Utilização e Política de Privacidade", "Consentimentos", cons_ok),
    ]
    so_morada = all(i["ok"] for i in itens if i["chave"] != "morada_entrega") and not morada_ok
    return _montar_resultado(
        papel="CLIENTE",
        itens=itens,
        aprovado_operacao=False,
        status_verificacao_modelo=None,
        exige_aprovacao_admin=False,
        url_completar="/moradas/" if so_morada else "/perfil/",
        limitacoes=["Finalizar encomendas (checkout) fica bloqueado até completar os dados obrigatórios."],
    )


def _avaliar_parceiro(user) -> dict[str, Any]:
    from apps.catalog.models import ParceiroLoja

    loja = ParceiroLoja.objects.filter(proprietario=user).first()
    limitacoes = [
        "A loja não aparece no catálogo público para os clientes.",
        "Não pode aceitar nem despachar pedidos no Terminal KDS.",
        "Repasses financeiros ficam retidos até à aprovação.",
    ]
    if loja is None:
        itens = [_item("loja", "Criar a loja comercial", "Identidade Comercial", False)]
        return _montar_resultado(
            "PARCEIRO", itens, False, ESTADO_INCOMPLETO, True,
            "/parceiro/perfil/#conformidade-legal", limitacoes,
        )

    db = loja.dados_bancarios if isinstance(loja.dados_bancarios, dict) else {}
    nif_ok, _ = normalizar_e_validar_nif_angola(loja.nif)
    bi_ok, _ = validar_bi_angola(loja.representante_bi)
    tel_ok, _ = validar_telemovel_angola(loja.contacto)
    iban_ok, _ = normalizar_e_validar_iban_angola(db.get("iban", ""))
    nome_loja_ok = bool(loja.nome and not is_placeholder_texto(loja.nome) and len(loja.nome.strip()) >= 3)
    morada_ok = bool(
        loja.provincia
        and loja.municipio
        and loja.morada_texto
        and not is_placeholder_texto(loja.morada_texto)
        and loja.geolocalizacao is not None
    )
    banco_ok = bool(
        (db.get("banco_nome") or "").strip()
        and (db.get("titular_conta") or "").strip()
        and iban_ok
    )

    itens = [
        _item("nome", "Nome comercial / Razão social real", "Identidade Comercial", nome_loja_ok),
        _item("nif", "NIF da empresa (AGT)", "Fiscal & Licenças", nif_ok),
        _item("alvara", "N.º do Alvará Comercial", "Fiscal & Licenças", bool((loja.alvara or "").strip())),
        _item("alvara_url", "Comprovativo do Alvará (foto/PDF)", "Fiscal & Licenças", bool(loja.alvara_url), True),
        _item("licenca_sanitaria", "N.º da Licença Sanitária", "Fiscal & Licenças", bool((loja.licenca_sanitaria or "").strip())),
        _item("licenca_sanitaria_url", "Comprovativo da Licença Sanitária (foto/PDF)", "Fiscal & Licenças", bool(loja.licenca_sanitaria_url), True),
        _item("representante_nome", "Nome do representante legal", "Representante Legal", _nome_completo_valido(loja.representante_nome)),
        _item("representante_bi", "N.º BI / Cartão de Residente do representante", "Representante Legal", bi_ok),
        _item("representante_bi_url", "Foto do BI do representante", "Representante Legal", bool(loja.representante_bi_url), True),
        _item("morada_localizacao", "Morada física (Província, Município, Rua) e pino GPS", "Identidade Comercial", morada_ok),
        _item("contacto", "Telemóvel comercial (+244)", "Identidade Comercial", tel_ok),
        _item("dados_bancarios", "Banco, titular e IBAN AO06 válido", "Dados Bancários", banco_ok),
        _item("comprovativo_iban_url", "Comprovativo de IBAN (declaração bancária)", "Dados Bancários", bool(loja.comprovativo_iban_url), True),
        _item("contrato_aceite", "Aceitação do Contrato Comercial de Parceiro", "Contrato", bool(loja.contrato_aceite_em)),
    ]
    aprovado = loja.estado in (ParceiroLoja.EstadoLoja.ATIVO, ParceiroLoja.EstadoLoja.PAUSADO)
    return _montar_resultado(
        "PARCEIRO", itens, aprovado, loja.status_verificacao, True,
        "/parceiro/perfil/#conformidade-legal", limitacoes, loja.motivo_rejeicao,
    )


def _avaliar_estafeta(user) -> dict[str, Any]:
    from apps.logistics.models import Estafeta

    est = Estafeta.objects.filter(utilizador=user).first()
    limitacoes = [
        "Não pode ficar Online nem receber alertas de corridas no Radar.",
        "Não pode aceitar entregas.",
        "Levantamentos da carteira ficam bloqueados até à aprovação.",
    ]
    if est is None:
        itens = [_item("perfil_estafeta", "Criar perfil de estafeta", "Identidade Civil", False)]
        return _montar_resultado(
            "ESTAFETA", itens, False, ESTADO_INCOMPLETO, True,
            "/estafeta/perfil/#conformidade-legal", limitacoes,
        )

    hoje = timezone.localdate()
    tel_ok, _ = validar_telemovel_angola(getattr(user, "telemovel", "") or "")
    bi_ok, _ = validar_bi_angola(est.numero_bi)
    nif_ok, _ = normalizar_e_validar_nif_angola(est.nif)
    iban_ok, _ = normalizar_e_validar_iban_angola(est.iban)
    banco_ok = bool((est.banco_nome or "").strip() and (est.titular_conta or "").strip() and iban_ok)
    morada_ok = bool(est.provincia and est.municipio and (est.morada_residencia or "").strip())

    itens = [
        _item("nome", "Nome completo", "Identidade Civil", _nome_completo_valido(user.nome)),
        _item("telemovel", "Telemóvel angolano (+244)", "Identidade Civil", tel_ok),
        _item("data_nascimento", "Data de nascimento (maior de 18 anos)", "Identidade Civil", _idade(user.data_nascimento) >= 18),
        _item("numero_bi", "N.º do Bilhete de Identidade / Cartão de Residente", "Identidade Civil", bi_ok),
        _item("bi_documentos", "Foto do BI (frente e verso)", "Identidade Civil", bool(est.bi_frente_url and est.bi_verso_url), True),
        _item("selfie_verificacao_url", "Selfie de verificação segurando o BI", "Identidade Civil", bool(est.selfie_verificacao_url), True),
        _item("morada_residencia", "Morada de residência (Província, Município, Bairro)", "Residência & Fiscal", morada_ok),
        _item("nif", "NIF (AGT) — para particulares coincide com o BI", "Residência & Fiscal", nif_ok),
        _item("dados_bancarios", "Banco, titular e IBAN AO06 válido", "Dados Bancários", banco_ok),
        _item("contrato_e_gps", "Contrato de prestação de serviços e consentimento GPS", "Contrato", bool(est.contrato_aceite_em)),
    ]

    if est.tipo_veiculo in (Estafeta.TipoVeiculo.MOTA, Estafeta.TipoVeiculo.CARRO):
        mat_ok, _ = validar_matricula_angola(est.matricula_veiculo)
        modelo_ok = bool((est.marca_modelo_veiculo or "").strip() and not is_placeholder_texto(est.marca_modelo_veiculo))
        carta_ok = bool(
            (est.carta_conducao or "").strip()
            and est.carta_conducao_validade
            and est.carta_conducao_validade >= hoje
        )
        seguro_ok = bool(
            (est.seguro_apolice or "").strip()
            and (est.seguro_seguradora or "").strip()
            and est.seguro_validade
            and est.seguro_validade >= hoje
        )
        itens += [
            _item("veiculo_identificacao", "Marca/Modelo e matrícula real da viatura", "Veículo", bool(mat_ok and modelo_ok)),
            _item("carta_conducao", "Carta de condução (n.º e validade em vigor)", "Veículo", carta_ok),
            _item("carta_conducao_url", "Foto da carta de condução", "Veículo", bool(est.carta_conducao_url), True),
            _item("livrete_url", "Livrete / Registo de propriedade", "Veículo", bool(est.livrete_url), True),
            _item("seguro_obrigatorio", "Seguro obrigatório de responsabilidade civil (em vigor)", "Veículo", seguro_ok),
            _item("seguro_url", "Comprovativo do seguro", "Veículo", bool(est.seguro_url), True),
        ]

    aprovado = est.status_onboarding == Estafeta.StatusOnboarding.APROVADO
    return _montar_resultado(
        "ESTAFETA", itens, aprovado, est.status_verificacao, True,
        "/estafeta/perfil/#conformidade-legal", limitacoes, est.motivo_rejeicao,
    )


def is_kyc_angola_ativo() -> bool:
    """Verifica na configuração global se a Verificação Legal (KYC Angola) está ativa."""
    try:
        from core.models import SystemConfiguration
        return bool(SystemConfiguration.get_settings().exigir_kyc_angola)
    except Exception:
        return True


def avaliar_conformidade_perfil(user) -> dict[str, Any]:
    """Calcula o estado de conformidade legal do utilizador para o seu papel atual."""
    if user is None or not getattr(user, "is_authenticated", False):
        return {
            "papel": "ANONIMO",
            "percentagem": 0,
            "completo": False,
            "aprovado_operacao": False,
            "exige_aprovacao_admin": False,
            "estado_verificacao": ESTADO_INCOMPLETO,
            "motivo_rejeicao": "",
            "itens": [],
            "campos_em_falta": [],
            "documentos_em_falta": [],
            "total_itens": 0,
            "itens_concluidos": 0,
            "limitacoes_ativas": [],
            "url_completar": "/entrar/",
        }

    if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
        return {
            "papel": "STAFF",
            "percentagem": 100,
            "completo": True,
            "aprovado_operacao": True,
            "exige_aprovacao_admin": False,
            "estado_verificacao": ESTADO_APROVADO,
            "motivo_rejeicao": "",
            "itens": [],
            "campos_em_falta": [],
            "documentos_em_falta": [],
            "total_itens": 0,
            "itens_concluidos": 0,
            "limitacoes_ativas": [],
            "url_completar": "/painel-admin/",
        }

    if not is_kyc_angola_ativo():
        return {
            "papel": getattr(user, "tipo_utilizador", "CLIENTE"),
            "percentagem": 100,
            "completo": True,
            "aprovado_operacao": True,
            "exige_aprovacao_admin": False,
            "estado_verificacao": ESTADO_APROVADO,
            "kyc_desativado": True,
            "motivo_rejeicao": "",
            "itens": [],
            "campos_em_falta": [],
            "documentos_em_falta": [],
            "total_itens": 0,
            "itens_concluidos": 0,
            "limitacoes_ativas": [],
            "url_completar": "/",
        }

    tipo = getattr(user, "tipo_utilizador", "CLIENTE")
    if tipo == "PARCEIRO":
        return _avaliar_parceiro(user)
    if tipo == "ESTAFETA":
        return _avaliar_estafeta(user)
    return _avaliar_cliente(user)


def resposta_bloqueio_conformidade(conformidade: dict[str, Any], acao: str) -> Response:
    """Resposta HTTP 403 estruturada quando o perfil ainda não permite a ação pedida."""
    estado = conformidade.get("estado_verificacao")
    em_falta = [i["rotulo"] for i in conformidade.get("campos_em_falta", [])] + [
        i["rotulo"] for i in conformidade.get("documentos_em_falta", [])
    ]

    if estado == ESTADO_REJEITADO:
        codigo = "VERIFICATION_REJECTED"
        motivo = conformidade.get("motivo_rejeicao") or "Documentação com pendências."
        detalhe = f"Não pode {acao}: a equipa de conformidade solicitou correções — {motivo}"
    elif estado == ESTADO_EM_ANALISE:
        codigo = "VERIFICATION_PENDING"
        detalhe = (
            f"Não pode {acao} ainda: os seus dados e documentos estão 100% submetidos e "
            "encontram-se em análise pela equipa de conformidade."
        )
    else:
        codigo = "PROFILE_INCOMPLETE"
        resumo = ", ".join(em_falta[:4])
        if len(em_falta) > 4:
            resumo += f" e mais {len(em_falta) - 4}"
        detalhe = (
            f"Para {acao} complete os dados legais obrigatórios do seu perfil "
            f"({conformidade.get('percentagem', 0)}% concluído). Em falta: {resumo}."
        )

    return Response(
        {
            "erro": detalhe,
            "detalhe": detalhe,
            "codigo": codigo,
            "acao_bloqueada": acao,
            "conformidade": conformidade,
        },
        status=status.HTTP_403_FORBIDDEN,
    )


def atualizar_estado_verificacao_apos_edicao(obj, conformidade: dict[str, Any]) -> bool:
    """
    Após o utilizador editar o perfil (Parceiro/Estafeta): se ficou 100% completo e estava
    INCOMPLETO ou REJEITADO, passa automaticamente para EM_ANALISE. Se deixou de estar completo
    e ainda não aprovado, volta a INCOMPLETO. Retorna True se alterou.
    """
    atual = getattr(obj, "status_verificacao", None)
    if atual == ESTADO_APROVADO:
        return False
    novo = atual
    if conformidade.get("completo") and atual in (ESTADO_INCOMPLETO, ESTADO_REJEITADO, None, ""):
        novo = ESTADO_EM_ANALISE
    elif not conformidade.get("completo") and atual == ESTADO_EM_ANALISE:
        novo = ESTADO_INCOMPLETO
    if novo != atual:
        obj.status_verificacao = novo
        campos = ["status_verificacao"]
        if novo == ESTADO_EM_ANALISE and getattr(obj, "motivo_rejeicao", ""):
            obj.motivo_rejeicao = ""
            campos.append("motivo_rejeicao")
        obj.save(update_fields=campos)
        return True
    return False
