"""
Estúdio e Motor de Personalização Visual Dinâmica do Painel Admin Personalizado.
Suporta 7 presets completos, contraste WCAG 2.1 automático, persistência global em BD
(support.Parametro: 'ADMIN_THEME_CONFIG' / 'ADMIN_THEME_COLOR') e cookies de sessão.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from django.http import HttpRequest

HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
FONT_FAMILY_RE = re.compile(r"^[A-Za-z0-9\s,'\"-]+$")

DEFAULT_THEME_CONFIG: dict[str, str] = {
    "theme_preset": "red",
    "primary_hex": "#EA1D2C",
    "primary_contrast": "#FFFFFF",
    "font_color_heading": "#111827",
    "font_color_default": "#1F2937",
    "font_color_subtle": "#6B7280",
    "font_family": "'Inter', system-ui, -apple-system, sans-serif",
    "background_body": "#F8FAFC",
    "background_sidebar": "#FFFFFF",
    "background_cards": "#FFFFFF",
    "background_header": "#FFFFFF",
    "icons_color": "#EA1D2C",
    "border_radius": "0.75rem",
    "dark_mode": "light",
}

RICH_THEME_PRESETS: dict[str, dict[str, Any]] = {
    "red": {
        "name": "Ango_Ifood Oficial",
        "description": "Vermelho institucional vibrante, superfícies claras e máximo contraste.",
        "primary_hex": "#EA1D2C",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#111827",
        "font_color_default": "#1F2937",
        "font_color_subtle": "#6B7280",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#F8FAFC",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#EA1D2C",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
    "emerald": {
        "name": "Esmeralda Logística",
        "description": "Verde esmeralda sustentável com tons naturais para despacho e frotas.",
        "primary_hex": "#10B981",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#064E3B",
        "font_color_default": "#065F46",
        "font_color_subtle": "#047857",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#F0FDF4",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#10B981",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
    "blue": {
        "name": "Azul Corporativo",
        "description": "Estilo clássico financeiro e bancário de alta solidez e legibilidade.",
        "primary_hex": "#2563EB",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#0F172A",
        "font_color_default": "#1E293B",
        "font_color_subtle": "#64748B",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#F8FAFC",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#2563EB",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
    "purple": {
        "name": "Roxo Tech & Inovação",
        "description": "Visual moderno voltado a tecnologia, produto e auditoria avançada.",
        "primary_hex": "#7C3AED",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#2E1065",
        "font_color_default": "#3B0764",
        "font_color_subtle": "#6D28D9",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#FAF5FF",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#7C3AED",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
    "amber": {
        "name": "Âmbar Restaurante",
        "description": "Tons quentes de gastronomia para gestão de cardápios e operações.",
        "primary_hex": "#F59E0B",
        "primary_contrast": "#111827",
        "font_color_heading": "#451A03",
        "font_color_default": "#78350F",
        "font_color_subtle": "#92400E",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#FFFBEB",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#D97706",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
    "midnight": {
        "name": "Midnight AMOLED (Modo Noturno Total)",
        "description": "Fundo negro profundo com acentos ciano para operações noturnas e baixa fadiga.",
        "primary_hex": "#0EA5E9",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#F8FAFC",
        "font_color_default": "#E2E8F0",
        "font_color_subtle": "#94A3B8",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#0B0F19",
        "background_sidebar": "#111827",
        "background_cards": "#1F2937",
        "background_header": "#111827",
        "icons_color": "#38BDF8",
        "border_radius": "0.75rem",
        "dark_mode": "dark",
    },
    "bronze": {
        "name": "Café & Bronze Luxo",
        "description": "Harmonia de tons café e bronze com elegância sóbria e alto conforto visual.",
        "primary_hex": "#B45309",
        "primary_contrast": "#FFFFFF",
        "font_color_heading": "#1C1917",
        "font_color_default": "#292524",
        "font_color_subtle": "#78716C",
        "font_family": "'Inter', system-ui, -apple-system, sans-serif",
        "background_body": "#FAFAF9",
        "background_sidebar": "#FFFFFF",
        "background_cards": "#FFFFFF",
        "background_header": "#FFFFFF",
        "icons_color": "#B45309",
        "border_radius": "0.75rem",
        "dark_mode": "light",
    },
}

THEME_PRESETS = {
    key: {"name": val["name"], "hex": val["primary_hex"]}
    for key, val in RICH_THEME_PRESETS.items()
}


def sanitize_hex(val: str | None, fallback: str) -> str:
    """Valida e normaliza um código hexadecimal para evitar CSS injection."""
    if not val:
        return fallback
    cleaned = str(val).strip()
    if HEX_RE.match(cleaned):
        return cleaned.upper()
    return fallback


def hex_to_rgb(hex_code: str) -> tuple[int, int, int]:
    """Converte código hexadecimal (#RRGGBB ou #RGB) para tupla (R, G, B)."""
    clean = (hex_code or "").strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(c * 2 for c in clean)
    if len(clean) != 6:
        return (234, 29, 44)
    try:
        return tuple(int(clean[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return (234, 29, 44)


def _blend_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(int(round(a + (b - a) * factor)) for a, b in zip(c1, c2))  # type: ignore[return-value]


def get_contrast_color(hex_code: str) -> str:
    """Calcula luminância relativa (WCAG 2.1) e retorna #FFFFFF ou #111827."""
    r, g, b = hex_to_rgb(hex_code)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#111827" if luminance > 0.55 else "#FFFFFF"


def get_full_theme_config(request: HttpRequest | None = None) -> dict[str, str]:
    """
    Resolve a configuração visual completa respeitando a hierarquia:
    1. Query Params (?admin_color=... ou ?admin_theme=...)
    2. Cookie individual do operador
    3. Parâmetro global persistido na BD ('ADMIN_THEME_CONFIG' / 'ADMIN_THEME_COLOR')
    4. Variáveis de ambiente
    5. Default institucional Ango_Ifood
    """
    config: dict[str, str] = dict(DEFAULT_THEME_CONFIG)

    try:
        from apps.support.models import Parametro

        p_json = Parametro.objects.filter(chave="ADMIN_THEME_CONFIG").first()
        if p_json and p_json.valor:
            db_data = json.loads(p_json.valor)
            if isinstance(db_data, dict):
                for k, v in db_data.items():
                    if k in config and v is not None:
                        config[k] = str(v)
        else:
            p_simple = Parametro.objects.filter(chave="ADMIN_THEME_COLOR").first()
            if p_simple and p_simple.valor:
                val = str(p_simple.valor).strip()
                if val.lower() in RICH_THEME_PRESETS:
                    config.update({k: str(v) for k, v in RICH_THEME_PRESETS[val.lower()].items()})
                    config["theme_preset"] = val.lower()
                elif HEX_RE.match(val):
                    config["primary_hex"] = val.upper()
                    config["icons_color"] = val.upper()
                    config["primary_contrast"] = get_contrast_color(val)
    except Exception:
        pass

    env_theme = os.environ.get("DJANGO_ADMIN_THEME")
    env_primary = os.environ.get("DJANGO_ADMIN_PRIMARY_COLOR")
    if env_theme and env_theme.lower() in RICH_THEME_PRESETS:
        config.update({k: str(v) for k, v in RICH_THEME_PRESETS[env_theme.lower()].items()})
        config["theme_preset"] = env_theme.lower()
    if env_primary and HEX_RE.match(env_primary.strip()):
        clean = env_primary.strip().upper()
        config["primary_hex"] = clean
        config["icons_color"] = clean
        config["primary_contrast"] = get_contrast_color(clean)

    if request and hasattr(request, "COOKIES"):
        cookie_cfg = request.COOKIES.get("custom_admin_theme_config") or request.COOKIES.get("django_admin_theme_config")
        if cookie_cfg:
            try:
                cookie_data = json.loads(cookie_cfg)
                if isinstance(cookie_data, dict):
                    for k, v in cookie_data.items():
                        if k in config and v is not None:
                            config[k] = str(v)
            except Exception:
                pass
        else:
            cookie_color = request.COOKIES.get("custom_admin_color") or request.COOKIES.get("django_admin_color")
            cookie_theme = request.COOKIES.get("custom_admin_theme") or request.COOKIES.get("django_admin_theme")
            if cookie_color and HEX_RE.match(cookie_color.strip()):
                clean = cookie_color.strip().upper()
                config["primary_hex"] = clean
                config["icons_color"] = clean
                config["primary_contrast"] = get_contrast_color(clean)
            elif cookie_theme and cookie_theme.lower() in RICH_THEME_PRESETS:
                config.update({k: str(v) for k, v in RICH_THEME_PRESETS[cookie_theme.lower()].items()})
                config["theme_preset"] = cookie_theme.lower()

    if request and hasattr(request, "GET"):
        url_theme = request.GET.get("admin_theme")
        url_color = request.GET.get("admin_color")
        if url_theme and url_theme.lower() in RICH_THEME_PRESETS:
            config.update({k: str(v) for k, v in RICH_THEME_PRESETS[url_theme.lower()].items()})
            config["theme_preset"] = url_theme.lower()
        if url_color and HEX_RE.match(url_color.strip()):
            clean = url_color.strip().upper()
            config["primary_hex"] = clean
            config["icons_color"] = clean
            config["primary_contrast"] = get_contrast_color(clean)

    # Sanitização estrita de todas as propriedades hexadecimais e raio
    hex_keys = (
        "primary_hex",
        "primary_contrast",
        "font_color_heading",
        "font_color_default",
        "font_color_subtle",
        "background_body",
        "background_sidebar",
        "background_cards",
        "background_header",
        "icons_color",
    )
    for k in hex_keys:
        config[k] = sanitize_hex(config.get(k), DEFAULT_THEME_CONFIG[k])

    allowed_radii = {"0.375rem", "0.5rem", "0.75rem", "1rem", "9999px"}
    if config.get("border_radius") not in allowed_radii:
        config["border_radius"] = DEFAULT_THEME_CONFIG["border_radius"]

    font_val = (config.get("font_family") or "").strip()
    if not font_val or not FONT_FAMILY_RE.match(font_val):
        config["font_family"] = DEFAULT_THEME_CONFIG["font_family"]

    return config


def save_full_theme_config(config_dict: dict[str, Any], global_save: bool = True) -> bool:
    """Persiste a configuração completa do tema na tabela support.Parametro."""
    cleaned: dict[str, str] = {}
    for key, val in config_dict.items():
        if val is not None:
            cleaned[key] = str(val).strip()

    if not global_save:
        return True

    try:
        from apps.support.models import Parametro

        json_str = json.dumps(cleaned, ensure_ascii=False)
        Parametro.objects.update_or_create(
            chave="ADMIN_THEME_CONFIG",
            defaults={
                "nome": "Configuração Visual Total do Painel Admin",
                "valor": json_str,
                "unidade": "JSON Config",
                "ambito": "SISTEMA",
            },
        )
        if "primary_hex" in cleaned:
            Parametro.objects.update_or_create(
                chave="ADMIN_THEME_COLOR",
                defaults={
                    "nome": "Cor Visual Primária do Painel Admin",
                    "valor": cleaned["primary_hex"],
                    "unidade": "HEX",
                    "ambito": "SISTEMA",
                },
            )
        return True
    except Exception:
        return False


def set_admin_theme(theme_name_or_hex: str) -> bool:
    """Ativa um dos 7 presets ou aplica uma cor primária HEX globalmente."""
    val = (theme_name_or_hex or "").strip()
    if val.lower() in RICH_THEME_PRESETS:
        preset_cfg = dict(RICH_THEME_PRESETS[val.lower()])
        preset_cfg["theme_preset"] = val.lower()
        return save_full_theme_config(preset_cfg, global_save=True)
    if HEX_RE.match(val):
        clean = val.upper()
        cfg = dict(DEFAULT_THEME_CONFIG)
        cfg["theme_preset"] = "custom"
        cfg["primary_hex"] = clean
        cfg["icons_color"] = clean
        cfg["primary_contrast"] = get_contrast_color(clean)
        return save_full_theme_config(cfg, global_save=True)
    return False


def list_available_themes() -> list[dict[str, str]]:
    """Lista todos os presets disponíveis com metadados visuais."""
    return [
        {
            "id": key,
            "name": str(data["name"]),
            "description": str(data["description"]),
            "hex": str(data["primary_hex"]),
            "bg": str(data["background_body"]),
            "text": str(data["font_color_heading"]),
            "dark_mode": str(data.get("dark_mode", "light")),
        }
        for key, data in RICH_THEME_PRESETS.items()
    ]


def render_dynamic_theme_css(request: HttpRequest | None = None) -> str:
    """Gera a folha de estilos CSS dinâmica nativa para o Painel Admin Personalizado."""
    cfg = get_full_theme_config(request)
    primary = cfg["primary_hex"]
    contrast = cfg["primary_contrast"]
    pr, pg, pb = hex_to_rgb(primary)
    hr, hg, hb = _blend_rgb((pr, pg, pb), (0, 0, 0), 0.16)
    hover_hex = f"#{hr:02x}{hg:02x}{hb:02x}"

    is_dark = cfg.get("dark_mode") == "dark" or sum(hex_to_rgb(cfg["background_body"])) < 360
    border_col = "#334155" if is_dark else "#E2E8F0"
    surface_alt = "#0F172A" if is_dark else "#F1F5F9"
    soft_primary = f"rgba({pr}, {pg}, {pb}, 0.12)"

    return f"""/* Ango_Ifood — Tema Dinâmico do Painel Admin Personalizado */
:root {{
  --ca-primary: {primary};
  --ca-primary-hover: {hover_hex};
  --ca-primary-contrast: {contrast};
  --ca-primary-soft: {soft_primary};
  --ca-bg-body: {cfg["background_body"]};
  --ca-bg-sidebar: {cfg["background_sidebar"]};
  --ca-bg-cards: {cfg["background_cards"]};
  --ca-bg-header: {cfg["background_header"]};
  --ca-surface-alt: {surface_alt};
  --ca-text-heading: {cfg["font_color_heading"]};
  --ca-text-default: {cfg["font_color_default"]};
  --ca-text-subtle: {cfg["font_color_subtle"]};
  --ca-icons: {cfg["icons_color"]};
  --ca-border: {border_col};
  --ca-radius: {cfg["border_radius"]};
  --ca-font: {cfg["font_family"]};
}}
"""
