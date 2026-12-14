"""
Pipeline automático de otimização e conversão de imagens para WebP leve.
Redimensiona fotos de pratos, logótipos, banners e documentos antes de persistir no storage,
preservando transparência, orientação EXIF e reduzindo drasticamente o consumo em redes 3G/4G.
"""
from __future__ import annotations

import io
import logging
import os
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile

logger = logging.getLogger("core.image_optimizer")

EXTENSOES_CONVERSAO_WEBP = {".jpg", ".jpeg", ".png", ".webp"}

LIMITES_DIMENSAO_DESTINO: dict[str, int] = {
    "logo": 512,
    "catalogo": 1200,
    "galeria": 1200,
    "banner": 1600,
    "vitrine": 1600,
    "alvara": 1800,
    "licenca_sanitaria": 1800,
    "representante_bi": 1800,
    "comprovativo_iban": 1800,
    "bi_frente": 1800,
    "bi_verso": 1800,
    "selfie_verificacao": 1200,
    "carta_conducao": 1800,
    "livrete": 1800,
    "seguro": 1800,
}


def otimizar_imagem_para_webp(
    arquivo: Any,
    *,
    destino: str = "catalogo",
    ext_atual: str = "",
    qualidade: int = 82,
) -> tuple[Any, str, str]:
    """
    Converte e redimensiona uma imagem enviada para formato WebP otimizado.
    Devolve `(arquivo_otimizado, nova_extensao, novo_content_type)`.
    Em caso de vídeo, PDF, GIF animado ou falha, devolve o ficheiro original intacto.
    """
    nome_orig = getattr(arquivo, "name", "upload.bin") or "upload.bin"
    ext = (ext_atual or os.path.splitext(nome_orig)[1]).lower()
    ct_orig = getattr(arquivo, "content_type", "application/octet-stream") or "application/octet-stream"

    if ext not in EXTENSOES_CONVERSAO_WEBP:
        return arquivo, ext, ct_orig

    try:
        from PIL import Image, ImageOps
    except ImportError:
        return arquivo, ext, ct_orig

    try:
        if hasattr(arquivo, "seek"):
            arquivo.seek(0)
        raw_bytes = arquivo.read()
        if hasattr(arquivo, "seek"):
            arquivo.seek(0)
        if not raw_bytes:
            return arquivo, ext, ct_orig

        with Image.open(io.BytesIO(raw_bytes)) as img:
            if getattr(img, "is_animated", False):
                return arquivo, ext, ct_orig

            img = ImageOps.exif_transpose(img)
            max_dim = LIMITES_DIMENSAO_DESTINO.get(destino.strip().lower(), 1200)
            w, h = img.size
            redimensionada = w > max_dim or h > max_dim
            if redimensionada:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img = img.convert("RGBA")
            elif img.mode != "RGB":
                img = img.convert("RGB")

            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=qualidade, method=4)
            webp_bytes = buf.getvalue()

        # Mantém original se já era WebP e não houve redução nem redimensionamento
        if ext == ".webp" and not redimensionada and len(webp_bytes) >= len(raw_bytes):
            return arquivo, ext, "image/webp"

        base_name = os.path.splitext(os.path.basename(nome_orig))[0] or "imagem"
        novo_nome = f"{base_name}.webp"
        novo_arquivo = SimpleUploadedFile(novo_nome, webp_bytes, content_type="image/webp")
        logger.debug(
            "Imagem '%s' otimizada para WebP (%d KB -> %d KB, destino=%s).",
            nome_orig,
            len(raw_bytes) // 1024,
            len(webp_bytes) // 1024,
            destino,
        )
        return novo_arquivo, ".webp", "image/webp"
    except Exception as exc:
        logger.warning("Falha ao otimizar '%s' para WebP (%s); mantendo original.", nome_orig, exc)
        if hasattr(arquivo, "seek"):
            try:
                arquivo.seek(0)
            except Exception:
                pass
        return arquivo, ext, ct_orig
