#!/usr/bin/env bash
# ==============================================================================
# Script de Entrada e Arranque em Produção (Render Cloud Web Service)
# Abre imediatamente a porta ${PORT:-10000} com Daphne ASGI e aplica migrações
# em segundo plano de forma não-bloqueante (zero port-scan timeout).
# ==============================================================================
set -e

echo "======================================================================"
echo "--> [Render] A iniciar Ango_Ifood Daphne ASGI na porta ${PORT:-10000}..."
echo "======================================================================"

(
  python manage.py migrate --noinput || true
) &

exec daphne -b 0.0.0.0 -p "${PORT:-10000}" --http-timeout 60 --application-close-timeout 15 config.asgi:application
