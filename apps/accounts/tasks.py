"""
Tarefas assíncronas Celery para envio resiliente de e-mails transacionais (OTP e redefinição de senha).
Inclui retentativas automáticas exponenciais (`retry_backoff=True`) sem bloquear workers HTTP.
"""
from __future__ import annotations

import logging

from celery import shared_task

from apps.accounts.brevo_service import BrevoEmailService

logger = logging.getLogger("accounts.tasks")


@shared_task(
    name="accounts.task_enviar_email_otp",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    retry_jitter=True,
    max_retries=4,
)
def task_enviar_email_otp(self, email_destino: str, codigo_otp: str) -> bool:
    """Envia código OTP por e-mail via SMTP/Brevo com backoff automático em falhas transitórias."""
    sucesso = BrevoEmailService().enviar_email_otp(email_destino, codigo_otp)
    if not sucesso:
        logger.warning("Envio de OTP para %s retornou False (sem provedor ou falha transitória).", email_destino)
    return bool(sucesso)


@shared_task(
    name="accounts.task_enviar_email_generico",
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=120,
    retry_jitter=True,
    max_retries=4,
)
def task_enviar_email_generico(
    self,
    email_destino: str,
    assunto: str,
    html_conteudo: str,
    texto_plano: str = "",
) -> bool:
    """Envia e-mail transacional genérico (ex: link de redefinição de palavra-passe) em background."""
    sucesso = BrevoEmailService().enviar_email_generico(
        email_destino=email_destino,
        assunto=assunto,
        html_conteudo=html_conteudo,
        texto_plano=texto_plano,
    )
    if not sucesso:
        logger.warning("Envio de e-mail '%s' para %s retornou False.", assunto, email_destino)
    return bool(sucesso)
