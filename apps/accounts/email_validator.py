"""
Validador rigoroso de endereços de e-mail oficiais para proteção contra contas falsas,
bots e provedores de e-mail temporários/descartáveis.
"""
from __future__ import annotations

import re

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _

# Domínios oficiais reconhecidos (provedores globais de confiança, lusófonos e institucionais de Angola)
OFFICIAL_EMAIL_DOMAINS: frozenset[str] = frozenset({
    # Google
    "gmail.com",
    "googlemail.com",
    # Microsoft
    "outlook.com",
    "outlook.pt",
    "outlook.com.br",
    "hotmail.com",
    "hotmail.pt",
    "hotmail.com.br",
    "live.com",
    "live.pt",
    "msn.com",
    # Apple
    "icloud.com",
    "me.com",
    "mac.com",
    # Yahoo
    "yahoo.com",
    "yahoo.pt",
    "yahoo.com.br",
    "ymail.com",
    # Privacidade / Corporativos Oficiais
    "proton.me",
    "protonmail.com",
    "zoho.com",
    "aol.com",
    "gmx.com",
    "gmx.net",
    "fastmail.com",
    # Lusófonos / Provedores Oficiais de Angola & Plataforma
    "sapo.pt",
    "sapo.ao",
    "netangola.com",
    "ebonet.net",
    "snet.co.ao",
    "tvcabo.co.ao",
    "angoifood.ao",
    "delivery.ao",
    "angola.ao",
})

# Sufixos institucionais / governamentais / académicos oficiais
OFFICIAL_INSTITUTIONAL_SUFFIXES: tuple[str, ...] = (
    ".gov.ao",
    ".edu.ao",
    ".org.ao",
    ".gov.pt",
    ".edu.pt",
)

# Lista explícita de domínios descartáveis, temporários e falsos conhecidos
DISPOSABLE_AND_FAKE_DOMAINS: frozenset[str] = frozenset({
    "mailinator.com",
    "tempmail.com",
    "temp-mail.org",
    "temp-mail.io",
    "10minutemail.com",
    "10minutemail.net",
    "guerrillamail.com",
    "guerrillamailblock.com",
    "guerrillamail.net",
    "guerrillamail.org",
    "grr.la",
    "sharklasers.com",
    "yopmail.com",
    "yopmail.fr",
    "yopmail.net",
    "trashmail.com",
    "trashmail.net",
    "getnada.com",
    "nada.email",
    "dispostable.com",
    "mohmal.com",
    "maildrop.cc",
    "throwawaymail.com",
    "fakeinbox.com",
    "burnermail.io",
    "minuteinbox.com",
    "emailondeck.com",
    "mailnesia.com",
    "tempail.com",
    "pokemail.net",
    "spam4.me",
    "mytemp.email",
    "tempmailo.com",
    "dropmail.me",
    "inboxbear.com",
    "harakirimail.com",
    "mailcatch.com",
    "mintemail.com",
    "crazymailing.com",
    "getairmail.com",
    "tempinbox.com",
    "disposablemail.com",
    "tmail.ws",
    "moakt.com",
    "tempr.email",
    "emailfake.com",
    "generator.email",
    "luxusmail.org",
    "tmpmail.org",
    "tmpmail.net",
    "mail.tm",
    "mail.gw",
    "anonbox.net",
    "discard.email",
    "mailtemp.net",
    "tempomail.fr",
    "emailtemporario.com.br",
    "cuvox.de",
    "dayrep.com",
    "einrot.com",
    "fleckens.hu",
    "gustr.com",
    "jourrapide.com",
    "rhyta.com",
    "superrito.com",
    "teleworm.us",
    "armyspy.com",
    # Domínios falsos / de teste / reservados
    "example.com",
    "example.org",
    "example.net",
    "test.com",
    "teste.com",
    "fake.com",
    "falso.com",
    "invalid.com",
    "localhost",
    "localhost.localdomain",
    "mail.test",
})

DISPOSABLE_KEYWORDS: tuple[str, ...] = (
    "tempmail",
    "temp-mail",
    "guerrilla",
    "mailinator",
    "yopmail",
    "trashmail",
    "10minute",
    "throwaway",
    "disposable",
    "fakeinbox",
    "fakemail",
    "burnermail",
    "spambox",
    "minuteinbox",
    "temporario",
    "temporary",
)

_LOCAL_PART_RE = re.compile(r"^[a-zA-Z0-9._%+\-]{2,64}$")


def validar_email_oficial(email: str) -> str:
    """
    Valida rigorosamente que o e-mail:
    1. Possui sintaxe válida e parte local sem pontos duplicados/inválidos.
    2. Não pertence a nenhum provedor de e-mail temporário, descartável ou falso.
    3. Pertence a um provedor de e-mail oficial reconhecido ou domínio institucional oficial.

    Devolve o e-mail normalizado (lowercase, sem espaços) ou lança DjangoValidationError.
    """
    email_limpo = str(email or "").strip().lower()
    if not email_limpo or "@" not in email_limpo or email_limpo.count("@") != 1:
        raise DjangoValidationError(
            _("Introduza um endereço de e-mail válido."),
            code="invalid_email",
        )

    local_part, domain = email_limpo.split("@", 1)
    if (
        not _LOCAL_PART_RE.match(local_part)
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
    ):
        raise DjangoValidationError(
            _("O endereço de e-mail contém caracteres inválidos."),
            code="invalid_email_local",
        )

    if not domain or "." not in domain or domain.startswith(".") or domain.endswith(".") or ".." in domain:
        raise DjangoValidationError(
            _("O domínio do endereço de e-mail é inválido."),
            code="invalid_email_domain",
        )

    # 1. Bloqueio explícito de e-mails temporários, descartáveis ou falsos
    if domain in DISPOSABLE_AND_FAKE_DOMAINS or any(
        domain.endswith("." + blocked) for blocked in DISPOSABLE_AND_FAKE_DOMAINS
    ) or any(kw in domain for kw in DISPOSABLE_KEYWORDS):
        raise DjangoValidationError(
            _(
                "E-mails falsos ou temporários não são permitidos. "
                "Utilize um e-mail oficial (ex.: Gmail, Outlook, Hotmail, iCloud, Yahoo ou Proton)."
            ),
            code="disposable_or_fake_email",
        )

    # 2. Verificação estrita de provedor oficial reconhecido ou sufixo institucional oficial
    is_official = (
        domain in OFFICIAL_EMAIL_DOMAINS
        or any(domain.endswith(suf) for suf in OFFICIAL_INSTITUTIONAL_SUFFIXES)
    )
    if not is_official:
        raise DjangoValidationError(
            _(
                "Apenas endereços de e-mail oficiais são aceites "
                "(ex.: Gmail, Outlook, Hotmail, iCloud, Yahoo, Proton, SAPO ou domínios .gov.ao / .edu.ao)."
            ),
            code="unofficial_email_domain",
        )

    return email_limpo
