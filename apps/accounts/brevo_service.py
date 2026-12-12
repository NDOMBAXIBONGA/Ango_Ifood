"""
Serviço de Integração com a API de E-mails Transacionais da Brevo (antigo Sendinblue).
Módulo isolado para emissão segura de códigos únicos (OTP) de autenticação e validação de contas.
"""
from __future__ import annotations

import logging
import os
from typing import Any

try:
    import requests
    from requests.adapters import HTTPAdapter
    from urllib3.util import Retry
except ImportError:
    requests = None  # type: ignore
    HTTPAdapter = None  # type: ignore
    Retry = None  # type: ignore
from django.conf import settings

logger = logging.getLogger(__name__)


class BrevoEmailService:
    """
    Classe utilitária e de serviço isolada para envio de e-mails transacionais via API v3 da Brevo.
    Utilizada principalmente no fluxo passwordless para envio de OTPs de validação e criação de conta.
    """

    # Endpoint oficial da API v3 da Brevo para envio de e-mails transacionais (SMTP)
    DEFAULT_API_URL = "https://api.brevo.com/v3/smtp/email"
    DEFAULT_SENDER_NAME = "Delivery Pro"
    DEFAULT_SENDER_EMAIL = "no-reply@deliverypro.ao"
    DEFAULT_TIMEOUT_SECONDS = 15

    # Sessão HTTP reutilizável com Connection Pooling para evitar re-negociação TLS e DNS contínuos
    _session: Any = None

    @classmethod
    def get_session(cls) -> Any:
        if requests is None:
            raise ImportError(
                "O pacote 'requests' é necessário para envio de e-mails. Instale-o com: pip install requests"
            )
        if cls._session is None:
            s = requests.Session()
            adapter = HTTPAdapter(
                pool_connections=5,
                pool_maxsize=10,
                max_retries=Retry(total=2, backoff_factor=0.2, status_forcelist=[500, 502, 503, 504]),
            )
            s.mount("https://", adapter)
            cls._session = s
        return cls._session

    def __init__(self, api_key: str | None = None, api_url: str | None = None) -> None:
        """
        Inicializa o serviço carregando a chave de API e configurações de remetente
        de forma segura a partir das variáveis de ambiente ou das configurações do Django.
        """
        self.api_key: str = (
            api_key
            or os.environ.get("BREVO_API_KEY")
            or getattr(settings, "BREVO_API_KEY", "")
        )

        self.api_url: str = (
            api_url
            or os.environ.get("BREVO_API_URL")
            or getattr(settings, "BREVO_API_URL", self.DEFAULT_API_URL)
        )

        self.sender_name: str = (
            os.environ.get("BREVO_SENDER_NAME")
            or getattr(settings, "BREVO_SENDER_NAME", self.DEFAULT_SENDER_NAME)
        )

        sender = (
            os.environ.get("BREVO_SENDER_EMAIL")
            or getattr(settings, "BREVO_SENDER_EMAIL", None)
            or os.environ.get("DEFAULT_FROM_EMAIL")
            or getattr(settings, "DEFAULT_FROM_EMAIL", None)
        )
        if not sender or "@localhost" in str(sender) or "deliverypro.ao" in str(sender):
            sender = "jobdealmeida016@gmail.com"
        self.sender_email: str = sender

        if not self.api_key:
            logger.warning(
                "BrevoEmailService inicializado sem 'BREVO_API_KEY'. "
                "O envio de e-mails falhará se a variável de ambiente não for configurada."
            )

    def _gerar_html_template_otp(self, codigo_otp: str) -> str:
        """
        Gera um template HTML minimalista, moderno e 100% responsivo em português de Angola.
        Destaca visualmente o código de 6 dígitos e apresenta as advertências legais de expiração e segurança.
        """
        return f"""<!DOCTYPE html>
<html lang="pt-AO">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Seu Código de Confirmação - Delivery Pro</title>
    <style>
        body {{
            margin: 0;
            padding: 0;
            background-color: #F8FAFC;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            color: #0F172A;
            line-height: 1.6;
        }}
        .email-wrapper {{
            max-width: 540px;
            margin: 30px auto;
            background-color: #FFFFFF;
            border-radius: 12px;
            overflow: hidden;
            border: 1px solid #E2E8F0;
        }}
        .header {{
            background-color: #0F172A;
            padding: 28px 24px;
            text-align: center;
        }}
        .header h1 {{
            margin: 0;
            color: #FFFFFF;
            font-size: 22px;
            font-weight: 800;
            letter-spacing: 2px;
            text-transform: uppercase;
        }}
        .header p {{
            margin: 6px 0 0 0;
            color: #94A3B8;
            font-size: 13px;
            font-weight: 500;
        }}
        .content {{
            padding: 32px 28px;
            text-align: center;
        }}
        .content h2 {{
            margin: 0 0 12px 0;
            font-size: 19px;
            font-weight: 700;
            color: #0F172A;
        }}
        .content p {{
            margin: 0 0 20px 0;
            font-size: 14px;
            color: #475569;
        }}
        .otp-container {{
            background-color: #F8FAFC;
            border: 2px solid #E2E8F0;
            border-radius: 10px;
            padding: 18px 24px;
            margin: 24px 0;
            display: inline-block;
            min-width: 220px;
        }}
        .otp-code {{
            font-size: 34px;
            font-weight: 800;
            letter-spacing: 8px;
            color: #0F172A;
            font-family: Consolas, 'Courier New', monospace;
            margin: 0;
        }}
        .alert-box {{
            background-color: #F1F5F9;
            border-left: 4px solid #64748B;
            padding: 12px 16px;
            border-radius: 6px;
            text-align: left;
            margin-top: 24px;
        }}
        .alert-box p {{
            margin: 0;
            font-size: 13px;
            color: #334155;
            line-height: 1.5;
        }}
        .footer {{
            background-color: #F1F5F9;
            padding: 24px 32px;
            text-align: center;
            border-top: 1px solid #E2E8F0;
        }}
        .footer p {{
            margin: 4px 0;
            font-size: 12px;
            color: #64748B;
        }}
    </style>
</head>
<body>
    <div class="email-wrapper">
        <div class="header">
            <h1>DELIVERY PRO</h1>
            <p>Plataforma de Entregas de Angola</p>
        </div>
        <div class="content">
            <h2>Validação de Segurança</h2>
            <p>Utilize o código de verificação abaixo para confirmar a sua identidade e continuar o acesso à sua conta.</p>
            
            <div class="otp-container">
                <div class="otp-code">{codigo_otp}</div>
            </div>

            <div class="alert-box">
                <p><strong>Aviso Importante:</strong> Este código expira em <strong>15 minutos</strong>. Se não solicitou esta validação, por favor ignore esta mensagem. Nunca partilhe este código com terceiros.</p>
            </div>
        </div>
        <div class="footer">
            <p>&copy; 2026 Delivery Pro Angola. Todos os direitos reservados.</p>
            <p>Este é um e-mail transacional gerado automaticamente. Por favor, não responda a esta mensagem.</p>
        </div>
    </div>
</body>
</html>"""

    def enviar_email_otp(self, email_destino: str, codigo_otp: str) -> bool:
        """
        Envia o e-mail transacional contendo o código OTP de 6 dígitos via API da Brevo.

        Args:
            email_destino: Endereço de e-mail do utilizador destinatário.
            codigo_otp: Código numérico de 6 dígitos gerado pelo sistema.

        Returns:
            bool: True se o e-mail foi aceite e enfileirado com sucesso pela Brevo (HTTP 200, 201 ou 202);
                  False em caso de erro de conexão, validação, credenciais inválidas ou timeout.
        """
        sanitized_email = email_destino.strip().lower() if email_destino else ""

        if not sanitized_email or not codigo_otp:
            logger.error(
                "Falha ao enviar e-mail OTP: 'email_destino' ou 'codigo_otp' ausente. "
                "Destino: '%s' | OTP: '%s'",
                sanitized_email,
                codigo_otp,
            )
            return False

        text_content = (
            f"O seu código de confirmação Delivery Pro é: {codigo_otp}\n\n"
            f"Validade: 15 minutos.\n"
            f"Se não solicitou este código, por favor ignore esta mensagem.\n"
            f"Nunca partilhe este código com terceiros."
        )

        subject = f"{codigo_otp} é o seu código de verificação Delivery Pro"
        html_content = self._gerar_html_template_otp(codigo_otp)

        # ----------------------------------------------------------------------
        # CANAL 1: Gmail SMTP Oficial (Garante 100% de entrega na Caixa Principal)
        # Se GMAIL_APP_PASSWORD ou EMAIL_HOST_PASSWORD estiver configurado,
        # o e-mail é assinado e enviado diretamente pelos servidores do Google.
        # ----------------------------------------------------------------------
        gmail_password = (
            os.environ.get("GMAIL_APP_PASSWORD")
            or os.environ.get("EMAIL_HOST_PASSWORD")
            or getattr(settings, "EMAIL_HOST_PASSWORD", "")
        )
        if gmail_password:
            try:
                from django.core.mail import EmailMultiAlternatives
                msg = EmailMultiAlternatives(
                    subject=subject,
                    body=text_content,
                    from_email=f"{self.sender_name} <{self.sender_email}>",
                    to=[sanitized_email],
                    reply_to=[self.sender_email],
                )
                msg.attach_alternative(html_content, "text/html")
                msg.send(fail_silently=False)
                logger.info(
                    "E-mail OTP enviado com sucesso via Gmail SMTP Oficial para %s (Entrega na Caixa Principal).",
                    sanitized_email,
                )
                return True
            except Exception as smtp_err:
                logger.warning(
                    "Falha ao enviar via Gmail SMTP (%s). A tentar fallback automático para a API Brevo...",
                    smtp_err,
                )

        # ----------------------------------------------------------------------
        # CANAL 2: Brevo Transactional API (Fallback resiliente)
        # ----------------------------------------------------------------------
        if not self.api_key:
            logger.critical(
                "Falha de configuração: 'BREVO_API_KEY' não está definida nas variáveis de ambiente. "
                "Impossível disparar e-mail OTP para %s.",
                sanitized_email,
            )
            return False

        headers: dict[str, str] = {
            "api-key": self.api_key,
            "content-type": "application/json",
            "accept": "application/json",
        }

        payload: dict[str, Any] = {
            "sender": {
                "name": self.sender_name,
                "email": self.sender_email,
            },
            "to": [
                {
                    "email": sanitized_email,
                }
            ],
            "replyTo": {
                "email": self.sender_email,
                "name": self.sender_name,
            },
            "subject": subject,
            "htmlContent": html_content,
            "textContent": text_content,
            "tags": ["otp", "autenticacao", "transacional"],
            "headers": {
                "Auto-Submitted": "auto-generated",
                "X-Auto-Response-Suppress": "All",
            },
        }

        try:
            logger.info(
                "A disparar e-mail OTP via Brevo para: %s | Remetente: %s <%s>",
                sanitized_email,
                self.sender_name,
                self.sender_email,
            )

            # Utiliza a sessão com pooling para latência mínima e conexões persistentes
            session = self.get_session()
            response = session.post(
                self.api_url,
                json=payload,
                headers=headers,
                timeout=self.DEFAULT_TIMEOUT_SECONDS,
            )

            # A Brevo retorna HTTP 201 Created quando o e-mail é enfileirado/enviado com sucesso
            if response.status_code in (200, 201, 202):
                resposta_data = {}
                try:
                    resposta_data = response.json()
                except Exception:
                    pass

                message_id = resposta_data.get("messageId", "desconhecido")
                logger.info(
                    "E-mail OTP enviado com sucesso via Brevo para %s (Status: %s | MessageID: %s).",
                    sanitized_email,
                    response.status_code,
                    message_id,
                )
                return True

            if response.status_code == 401:
                logger.critical(
                    "BREVO API KEY INVÁLIDA: A Brevo rejeitou a autenticação (HTTP 401). "
                    "Verifique se a variável BREVO_API_KEY no painel do Render é uma chave válida (xkeysib-...)."
                )
            elif response.status_code == 400 and ("sender" in response.text.lower() or "unauthorized" in response.text.lower()):
                logger.error(
                    "REMETENTE BREVO NÃO AUTORIZADO: A Brevo rejeitou o e-mail remetente '%s'. "
                    "Configure a variável de ambiente BREVO_SENDER_EMAIL no Render com um endereço de e-mail "
                    "ou domínio validado na sua conta Brevo (Senders & IP). Resposta: %s",
                    self.sender_email,
                    response.text,
                )
            else:
                logger.error(
                    "A API da Brevo rejeitou o envio do e-mail para %s. "
                    "Código de resposta HTTP: %s | Detalhes: %s",
                    sanitized_email,
                    response.status_code,
                    response.text,
                )
            return False

        except requests.exceptions.Timeout as e:
            logger.error(
                "Timeout ao comunicar com a API da Brevo ao enviar OTP para %s após %ds: %s",
                sanitized_email,
                self.DEFAULT_TIMEOUT_SECONDS,
                str(e),
                exc_info=True,
            )
            return False

        except requests.exceptions.ConnectionError as e:
            logger.error(
                "Erro de conexão de rede ao comunicar com a Brevo para %s: %s",
                sanitized_email,
                str(e),
                exc_info=True,
            )
            return False

        except requests.exceptions.RequestException as e:
            logger.error(
                "Exceção genérica de requisição HTTP na API da Brevo para %s: %s",
                sanitized_email,
                str(e),
                exc_info=True,
            )
            return False

        except Exception as e:
            logger.critical(
                "Erro inesperado no serviço BrevoEmailService ao enviar OTP para %s: %s",
                sanitized_email,
                str(e),
                exc_info=True,
            )
            return False

    def enviar_email_generico(
        self,
        email_destino: str,
        assunto: str,
        html_conteudo: str,
        texto_plano: str = "",
    ) -> bool:
        """
        Envia um e-mail transacional genérico utilizando a mesma infraestrutura
        (Gmail SMTP Oficial + fallback Brevo API) do serviço OTP.
        """
        sanitized_email = email_destino.strip().lower() if email_destino else ""
        if not sanitized_email or not assunto:
            return False

        # CANAL 1: Gmail SMTP Oficial
        gmail_password = (
            os.environ.get("GMAIL_APP_PASSWORD")
            or os.environ.get("EMAIL_HOST_PASSWORD")
            or getattr(settings, "EMAIL_HOST_PASSWORD", "")
        )
        gmail_user = (
            os.environ.get("GMAIL_USER")
            or os.environ.get("EMAIL_HOST_USER")
            or getattr(settings, "EMAIL_HOST_USER", "")
            or self.sender_email
        )
        if gmail_password and gmail_user:
            try:
                from django.core.mail import EmailMultiAlternatives
                msg = EmailMultiAlternatives(
                    subject=assunto,
                    body=texto_plano or assunto,
                    from_email=f"{self.sender_name} <{gmail_user}>",
                    to=[sanitized_email],
                )
                msg.attach_alternative(html_conteudo, "text/html")
                msg.send(fail_silently=False)
                return True
            except Exception as exc:
                logger.warning("Falha no envio SMTP para %s (tentando Brevo): %s", sanitized_email, exc)

        # CANAL 2: Brevo API
        if not self.api_key:
            return False
        try:
            session = self.get_session()
            resp = session.post(
                self.api_url,
                headers={
                    "accept": "application/json",
                    "api-key": self.api_key,
                    "content-type": "application/json",
                },
                json={
                    "sender": {"name": self.sender_name, "email": self.sender_email},
                    "to": [{"email": sanitized_email}],
                    "subject": assunto,
                    "htmlContent": html_conteudo,
                    "textContent": texto_plano or assunto,
                },
                timeout=(3.5, 10.0),
            )
            return resp.status_code in (200, 201, 202)
        except Exception as exc:
            logger.warning("Falha na API Brevo para %s: %s", sanitized_email, exc)
            return False

