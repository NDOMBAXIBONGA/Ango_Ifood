"""
Endpoints JSON & CSV do Painel Admin Personalizado (`/api/v1/painel-admin/...`).
Acesso estritamente restrito a contas `is_staff=True` ou `is_superuser=True`.
"""
from __future__ import annotations

import json
from typing import Any

from django.apps import apps
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from apps.custom_admin.permissions import record_audit_log, staff_required_api
from apps.custom_admin.registry import admin_registry
from apps.custom_admin.services import _is_valid_uuid, build_list_data, export_queryset_csv


def _is_fk_target_allowed(app_label: str, model_name: str) -> bool:
    if admin_registry.get(app_label, model_name):
        return True
    target_key = f"{app_label.lower()}.{model_name.lower()}"
    for cfg in admin_registry.all():
        try:
            m = cfg.get_model()
        except Exception:
            continue
        for f in m._meta.get_fields():
            rel = getattr(f, "related_model", None)
            if rel and f"{rel._meta.app_label.lower()}.{rel._meta.model_name.lower()}" == target_key:
                return True
    return False


@staff_required_api
@require_GET
def search_fk_api_view(request: HttpRequest, app_label: str, model_name: str) -> JsonResponse:
    """Pesquisa rápida para campos de relação ForeignKey dentro do catálogo governado."""
    if not _is_fk_target_allowed(app_label, model_name):
        return JsonResponse({"erro": "modelo_nao_autorizado"}, status=403)
    try:
        model = apps.get_model(app_label, model_name)
    except LookupError:
        return JsonResponse({"erro": "modelo_invalido"}, status=404)

    q_text = (request.GET.get("q") or "").strip()
    qs = model.objects.all()
    if q_text:
        q_obj = Q()
        if model._meta.pk and model._meta.pk.get_internal_type() == "UUIDField" and _is_valid_uuid(q_text):
            q_obj |= Q(pk=q_text)
        for f in model._meta.fields:
            if f.get_internal_type() in ("CharField", "EmailField", "TextField"):
                q_obj |= Q(**{f"{f.name}__icontains": q_text})
        if q_obj.children:
            qs = qs.filter(q_obj)

    items = [{"pk": str(o.pk), "label": str(o)} for o in qs[:30]]
    return JsonResponse({"results": items})


@staff_required_api
@require_POST
def inline_quick_update_api_view(request: HttpRequest, app_label: str, model_name: str, pk: str) -> JsonResponse:
    """
    Atualização rápida inline diretamente na tabela (ex.: `AppBannerDinamico`: ativo & ordem).
    """
    cfg = admin_registry.get(app_label, model_name)
    if not cfg or not cfg.list_editable:
        return JsonResponse({"erro": "edicao_inline_nao_suportada"}, status=400)

    model = cfg.get_model()
    obj = get_object_or_404(model, pk=pk)

    try:
        payload: dict[str, Any] = json.loads(request.body.decode("utf-8")) if request.body else request.POST.dict()
    except Exception:
        return JsonResponse({"erro": "json_invalido"}, status=400)

    changes: dict[str, Any] = {}
    for field_name in cfg.list_editable:
        if field_name not in payload:
            continue
        fobj = model._meta.get_field(field_name)
        itype = fobj.get_internal_type()
        old_val = getattr(obj, field_name)
        raw_val = payload[field_name]
        if itype == "BooleanField":
            new_val = bool(raw_val) if isinstance(raw_val, bool) else str(raw_val).lower() in ("1", "true", "on", "sim")
        elif itype in (
            "IntegerField",
            "PositiveIntegerField",
            "BigIntegerField",
            "PositiveBigIntegerField",
            "SmallIntegerField",
            "PositiveSmallIntegerField",
        ):
            try:
                new_val = int(raw_val)
            except (TypeError, ValueError):
                return JsonResponse({"erro": f"Valor inteiro inválido para '{field_name}'."}, status=400)
            if itype in ("PositiveIntegerField", "PositiveBigIntegerField", "PositiveSmallIntegerField") and new_val < 0:
                return JsonResponse({"erro": f"'{field_name}' não pode ser negativo."}, status=400)
        else:
            new_val = str(raw_val)

        if old_val != new_val:
            setattr(obj, field_name, new_val)
            changes[field_name] = {"antes": old_val, "depois": new_val}

    if changes:
        obj.save()
        record_audit_log(
            request,
            app_label=cfg.app_label,
            model_name=cfg.model_name,
            object_id=obj.pk,
            object_repr=str(obj),
            action_type="UPDATE",
            message=f"Edição rápida inline em {cfg.title}: {', '.join(changes.keys())}.",
            changes=changes,
        )

    return JsonResponse({"sucesso": True, "pk": str(obj.pk), "alteracoes": changes})


@staff_required_api
@require_POST
def parametro_rollback_api_view(request: HttpRequest, history_pk: str) -> JsonResponse:
    """Executa rollback em 1-clique de um `ParametroHistorico`."""
    ParametroHistorico = apps.get_model("support", "ParametroHistorico")
    hist = get_object_or_404(ParametroHistorico, pk=history_pk)

    hist.reverter(utilizador_solicitante=str(request.user))
    param = hist.parametro
    param.refresh_from_db()
    record_audit_log(
        request,
        app_label="support",
        model_name="parametro",
        object_id=param.pk,
        object_repr=str(param),
        action_type="ROLLBACK",
        message=f"Parâmetro '{param.chave}' revertido para versão v{hist.versao} (atual v{param.versao}).",
        changes={"snapshot_id": str(hist.pk), "versao_restaurada": hist.versao, "nova_versao": param.versao},
    )
    return JsonResponse(
        {
            "sucesso": True,
            "chave": param.chave,
            "nova_versao": param.versao,
            "valor": param.valor,
            "mensagem": f"Parâmetro '{param.chave}' revertido com sucesso para v{hist.versao}!",
        }
    )


@staff_required_api
@require_GET
def export_csv_api_view(request: HttpRequest, app_label: str, model_name: str) -> HttpResponse:
    """Exporta registos filtrados ou selecionados em CSV UTF-8 BOM (;)."""
    cfg = admin_registry.get(app_label, model_name)
    if not cfg:
        return JsonResponse({"erro": "modelo_nao_encontrado"}, status=404)

    ids_raw = (request.GET.get("ids") or "").strip()
    if ids_raw:
        id_list = [i.strip() for i in ids_raw.split(",") if i.strip()]
        qs = cfg.get_model().objects.filter(pk__in=id_list)
    else:
        qs = build_list_data(request, cfg)["queryset"]
    return export_queryset_csv(request, cfg, qs)
