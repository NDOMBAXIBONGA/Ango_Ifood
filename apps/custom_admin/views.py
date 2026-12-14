"""
Views HTML Server-Rendered do Painel Admin Personalizado (`/painel-admin/`).
Acesso estritamente reservado a contas `is_staff=True` ou `is_superuser=True`.
"""
from __future__ import annotations

import json
from typing import Any

from django.apps import apps
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.custom_admin.permissions import record_audit_log, staff_required_html
from apps.custom_admin.registry import ModelConfig, admin_registry
from apps.custom_admin.services import (
    build_form_sections,
    build_inlines_context,
    build_list_data,
    change_user_password,
    delete_model_record,
    execute_bulk_action,
    save_model_record,
)
from apps.custom_admin.theme import (
    RICH_THEME_PRESETS,
    get_contrast_color,
    get_full_theme_config,
    list_available_themes,
    render_dynamic_theme_css,
    sanitize_hex,
    save_full_theme_config,
    set_admin_theme,
)


def _get_cfg_or_404(app_label: str, model_name: str) -> ModelConfig:
    cfg = admin_registry.get(app_label, model_name)
    if cfg is None:
        raise Http404(f"Modelo '{app_label}.{model_name}' não encontrado no registo administrativo.")
    return cfg


def _base_context(request: HttpRequest, *, active_key: str = "", page_title: str = "Painel Admin") -> dict[str, Any]:
    theme_cfg = get_full_theme_config(request)
    return {
        "page_title": page_title,
        "active_key": active_key,
        "sidebar_sections": admin_registry.grouped_navigation(),
        "theme_cfg": theme_cfg,
        "theme_presets": list_available_themes(),
        "staff_timeout_seconds": int(getattr(settings, "STAFF_INACTIVITY_TIMEOUT_SECONDS", 300)),
        "current_user": request.user,
    }


@staff_required_html
def admin_dashboard_view(request: HttpRequest) -> HttpResponse:
    """Dashboard Executivo do Painel Admin Personalizado."""
    from core.models import AdminAuditLog, SystemConfiguration

    sys_cfg = SystemConfiguration.get_settings()
    Pedido = apps.get_model("orders", "Pedido")
    CustomUser = apps.get_model("accounts", "CustomUser")
    ParceiroLoja = apps.get_model("catalog", "ParceiroLoja")
    Estafeta = apps.get_model("logistics", "Estafeta")
    TicketDisputa = apps.get_model("support", "TicketDisputa")

    hoje = timezone.localdate()
    metrics = {
        "pedidos_total": Pedido.objects.count(),
        "pedidos_hoje": Pedido.objects.filter(data_criacao__date=hoje).count(),
        "utilizadores_total": CustomUser.objects.count(),
        "utilizadores_staff": CustomUser.objects.filter(Q(is_staff=True) | Q(is_superuser=True)).count(),
        "lojas_ativas": ParceiroLoja.objects.filter(estado="ATIVO").count(),
        "estafetas_online": Estafeta.objects.filter(is_online=True).count(),
        "tickets_abertos": TicketDisputa.objects.filter(estado__in=["ABERTO", "EM_ANALISE"]).count(),
        "modo_manutencao": bool(sys_cfg.modo_manutencao),
        "db_vendor": connection.vendor.upper(),
    }

    from django.core.cache import cache

    counts_cache_key = "custom_admin:dashboard_model_counts:v1"
    cached_counts = cache.get(counts_cache_key)
    if not isinstance(cached_counts, dict):
        cached_counts = {}
        for sec in admin_registry.grouped_navigation():
            for mcfg in sec["items"]:
                model_cls = mcfg.get_model()
                key = f"{mcfg.app_label}.{mcfg.model_name}"
                try:
                    cached_counts[key] = model_cls.objects.count()
                except Exception:
                    cached_counts[key] = 0
        cache.set(counts_cache_key, cached_counts, timeout=60)

    catalog_cards = []
    for sec in admin_registry.grouped_navigation():
        sec_items = []
        for mcfg in sec["items"]:
            key = f"{mcfg.app_label}.{mcfg.model_name}"
            sec_items.append({"cfg": mcfg, "count": cached_counts.get(key, 0)})
        catalog_cards.append({"title": sec["title"], "icon": sec["icon"], "items": sec_items})

    recent_logs = list(AdminAuditLog.objects.select_related("actor").all()[:15])

    ctx = {
        **_base_context(request, active_key="dashboard", page_title="Dashboard Executivo"),
        "metrics": metrics,
        "sys_cfg": sys_cfg,
        "catalog_cards": catalog_cards,
        "recent_logs": recent_logs,
        "total_registered_models": len(admin_registry.all()),
    }
    return render(request, "custom_admin/dashboard.html", ctx)


@staff_required_html
def model_list_view(request: HttpRequest, app_label: str, model_name: str) -> HttpResponse:
    """Listagem dinâmica universal para qualquer um dos 33+ modelos."""
    cfg = _get_cfg_or_404(app_label, model_name)
    model = cfg.get_model()

    if request.method == "POST":
        action_name = (request.POST.get("action") or "").strip()
        selected_pks = request.POST.getlist("selected_ids")
        if action_name:
            try:
                result = execute_bulk_action(request, cfg, action_name, selected_pks)
                if isinstance(result, HttpResponse):
                    return result
                lvl, msg = result
                getattr(messages, lvl if lvl in ("success", "warning", "error", "info") else "info")(request, msg)
                return redirect(request.get_full_path())
            except PermissionDenied as exc:
                messages.error(request, str(exc))
                list_data = build_list_data(request, cfg)
                ctx = {
                    **_base_context(request, active_key=cfg.key, page_title=cfg.title),
                    "cfg": cfg,
                    **list_data,
                    "can_create": False,
                    "can_delete_bulk": not (cfg.protected_from_deletion or cfg.immutable or cfg.is_singleton),
                    "has_active_filters": bool(list_data["q"] or any(f["current"] for f in list_data["filters"])),
                    "error_banner": str(exc),
                }
                return render(request, "custom_admin/model_list.html", ctx, status=403)

    list_data = build_list_data(request, cfg)
    can_create = cfg.can_add and not cfg.immutable
    if cfg.is_singleton and model.objects.exists():
        can_create = False

    has_active_filters = bool(list_data["q"] or any(f["current"] for f in list_data["filters"]))
    ctx = {
        **_base_context(request, active_key=cfg.key, page_title=cfg.title),
        "cfg": cfg,
        **list_data,
        "can_create": can_create,
        "can_delete_bulk": not (cfg.protected_from_deletion or cfg.immutable or cfg.is_singleton),
        "has_active_filters": has_active_filters,
    }
    return render(request, "custom_admin/model_list.html", ctx)


@staff_required_html
def model_create_view(request: HttpRequest, app_label: str, model_name: str) -> HttpResponse:
    """Criação de novo registo para qualquer modelo permitido."""
    cfg = _get_cfg_or_404(app_label, model_name)
    model = cfg.get_model()

    if cfg.is_singleton:
        existing = model.objects.first()
        if existing:
            return redirect("custom_admin:model-edit", app_label=cfg.app_label, model_name=cfg.model_name, pk=str(existing.pk))

    if not cfg.can_add or (cfg.immutable and not request.user.is_superuser):
        return render(
            request,
            "custom_admin/403_forbidden.html",
            {
                **_base_context(request, active_key=cfg.key, page_title="Criação Bloqueada"),
                "reason": f"O modelo '{cfg.title}' não permite criação manual.",
            },
            status=403,
        )

    error_msg = ""
    post_data = None

    if request.method == "POST":
        post_data = request.POST
        try:
            saved_obj = save_model_record(request, cfg, None, request.POST, request.FILES)
            messages.success(request, f"Registo '{saved_obj}' criado com sucesso.")
            return redirect("custom_admin:model-edit", app_label=cfg.app_label, model_name=cfg.model_name, pk=str(saved_obj.pk))
        except PermissionDenied as exc:
            return render(
                request,
                "custom_admin/403_forbidden.html",
                {**_base_context(request, active_key=cfg.key, page_title="Operação Negada"), "reason": str(exc)},
                status=403,
            )
        except ValidationError as exc:
            error_msg = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        except Exception as exc:
            error_msg = f"Erro ao gravar registo: {exc}"

    sections = build_form_sections(cfg, None, post_data=post_data)
    ctx = {
        **_base_context(request, active_key=cfg.key, page_title=f"Novo(a) {cfg.title}"),
        "cfg": cfg,
        "is_create": True,
        "obj": None,
        "sections": sections,
        "inlines": [],
        "can_save": True,
        "can_delete": False,
        "error_msg": error_msg,
    }
    return render(request, "custom_admin/model_form.html", ctx)


@staff_required_html
def model_detail_edit_view(request: HttpRequest, app_label: str, model_name: str, pk: str) -> HttpResponse:
    """Visualização e edição completa de registo + Inlines + ações especiais."""
    cfg = _get_cfg_or_404(app_label, model_name)
    model = cfg.get_model()
    fk_cols = [
        f.name
        for f in model._meta.fields
        if getattr(f, "many_to_one", False) or getattr(f, "one_to_one", False)
    ]
    detail_qs = model.objects.select_related(*fk_cols[:6]) if fk_cols else model.objects.all()
    obj = get_object_or_404(detail_qs, pk=pk)

    error_msg = ""
    post_data = None

    if request.method == "POST":
        if cfg.immutable:
            return render(
                request,
                "custom_admin/403_forbidden.html",
                {
                    **_base_context(request, active_key=cfg.key, page_title="Registo Imutável"),
                    "reason": f"'{cfg.title}' é um registo imutável (Read-Only) e não pode ser alterado.",
                },
                status=403,
            )
        post_data = request.POST
        try:
            saved_obj = save_model_record(request, cfg, obj, request.POST, request.FILES)
            messages.success(request, f"Alterações em '{saved_obj}' guardadas com sucesso.")
            if request.POST.get("_save_and_back") == "1":
                return redirect("custom_admin:model-list", app_label=cfg.app_label, model_name=cfg.model_name)
            return redirect("custom_admin:model-edit", app_label=cfg.app_label, model_name=cfg.model_name, pk=str(saved_obj.pk))
        except PermissionDenied as exc:
            return render(
                request,
                "custom_admin/403_forbidden.html",
                {**_base_context(request, active_key=cfg.key, page_title="Operação Negada"), "reason": str(exc)},
                status=403,
            )
        except ValidationError as exc:
            error_msg = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        except Exception as exc:
            error_msg = f"Erro ao atualizar registo: {exc}"

    sections = build_form_sections(cfg, obj, post_data=post_data)
    inlines = build_inlines_context(cfg, obj)
    can_delete = not (cfg.protected_from_deletion or cfg.immutable or cfg.is_singleton)
    can_save = not cfg.immutable

    ctx = {
        **_base_context(request, active_key=cfg.key, page_title=f"Gerir: {obj}"),
        "cfg": cfg,
        "is_create": False,
        "obj": obj,
        "obj_pk": str(obj.pk),
        "sections": sections,
        "inlines": inlines,
        "can_save": can_save,
        "can_delete": can_delete,
        "has_is_active": hasattr(obj, "is_active"),
        "is_user_model": cfg.key == "accounts.customuser",
        "is_history_model": cfg.key == "support.parametrohistorico",
        "error_msg": error_msg,
    }
    return render(request, "custom_admin/model_form.html", ctx)


@staff_required_html
@require_POST
def model_delete_view(request: HttpRequest, app_label: str, model_name: str, pk: str) -> HttpResponse:
    """Endpoint seguro POST para eliminação ou Soft Delete de registo."""
    cfg = _get_cfg_or_404(app_label, model_name)
    model = cfg.get_model()
    fk_cols = [
        f.name
        for f in model._meta.fields
        if getattr(f, "many_to_one", False) or getattr(f, "one_to_one", False)
    ]
    detail_qs = model.objects.select_related(*fk_cols[:6]) if fk_cols else model.objects.all()
    obj = get_object_or_404(detail_qs, pk=pk)

    try:
        _action, msg = delete_model_record(request, cfg, obj)
        messages.success(request, msg)
        return redirect("custom_admin:model-list", app_label=cfg.app_label, model_name=cfg.model_name)
    except PermissionDenied as exc:
        return render(
            request,
            "custom_admin/403_forbidden.html",
            {**_base_context(request, active_key=cfg.key, page_title="Eliminação Bloqueada"), "reason": str(exc)},
            status=403,
        )


@staff_required_html
def user_password_change_view(request: HttpRequest, pk: str) -> HttpResponse:
    """Formulário dedicado de alteração de palavra-passe para CustomUser."""
    cfg = _get_cfg_or_404("accounts", "customuser")
    CustomUser = cfg.get_model()
    target_user = get_object_or_404(CustomUser, pk=pk)

    error_msg = ""
    if request.method == "POST":
        p1 = request.POST.get("new_password1") or ""
        p2 = request.POST.get("new_password2") or ""
        try:
            change_user_password(request, target_user, p1, p2)
            messages.success(request, f"Palavra-passe de '{target_user}' atualizada com sucesso.")
            return redirect("custom_admin:model-edit", app_label="accounts", model_name="customuser", pk=str(target_user.pk))
        except PermissionDenied as exc:
            return render(
                request,
                "custom_admin/403_forbidden.html",
                {**_base_context(request, active_key="accounts.customuser", page_title="Operação Negada"), "reason": str(exc)},
                status=403,
            )
        except ValidationError as exc:
            error_msg = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)

    ctx = {
        **_base_context(request, active_key="accounts.customuser", page_title=f"Alterar Senha: {target_user}"),
        "cfg": cfg,
        "target_user": target_user,
        "error_msg": error_msg,
    }
    return render(request, "custom_admin/user_password.html", ctx)


@staff_required_html
def system_config_shortcut_view(request: HttpRequest) -> HttpResponse:
    """Atalho direto para editar o Singleton Global SystemConfiguration."""
    from core.models import SystemConfiguration

    cfg_obj, _ = SystemConfiguration.objects.get_or_create(pk=1)
    return model_detail_edit_view(request, "core", "systemconfiguration", str(cfg_obj.pk))


@staff_required_html
def audit_logs_view(request: HttpRequest) -> HttpResponse:
    """Explorador dedicado da trilha de auditoria `core.AdminAuditLog`."""
    from django.core.paginator import Paginator
    from django.db.models import Q
    from core.models import AdminAuditLog

    qs = AdminAuditLog.objects.select_related("actor").all()
    q_text = (request.GET.get("q") or "").strip()
    action_flt = (request.GET.get("action_type") or "").strip()
    app_flt = (request.GET.get("app_label") or "").strip()

    if q_text:
        qs = qs.filter(
            Q(actor_label__icontains=q_text)
            | Q(ip_address__icontains=q_text)
            | Q(object_id__icontains=q_text)
            | Q(object_repr__icontains=q_text)
            | Q(message__icontains=q_text)
        )
    if action_flt:
        qs = qs.filter(action_type=action_flt)
    if app_flt:
        qs = qs.filter(app_label=app_flt)

    page_obj = Paginator(qs, 40).get_page(request.GET.get("page") or 1)
    formatted_logs = []
    for log in page_obj.object_list:
        formatted_logs.append(
            {
                "obj": log,
                "changes_pretty": json.dumps(log.changes_json or {}, ensure_ascii=False, indent=2),
            }
        )

    ctx = {
        **_base_context(request, active_key="audit_logs", page_title="Trilha de Auditoria Admin"),
        "page_obj": page_obj,
        "logs": formatted_logs,
        "q": q_text,
        "action_flt": action_flt,
        "app_flt": app_flt,
        "action_choices": AdminAuditLog.ActionType.choices,
        "app_choices": [a for a in sorted(set(AdminAuditLog.objects.values_list("app_label", flat=True))) if a],
    }
    return render(request, "custom_admin/audit_logs.html", ctx)


# ==============================================================================
# ESTÚDIO DE PERSONALIZAÇÃO VISUAL & TEMAS
# ==============================================================================
@staff_required_html
def theme_studio_view(request: HttpRequest) -> HttpResponse:
    """Interface nativa do Estúdio de Personalização Visual do Painel Admin."""
    ctx = {
        **_base_context(request, active_key="theme_studio", page_title="Estúdio de Personalização Visual"),
        "saved_scope": request.GET.get("saved", ""),
    }
    return render(request, "custom_admin/theme_studio.html", ctx)


def theme_dynamic_css_view(request: HttpRequest) -> HttpResponse:
    """Folha CSS dinâmica servida em `/painel-admin/tema/dynamic.css`."""
    css = render_dynamic_theme_css(request)
    resp = HttpResponse(css, content_type="text/css; charset=utf-8")
    resp["Cache-Control"] = "no-cache, no-store, must-revalidate"
    resp["Pragma"] = "no-cache"
    resp["Expires"] = "0"
    return resp


@staff_required_html
@require_POST
def theme_save_view(request: HttpRequest) -> HttpResponse:
    """Guarda configuração customizada de tema (Global na BD ou Sessão em Cookie) com CSRF."""
    scope = (request.POST.get("scope") or "global").strip()
    primary_hex = sanitize_hex(request.POST.get("primary_hex"), "#EA1D2C")
    config_data = {
        "theme_preset": "custom",
        "primary_hex": primary_hex,
        "primary_contrast": sanitize_hex(request.POST.get("primary_contrast"), get_contrast_color(primary_hex)),
        "font_color_heading": sanitize_hex(request.POST.get("font_color_heading"), "#111827"),
        "font_color_default": sanitize_hex(request.POST.get("font_color_default"), "#1F2937"),
        "font_color_subtle": sanitize_hex(request.POST.get("font_color_subtle"), "#6B7280"),
        "background_body": sanitize_hex(request.POST.get("background_body"), "#F8FAFC"),
        "background_sidebar": sanitize_hex(request.POST.get("background_sidebar"), "#FFFFFF"),
        "background_cards": sanitize_hex(request.POST.get("background_cards"), "#FFFFFF"),
        "background_header": sanitize_hex(request.POST.get("background_header"), "#FFFFFF"),
        "icons_color": sanitize_hex(request.POST.get("icons_color"), primary_hex),
        "border_radius": request.POST.get("border_radius") or "0.75rem",
    }

    if scope == "global":
        save_full_theme_config(config_data, global_save=True)
        record_audit_log(
            request,
            app_label="support",
            model_name="parametro",
            object_id="ADMIN_THEME_CONFIG",
            object_repr="Tema Global do Painel Admin",
            action_type="THEME_CHANGE",
            message="Tema visual global personalizado guardado na base de dados.",
            changes=config_data,
        )
        messages.success(request, "Tema visual guardado globalmente em todo o sistema!")
        resp = redirect("/painel-admin/tema/?saved=global")
        for ck in ("custom_admin_theme_config", "custom_admin_color", "custom_admin_theme", "django_admin_theme_config", "django_admin_color", "django_admin_theme"):
            resp.delete_cookie(ck, path="/")
        return resp

    resp = redirect("/painel-admin/tema/?saved=session")
    resp.set_cookie(
        "custom_admin_theme_config",
        json.dumps(config_data),
        max_age=365 * 24 * 3600,
        path="/",
    )
    messages.info(request, "Tema aplicado apenas neste navegador.")
    return resp


@staff_required_html
def theme_preset_view(request: HttpRequest, theme_name: str) -> HttpResponse:
    """Ativa um preset visual de 1-clique com auditoria."""
    val = (theme_name or "").strip().lower()
    if val not in RICH_THEME_PRESETS:
        messages.warning(request, "Preset visual inválido.")
        return redirect("/painel-admin/tema/")

    set_admin_theme(val)
    record_audit_log(
        request,
        app_label="support",
        model_name="parametro",
        object_id="ADMIN_THEME_CONFIG",
        object_repr=f"Preset {val}",
        action_type="THEME_CHANGE",
        message=f"Preset visual '{val}' ativado globalmente.",
    )
    messages.success(request, f"Preset visual '{RICH_THEME_PRESETS[val]['name']}' ativado com sucesso!")
    resp = redirect("/painel-admin/tema/?saved=global")
    for ck in ("custom_admin_theme_config", "custom_admin_color", "django_admin_theme_config", "django_admin_color"):
        resp.delete_cookie(ck, path="/")
    resp.set_cookie("custom_admin_theme", val, max_age=365 * 24 * 3600, path="/")
    return resp


@staff_required_html
def kyc_verification_queue_view(request: HttpRequest) -> HttpResponse:
    """Fila de Verificação Legal (KYC Angola) para Parceiros/Lojas e Estafetas."""
    from apps.accounts.compliance import avaliar_conformidade_perfil
    from apps.catalog.models import ParceiroLoja
    from apps.logistics.models import Estafeta

    filtro = (request.GET.get("estado") or "EM_ANALISE").strip().upper()
    valid_filters = {"EM_ANALISE", "INCOMPLETO", "REJEITADO", "APROVADO", "TODOS"}
    if filtro not in valid_filters:
        filtro = "EM_ANALISE"

    from django.db.models import Count

    lojas_qs = (
        ParceiroLoja.objects.select_related("proprietario")
        .defer("poligono_cobertura")
        .order_by("-id")
    )
    estafetas_qs = Estafeta.objects.select_related("utilizador").order_by("-id")
    if filtro != "TODOS":
        lojas_qs = lojas_qs.filter(status_verificacao=filtro)
        estafetas_qs = estafetas_qs.filter(status_verificacao=filtro)

    parceiros_cards = []
    for loja in lojas_qs[:100]:
        conf = avaliar_conformidade_perfil(loja.proprietario) if loja.proprietario else None
        db = loja.dados_bancarios if isinstance(loja.dados_bancarios, dict) else {}
        parceiros_cards.append({
            "obj": loja,
            "conf": conf,
            "iban": db.get("iban", ""),
            "banco_nome": db.get("banco_nome", ""),
            "titular_conta": db.get("titular_conta", ""),
        })

    estafetas_cards = []
    for est in estafetas_qs[:100]:
        conf = avaliar_conformidade_perfil(est.utilizador) if est.utilizador else None
        estafetas_cards.append({
            "obj": est,
            "conf": conf,
        })

    lojas_counts_map = {
        row["status_verificacao"]: row["total"]
        for row in ParceiroLoja.objects.values("status_verificacao").annotate(total=Count("id"))
    }
    est_counts_map = {
        row["status_verificacao"]: row["total"]
        for row in Estafeta.objects.values("status_verificacao").annotate(total=Count("id"))
    }
    counts = {
        "em_analise": lojas_counts_map.get("EM_ANALISE", 0) + est_counts_map.get("EM_ANALISE", 0),
        "incompleto": lojas_counts_map.get("INCOMPLETO", 0) + est_counts_map.get("INCOMPLETO", 0),
        "rejeitado": lojas_counts_map.get("REJEITADO", 0) + est_counts_map.get("REJEITADO", 0),
        "aprovado": lojas_counts_map.get("APROVADO", 0) + est_counts_map.get("APROVADO", 0),
    }

    ctx = _base_context(
        request,
        active_key="kyc_verification",
        page_title="Verificação Legal (KYC Angola)",
    )
    ctx.update({
        "filtro": filtro,
        "counts": counts,
        "parceiros_cards": parceiros_cards,
        "estafetas_cards": estafetas_cards,
        "kyc_ativo": __import__("apps.accounts.compliance", fromlist=["is_kyc_angola_ativo"]).is_kyc_angola_ativo(),
    })
    return render(request, "custom_admin/kyc_verification.html", ctx)


@staff_required_html
@require_POST
def kyc_verification_decide_view(request: HttpRequest, entity_type: str, pk: str) -> HttpResponse:
    """Aprova ou solicita correção (rejeita com motivo) de um Parceiro ou Estafeta na fila KYC."""
    from apps.catalog.models import ParceiroLoja
    from apps.logistics.models import Estafeta

    acao = (request.POST.get("acao") or "").strip().lower()
    motivo = (request.POST.get("motivo") or "").strip()
    filtro_retorno = (request.POST.get("filtro") or "EM_ANALISE").strip().upper()

    if acao not in ("aprovar", "rejeitar"):
        messages.error(request, "Ação inválida.")
        return redirect(f"/painel-admin/verificacao/?estado={filtro_retorno}")

    if acao == "rejeitar" and len(motivo) < 10:
        messages.error(request, "Informe um motivo claro com pelo menos 10 caracteres ao solicitar correção.")
        return redirect(f"/painel-admin/verificacao/?estado={filtro_retorno}")

    agora = timezone.now()
    if entity_type == "parceiro":
        loja = get_object_or_404(ParceiroLoja, pk=pk)
        if acao == "aprovar":
            loja.status_verificacao = ParceiroLoja.StatusVerificacao.APROVADO
            loja.estado = ParceiroLoja.EstadoLoja.ATIVO
            loja.motivo_rejeicao = ""
            loja.verificado_por = request.user
            loja.verificado_em = agora
            loja.save(update_fields=["status_verificacao", "estado", "motivo_rejeicao", "verificado_por", "verificado_em"])
            record_audit_log(
                request,
                app_label="catalog",
                model_name="parceiroloja",
                object_id=loja.pk,
                object_repr=str(loja),
                action_type="UPDATE",
                message=f"KYC Angola APROVADO para loja '{loja.nome}' (ativada no catálogo).",
            )
            messages.success(request, f"Loja '{loja.nome}' aprovada e ativada com sucesso!")
        else:
            loja.status_verificacao = ParceiroLoja.StatusVerificacao.REJEITADO
            loja.estado = ParceiroLoja.EstadoLoja.PENDENTE
            loja.motivo_rejeicao = motivo
            loja.verificado_por = request.user
            loja.verificado_em = agora
            loja.save(update_fields=["status_verificacao", "estado", "motivo_rejeicao", "verificado_por", "verificado_em"])
            record_audit_log(
                request,
                app_label="catalog",
                model_name="parceiroloja",
                object_id=loja.pk,
                object_repr=str(loja),
                action_type="UPDATE",
                message=f"KYC Angola REJEITADO para loja '{loja.nome}': {motivo[:120]}",
            )
            messages.warning(request, f"Correção solicitada para a loja '{loja.nome}'.")
    elif entity_type == "estafeta":
        est = get_object_or_404(Estafeta.objects.select_related("utilizador"), pk=pk)
        nome_est = est.utilizador.nome if est.utilizador else str(est.id)
        if acao == "aprovar":
            est.status_verificacao = Estafeta.StatusVerificacao.APROVADO
            est.status_onboarding = Estafeta.StatusOnboarding.APROVADO
            est.motivo_rejeicao = ""
            est.verificado_por = request.user
            est.verificado_em = agora
            est.save(update_fields=["status_verificacao", "status_onboarding", "motivo_rejeicao", "verificado_por", "verificado_em"])
            record_audit_log(
                request,
                app_label="logistics",
                model_name="estafeta",
                object_id=est.pk,
                object_repr=str(est),
                action_type="UPDATE",
                message=f"KYC Angola APROVADO para estafeta '{nome_est}'.",
            )
            messages.success(request, f"Estafeta '{nome_est}' aprovado com sucesso!")
        else:
            est.status_verificacao = Estafeta.StatusVerificacao.REJEITADO
            est.status_onboarding = Estafeta.StatusOnboarding.PENDENTE
            est.is_online = False
            est.motivo_rejeicao = motivo
            est.verificado_por = request.user
            est.verificado_em = agora
            est.save(update_fields=["status_verificacao", "status_onboarding", "is_online", "motivo_rejeicao", "verificado_por", "verificado_em"])
            record_audit_log(
                request,
                app_label="logistics",
                model_name="estafeta",
                object_id=est.pk,
                object_repr=str(est),
                action_type="UPDATE",
                message=f"KYC Angola REJEITADO para estafeta '{nome_est}': {motivo[:120]}",
            )
            messages.warning(request, f"Correção solicitada para o estafeta '{nome_est}'.")
    else:
        raise Http404("Tipo de entidade inválido.")

    return redirect(f"/painel-admin/verificacao/?estado={filtro_retorno}")


@staff_required_html
@require_POST
def kyc_verification_toggle_view(request: HttpRequest) -> HttpResponse:
    """Ativa ou desativa globalmente a Verificação Legal & Documental (KYC Angola) para manutenção/testes."""
    from core.models import SystemConfiguration

    cfg = SystemConfiguration.get_settings()
    novo_estado = not bool(cfg.exigir_kyc_angola)
    cfg.exigir_kyc_angola = novo_estado
    cfg.save()

    record_audit_log(
        request,
        app_label="core",
        model_name="systemconfiguration",
        object_id=cfg.pk,
        object_repr=str(cfg),
        action_type="UPDATE",
        message=(
            "Verificação Legal & Documental (KYC Angola) ATIVADA."
            if novo_estado
            else "Verificação Legal & Documental (KYC Angola) DESATIVADA para manutenção/testes."
        ),
    )
    if novo_estado:
        messages.success(request, "🟢 Verificação Legal & Documental (KYC Angola) ATIVADA.")
    else:
        messages.warning(request, "🟡 Verificação Legal & Documental (KYC Angola) DESATIVADA (Modo Manutenção/Testes).")

    filtro = (request.POST.get("filtro") or "EM_ANALISE").strip().upper()
    return redirect(f"/painel-admin/verificacao/?estado={filtro}")
