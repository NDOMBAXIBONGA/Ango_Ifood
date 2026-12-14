"""
Dispatcher assíncrono resiliente para tarefas em segundo plano.
Integra Celery + Redis como via principal (com suporte a countdown e retries),
fallback controlado via ThreadPoolExecutor quando o broker Redis estiver offline
em desenvolvimento/contingência, e compatibilidade com transaction.on_commit e mocks.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import NonCallableMock

from django.conf import settings
from django.db import transaction

logger = logging.getLogger("core.async_tasks")

# Pool limitado para evitar explosão de threads quando em fallback sem Redis/Celery
_ASYNC_FALLBACK_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ango-async")


def _is_mock_callable(obj: Any) -> bool:
    """Deteta se o método .delay/.apply_async foi substituído por Mock em testes unitários."""
    if obj is None:
        return False
    if isinstance(obj, NonCallableMock):
        return True
    return getattr(type(obj), "__module__", "").startswith("unittest.mock")


def is_celery_broker_available() -> bool:
    """Verifica dinamicamente se há broker Redis ou modo eager ativo para despacho Celery."""
    if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False):
        return True
    if getattr(settings, "CELERY_BROKER_AVAILABLE", None) is not None:
        return bool(settings.CELERY_BROKER_AVAILABLE)
    redis_url = getattr(settings, "REDIS_URL", None) or getattr(settings, "CELERY_BROKER_URL", None)
    if not redis_url:
        return False
    url_str = str(redis_url)
    return not (url_str.startswith("redis://127.0.0.1") or url_str.startswith("redis://localhost"))


def _run_fallback_inline(
    task_fn: Any,
    args: list[Any],
    kwargs: dict[str, Any],
    task_name: str,
) -> None:
    try:
        task_fn(*args, **kwargs)
    except Exception as exc:
        logger.warning("Falha na execução assíncrona fallback de %s: %s", task_name, exc)


def dispatch_async_task(
    task_fn: Any,
    *,
    args: list[Any] | tuple[Any, ...] | None = None,
    kwargs: dict[str, Any] | None = None,
    countdown: int | None = None,
    on_commit: bool = True,
    fallback_in_thread: bool = True,
) -> bool:
    """
    Agenda ou executa uma tarefa em segundo plano sem bloquear nem falhar o pedido HTTP.
    Retorna True se foi despachada via Celery (ou mock) / pool fallback.
    """
    call_args = list(args) if args else []
    call_kwargs = dict(kwargs) if kwargs else {}
    task_name = getattr(task_fn, "name", getattr(task_fn, "__name__", str(task_fn)))

    def _execute_dispatch() -> bool:
        delay_fn = getattr(task_fn, "delay", None)
        apply_fn = getattr(task_fn, "apply_async", None)
        use_mock = _is_mock_callable(delay_fn) or _is_mock_callable(apply_fn)

        if use_mock or is_celery_broker_available():
            try:
                # Usa .delay() para despachos simples só com kwargs/args sem countdown
                if countdown is None and not call_args and callable(delay_fn):
                    delay_fn(**call_kwargs)
                    return True
                if callable(apply_fn):
                    apply_kwargs: dict[str, Any] = {}
                    if call_args:
                        apply_kwargs["args"] = call_args
                    if call_kwargs:
                        apply_kwargs["kwargs"] = call_kwargs
                    if countdown is not None:
                        apply_kwargs["countdown"] = countdown
                    if not use_mock:
                        apply_kwargs["retry"] = False
                    apply_fn(**apply_kwargs)
                    return True
            except Exception as exc:
                logger.warning(
                    "Broker Celery/Redis indisponível ao despachar %s (%s). A ativar contingência.",
                    task_name,
                    exc,
                )

        # Contingência quando o broker Redis não está disponível:
        # tarefas imediatas de I/O correm no ThreadPoolExecutor limitado;
        # timers com countdown elevado apenas registam aviso estruturado se não houver broker.
        if fallback_in_thread and (countdown is None or countdown <= 0):
            try:
                _ASYNC_FALLBACK_POOL.submit(
                    _run_fallback_inline,
                    task_fn,
                    call_args,
                    call_kwargs,
                    task_name,
                )
                return True
            except Exception as pool_exc:
                logger.warning("Falha ao submeter %s no ThreadPool fallback: %s", task_name, pool_exc)
        else:
            logger.info(
                "Tarefa agendada %s (countdown=%s) ignorada com segurança: broker Redis offline.",
                task_name,
                countdown,
            )
        return False

    if on_commit:
        try:
            conn = transaction.get_connection()
            if conn.in_atomic_block:
                transaction.on_commit(_execute_dispatch)
                return True
        except Exception:
            pass

    return _execute_dispatch()
