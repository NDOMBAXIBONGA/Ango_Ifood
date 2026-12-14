"""
Backend WhiteNoise personalizado com minificação automática de CSS/JS durante collectstatic.
Mantém os ficheiros fonte legíveis em `static/` e grava versões minificadas + .gz + .br
em `staticfiles/` sem alterar nomes de URL ou quebrar o Service Worker / PWA.
"""
from __future__ import annotations

import logging
import os

from whitenoise.storage import CompressedStaticFilesStorage

logger = logging.getLogger("core.static_storage")


class MinifiedCompressedStaticFilesStorage(CompressedStaticFilesStorage):
    """
    Minifica `.css` (via rcssmin) e `.js` (via rjsmin) na pasta de destino (`staticfiles/`)
    antes de gerar ficheiros comprimidos GZip (.gz) e Brotli (.br).
    """

    def post_process(self, paths, dry_run=False, **options):
        if not dry_run:
            self._minify_collected_assets(paths)
        yield from super().post_process(paths, dry_run=dry_run, **options)

    def _minify_collected_assets(self, paths) -> None:
        try:
            import rcssmin
        except ImportError:
            rcssmin = None
        try:
            import rjsmin
        except ImportError:
            rjsmin = None

        if rcssmin is None and rjsmin is None:
            return

        for path in paths:
            lower = str(path).lower()
            if lower.endswith(".min.css") or lower.endswith(".min.js"):
                continue
            full_path = self.path(path)
            if not os.path.isfile(full_path):
                continue

            if lower.endswith(".css") and rcssmin is not None:
                try:
                    with open(full_path, "r", encoding="utf-8") as f:
                        src = f.read()
                    minified = rcssmin.cssmin(src)
                    if minified and len(minified) < len(src):
                        with open(full_path, "w", encoding="utf-8") as f:
                            f.write(minified)
                except Exception as exc:
                    logger.debug("Aviso ao minificar CSS %s: %s", path, exc)

            elif lower.endswith(".js") and rjsmin is not None:
                try:
                    with open(full_path, "r", encoding="utf-8") as f:
                        src = f.read()
                    minified = rjsmin.jsmin(src)
                    if minified and len(minified) < len(src):
                        with open(full_path, "w", encoding="utf-8") as f:
                            f.write(minified)
                except Exception as exc:
                    logger.debug("Aviso ao minificar JS %s: %s", path, exc)
