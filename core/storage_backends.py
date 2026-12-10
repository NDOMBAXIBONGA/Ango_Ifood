"""
Backends de Armazenamento Cloudflare R2 (S3-compatível), organizadores de caminhos (`upload_to_r2`)
e validadores de segurança para imagens, vídeos e documentos.
"""
from __future__ import annotations

import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.deconstruct import deconstructible
from django.utils.translation import gettext_lazy as _

try:
    from storages.backends.s3 import S3Storage
except ImportError:  # pragma: no cover - ambiente sem django-storages instalado
    S3Storage = object  # type: ignore[assignment,misc]


EXTENSOES_IMAGEM = {".jpg", ".jpeg", ".png", ".webp"}
EXTENSOES_VIDEO = {".mp4", ".webm"}
EXTENSOES_DOCUMENTO = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}

MAX_BYTES_IMAGEM = 5 * 1024 * 1024    # 5 MB
MAX_BYTES_VIDEO = 50 * 1024 * 1024    # 50 MB
MAX_BYTES_DOCUMENTO = 10 * 1024 * 1024  # 10 MB


class CloudflareR2Storage(S3Storage):  # type: ignore[misc]
    """
    Storage customizado para Cloudflare R2 usando assinatura S3v4, região 'auto'
    e URLs públicas limpas (sem querystring de autenticação quando custom_domain/bucket público).
    """

    def __init__(self, **kwargs):
        account_id = getattr(settings, "R2_ACCOUNT_ID", "")
        custom_domain = getattr(settings, "R2_CUSTOM_DOMAIN", "")
        defaults = {
            "access_key": getattr(settings, "R2_ACCESS_KEY_ID", ""),
            "secret_key": getattr(settings, "R2_SECRET_ACCESS_KEY", ""),
            "bucket_name": getattr(settings, "R2_BUCKET_NAME", ""),
            "endpoint_url": f"https://{account_id}.r2.cloudflarestorage.com" if account_id else None,
            "signature_version": "s3v4",
            "region_name": "auto",
            "querystring_auth": False,
            "default_acl": None,
            "file_overwrite": False,
            "object_parameters": {
                "CacheControl": "public, max-age=31536000, immutable",
            },
        }
        if custom_domain:
            defaults["custom_domain"] = custom_domain
        defaults.update(kwargs)
        super().__init__(**defaults)


@deconstructible
class UploadToR2:
    """
    Gera caminhos organizados por pasta/ano/mês e nome único com `uuid4`
    para evitar conflitos e sobrescritas no Cloudflare R2.
    Exemplo: `produtos/2026/12/4f8a9c12e3b14a79b8c2d1e0f9a8b7c6.webp`
    """

    def __init__(self, pasta: str = "uploads") -> None:
        self.pasta = pasta.strip("/")

    def __call__(self, instance, filename: str) -> str:
        ext = os.path.splitext(filename or "")[1].lower()
        if not ext:
            ext = ".bin"
        agora = timezone.now()
        nome_unico = f"{uuid.uuid4().hex}{ext}"
        return f"{self.pasta}/{agora:%Y}/{agora:%m}/{nome_unico}"


def upload_to_r2(pasta: str = "uploads") -> UploadToR2:
    """Factory utilitária para usar em `ImageField(upload_to=upload_to_r2('produtos'))`."""
    return UploadToR2(pasta)


def gerar_caminho_r2(pasta: str, filename: str) -> str:
    """Gera diretamente a chave (key) organizada por pasta/ano/mês + uuid4."""
    return UploadToR2(pasta)(None, filename)


def validar_imagem_r2(arquivo) -> None:
    """Restringe extensões (.jpg, .jpeg, .png, .webp) e tamanho máximo (5 MB)."""
    ext = os.path.splitext(getattr(arquivo, "name", "") or "")[1].lower()
    if ext not in EXTENSOES_IMAGEM:
        raise ValidationError(
            _("Formato de imagem não permitido. Utilize apenas: .jpg, .jpeg, .png ou .webp.")
        )
    tamanho = getattr(arquivo, "size", 0) or 0
    if tamanho > MAX_BYTES_IMAGEM:
        raise ValidationError(
            _("A imagem ultrapassa o tamanho máximo permitido de 5 MB.")
        )


def validar_video_r2(arquivo) -> None:
    """Restringe extensões (.mp4, .webm) e tamanho máximo (50 MB)."""
    ext = os.path.splitext(getattr(arquivo, "name", "") or "")[1].lower()
    if ext not in EXTENSOES_VIDEO:
        raise ValidationError(
            _("Formato de vídeo não permitido. Utilize apenas: .mp4 ou .webm.")
        )
    tamanho = getattr(arquivo, "size", 0) or 0
    if tamanho > MAX_BYTES_VIDEO:
        raise ValidationError(
            _("O vídeo ultrapassa o tamanho máximo permitido de 50 MB.")
        )
