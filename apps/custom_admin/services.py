"""
Motor de Serviços do Painel Admin Personalizado:
- Pesquisa segura (incl. UUID/FK), filtros, ordenação e paginação;
- Formulários dinâmicos completos (incl. GeoDjango Point/Polygon, Uploads, M2M, JSON, Senhas);
- Inlines editáveis (ParceiroLoja, GrupoOpcao, Pedido, LinhaPedido) e histórico read-only (Parametro);
- Exportação CSV UTF-8 BOM (;) compatível com Excel;
- Regras de governança (Singleton, Imutabilidade Financeira, Proteção contra Exclusão, Soft Delete, Rollback);
- Ações em massa de domínio com registo em core.AdminAuditLog.
"""
from __future__ import annotations

import csv
import json
import re
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.apps import apps
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import models, transaction
from django.db.models import Q, QuerySet
from django.http import HttpRequest, HttpResponse, StreamingHttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime, parse_time

from apps.custom_admin.permissions import get_client_ip, record_audit_log
from apps.custom_admin.registry import InlineConfig, ModelConfig


CSV_FORMULA_RE = re.compile(r"^[+\-][A-Za-z=(]")


def _sanitize_csv_cell(val: str) -> str:
    """Previne CSV/Formula Injection no Excel sem corromper telemóveis (+244) ou coordenadas (-8.83)."""
    if not val:
        return ""
    if val[0] in ("=", "@", "\t", "\r") or CSV_FORMULA_RE.match(val):
        return f"'{val}"
    return val


def _is_valid_uuid(value: str) -> bool:
    try:
        uuid.UUID(str(value).strip())
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def _json_safe(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, Decimal):
        return str(val)
    if isinstance(val, uuid.UUID):
        return str(val)
    if isinstance(val, models.Model):
        return str(val.pk)
    if hasattr(val, "isoformat"):
        return val.isoformat()
    if isinstance(val, (list, tuple)):
        return [_json_safe(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return str(val)


def format_geo_value(val: Any) -> str:
    """Formata um campo GeoDjango Point/Polygon para exibição legível e editável."""
    if not val:
        return ""
    try:
        geom_type = getattr(val, "geom_type", "")
        if geom_type == "Point":
            return f"{val.y:.6f}, {val.x:.6f}"
        if hasattr(val, "wkt"):
            return str(val.wkt)
    except Exception:
        pass
    return str(val)


def parse_geo_input(internal_type: str, raw_val: str) -> Any:
    """
    Converte entrada textual ('lat, lng', WKT ou GeoJSON) em geometria GeoDjango SRID 4326.
    """
    clean = (raw_val or "").strip()
    if not clean:
        return None
    from django.contrib.gis.geos import GEOSGeometry, Point

    if internal_type == "PointField" and "," in clean and not clean.startswith("{") and not clean.upper().startswith("POINT"):
        parts = [p.strip() for p in clean.split(",")]
        if len(parts) == 2:
            try:
                lat = float(parts[0])
                lng = float(parts[1])
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    raise ValidationError("Coordenadas fora dos limites válidos (lat [-90..90], lng [-180..180]).")
                return Point(lng, lat, srid=4326)
            except ValueError as exc:
                raise ValidationError("Formato de coordenadas inválido. Use 'lat, lng' (ex.: -8.8383, 13.2344).") from exc

    try:
        geom = GEOSGeometry(clean, srid=4326)
        if geom.srid is None:
            geom.srid = 4326
        return geom
    except Exception as exc:
        raise ValidationError(f"Geometria inválida ({internal_type}): {exc}") from exc


def get_model_field_map(model: type[models.Model]) -> dict[str, Any]:
    """Mapeia nome de campo para objeto Field do Django."""
    fmap: dict[str, Any] = {}
    for f in model._meta.get_fields():
        if hasattr(f, "get_internal_type") and not getattr(f, "auto_created", False):
            fmap[f.name] = f
    return fmap


def get_column_header(model: type[models.Model], col: str) -> str:
    """Retorna rótulo legível para uma coluna da lista."""
    fmap = get_model_field_map(model)
    if col in fmap:
        return str(getattr(fmap[col], "verbose_name", col)).capitalize()
    return col.replace("_", " ").capitalize()


def format_cell_data(obj: models.Model, col: str, cfg: ModelConfig) -> dict[str, Any]:
    """
    Extrai e formata dados de uma célula da tabela de listagem (suporta badges, bools,
    datas, geo, FKs, previews de banners/parâmetros e properties).
    """
    raw = getattr(obj, col, None)
    if callable(raw):
        try:
            raw = raw()
        except Exception:
            raw = None

    # Preview especial para AppBannerDinamico (título com miniatura)
    if cfg.key == "support.appbannerdinamico" and col == "titulo":
        img_url = getattr(obj, "url_imagem_final", None) or ""
        return {
            "kind": "banner_title",
            "text": str(raw or "(Sem Título)"),
            "image_url": str(img_url),
            "bg_hex": getattr(obj, "cor_fundo_hex", "#EA1D2C") or "#EA1D2C",
        }

    # Preview especial para Parametro
    if cfg.key == "support.parametro" and col == "valor":
        tipo = getattr(obj, "tipo_dado", "")
        resolved = raw
        try:
            if hasattr(obj, "get_valor_resolvido"):
                resolved = obj.get_valor_resolvido()
        except Exception:
            pass
        if tipo == "COLOR_HEX" and raw and str(raw).strip().startswith("#"):
            return {"kind": "color", "text": str(raw).strip(), "hex": str(raw).strip()}
        if tipo == "BOOLEAN":
            return {"kind": "boolean", "bool_val": bool(resolved), "text": "Ativo" if resolved else "Inativo"}
        if tipo == "FILE_ASSET":
            f_obj = getattr(obj, "ficheiro_asset", None)
            if f_obj:
                try:
                    return {"kind": "link", "text": "Visualizar Ficheiro", "url": f_obj.url}
                except Exception:
                    pass
        txt = str(resolved if resolved is not None else (raw or "-"))
        return {"kind": "text", "text": (txt[:48] + "...") if len(txt) > 50 else (txt or "-")}

    # Badges declarativos
    if col in cfg.badge_fields:
        val_str = str(raw or "-")
        tone = cfg.badge_fields[col].get(val_str, "neutral")
        disp_fn = getattr(obj, f"get_{col}_display", None)
        label = str(disp_fn()) if callable(disp_fn) else val_str
        return {"kind": "badge", "text": label, "tone": tone}

    if isinstance(raw, bool):
        return {"kind": "boolean", "bool_val": raw, "text": "Sim" if raw else "Não"}

    if raw is None or raw == "":
        return {"kind": "text", "text": "-"}

    if hasattr(raw, "geom_type"):
        return {"kind": "text", "text": format_geo_value(raw)}

    if hasattr(raw, "strftime"):
        try:
            if isinstance(raw, datetime):
                dt_val = timezone.localtime(raw) if timezone.is_aware(raw) else raw
                return {"kind": "text", "text": dt_val.strftime("%d/%m/%Y %H:%M")}
            if isinstance(raw, date):
                return {"kind": "text", "text": raw.strftime("%d/%m/%Y")}
            return {"kind": "text", "text": raw.strftime("%H:%M")}
        except Exception:
            return {"kind": "text", "text": str(raw)}

    if isinstance(raw, Decimal):
        return {"kind": "text", "text": f"{raw:,.2f}"}

    if isinstance(raw, models.Model):
        return {"kind": "text", "text": str(raw)}

    txt = str(raw)
    if col == "id" and len(txt) > 14:
        return {"kind": "code", "text": f"#{txt[:8].upper()}", "title": txt}

    return {"kind": "text", "text": (txt[:77] + "...") if len(txt) > 80 else txt}


def _resolve_filter_options(model: type[models.Model], cfg: ModelConfig, request: HttpRequest) -> list[dict[str, Any]]:
    """Constrói filtros laterais/superiores equivalentes a `list_filter`."""
    filters_ui: list[dict[str, Any]] = []
    fmap = get_model_field_map(model)

    for flt in cfg.list_filter:
        current_val = request.GET.get(f"f_{flt}", "")
        if "__" in flt:
            # Filtro em relação FK (ex.: item__loja, pedido__estado)
            parts = flt.split("__")
            rel_model = model
            target_field = None
            for idx, part in enumerate(parts):
                rfmap = get_model_field_map(rel_model)
                fobj = rfmap.get(part)
                if not fobj:
                    break
                if idx == len(parts) - 1:
                    target_field = fobj
                elif getattr(fobj, "related_model", None):
                    rel_model = fobj.related_model
            if target_field is None:
                continue
            label = f"{parts[0].capitalize()} ({getattr(target_field, 'verbose_name', parts[-1])})"
            opts = _extract_options_for_field(target_field)
        else:
            fobj = fmap.get(flt)
            if not fobj:
                continue
            label = str(getattr(fobj, "verbose_name", flt)).capitalize()
            opts = _extract_options_for_field(fobj)

        if opts:
            filters_ui.append(
                {
                    "param": f"f_{flt}",
                    "field": flt,
                    "label": label,
                    "current": current_val,
                    "options": opts,
                }
            )
    return filters_ui


def _extract_options_for_field(fobj: Any) -> list[dict[str, str]]:
    itype = fobj.get_internal_type()
    if getattr(fobj, "choices", None):
        return [{"value": str(k), "label": str(v)} for k, v in fobj.choices]
    if itype == "BooleanField":
        return [{"value": "1", "label": "Sim"}, {"value": "0", "label": "Não"}]
    if itype in ("DateTimeField", "DateField"):
        return [
            {"value": "today", "label": "Hoje"},
            {"value": "7d", "label": "Últimos 7 dias"},
            {"value": "30d", "label": "Últimos 30 dias"},
        ]
    if getattr(fobj, "related_model", None):
        rel_qs = fobj.related_model.objects.all()[:60]
        return [{"value": str(o.pk), "label": str(o)} for o in rel_qs]
    return []


def build_list_data(request: HttpRequest, cfg: ModelConfig) -> dict[str, Any]:
    """Constrói queryset filtrado/pesquisado/ordenado/paginado e estrutura tabular para a vista de lista."""
    model = cfg.get_model()
    fmap = get_model_field_map(model)
    qs: QuerySet = model.objects.all()

    # Select related automático para chaves estrangeiras exibidas
    fk_cols = [
        f.name
        for f in model._meta.fields
        if f.get_internal_type() in ("ForeignKey", "OneToOneField")
    ]
    if fk_cols:
        qs = qs.select_related(*fk_cols[:6])

    # Pesquisa
    q_text = (request.GET.get("q") or "").strip()
    if q_text and cfg.search_fields:
        q_obj = Q()
        for sf in cfg.search_fields:
            base_name = sf.split("__")[0]
            base_field = fmap.get(base_name)
            # Evita erro de sintaxe UUID quando utilizador pesquisa texto normal
            if sf == "id" or (base_field and base_field.get_internal_type() == "UUIDField" and "__" not in sf):
                if _is_valid_uuid(q_text):
                    q_obj |= Q(**{sf: q_text})
                continue
            if "__id" in sf:
                if _is_valid_uuid(q_text):
                    q_obj |= Q(**{sf: q_text})
                continue
            q_obj |= Q(**{f"{sf}__icontains": q_text})
        if q_obj.children:
            qs = qs.filter(q_obj)

    # Filtros (com resiliência a parâmetros inválidos para evitar HTTP 500)
    for flt in cfg.list_filter:
        val = (request.GET.get(f"f_{flt}") or "").strip()
        if not val:
            continue
        try:
            if val in ("today", "7d", "30d"):
                now = timezone.now()
                if val == "today":
                    qs = qs.filter(**{f"{flt}__date": now.date()})
                elif val == "7d":
                    qs = qs.filter(**{f"{flt}__gte": now - timedelta(days=7)})
                elif val == "30d":
                    qs = qs.filter(**{f"{flt}__gte": now - timedelta(days=30)})
            elif val in ("0", "1") and flt in fmap and fmap[flt].get_internal_type() == "BooleanField":
                qs = qs.filter(**{flt: val == "1"})
            else:
                qs = qs.filter(**{flt: val})
        except (ValueError, ValidationError):
            continue

    # Ordenação
    sort_param = (request.GET.get("sort") or "").strip()
    valid_sort_fields = {f.name for f in model._meta.fields}
    if sort_param and sort_param.lstrip("-") in valid_sort_fields:
        qs = qs.order_by(sort_param)
    elif cfg.ordering:
        safe_ord = [o for o in cfg.ordering if o.lstrip("-").split("__")[0] in valid_sort_fields]
        if safe_ord:
            qs = qs.order_by(*safe_ord)
        else:
            qs = qs.order_by(model._meta.pk.name)
    elif not qs.ordered:
        qs = qs.order_by(model._meta.pk.name)

    total_count = qs.count()
    paginator = Paginator(qs, cfg.per_page)
    page_num = request.GET.get("page") or 1
    page_obj = paginator.get_page(page_num)

    cols = cfg.list_display or [f.name for f in model._meta.fields[:6]]
    headers = []
    for col in cols:
        headers.append(
            {
                "name": col,
                "label": get_column_header(model, col),
                "sortable": col in valid_sort_fields,
                "active_sort": "asc" if sort_param == col else ("desc" if sort_param == f"-{col}" else ""),
                "next_sort": f"-{col}" if sort_param == col else col,
            }
        )

    rows = []
    for obj in page_obj.object_list:
        cells = []
        for col in cols:
            if col in cfg.list_editable:
                fobj = fmap.get(col)
                itype = fobj.get_internal_type() if fobj else "CharField"
                cells.append(
                    {
                        "col": col,
                        "editable": True,
                        "input_type": "checkbox" if itype == "BooleanField" else "number",
                        "raw_value": getattr(obj, col, ""),
                    }
                )
            else:
                cell = format_cell_data(obj, col, cfg)
                cell["col"] = col
                cell["editable"] = False
                cells.append(cell)
        rows.append(
            {
                "pk": str(obj.pk),
                "str": str(obj),
                "cells": cells,
            }
        )

    qd_no_page = request.GET.copy()
    qd_no_page.pop("page", None)
    qd_no_sort = request.GET.copy()
    qd_no_sort.pop("sort", None)
    qd_no_sort.pop("page", None)
    qd_export = request.GET.copy()
    qd_export.pop("page", None)

    return {
        "queryset": qs,
        "page_obj": page_obj,
        "total_count": total_count,
        "headers": headers,
        "rows": rows,
        "filters": _resolve_filter_options(model, cfg, request),
        "q": q_text,
        "sort": sort_param,
        "query_no_page": qd_no_page.urlencode(),
        "query_no_sort": qd_no_sort.urlencode(),
        "query_export": qd_export.urlencode(),
    }


def export_queryset_csv(request: HttpRequest, cfg: ModelConfig, qs: QuerySet) -> StreamingHttpResponse:
    """Exporta qualquer tabela para CSV em streaming UTF-8 BOM compatível com Excel."""
    import io

    model = cfg.get_model()
    fields = model._meta.fields
    headers = [str(f.verbose_name) for f in fields]
    field_names = [f.name for f in fields]

    def _csv_stream():
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.writer(buf, delimiter=";")
        writer.writerow(headers)
        yield buf.getvalue()

        count = 0
        for obj in qs[:5000].iterator(chunk_size=500):
            buf.seek(0)
            buf.truncate(0)
            row = []
            for fname in field_names:
                val = getattr(obj, fname, "")
                if callable(val):
                    val = val()
                elif hasattr(val, "geom_type"):
                    val = format_geo_value(val)
                row.append(_sanitize_csv_cell(str(val) if val is not None else ""))
            writer.writerow(row)
            count += 1
            yield buf.getvalue()

        record_audit_log(
            request,
            app_label=cfg.app_label,
            model_name=cfg.model_name,
            action_type="EXPORT",
            message=f"Exportação CSV de {count} registo(s) de {cfg.title}.",
        )

    response = StreamingHttpResponse(_csv_stream(), content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="{cfg.model_name}_export.csv"'
    return response


def _build_field_descriptor(fobj: Any, obj: models.Model | None, cfg: ModelConfig, is_create: bool, post_data: Any = None) -> dict[str, Any]:
    fname = fobj.name
    itype = fobj.get_internal_type()
    ro_set = set(cfg.readonly_fields)
    is_ro = cfg.immutable or (fname in ro_set) or not getattr(fobj, "editable", True)
    # Protege alteração de PK após criação
    if not is_create and getattr(fobj, "primary_key", False):
        is_ro = True

    raw_val = None
    if post_data is not None and not is_ro:
        if itype == "BooleanField":
            raw_val = fname in post_data
        elif itype == "ManyToManyField":
            raw_val = post_data.getlist(fname)
        else:
            raw_val = post_data.get(fname)
    elif obj is not None:
        if itype == "ManyToManyField":
            raw_val = [str(x) for x in getattr(obj, fname).values_list("pk", flat=True)]
        elif itype in ("ForeignKey", "OneToOneField"):
            raw_val = str(getattr(obj, f"{fname}_id") or "")
        else:
            raw_val = getattr(obj, fname, None)
    else:
        default_v = fobj.get_default() if fobj.has_default() else None
        raw_val = default_v() if callable(default_v) else default_v

    # Formatação para input HTML
    display_val: Any = raw_val
    choices_list: list[dict[str, Any]] = []
    file_url = ""
    input_type = "text"

    if is_ro:
        input_type = "readonly"
        if itype in ("ForeignKey", "OneToOneField") and obj is not None:
            display_val = str(getattr(obj, fname, None) or "-")
        elif itype == "JSONField" and raw_val is not None:
            display_val = json.dumps(raw_val, ensure_ascii=False, indent=2) if not isinstance(raw_val, str) else raw_val
        elif hasattr(raw_val, "geom_type"):
            display_val = format_geo_value(raw_val)
        elif hasattr(raw_val, "strftime"):
            val_dt = timezone.localtime(raw_val) if timezone.is_aware(raw_val) else raw_val
            display_val = val_dt.strftime("%d/%m/%Y %H:%M:%S")
        elif isinstance(raw_val, bool):
            display_val = "Sim" if raw_val else "Não"
        else:
            display_val = "-" if raw_val in (None, "") else str(raw_val)
    elif getattr(fobj, "choices", None):
        input_type = "select"
        choices_list = [{"value": str(k), "label": str(v)} for k, v in fobj.choices]
        display_val = "" if raw_val is None else str(raw_val)
    elif itype in ("ForeignKey", "OneToOneField"):
        input_type = "select"
        rel_model = fobj.related_model
        rel_qs = rel_model.objects.all()[:200]
        choices_list = [{"value": str(r.pk), "label": str(r)} for r in rel_qs]
        if obj is not None and raw_val:
            if not any(c["value"] == str(raw_val) for c in choices_list):
                cur_rel = getattr(obj, fname, None)
                if cur_rel:
                    choices_list.insert(0, {"value": str(cur_rel.pk), "label": str(cur_rel)})
        display_val = "" if raw_val is None else str(raw_val)
    elif itype == "ManyToManyField":
        input_type = "m2m"
        rel_model = fobj.related_model
        rel_qs = rel_model.objects.all()[:500]
        choices_list = [{"value": str(r.pk), "label": str(r)} for r in rel_qs]
        display_val = [str(x) for x in (raw_val or [])]
    elif itype == "BooleanField":
        input_type = "checkbox"
        display_val = bool(raw_val)
    elif itype in ("TextField",):
        input_type = "textarea"
        display_val = "" if raw_val is None else str(raw_val)
    elif itype == "JSONField":
        input_type = "json"
        if isinstance(raw_val, str):
            display_val = raw_val
        elif raw_val is None:
            display_val = "{}"
        else:
            display_val = json.dumps(raw_val, ensure_ascii=False, indent=2)
    elif itype in ("IntegerField", "PositiveIntegerField", "BigIntegerField", "PositiveBigIntegerField", "SmallIntegerField", "PositiveSmallIntegerField"):
        input_type = "number"
        display_val = "" if raw_val is None else str(raw_val)
    elif itype in ("DecimalField", "FloatField"):
        input_type = "decimal"
        display_val = "" if raw_val is None else str(raw_val)
    elif itype == "EmailField":
        input_type = "email"
        display_val = "" if raw_val is None else str(raw_val)
    elif itype == "URLField":
        input_type = "url"
        display_val = "" if raw_val is None else str(raw_val)
    elif itype == "DateTimeField":
        input_type = "datetime"
        if hasattr(raw_val, "strftime"):
            dt_v = timezone.localtime(raw_val) if timezone.is_aware(raw_val) else raw_val
            display_val = dt_v.strftime("%Y-%m-%dT%H:%M")
        else:
            display_val = "" if raw_val is None else str(raw_val)
    elif itype == "DateField":
        input_type = "date"
        if hasattr(raw_val, "strftime"):
            display_val = raw_val.strftime("%Y-%m-%d")
        else:
            display_val = "" if raw_val is None else str(raw_val)
    elif itype == "TimeField":
        input_type = "time"
        if hasattr(raw_val, "strftime"):
            display_val = raw_val.strftime("%H:%M")
        else:
            display_val = "" if raw_val is None else str(raw_val)
    elif itype in ("FileField", "ImageField"):
        input_type = "file"
        if obj is not None:
            f_val = getattr(obj, fname, None)
            try:
                if f_val and hasattr(f_val, "url"):
                    file_url = str(f_val.url)
            except Exception:
                pass
        display_val = str(raw_val or "")
    elif itype in ("PointField", "PolygonField", "MultiPolygonField", "GeometryField"):
        input_type = "geo"
        display_val = format_geo_value(raw_val) if not isinstance(raw_val, str) else raw_val
    else:
        input_type = "text"
        display_val = "" if raw_val is None else str(raw_val)

    is_required = not getattr(fobj, "blank", False) and not getattr(fobj, "null", False) and itype != "BooleanField" and not is_ro

    return {
        "name": fname,
        "label": str(getattr(fobj, "verbose_name", fname)).capitalize(),
        "help_text": str(getattr(fobj, "help_text", "") or ""),
        "input_type": input_type,
        "itype": itype,
        "value": display_val,
        "choices": choices_list,
        "required": is_required,
        "readonly": is_ro,
        "null": bool(getattr(fobj, "null", False)),
        "blank": bool(getattr(fobj, "blank", False)),
        "file_url": file_url,
    }


def build_form_sections(
    cfg: ModelConfig,
    obj: models.Model | None = None,
    post_data: Any = None,
) -> list[dict[str, Any]]:
    """Agrupa todos os descritores de campos em secções (fieldsets)."""
    model = cfg.get_model()
    fmap = get_model_field_map(model)
    is_create = obj is None
    excluded = set(cfg.exclude_fields)

    # Caso especial: Criação de CustomUser com password1 & password2
    if is_create and cfg.key == "accounts.customuser":
        create_fields = ["telemovel", "email", "nome", "tipo_utilizador", "estado", "is_staff", "is_superuser", "is_active"]
        descriptors = [_build_field_descriptor(fmap[fn], None, cfg, True, post_data) for fn in create_fields if fn in fmap]
        descriptors.insert(
            3,
            {
                "name": "password1",
                "label": "Palavra-passe",
                "help_text": "Mínimo 8 caracteres.",
                "input_type": "password",
                "itype": "CharField",
                "value": "",
                "choices": [],
                "required": True,
                "readonly": False,
                "null": False,
                "blank": False,
                "file_url": "",
            },
        )
        descriptors.insert(
            4,
            {
                "name": "password2",
                "label": "Confirmar Palavra-passe",
                "help_text": "Repita a palavra-passe exatamente.",
                "input_type": "password",
                "itype": "CharField",
                "value": "",
                "choices": [],
                "required": True,
                "readonly": False,
                "null": False,
                "blank": False,
                "file_url": "",
            },
        )
        return [{"title": "Criar Nova Conta de Utilizador", "description": "", "fields": descriptors}]

    used: set[str] = set()
    sections: list[dict[str, Any]] = []

    if cfg.fieldsets:
        for title, field_names, desc in cfg.fieldsets:
            sec_fields = []
            for fn in field_names:
                if fn in excluded or fn not in fmap:
                    continue
                if is_create and getattr(fmap[fn], "auto_now_add", False):
                    continue
                if is_create and fn in ("id", "criado_em", "atualizado_em", "data_criacao", "data_atualizacao") and not fmap[fn].editable:
                    continue
                sec_fields.append(_build_field_descriptor(fmap[fn], obj, cfg, is_create, post_data))
                used.add(fn)
            if sec_fields:
                sections.append({"title": title, "description": desc, "fields": sec_fields})

    remaining = []
    for fname, fobj in fmap.items():
        if fname in used or fname in excluded:
            continue
        if fobj.get_internal_type() in ("AutoField", "BigAutoField"):
            continue
        if is_create and not getattr(fobj, "editable", True):
            continue
        remaining.append(_build_field_descriptor(fobj, obj, cfg, is_create, post_data))

    if remaining:
        sections.append(
            {
                "title": "Dados do Registo" if not sections else "Outros Campos",
                "description": "",
                "fields": remaining,
            }
        )
    return sections


def _coerce_field_value(fobj: Any, raw: Any, files_data: Any, current_obj: models.Model | None, post_data: Any) -> tuple[bool, Any]:
    """Converte entrada POST/FILES para valor Python compatível com o modelo. Retorna (alterar?, valor)."""
    fname = fobj.name
    itype = fobj.get_internal_type()

    if itype == "BooleanField":
        return True, fname in post_data

    if itype in ("FileField", "ImageField"):
        if f"clear_{fname}" in post_data:
            return True, None
        if files_data and fname in files_data:
            return True, files_data[fname]
        return False, None

    str_val = "" if raw is None else str(raw).strip()
    if str_val == "":
        if getattr(fobj, "null", False):
            return True, None
        if itype in ("CharField", "TextField", "EmailField", "URLField", "SlugField"):
            return True, ""
        if getattr(fobj, "blank", False):
            if itype == "JSONField":
                return True, {}
            return True, None
        raise ValidationError(f"O campo '{fobj.verbose_name}' é obrigatório.")

    if itype in ("ForeignKey", "OneToOneField"):
        rel_obj = fobj.related_model.objects.filter(pk=str_val).first()
        if not rel_obj:
            raise ValidationError(f"Valor de referência inválido para '{fobj.verbose_name}'.")
        return True, rel_obj

    if itype in ("IntegerField", "PositiveIntegerField", "BigIntegerField", "PositiveBigIntegerField", "SmallIntegerField", "PositiveSmallIntegerField"):
        try:
            int_val = int(str_val)
        except ValueError as exc:
            raise ValidationError(f"'{fobj.verbose_name}' requer um número inteiro.") from exc
        if itype in ("PositiveIntegerField", "PositiveBigIntegerField", "PositiveSmallIntegerField") and int_val < 0:
            raise ValidationError(f"'{fobj.verbose_name}' não pode ser negativo.")
        return True, int_val

    if itype == "FloatField":
        try:
            return True, float(str_val.replace(",", "."))
        except ValueError as exc:
            raise ValidationError(f"'{fobj.verbose_name}' requer um número válido.") from exc

    if itype == "DecimalField":
        try:
            return True, Decimal(str_val.replace(",", "."))
        except (InvalidOperation, ValueError) as exc:
            raise ValidationError(f"'{fobj.verbose_name}' requer um valor decimal válido.") from exc

    if itype == "JSONField":
        try:
            return True, json.loads(str_val)
        except json.JSONDecodeError as exc:
            raise ValidationError(f"JSON inválido em '{fobj.verbose_name}': {exc}") from exc

    if itype == "DateTimeField":
        dt = parse_datetime(str_val)
        if not dt:
            raise ValidationError(f"Data/hora inválida em '{fobj.verbose_name}'.")
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_default_timezone())
        return True, dt

    if itype == "DateField":
        d = parse_date(str_val)
        if not d:
            raise ValidationError(f"Data inválida em '{fobj.verbose_name}'.")
        return True, d

    if itype == "TimeField":
        t = parse_time(str_val)
        if not t:
            raise ValidationError(f"Hora inválida em '{fobj.verbose_name}'.")
        return True, t

    if itype in ("PointField", "PolygonField", "MultiPolygonField", "GeometryField"):
        return True, parse_geo_input(itype, str_val)

    return True, str_val


def build_inlines_context(cfg: ModelConfig, parent_obj: models.Model | None) -> list[dict[str, Any]]:
    """Constrói os dados dos inlines associados ao registo pai."""
    if parent_obj is None:
        return []
    inlines_ctx = []
    for idx_in, inline in enumerate(cfg.inlines):
        child_model = apps.get_model(inline.model_label)
        fmap = get_model_field_map(child_model)
        qs = child_model.objects.filter(**{inline.fk_name: parent_obj})
        if inline.ordering:
            qs = qs.order_by(*inline.ordering)

        rows = []
        for child in qs[:100]:
            cells = []
            for fn in inline.fields:
                fobj = fmap.get(fn)
                if not fobj:
                    continue
                is_ro = (not inline.can_add and not inline.can_delete) or (fn in inline.readonly_fields) or not fobj.editable
                fake_cfg = ModelConfig(
                    app_label=child._meta.app_label,
                    model_name=child._meta.model_name,
                    section="",
                    title="",
                    readonly_fields=list(inline.readonly_fields),
                    immutable=(not inline.can_add and not inline.can_delete),
                )
                cells.append(_build_field_descriptor(fobj, child, fake_cfg, False))
            rows.append({"pk": str(child.pk), "cells": cells, "obj": child})

        new_template_fields = []
        if inline.can_add:
            fake_create_cfg = ModelConfig(
                app_label=child_model._meta.app_label,
                model_name=child_model._meta.model_name,
                section="",
                title="",
                readonly_fields=[],
            )
            for fn in inline.fields:
                fobj = fmap.get(fn)
                if fobj and fobj.editable:
                    new_template_fields.append(_build_field_descriptor(fobj, None, fake_create_cfg, True))

        headers = [get_column_header(child_model, fn) for fn in inline.fields if fn in fmap]
        inlines_ctx.append(
            {
                "key": f"in_{idx_in}",
                "model_label": inline.model_label,
                "title": inline.title,
                "headers": headers,
                "rows": rows,
                "can_add": inline.can_add,
                "can_delete": inline.can_delete,
                "is_history_rollback": inline.is_history_rollback,
                "new_fields": new_template_fields,
            }
        )
    return inlines_ctx


def _save_inlines(cfg: ModelConfig, parent_obj: models.Model, post_data: Any, files_data: Any) -> int:
    """Processa criação, atualização e remoção de registos filhos dos inlines."""
    mutations = 0
    for idx_in, inline in enumerate(cfg.inlines):
        if not inline.can_add and not inline.can_delete:
            continue
        child_model = apps.get_model(inline.model_label)
        fmap = get_model_field_map(child_model)
        prefix = f"in_{idx_in}"

        # 1. Atualizar ou remover linhas existentes
        existing_pks = post_data.getlist(f"{prefix}__existing_pks")
        for c_pk in existing_pks:
            child = child_model.objects.filter(pk=c_pk, **{inline.fk_name: parent_obj}).first()
            if not child:
                continue
            if inline.can_delete and post_data.get(f"{prefix}__row_{c_pk}__DELETE") == "on":
                child.delete()
                mutations += 1
                continue
            for fn in inline.fields:
                if fn in inline.readonly_fields or fn not in fmap or not fmap[fn].editable:
                    continue
                fobj = fmap[fn]
                post_key = f"{prefix}__row_{c_pk}__{fn}"
                if fobj.get_internal_type() == "BooleanField":
                    setattr(child, fn, post_key in post_data)
                elif post_key in post_data:
                    should_set, val = _coerce_field_value(fobj, post_data.get(post_key), files_data, child, {fn: post_data.get(post_key)})
                    if should_set:
                        setattr(child, fn, val)
            child.save()
            mutations += 1

        # 2. Novas linhas adicionadas dinamicamente no frontend
        if inline.can_add:
            new_indices = post_data.getlist(f"{prefix}__new_indices")
            for n_idx in new_indices:
                has_any_val = False
                for fn in inline.fields:
                    val_str = (post_data.get(f"{prefix}__new_{n_idx}__{fn}") or "").strip()
                    if val_str:
                        has_any_val = True
                        break
                if not has_any_val:
                    continue
                new_child = child_model(**{inline.fk_name: parent_obj})
                for fn in inline.fields:
                    fobj = fmap.get(fn)
                    if not fobj or not fobj.editable:
                        continue
                    post_key = f"{prefix}__new_{n_idx}__{fn}"
                    if fobj.get_internal_type() == "BooleanField":
                        setattr(new_child, fn, post_key in post_data)
                    else:
                        should_set, val = _coerce_field_value(
                            fobj,
                            post_data.get(post_key, ""),
                            files_data,
                            None,
                            {fn: post_data.get(post_key, "")} if post_key in post_data else {},
                        )
                        if should_set:
                            setattr(new_child, fn, val)
                new_child.save()
                mutations += 1
    return mutations


def save_model_record(
    request: HttpRequest,
    cfg: ModelConfig,
    obj: models.Model | None,
    post_data: Any,
    files_data: Any = None,
) -> models.Model:
    """
    Valida, persiste um registo (criação ou edição), processa inlines, cria snapshot
    de Parametro se aplicável e grava trilha de auditoria em core.AdminAuditLog.
    """
    model = cfg.get_model()
    is_create = obj is None

    if cfg.immutable and not (is_create and getattr(request.user, "is_superuser", False)):
        raise PermissionDenied("Registos financeiros ou de auditoria são 100% imutáveis.")
    if is_create and not cfg.can_add:
        raise PermissionDenied("A criação manual de registos está bloqueada para este modelo.")
    if is_create and cfg.is_singleton and model.objects.exists():
        raise PermissionDenied("Este modelo é Singleton; já existe uma configuração ativa.")

    with transaction.atomic():
        # Caso especial: criação de CustomUser com palavra-passe e proteção de escalação de privilégio
        if is_create and cfg.key == "accounts.customuser":
            if ("is_superuser" in post_data) and not getattr(request.user, "is_superuser", False):
                raise PermissionDenied("Apenas um Superuser pode criar contas com privilégio de Superuser.")

            p1 = post_data.get("password1") or ""
            p2 = post_data.get("password2") or ""
            if not p1 or p1 != p2:
                raise ValidationError("As duas palavras-passe não coincidem ou estão vazias.")
            validate_password(p1)

            telemovel = (post_data.get("telemovel") or "").strip() or None
            email = (post_data.get("email") or "").strip().lower() or None
            nome = (post_data.get("nome") or "").strip()
            tipo = post_data.get("tipo_utilizador") or "CLIENTE"
            estado = post_data.get("estado") or "ATIVO"

            obj = model.objects.create_user(
                telemovel=telemovel,
                email=email,
                nome=nome,
                password=p1,
                tipo_utilizador=tipo,
                estado=estado,
                is_staff=("is_staff" in post_data),
                is_superuser=("is_superuser" in post_data),
                is_active=("is_active" in post_data),
            )
            record_audit_log(
                request,
                app_label=cfg.app_label,
                model_name=cfg.model_name,
                object_id=obj.pk,
                object_repr=str(obj),
                action_type="CREATE",
                message=f"Conta '{obj}' criada via Painel Admin Personalizado.",
                changes={"tipo_utilizador": tipo, "is_staff": obj.is_staff, "is_superuser": obj.is_superuser},
            )
            return obj

        target = model() if is_create else obj
        assert target is not None

        if not is_create and cfg.key == "accounts.customuser":
            actor_is_super = bool(getattr(request.user, "is_superuser", False))
            if getattr(target, "is_superuser", False) and not actor_is_super:
                raise PermissionDenied("Apenas um Superuser pode editar outra conta Superuser.")
            if ("is_superuser" in post_data) and not getattr(target, "is_superuser", False) and not actor_is_super:
                raise PermissionDenied("Apenas um Superuser pode conceder privilégio de Superuser.")
            if str(target.pk) == str(request.user.pk) and "is_active" not in post_data:
                raise ValidationError("Não pode desativar a sua própria conta ativa.")

        fmap = get_model_field_map(model)
        ro_set = set(cfg.readonly_fields)
        excluded = set(cfg.exclude_fields)

        # Snapshot prévio para diff de auditoria e ParametroHistorico
        before_vals: dict[str, Any] = {}
        if not is_create:
            for fn in fmap:
                if fmap[fn].get_internal_type() != "ManyToManyField":
                    before_vals[fn] = _json_safe(getattr(target, fn, None))

        if not is_create and cfg.key == "support.parametro":
            antigo = model.objects.get(pk=target.pk)
            snapshot = {
                "valor": antigo.valor,
                "valor_numerico": str(antigo.valor_numerico) if antigo.valor_numerico else None,
                "valor_booleano": antigo.valor_booleano,
                "valor_json": antigo.valor_json,
                "tipo_dado": antigo.tipo_dado,
                "categoria": antigo.categoria,
            }

        m2m_pending: list[tuple[str, list[str]]] = []
        changes: dict[str, Any] = {}

        for fname, fobj in fmap.items():
            if fname in ro_set or fname in excluded or not getattr(fobj, "editable", True):
                continue
            if not is_create and getattr(fobj, "primary_key", False):
                continue
            if is_create and fname not in post_data and fname not in (files_data or {}) and fobj.get_internal_type() not in ("BooleanField", "ManyToManyField"):
                if fobj.has_default() or getattr(fobj, "primary_key", False):
                    continue

            itype = fobj.get_internal_type()
            if not is_create and fname not in post_data and fname not in (files_data or {}) and itype not in ("BooleanField", "ManyToManyField"):
                continue
            if itype == "ManyToManyField":
                m2m_pending.append((fname, post_data.getlist(fname)))
                continue

            should_set, new_val = _coerce_field_value(
                fobj,
                post_data.get(fname),
                files_data,
                target if not is_create else None,
                post_data,
            )
            if should_set:
                old_repr = before_vals.get(fname)
                setattr(target, fname, new_val)
                new_repr = _json_safe(new_val)
                if is_create or old_repr != new_repr:
                    changes[fname] = {"antes": old_repr, "depois": new_repr}

        # Autoria automática
        if "atualizado_por" in fmap:
            target.atualizado_por = request.user
        if is_create and "criado_por" in fmap and not getattr(target, "criado_por_id", None):
            target.criado_por = request.user

        # Versionamento automático + snapshot para Parametro
        if not is_create and cfg.key == "support.parametro" and changes:
            ParametroHistorico = apps.get_model("support", "ParametroHistorico")
            old_ver = int(antigo.versao or 1)
            target.versao = old_ver + 1
            target.autor = str(request.user)
            ParametroHistorico.objects.create(
                parametro=target,
                versao=old_ver,
                snapshot_valor=snapshot,
                alterado_por=str(request.user),
                ip_origem=get_client_ip(request),
                motivo_alteracao=f"Edição via Painel Admin: {', '.join(changes.keys())}",
            )

        clean_exclude = [
            fn for fn, fobj in fmap.items()
            if fn in ro_set or fn in excluded or not getattr(fobj, "editable", True)
        ]
        target.full_clean(exclude=clean_exclude)
        target.save()

        for m2m_name, pk_list in m2m_pending:
            getattr(target, m2m_name).set(pk_list)
            changes[m2m_name] = {"total_selecionados": len(pk_list)}

        # Processar inlines na edição
        if not is_create and cfg.inlines:
            in_muts = _save_inlines(cfg, target, post_data, files_data)
            if in_muts:
                changes["_inlines_atualizados"] = in_muts

        record_audit_log(
            request,
            app_label=cfg.app_label,
            model_name=cfg.model_name,
            object_id=target.pk,
            object_repr=str(target),
            action_type="CREATE" if is_create else "UPDATE",
            message=f"{'Criado' if is_create else 'Atualizado'} {cfg.title}: {target}",
            changes=changes,
        )
        return target


def change_user_password(request: HttpRequest, user_obj: models.Model, p1: str, p2: str) -> None:
    """Altera de forma segura a palavra-passe de um CustomUser com auditoria."""
    if getattr(user_obj, "is_superuser", False) and not getattr(request.user, "is_superuser", False):
        raise PermissionDenied("Apenas um Superuser pode alterar a palavra-passe de uma conta Superuser.")
    if not p1 or p1 != p2:
        raise ValidationError("As duas palavras-passe não coincidem ou estão vazias.")
    validate_password(p1, user=user_obj)
    user_obj.set_password(p1)
    user_obj.save(update_fields=["password"])
    record_audit_log(
        request,
        app_label="accounts",
        model_name="customuser",
        object_id=user_obj.pk,
        object_repr=str(user_obj),
        action_type="PASSWORD_CHANGE",
        message=f"Palavra-passe alterada administrativamente para {user_obj}.",
    )


def delete_model_record(request: HttpRequest, cfg: ModelConfig, obj: models.Model) -> tuple[str, str]:
    """
    Aplica Soft Delete ou Eliminação Física conforme governança do modelo.
    Lança PermissionDenied em modelos protegidos, imutáveis ou Singleton.
    """
    if cfg.protected_from_deletion or cfg.immutable or cfg.is_singleton:
        raise PermissionDenied(
            f"O modelo '{cfg.title}' está protegido contra eliminação para garantir conformidade fiscal e de auditoria."
        )
    if cfg.key == "accounts.customuser":
        if str(obj.pk) == str(request.user.pk):
            raise PermissionDenied("Não pode desativar ou eliminar a sua própria conta.")
        if getattr(obj, "is_superuser", False) and not getattr(request.user, "is_superuser", False):
            raise PermissionDenied("Apenas um Superuser pode desativar uma conta Superuser.")

    obj_pk = str(obj.pk)
    obj_repr = str(obj)
    if cfg.enable_soft_delete and hasattr(obj, "is_active"):
        obj.is_active = False
        if hasattr(obj, "atualizado_por"):
            obj.atualizado_por = request.user
        obj.save()
        record_audit_log(
            request,
            app_label=cfg.app_label,
            model_name=cfg.model_name,
            object_id=obj_pk,
            object_repr=obj_repr,
            action_type="SOFT_DELETE",
            message=f"Registo '{obj_repr}' desativado logicamente (is_active=False).",
        )
        return "SOFT_DELETE", f"Registo '{obj_repr}' desativado logicamente com sucesso."

    obj.delete()
    record_audit_log(
        request,
        app_label=cfg.app_label,
        model_name=cfg.model_name,
        object_id=obj_pk,
        object_repr=obj_repr,
        action_type="DELETE",
        message=f"Registo '{obj_repr}' eliminado fisicamente.",
    )
    return "DELETE", f"Registo '{obj_repr}' eliminado com sucesso."


def execute_bulk_action(
    request: HttpRequest,
    cfg: ModelConfig,
    action_name: str,
    selected_pks: list[str],
) -> tuple[str, str] | HttpResponse:
    """Executa ações em massa de domínio, export CSV ou delete_selected."""
    model = cfg.get_model()
    qs = model.objects.filter(pk__in=selected_pks)

    if action_name == "export_to_csv":
        if not selected_pks:
            qs = build_list_data(request, cfg)["queryset"]
        return export_queryset_csv(request, cfg, qs)

    if not selected_pks:
        return "warning", "Selecione pelo menos um registo antes de executar uma ação em massa."

    count = 0
    level = "success"
    msg = ""

    with transaction.atomic():
        if action_name == "delete_selected":
            if cfg.protected_from_deletion or cfg.immutable or cfg.is_singleton:
                raise PermissionDenied(
                    f"Eliminação em massa bloqueada: '{cfg.title}' possui proteção de governança."
                )
            for obj in qs:
                delete_model_record(request, cfg, obj)
                count += 1
            return "success", f"{count} registo(s) processado(s) para eliminação/desativação."

        # Ações de Utilizadores (accounts.customuser)
        if cfg.key == "accounts.customuser":
            if action_name == "ativar_contas":
                count = qs.update(estado="ATIVO", is_active=True)
                msg = f"{count} conta(s) ativada(s) com sucesso."
            elif action_name in ("suspender_contas", "bloquear_contas"):
                if not getattr(request.user, "is_superuser", False) and qs.filter(is_superuser=True).exists():
                    raise PermissionDenied("Apenas um Superuser pode suspender ou bloquear contas Superuser.")
                qs_alvo = qs.exclude(pk=request.user.pk)
                if not qs_alvo.exists():
                    return "warning", "Não pode suspender ou bloquear a sua própria conta."
                if action_name == "suspender_contas":
                    count = qs_alvo.update(estado="SUSPENSO", is_active=False)
                    level = "warning"
                    msg = f"{count} conta(s) suspensa(s)."
                else:
                    count = qs_alvo.update(estado="SUSPENSO", is_active=False, is_staff=False)
                    level = "error"
                    msg = f"{count} conta(s) bloqueada(s) e desativada(s)."

        # Ações de Estafetas (logistics.estafeta)
        elif cfg.key == "logistics.estafeta":
            if action_name == "aprovar_onboarding":
                count = qs.update(status_onboarding="APROVADO")
                msg = f"{count} estafeta(s) aprovado(s) com sucesso."
            elif action_name == "bloquear_estafeta":
                CustomUserModel = apps.get_model("accounts", "CustomUser")
                user_ids = []
                for est_obj in qs:
                    est_obj.is_online = False
                    est_obj.status_onboarding = "PENDENTE"
                    est_obj.save(update_fields=["is_online", "status_onboarding"])
                    if est_obj.utilizador_id:
                        user_ids.append(est_obj.utilizador_id)
                    count += 1
                if user_ids:
                    CustomUserModel.objects.filter(pk__in=user_ids, is_superuser=False).update(
                        estado="SUSPENSO",
                        is_active=False,
                    )
                level = "warning"
                msg = f"{count} estafeta(s) bloqueado(s) e contas suspensas."

        # Ação de Entregas (logistics.entrega)
        elif cfg.key == "logistics.entrega" and action_name == "marcar_entregue_manual":
            EventoPedidoModel = apps.get_model("finance", "EventoPedido")
            agora = timezone.now()
            estados_terminais_ped = {"ENTREGUE", "CONCLUIDO", "CANCELADO", "REJEITADO", "REEMBOLSADO"}
            for entrega in qs.select_related("pedido"):
                entrega.estado_logistico = "ENTREGUE"
                entrega.estado_entrega = "ENTREGUE"
                if not entrega.entregue_em:
                    entrega.entregue_em = agora
                entrega.save()
                ped = getattr(entrega, "pedido", None)
                if ped and ped.estado not in estados_terminais_ped:
                    ped.estado = "ENTREGUE"
                    ped.save(update_fields=["estado", "data_atualizacao"])
                    EventoPedidoModel.objects.create(
                        pedido=ped,
                        tipo_evento="order.delivered",
                        autor=f"admin:{request.user.pk}",
                        dados_adicionais={"origem": "painel_admin_manual"},
                    )
                count += 1
            msg = f"{count} entrega(s) concluída(s) manualmente."

        # Ação Rollback 1-Clique (support.parametrohistorico)
        elif cfg.key == "support.parametrohistorico" and action_name == "reverter_para_snapshot":
            for hist in qs:
                if getattr(hist, "parametro_id", None):
                    hist.reverter(utilizador_solicitante=str(request.user))
                    count += 1
            record_audit_log(
                request,
                app_label=cfg.app_label,
                model_name=cfg.model_name,
                action_type="ROLLBACK",
                message=f"Rollback executado para {count} snapshot(s) de parâmetro.",
                changes={"pks": selected_pks},
            )
            return "success", f"{count} parâmetro(s) revertido(s) com sucesso para o snapshot histórico."

        # Ação Tokens JWT (token_blacklist.outstandingtoken)
        elif cfg.key == "token_blacklist.outstandingtoken" and action_name == "revogar_tokens":
            BlacklistedToken = apps.get_model("token_blacklist", "BlacklistedToken")
            for tok in qs:
                _, created = BlacklistedToken.objects.get_or_create(token=tok)
                if created:
                    count += 1
            msg = f"{count} token(s) JWT revogado(s) na Blacklist."

    if not msg:
        return "warning", f"Ação '{action_name}' desconhecida ou sem efeito."

    record_audit_log(
        request,
        app_label=cfg.app_label,
        model_name=cfg.model_name,
        action_type="BULK_ACTION",
        message=f"Ação em massa '{action_name}': {msg}",
        changes={"action": action_name, "selected_pks": selected_pks},
    )
    return level, msg
