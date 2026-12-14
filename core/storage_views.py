"""
Endpoint de API para geração de Presigned URLs (PUT) no Cloudflare R2,
permitindo upload direto de vídeos promocionais e imagens pesadas pelo frontend
sem bloquear os workers do Django.
"""
from __future__ import annotations

import os

from django.conf import settings
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.storage_backends import (
    EXTENSOES_IMAGEM,
    EXTENSOES_VIDEO,
    MAX_BYTES_IMAGEM,
    MAX_BYTES_VIDEO,
    gerar_caminho_r2,
)

PRESIGNED_URL_TTL_SEGUNDOS = 300  # 5 minutos

CONTENT_TYPE_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
}


class R2PresignedUploadView(APIView):
    """
    `POST /api/v1/storage/presigned-url/`
    Gera uma URL pré-assinada (`put_object`) válida por 5 minutos para upload direto no R2.
    """

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request: Request) -> Response:
        if not getattr(settings, "USE_CLOUDFLARE_R2", False):
            return Response(
                {
                    "erro": "r2_nao_configurado",
                    "detalhe": _("O armazenamento Cloudflare R2 não está configurado neste ambiente."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        nome_ficheiro = str(request.data.get("filename") or "").strip()
        pasta = str(request.data.get("pasta") or "videos").strip("/").lower()
        tamanho = request.data.get("size_bytes")

        ext = os.path.splitext(nome_ficheiro)[1].lower()
        permitidas = EXTENSOES_IMAGEM | EXTENSOES_VIDEO
        if ext not in permitidas:
            return Response(
                {
                    "erro": "extensao_nao_permitida",
                    "detalhe": _("Formato não suportado. Utilize .jpg, .jpeg, .png, .webp, .mp4 ou .webm."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        is_video = ext in EXTENSOES_VIDEO
        limite = MAX_BYTES_VIDEO if is_video else MAX_BYTES_IMAGEM
        if tamanho is not None:
            try:
                if int(tamanho) > limite:
                    limite_mb = limite // (1024 * 1024)
                    return Response(
                        {
                            "erro": "ficheiro_muito_grande",
                            "detalhe": _(f"O ficheiro excede o limite máximo permitido de {limite_mb} MB."),
                        },
                        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    )
            except (ValueError, TypeError):
                pass

        content_type = str(request.data.get("content_type") or CONTENT_TYPE_MAP.get(ext, "application/octet-stream"))
        chave_r2 = gerar_caminho_r2(pasta or "uploads", nome_ficheiro)

        import boto3
        from botocore.config import Config

        s3_client = boto3.client(
            "s3",
            endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=settings.R2_ACCESS_KEY_ID,
            aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
            region_name="auto",
            config=Config(
                signature_version="s3v4",
                connect_timeout=3,
                read_timeout=10,
                retries={"max_attempts": 2},
            ),
        )
        presigned_url = s3_client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": settings.R2_BUCKET_NAME,
                "Key": chave_r2,
                "ContentType": content_type,
            },
            ExpiresIn=PRESIGNED_URL_TTL_SEGUNDOS,
        )

        custom_domain = getattr(settings, "R2_CUSTOM_DOMAIN", "")
        if custom_domain:
            public_url = f"https://{custom_domain.rstrip('/')}/{chave_r2}"
        else:
            public_url = f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com/{settings.R2_BUCKET_NAME}/{chave_r2}"

        return Response(
            {
                "presigned_url": presigned_url,
                "public_url": public_url,
                "key": chave_r2,
                "content_type": content_type,
                "expires_in_seconds": PRESIGNED_URL_TTL_SEGUNDOS,
            },
            status=status.HTTP_200_OK,
        )
