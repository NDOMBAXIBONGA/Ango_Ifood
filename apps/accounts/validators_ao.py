"""
Validadores legais e utilitários oficiais de Angola (AGT, BNA/UIF, Código de Estrada, MINDCOM).
Valida BI / Cartão de Residente, NIF, IBAN (AO06), Matrícula, Telemóvel (+244) e deteta placeholders legados.
"""
from __future__ import annotations

import re

PROVINCIAS_ANGOLA: tuple[str, ...] = (
    "Bengo",
    "Benguela",
    "Bié",
    "Cabinda",
    "Cuando",
    "Cubango",
    "Cuanza Norte",
    "Cuanza Sul",
    "Cunene",
    "Huambo",
    "Huíla",
    "Icolo e Bengo",
    "Luanda",
    "Lunda Norte",
    "Lunda Sul",
    "Malanje",
    "Moxico",
    "Moxico Leste",
    "Namibe",
    "Uíge",
    "Zaire",
)

BANCOS_ANGOLA: tuple[str, ...] = (
    "Banco Angolano de Investimentos (BAI)",
    "Banco de Fomento Angola (BFA)",
    "Banco BIC (BIC)",
    "Banco Millennium Atlântico",
    "Banco Sol",
    "Standard Bank Angola",
    "Banco de Poupança e Crédito (BPC)",
    "Banco Keve",
    "Banco Económico",
    "Banco Yetu",
    "Banco Valor",
    "Banco Comercial do Huambo (BCH)",
    "Finibanco Angola",
    "Banco da China Limitada - Sucursal em Luanda",
)

_PLACEHOLDERS_EXATOS = {
    "luanda, angola",
    "centro de luanda, ingombota, luanda",
    "haojue 125",
    "ld-00-00-aa",
    "ld0000aa",
    "ao06.0040.0000.0000.0000.0000.0",
    "ao06004000000000000000000",
    "0000000000",
    "1111111111",
    "5400000000",
    "000000000la000",
    "00000000000000",
}

_PLACEHOLDER_PREFIXOS = (
    "nif-",
    "pend-",
    "loja de ",
)


def is_placeholder_texto(valor: str | None) -> bool:
    """Deteta strings vazias ou placeholders automáticos criados pelo sistema legado."""
    if not valor or not isinstance(valor, str):
        return True
    norm = re.sub(r"\s+", " ", valor.strip().lower())
    if not norm:
        return True
    if norm in _PLACEHOLDERS_EXATOS:
        return True
    norm_compacto = re.sub(r"[\s.\-]", "", norm)
    if norm_compacto in _PLACEHOLDERS_EXATOS:
        return True
    for pref in _PLACEHOLDER_PREFIXOS:
        if norm.startswith(pref):
            return True
    return False


def validar_telemovel_angola(valor: str | None) -> tuple[bool, str]:
    """
    Normaliza e valida um número de telemóvel angolano no formato E.164 `+2449XXXXXXXX`.
    Retorna `(valido, valor_normalizado_ou_erro)`.
    """
    if not valor or not isinstance(valor, str):
        return False, "Informe um número de telemóvel angolano válido (+244 9XX XXX XXX)."
    digitos = re.sub(r"\D", "", valor)
    if digitos.startswith("00244"):
        digitos = digitos[2:]
    if digitos.startswith("244") and len(digitos) == 12:
        local = digitos[3:]
    elif digitos.startswith("0") and len(digitos) == 10:
        local = digitos[1:]
    elif len(digitos) == 9:
        local = digitos
    else:
        return False, "O telemóvel angolano deve ter 9 dígitos após +244 (ex.: +244923456789)."

    if not re.fullmatch(r"9\d{8}", local):
        return False, "O telemóvel angolano deve começar por 9 e ter 9 dígitos (ex.: +244923456789)."
    if len(set(local)) == 1:
        return False, "Informe um número de telemóvel real."
    return True, f"+244{local}"


def validar_bi_angola(valor: str | None) -> tuple[bool, str]:
    """
    Valida Bilhete de Identidade de Angola (`000000000LA000`) ou Cartão de Residente Estrangeiro.
    """
    if not valor or not isinstance(valor, str):
        return False, "Informe o número do Bilhete de Identidade (BI) ou Cartão de Residente."
    if is_placeholder_texto(valor):
        return False, "O número de identificação fornecido não é válido."

    norm = re.sub(r"[\s\-]", "", valor.strip().upper())
    if re.fullmatch(r"\d{9}[A-Z]{2}\d{3}", norm):
        # Bloqueia sequências triviais como 000000000XX000 ou 111111111XX111
        if len(set(norm[:9])) == 1 and len(set(norm[11:])) == 1:
            return False, "Informe um número de Bilhete de Identidade real (ex.: 004512890LA042)."
        return True, norm

    if re.fullmatch(r"(?:CR|RE|AR)\d{6,12}[A-Z]{0,2}", norm):
        return True, norm

    return (
        False,
        "Formato de BI inválido. Use o formato oficial angolano (ex.: 004512890LA042) ou Cartão de Residente.",
    )


def normalizar_e_validar_nif_angola(valor: str | None) -> tuple[bool, str]:
    """
    Valida o NIF emitido pela AGT:
    - Pessoa Coletiva / Empresa: 10 dígitos (ex.: 5401234567).
    - Pessoa Singular / ENI: 14 caracteres alfanuméricos iguais ao BI (ex.: 004512890LA042).
    """
    if not valor or not isinstance(valor, str):
        return False, "Informe o Número de Identificação Fiscal (NIF AGT)."
    if is_placeholder_texto(valor):
        return False, "Substitua o NIF provisório pelo NIF oficial da AGT."

    norm = re.sub(r"[\s.\-]", "", valor.strip().upper())
    if re.fullmatch(r"\d{10}", norm):
        if len(set(norm)) == 1 or norm in {"5400000000", "0000000000", "1111111111"}:
            return False, "Informe um NIF empresarial válido da AGT (ex.: 5401234567)."
        if norm.endswith("00000000"):
            return False, "Informe um NIF empresarial válido da AGT."
        return True, norm

    if re.fullmatch(r"\d{9}[A-Z]{2}\d{3}", norm):
        if len(set(norm[:9])) == 1 and len(set(norm[11:])) == 1:
            return False, "Informe um NIF singular / BI válido."
        return True, norm

    return (
        False,
        "Formato de NIF AGT inválido. Utilize 10 dígitos para empresas (ex.: 5401234567) ou 14 caracteres (BI) para singular.",
    )


def normalizar_e_validar_iban_angola(valor: str | None) -> tuple[bool, str]:
    """
    Normaliza e valida um IBAN bancário angolano: `AO06` + 21 dígitos (25 caracteres no total).
    Rejeita explicitamente o placeholder legado `AO06004000000000000000000`.
    """
    if not valor or not isinstance(valor, str):
        return False, "Informe um IBAN angolano válido iniciado por AO06."
    norm = re.sub(r"[\s.\-]", "", valor.strip().upper())
    if norm in _PLACEHOLDERS_EXATOS or is_placeholder_texto(norm):
        return False, "Substitua o IBAN provisório pelo seu IBAN real (25 caracteres AO06...)."
    if not re.fullmatch(r"AO06\d{21}", norm):
        return False, "IBAN angolano inválido. Deve começar por AO06 seguido de 21 dígitos (total 25 caracteres)."
    if "0" * 12 in norm:
        return False, "O IBAN informado parece ser um modelo fictício. Informe o IBAN real da sua conta."
    return True, norm


def validar_matricula_angola(valor: str | None) -> tuple[bool, str]:
    """
    Valida chapa de matrícula angolana (ex.: `LD-44-99-AF` ou `BG-12-34-AA`).
    Rejeita placeholders como `LD-00-00-AA`.
    """
    if not valor or not isinstance(valor, str):
        return False, "Informe a matrícula oficial da viatura (ex.: LD-44-99-AF)."
    if is_placeholder_texto(valor):
        return False, "Substitua a matrícula de exemplo pela matrícula real da viatura."
    norm = re.sub(r"[\s\-]+", "-", valor.strip().upper()).strip("-")
    if norm in {"LD-00-00-AA", "AA-00-00-AA"} or "-00-00-" in norm:
        return False, "Informe uma matrícula real válida da viatura (ex.: LD-44-99-AF)."
    compacto = norm.replace("-", "")
    if re.fullmatch(r"[A-Z]{2}\d{2}\d{2}[A-Z]{2}", compacto):
        formatada = f"{compacto[:2]}-{compacto[2:4]}-{compacto[4:6]}-{compacto[6:8]}"
        return True, formatada
    return False, "Formato de matrícula inválido. Utilize o padrão oficial (ex.: LD-44-99-AF)."
