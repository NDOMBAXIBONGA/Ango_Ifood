"""
Views e ViewSets da aplicação 'catalog':
1. `StoreDiscoveryViewSet`: Descoberta Geoespacial de Lojas com PostGIS (RN-025 a RN-030).
2. `PartnerCategoryViewSet` (`/api/v1/partner/catalog/categories/`): CRUD de categorias pelo Parceiro (RN-014, RN-020).
3. `PartnerMenuItemViewSet` (`/api/v1/partner/catalog/items/`): CRUD de itens, grupos de opções e opções pelo Parceiro,
   com validação de preços não negativos (RN-016), paridade (RN-017) e invalidação instantânea de cache + evento
   assíncrono quando `is_disponivel=False` (RN-015, RN-020).
"""
from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse

from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import (
    BooleanField,
    Case,
    Count,
    Exists,
    ExpressionWrapper,
    F,
    FloatField,
    OuterRef,
    Prefetch,
    Q,
    QuerySet,
    Sum,
    Value,
    When,
)
from django.db.models.deletion import ProtectedError
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.authentication import JWTAuthentication

from core.throttling import CatalogBrowseThrottle, CatalogTextSearchThrottle

logger = logging.getLogger(__name__)

from apps.catalog.models import (
    CategoriaItem,
    GrupoOpcao,
    HorarioFuncionamento,
    ItemMenu,
    ParceiroLoja,
)
from apps.catalog.permissions import IsActivePartner
from apps.catalog.serializers import (
    DiscoveryQueryParamsSerializer,
    HorarioFuncionamentoSerializer,
    PartnerCategoriaItemSerializer,
    PartnerItemMenuSerializer,
    PartnerStoreHoursMatrixSerializer,
    PartnerStorePauseStatusSerializer,
    StoreDiscoverySerializer,
)
from apps.catalog.tasks import (
    invalidar_cache_catalogo_imediato,
    obter_versao_catalogo_global,
    obter_versao_catalogo_loja,
    sincronizar_alteracao_item_menu_task,
)


NOMES_ARTIGOS_ESTATICOS_SEED: set[str] = {
    "Hambúrguer Artesanal Luanda Duplo",
    "Frango Grelhado no Carvão com Batata Frita",
    "Mufete Tradicional da Ilha",
    "Pizza Familiar Suprema de Luanda",
    "Pizza Familiar Suprema no Forno a Lenha",
    "Sumo Natural de Múcua / Maracujá (500ml)",
    "Pudim Caseiro de Leite Condensado",
    "Chamuças Artesanais Estaladiças (4 Unid.)",
    "Tábua de Camarão ao Alhinho & Torradas",
    "Cocktail Tropical Marginal Sunset (Sem Álcool)",
}

CATEGORIAS_ESTATICAS_SEED: set[str] = {
    "Especialidades",
    "Pizzas & Massas",
    "Bebidas & Sobremesas",
    "Entradas & Petiscos",
    "Vinhos & Cocktails",
}


def limpar_artigos_estaticos_seed(loja: ParceiroLoja | None = None) -> None:
    """
    Remove todos os artigos e destaques estáticos (seed automático legado) da base de dados,
    executando apenas 1 vez por dia via lock em cache para evitar queries em cada leitura.
    """
    try:
        if not cache.add("catalog:seed_cleaned_v1", 1, timeout=86400):
            return
        itens_estaticos_qs = ItemMenu.objects.filter(nome__in=NOMES_ARTIGOS_ESTATICOS_SEED).only("id")
        if itens_estaticos_qs.exists():
            for it in list(itens_estaticos_qs):
                try:
                    it.delete()
                except Exception:
                    # Caso esteja referenciado por um pedido antigo (PROTECT), desvincula da loja e categoria
                    it.loja = None
                    it.categoria = None
                    it.is_disponivel = False
                    it.is_destaque = False
                    it.save(update_fields=["loja", "categoria", "is_disponivel", "is_destaque"])

        # Remove categorias de seed antigas que ficaram vazias (sem itens do parceiro)
        cats_seed_qs = CategoriaItem.objects.filter(nome__in=CATEGORIAS_ESTATICAS_SEED)
        for cat in list(cats_seed_qs):
            if not ItemMenu.objects.filter(categoria=cat).exists():
                try:
                    cat.delete()
                except Exception:
                    pass
    except Exception:
        pass


def sanitizar_url_midia_absoluta(url: str | None, request: Request | None = None) -> str:
    """Garante que URLs de mídia funcionem em qualquer domínio e promove HTTP legado para HTTPS no Render."""
    if not url:
        return ""
    u = str(url).strip()
    if not u:
        return ""
    if u.startswith("/media/"):
        if request is not None:
            abs_u = request.build_absolute_uri(u)
            if "onrender.com" in abs_u and abs_u.startswith("http://"):
                return abs_u.replace("http://", "https://", 1)
            return abs_u
        return u
    if u.startswith("http://ango-ifood.onrender.com"):
        return u.replace("http://", "https://", 1)
    return u


def sanitizar_urls_vitrine(vitrine: dict[str, Any]) -> dict[str, Any]:
    """Sanitiza recursivamente todas as URLs de fotografias e vídeos da Vitrine Digital."""
    if not isinstance(vitrine, dict):
        return vitrine
    home = vitrine.get("identidade_home")
    if isinstance(home, dict):
        for k in ("hero_imagem_url", "hero_video_url", "logo_url"):
            if home.get(k):
                home[k] = sanitizar_url_midia_absoluta(home[k])
        pratos = home.get("pratos_destaque")
        if isinstance(pratos, list):
            for p in pratos:
                if isinstance(p, dict) and p.get("midia_url"):
                    p["midia_url"] = sanitizar_url_midia_absoluta(p["midia_url"])

    sobre = vitrine.get("sobre_nos")
    if isinstance(sobre, dict):
        if sobre.get("chef_foto_url"):
            sobre["chef_foto_url"] = sanitizar_url_midia_absoluta(sobre["chef_foto_url"])
        galeria = sobre.get("galeria_midia")
        if isinstance(galeria, list):
            for g in galeria:
                if isinstance(g, dict) and g.get("url"):
                    g["url"] = sanitizar_url_midia_absoluta(g["url"])
    return vitrine


def obter_ou_inicializar_vitrine_loja(loja: ParceiroLoja) -> dict[str, Any]:
    """
    Obtém ou inicializa a configuração completa da Vitrine Digital (CMS) da loja:
    1. Página Inicial (Home): Identidade visual, foto/vídeo de destaque, resumo do conceito e CTAs;
    2. Sobre Nós (A Nossa História): Trajetória, origem dos pratos, filosofia da equipa, biografia do Chef e galeria;
    3. Reservas: Configuração de agendamento de mesas online (capacidade, zonas, horários);
    4. Localização e Contacto: Morada exata, referência, telefone, WhatsApp, link GPS e redes sociais.
    Armazenado de forma persistente e transacional em `loja.dados_bancarios["vitrine_cms"]`.
    """
    dados = loja.dados_bancarios if isinstance(loja.dados_bancarios, dict) else {}
    lat = float(loja.geolocalizacao.y) if loja.geolocalizacao else -8.8368
    lng = float(loja.geolocalizacao.x) if loja.geolocalizacao else 13.2343
    contacto_padrao = loja.contacto or "+244 923 000 000"
    morada_padrao = loja.morada_texto or "Avenida 4 de Fevereiro, Marginal de Luanda, Angola"

    default_vitrine: dict[str, Any] = {
        "identidade_home": {
            "slogan": f"Sabores Autênticos & Alta Gastronomia em {loja.nome}",
            "resumo_conceito": (
                f"Bem-vindo ao {loja.nome}. Combinamos ingredientes frescos selecionados diariamente "
                "com receitas tradicionais angolanas e técnicas contemporâneas de brasa e forno, "
                "oferecendo uma experiência gastronómica memorável tanto no nosso salão como em entregas rápidas."
            ),
            "hero_imagem_url": "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?w=1200",
            "hero_video_url": "https://assets.mixkit.co/videos/preview/mixkit-frying-meat-in-a-pan-with-spices-41876-large.mp4",
            "logo_url": "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?w=400",
            "cor_destaque_hex": "#E11D48",
            "aceita_reservas": True,
            "aceita_pedidos": True,
            "pratos_destaque": [],
        },
        "sobre_nos": {
            "titulo_historia": f"A Nossa História — Tradição e Paixão desde a Fundação",
            "historia_restaurante": (
                f"Fundado no coração de Luanda, o {loja.nome} nasceu do sonho de criar um espaço onde a "
                "hospitalidade angolana se encontra com o rigor da gastronomia moderna. Ao longo dos anos, "
                "tornámo-nos ponto de encontro para famílias, reuniões de negócios e amantes da boa mesa."
            ),
            "origem_pratos": (
                "Trabalhamos diretamente com produtores agrícolas locais e pescadores artesanais da Ilha de Luanda "
                "e do Mussulo. Cada prato respeita o tempo natural de marinada e confeção em carvão vegetal."
            ),
            "filosofia_equipa": (
                "A nossa equipa acredita que cada refeição deve celebrar a cultura e o convívio. "
                "Do rigor na higiene alimentar à simpatia no atendimento, cozinhamos com alma e dedicação."
            ),
            "chef_nome": "Chef Mateus Ndombaxi",
            "chef_titulo": "Chef Executivo & Curador Gastronómico",
            "chef_biografia": (
                "Com mais de 15 anos de experiência em alta cozinha lusófona e africana, o Chef Mateus Ndombaxi "
                "lidera a cozinha com foco no equilíbrio entre aromas tradicionais angolanos (como o jindungo, "
                "a múcua e o óleo de palma artesanal) e apresentações contemporâneas."
            ),
            "chef_foto_url": "https://images.unsplash.com/photo-1577219491135-ce391730fb2c?w=600",
            "galeria_midia": [
                {
                    "tipo": "imagem",
                    "url": "https://images.unsplash.com/photo-1517248135467-4c7edcad34c4?w=800",
                    "legenda": "Salão Principal Climatizado",
                },
                {
                    "tipo": "imagem",
                    "url": "https://images.unsplash.com/photo-1555396273-367ea4eb4db5?w=800",
                    "legenda": "Preparação Artesanal na Cozinha",
                },
                {
                    "tipo": "video",
                    "url": "https://assets.mixkit.co/videos/preview/mixkit-frying-meat-in-a-pan-with-spices-41876-large.mp4",
                    "legenda": "Vídeo: Grelhados na Brasa ao Vivo",
                },
                {
                    "tipo": "imagem",
                    "url": "https://images.unsplash.com/photo-1544025162-d76694265947?w=800",
                    "legenda": "Especialidades da Casa",
                },
            ],
        },
        "config_reservas": {
            "capacidade_maxima_pessoas": 20,
            "zonas_disponiveis": [
                "Salão Principal Climatizado",
                "Esplanada / Terraço Panorâmico",
                "Sala VIP Privada (Eventos & Reuniões)",
            ],
            "horarios_disponiveis": [
                "12:00",
                "12:30",
                "13:00",
                "13:30",
                "14:00",
                "19:00",
                "19:30",
                "20:00",
                "20:30",
                "21:00",
                "21:30",
                "22:00",
            ],
            "politica_reserva": (
                "Tolerância de 15 minutos após o horário agendado. Para grupos superiores a 10 pessoas "
                "ou eventos especiais, a nossa equipa entrará em contacto para preparar a sua mesa."
            ),
        },
        "localizacao_contacto": {
            "morada_completa": morada_padrao,
            "ponto_referencia": "Próximo à Marginal de Luanda / Estacionamento Privativo disponível",
            "telefone_principal": contacto_padrao,
            "whatsapp": contacto_padrao,
            "email_contacto": "reservas@restaurante-luanda.ao",
            "instagram": "@restaurante.luanda.oficial",
            "website_url": "https://ango-ifood.onrender.com",
            "gps_link_externo": f"https://www.google.com/maps/search/?api=1&query={lat},{lng}",
            "latitude": lat,
            "longitude": lng,
        },
    }

    needs_save = False
    if "vitrine_cms" not in dados or not isinstance(dados.get("vitrine_cms"), dict):
        dados["vitrine_cms"] = default_vitrine
        needs_save = True
    else:
        vitrine_atual = dados["vitrine_cms"]
        for sec_key, sec_default in default_vitrine.items():
            if sec_key not in vitrine_atual or not isinstance(vitrine_atual.get(sec_key), dict):
                vitrine_atual[sec_key] = sec_default
                needs_save = True
            else:
                for k, v in sec_default.items():
                    if k not in vitrine_atual[sec_key]:
                        vitrine_atual[sec_key][k] = v
                        needs_save = True

        # Remove quaisquer pratos estáticos de seed guardados anteriormente em pratos_destaque
        home_sec = vitrine_atual.get("identidade_home")
        if isinstance(home_sec, dict) and isinstance(home_sec.get("pratos_destaque"), list):
            destaques_limpos = [
                d
                for d in home_sec["pratos_destaque"]
                if isinstance(d, dict)
                and str(d.get("titulo") or "").strip() not in NOMES_ARTIGOS_ESTATICOS_SEED
            ]
            if len(destaques_limpos) != len(home_sec["pratos_destaque"]):
                home_sec["pratos_destaque"] = destaques_limpos
                needs_save = True

    if "reservas_mesa" not in dados or not isinstance(dados.get("reservas_mesa"), list):
        dados["reservas_mesa"] = []
        needs_save = True

    if "mensagens_clientes" not in dados or not isinstance(dados.get("mensagens_clientes"), list):
        dados["mensagens_clientes"] = []
        needs_save = True

    if needs_save:
        loja.dados_bancarios = dados
        loja.save(update_fields=["dados_bancarios"])

    return sanitizar_urls_vitrine(dados["vitrine_cms"])


# ==============================================================================
# 1. DESCOBERTA GEOESPACIAL DE LOJAS (StoreDiscoveryViewSet - RN-025 a RN-030)
# ==============================================================================

class StoreDiscoveryPagination(PageNumberPagination):
    """
    Paginação performante para o catálogo de descoberta de lojas.
    Permite ao cliente mobile definir `page_size` até ao limite máximo de 50 lojas por página.
    """

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 50


class StoreDiscoveryViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Endpoint de Descoberta e Cobertura Geográfica de Lojas (`GET /api/v1/catalog/stores/`).
    Implementa as regras de negócio RN-025, RN-026, RN-027, RN-028, RN-029 e RN-030.

    Requisitos e Regras Técnicas:
    - RN-025: Geofencing espacial com PostGIS (`Point`, `PolygonField`, `Distance`).
      Filtra lojas cujo `poligono_cobertura` contém o ponto do cliente ou, caso ausente,
      a distância linear seja inferior ou igual ao raio máximo de entrega da loja (`raio_entrega_km`).
    - RN-026: Disponibilidade operacional dinâmica em tempo de execução via subquery SQL anotada.
      Avalia se a loja possui turno aberto no momento atual (`agora`). Se `show_closed=False` (padrão),
      omite estabelecimentos fechados; se `show_closed=True`, inclui-os empurrados para o final.
    - RN-027: Algoritmo de ranking unificado multinível:
      1. Disponibilidade (`-esta_aberta_db`);
      2. Destaque patrocinado (`-is_patrocinado`);
      3. Menor distância física calculada pelo PostGIS (`distancia`);
      4. Maior score de reputação do parceiro (`-score_reputacao`);
      5. Desempate alfabético por nome (`nome`).
    - RN-028: Filtros avançados combináveis:
      * `tipo_cozinha` / `categoria`: Filtragem por especialidade culinária ou categoria;
      * `avaliacao_min` / `score_min`: Reputação mínima do parceiro (0.00 a 5.00);
      * `entrega_gratis`: Lojas com taxa de entrega gratuita;
      * `max_eta`: Tempo estimado de entrega máximo em minutos (RN-029);
      * `q`: Busca textual por nome do restaurante, categoria ou itens do menu.
    - RN-030: Prevenção estrita de N+1 queries com `select_related("proprietario")`
      e `prefetch_related("categorias", "horarios")`.
    """

    serializer_class = StoreDiscoverySerializer
    pagination_class = StoreDiscoveryPagination
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [CatalogBrowseThrottle, CatalogTextSearchThrottle]
    queryset = ParceiroLoja.objects.none()

    def _construir_subquery_horario_aberto(self, agora: Any) -> Exists:
        """
        RN-026: Subquery SQL de alto desempenho para verificar se existe um turno de funcionamento
        aberto no momento `agora`, incluindo suporte a horários noturnos que cruzam a meia-noite
        e respeito a pausas operacionais temporárias (RN-013).
        """
        agora_local = timezone.localtime(agora) if timezone.is_aware(agora) else agora
        dia_atual = agora_local.weekday()
        dia_anterior = (dia_atual - 1) % 7
        hora_atual = agora_local.time()

        # Turno diurno padrão (ex.: 08:00 às 22:00)
        condicao_turno_diurno = (
            Q(dia_semana=dia_atual)
            & Q(hora_abertura__lte=F("hora_fecho"))
            & Q(hora_abertura__lte=hora_atual)
            & Q(hora_fecho__gte=hora_atual)
        )
        # Turno noturno que começou hoje e fecha amanhã (ex.: 18:00 às 02:00)
        condicao_turno_noturno_hoje = Q(
            dia_semana=dia_atual,
            hora_abertura__gt=F("hora_fecho"),
            hora_abertura__lte=hora_atual,
        )
        # Turno noturno que começou ontem e ainda está ativo nesta madrugada (ex.: até às 02:00)
        condicao_turno_madrugada_ontem = Q(
            dia_semana=dia_anterior,
            hora_abertura__gt=F("hora_fecho"),
            hora_fecho__gte=hora_atual,
        )
        # Sem pausa temporária ativa ou pausa cujo prazo já expirou (RN-013)
        condicao_sem_pausa_ativa = Q(is_pausa_temporaria=False) | Q(
            is_pausa_temporaria=True,
            reativacao_automatica_em__isnull=False,
            reativacao_automatica_em__lte=agora,
        )

        horarios_abertos_qs = (
            HorarioFuncionamento.objects.filter(loja=OuterRef("pk"))
            .filter(
                condicao_turno_diurno
                | condicao_turno_noturno_hoje
                | condicao_turno_madrugada_ontem
            )
            .filter(condicao_sem_pausa_ativa)
        )
        return Exists(horarios_abertos_qs)

    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """
        Executa a listagem geoespacial otimizada de lojas parceiras com geofencing PostGIS.
        """
        # 1. Validação obrigatória dos parâmetros geoespaciais e filtros
        params_serializer = DiscoveryQueryParamsSerializer(data=request.query_params)
        params_serializer.is_valid(raise_exception=True)
        params = params_serializer.validated_data

        lat: float = params["lat"]
        lng: float = params["lng"]
        show_closed: bool = params.get("show_closed", False)
        termo_pesquisa: str = (params.get("q") or "").strip()[:80]
        termo_categoria: str = (params.get("tipo_cozinha") or params.get("categoria") or "").strip()[:60]
        avaliacao_min = params.get("avaliacao_min") or params.get("score_min")
        entrega_gratis: bool = params.get("entrega_gratis", False)
        max_eta: int | None = params.get("max_eta")

        # 2. Construção do Ponto Geográfico PostGIS WGS84 (SRID 4326)
        ponto_cliente = Point(float(lng), float(lat), srid=4326)
        agora = timezone.now()

        from apps.accounts.compliance import is_kyc_angola_ativo

        kyc_ativo = is_kyc_angola_ativo()
        provincia_raw = (request.query_params.get("provincia") or "").strip()
        is_todas_provincias = provincia_raw.upper() == "TODAS"
        provincia_filtro = "" if is_todas_provincias else provincia_raw
        is_private_province = False
        if not provincia_filtro and not is_todas_provincias and getattr(request, "user", None) and request.user.is_authenticated:
            from apps.accounts.models import Morada
            morada_cli = (
                Morada.objects.filter(utilizador=request.user, is_placeholder=False)
                .exclude(provincia="")
                .order_by("-id")
                .first()
            )
            if morada_cli:
                provincia_filtro = morada_cli.provincia.strip()
                is_private_province = True

        global_ver = obter_versao_catalogo_global()
        minute_bucket = agora.strftime("%Y%m%d%H%M")
        raw_cache_sig = "|".join([
            str(global_ver),
            str(int(kyc_ativo)),
            minute_bucket,
            f"{round(lat, 4):.4f}",
            f"{round(lng, 4):.4f}",
            "1" if show_closed else "0",
            termo_pesquisa.lower(),
            termo_categoria.lower(),
            "TODAS" if is_todas_provincias else provincia_filtro.upper(),
            str(avaliacao_min or ""),
            "1" if entrega_gratis else "0",
            str(max_eta or ""),
            str(request.query_params.get("page") or "1"),
            str(request.query_params.get("page_size") or ""),
            str(request.get_host() or ""),
        ])
        stores_cache_key = f"catalog:v:{global_ver}:stores:{hashlib.md5(raw_cache_sig.encode('utf-8')).hexdigest()}"
        cache_ctrl_header = "private, max-age=30" if is_private_province else "public, max-age=30, stale-while-revalidate=60"
        cached_stores_resp = cache.get(stores_cache_key)
        if cached_stores_resp is not None:
            resp = Response(cached_stores_resp, status=status.HTTP_200_OK)
            resp["Cache-Control"] = cache_ctrl_header
            return resp

        # 3. Otimização N+1: Prefetch de categorias e horários ordenados
        prefetch_horarios = Prefetch(
            "horarios",
            queryset=HorarioFuncionamento.objects.order_by("dia_semana", "hora_abertura"),
        )
        prefetch_categorias = Prefetch(
            "categorias",
            queryset=CategoriaItem.objects.order_by("ordem_exibicao", "nome"),
        )

        # 4. Elegibilidade de estados: apenas lojas Ativas ou Pausadas (inclui Pendentes apenas se KYC estiver desativado para testes)
        estados_elegiveis = [
            ParceiroLoja.EstadoLoja.ATIVO,
            ParceiroLoja.EstadoLoja.PAUSADO,
        ]
        if not kyc_ativo:
            estados_elegiveis.append(ParceiroLoja.EstadoLoja.PENDENTE)

        is_postgis = connection.vendor == "postgresql"

        # 5. QuerySet base com Anotação Espacial e Subquery de Disponibilidade
        qs: QuerySet[ParceiroLoja] = (
            ParceiroLoja.objects.filter(estado__in=estados_elegiveis)
            .defer(
                "poligono_cobertura",
                "motivo_rejeicao",
            )
            .prefetch_related(prefetch_horarios, prefetch_categorias)
        )
        if is_postgis:
            qs = qs.annotate(
                distancia=Distance("geolocalizacao", ponto_cliente),
                raio_max_metros=ExpressionWrapper(
                    Cast(F("raio_entrega_km"), FloatField()) * Value(1000.0),
                    output_field=FloatField(),
                ),
            )

        qs = qs.annotate(
            tem_turno_aberto=self._construir_subquery_horario_aberto(agora),
            tem_algum_horario=Exists(
                HorarioFuncionamento.objects.filter(loja_id=OuterRef("pk"))
            ),
        ).annotate(
            esta_aberta_db=Case(
                When(
                    estado=ParceiroLoja.EstadoLoja.ATIVO,
                    tem_turno_aberto=True,
                    then=Value(True),
                ),
                When(
                    estado=ParceiroLoja.EstadoLoja.ATIVO,
                    tem_algum_horario=False,
                    then=Value(True),
                ),
                default=Value(False),
                output_field=BooleanField(),
            ),
        )

        # 6. Geofencing Espacial PostGIS (RN-025) — ignorado quando o utilizador pede explicitamente 'TODAS' as províncias
        if is_postgis and not is_todas_provincias:
            filtro_cobertura = (
                Q(poligono_cobertura__isnull=False, poligono_cobertura__contains=ponto_cliente)
                | Q(poligono_cobertura__isnull=True, distancia__lte=F("raio_max_metros"))
            )
            qs = qs.filter(filtro_cobertura)

        # 7. Disponibilidade Operacional (RN-026)
        if not show_closed:
            qs = qs.filter(esta_aberta_db=True)

        # 8. Filtros adicionais (RN-028)
        if termo_pesquisa:
            qs = qs.filter(
                Q(nome__icontains=termo_pesquisa)
                | Q(categorias__nome__icontains=termo_pesquisa)
                | Q(categorias__itens_categoria__nome__icontains=termo_pesquisa)
                | Q(itens__nome__icontains=termo_pesquisa)
            ).distinct()

        if termo_categoria:
            qs = qs.filter(
                Q(categorias__nome__icontains=termo_categoria)
                | Q(nome__icontains=termo_categoria)
            ).distinct()

        if provincia_filtro:
            qs = qs.filter(
                Q(provincia__iexact=provincia_filtro)
                | Q(provincia="", morada_texto__icontains=provincia_filtro)
                | Q(provincia="", dados_bancarios__vitrine_cms__localizacao_contacto__morada_completa__icontains=provincia_filtro)
            ).distinct()

        if avaliacao_min is not None:
            qs = qs.filter(score_reputacao__gte=avaliacao_min)

        if entrega_gratis:
            qs = qs.filter(is_entrega_gratis=True)

        if max_eta is not None and is_postgis:
            # RN-029: ETA = 25 min base + 3.5 min/km -> km_max = max(0.5, (max_eta - 25) / 3.5)
            raio_eta_km = max(0.5, (float(max_eta) - 25.0) / 3.5)
            raio_eta_metros = raio_eta_km * 1000.0
            qs = qs.filter(distancia__lte=raio_eta_metros)

        # 9. Algoritmo de Ranking Unificado (RN-027) e Paginação
        if is_postgis:
            ranking_order = [
                "-esta_aberta_db",
                "-is_patrocinado",
                "distancia",
                "-score_reputacao",
                "nome",
            ]
            qs = qs.order_by(*ranking_order)
            pagina = self.paginate_queryset(qs)
            lojas_pagina: list[ParceiroLoja] = list(pagina if pagina is not None else qs)
        else:
            from apps.catalog.geo_views import calcular_distancia_haversine

            candidatas = list(qs)
            lojas_filtradas: list[ParceiroLoja] = []
            max_eta_km = max(0.5, (float(max_eta) - 25.0) / 3.5) if max_eta is not None else None

            for loja in candidatas:
                if loja.geolocalizacao:
                    km = calcular_distancia_haversine(
                        float(lat),
                        float(lng),
                        float(loja.geolocalizacao.y),
                        float(loja.geolocalizacao.x),
                    )
                else:
                    km = 0.0
                loja.distancia_metros_calc = km * 1000.0  # type: ignore[attr-defined]
                raio_km = float(loja.raio_entrega_km or Decimal("7.00"))
                if not is_todas_provincias and loja.geolocalizacao and km > raio_km:
                    continue
                if max_eta_km is not None and km > max_eta_km:
                    continue
                lojas_filtradas.append(loja)

            lojas_filtradas.sort(
                key=lambda loja_obj: (
                    not bool(getattr(loja_obj, "esta_aberta_db", False)),
                    not bool(loja_obj.is_patrocinado),
                    float(getattr(loja_obj, "distancia_metros_calc", 0.0)),
                    -float(loja_obj.score_reputacao or 0),
                    loja_obj.nome,
                )
            )
            pagina = self.paginate_queryset(lojas_filtradas)
            lojas_pagina = list(pagina if pagina is not None else lojas_filtradas)

        for loja in lojas_pagina:
            aberta_cache = getattr(loja, "esta_aberta_db", None)
            if aberta_cache is not None:
                loja._cached_is_loja_aberta = bool(aberta_cache)  # type: ignore[attr-defined]

        serializer = self.get_serializer(
            lojas_pagina,
            many=True,
            context={
                **self.get_serializer_context(),
                "data_hora_atual": agora,
                "ponto_cliente": ponto_cliente,
            },
        )

        if pagina is not None:
            resp = self.get_paginated_response(serializer.data)
            cache.set(stores_cache_key, resp.data, timeout=60)
            resp["Cache-Control"] = cache_ctrl_header
            return resp

        cache.set(stores_cache_key, serializer.data, timeout=60)
        resp = Response(serializer.data, status=status.HTTP_200_OK)
        resp["Cache-Control"] = cache_ctrl_header
        return resp

    @action(detail=True, methods=["get"], url_path="menu")
    def menu(self, request: Request, pk: str | None = None) -> Response:
        """
        Endpoint público (`GET /api/v1/catalog/stores/<id>/menu/`) consumido pelo `StoreMenuScreen`
        na aplicação mobile do Cliente para listar as categorias, itens e opções da loja (RN-014, RN-015).
        Remove quaisquer artigos estáticos de seed e garante que o cliente recebe todos os artigos reais do parceiro.
        """
        limpar_artigos_estaticos_seed()

        from apps.accounts.compliance import is_kyc_angola_ativo

        loja = get_object_or_404(
            ParceiroLoja.objects.prefetch_related("horarios").exclude(estado=ParceiroLoja.EstadoLoja.SUSPENSO),
            pk=pk,
        )
        is_pending_preview = bool(loja.estado == ParceiroLoja.EstadoLoja.PENDENTE and is_kyc_angola_ativo())
        if is_pending_preview:
            user = getattr(request, "user", None)
            is_owner_or_staff = bool(
                user
                and getattr(user, "is_authenticated", False)
                and (
                    getattr(user, "is_staff", False)
                    or getattr(user, "is_superuser", False)
                    or loja.proprietario_id == user.id
                )
            )
            if not is_owner_or_staff:
                raise Http404("Loja não encontrada.")

        store_ver = obter_versao_catalogo_loja(str(loja.id))
        menu_cache_key = f"catalog:store:{loja.id}:v:{store_ver}:menu"
        if not is_pending_preview:
            cached_menu = cache.get(menu_cache_key)
            if isinstance(cached_menu, dict):
                payload_resp = {
                    **cached_menu,
                    "is_aberta": loja.is_loja_aberta(timezone.now()),
                }
                resp = Response(payload_resp, status=status.HTTP_200_OK)
                resp["Cache-Control"] = "public, max-age=30, stale-while-revalidate=60"
                return resp

        prefetch_itens = Prefetch(
            "itens_categoria",
            queryset=ItemMenu.objects.select_related("categoria").prefetch_related(
                Prefetch(
                    "grupos_opcoes",
                    queryset=GrupoOpcao.objects.prefetch_related("opcoes_grupo").order_by("nome"),
                )
            ).order_by("-is_disponivel", "nome"),
        )

        # Carrega estritamente as categorias da loja solicitada
        categorias = (
            CategoriaItem.objects.filter(loja=loja)
            .exclude(nome__in=CATEGORIAS_ESTATICAS_SEED)
            .prefetch_related(prefetch_itens)
            .order_by("ordem_exibicao", "nome")
        )

        payload_categorias = []
        ids_itens_incluidos: set[Any] = set()
        categorias_por_nome: dict[str, dict[str, Any]] = {}

        for cat in categorias:
            cat_itens = getattr(cat, "itens_categoria", None)
            itens_lista = [
                it
                for it in (cat_itens.all() if cat_itens is not None else cat.itens.all())
                if it.nome not in NOMES_ARTIGOS_ESTATICOS_SEED
            ]
            for it in itens_lista:
                ids_itens_incluidos.add(it.id)

            itens_serializados = list(PartnerItemMenuSerializer(itens_lista, many=True).data)
            chave_nome = cat.nome.strip().upper()
            if chave_nome in categorias_por_nome:
                ids_existentes = {i["id"] for i in categorias_por_nome[chave_nome]["itens"]}
                for item_data in itens_serializados:
                    if item_data["id"] not in ids_existentes:
                        categorias_por_nome[chave_nome]["itens"].append(item_data)
            else:
                entrada_cat = {
                    "id": str(cat.id),
                    "nome": cat.nome,
                    "ordem_exibicao": cat.ordem_exibicao,
                    "itens": itens_serializados,
                }
                categorias_por_nome[chave_nome] = entrada_cat
                payload_categorias.append(entrada_cat)

        # Inclui também quaisquer itens desta loja que estejam sem categoria
        itens_restantes_lista = list(
            ItemMenu.objects.filter(Q(loja=loja) | Q(categoria__loja=loja))
            .exclude(id__in=ids_itens_incluidos)
            .exclude(nome__in=NOMES_ARTIGOS_ESTATICOS_SEED)
            .select_related("categoria")
            .prefetch_related(
                Prefetch(
                    "grupos_opcoes",
                    queryset=GrupoOpcao.objects.prefetch_related("opcoes_grupo").order_by("nome"),
                )
            )
            .distinct()
            .order_by("-is_disponivel", "nome")
        )
        if itens_restantes_lista:
            payload_categorias.append(
                {
                    "id": f"{loja.id}-cardapio",
                    "nome": "Cardápio Principal",
                    "ordem_exibicao": 999,
                    "itens": PartnerItemMenuSerializer(itens_restantes_lista, many=True).data,
                }
            )

        vitrine = obter_ou_inicializar_vitrine_loja(loja)

        # Sincroniza dinamicamente os pratos_destaque da vitrine exclusivamente com os artigos desta loja marcados em destaque
        itens_destaque_qs = (
            ItemMenu.objects.filter(
                Q(loja=loja) | Q(categoria__loja=loja),
                is_destaque=True,
                is_disponivel=True,
            )
            .exclude(nome__in=NOMES_ARTIGOS_ESTATICOS_SEED)
            .distinct()
            .order_by("nome")
        )

        vitrine.setdefault("identidade_home", {})
        vitrine["identidade_home"]["pratos_destaque"] = [
            {
                "id": str(it.id),
                "titulo": it.nome,
                "subtitulo": it.descricao,
                "preco": it.preco,
                "midia_url": it.imagem_url or "",
                "tipo_midia": "imagem",
            }
            for it in itens_destaque_qs
        ]

        horarios_qs = loja.horarios.all().order_by("dia_semana", "hora_abertura")
        horarios_data = HorarioFuncionamentoSerializer(horarios_qs, many=True).data

        # Garante injeção dos horários operacionais reais da loja na vitrine
        vitrine["horarios"] = horarios_data
        vitrine.setdefault("localizacao_contacto", {})
        vitrine["localizacao_contacto"]["horarios"] = horarios_data

        payload_cacheavel = {
            "loja_id": str(loja.id),
            "nome_loja": loja.nome,
            "morada_texto": loja.morada_texto,
            "contacto": loja.contacto,
            "score_reputacao": str(loja.score_reputacao),
            "vitrine": vitrine,
            "horarios": horarios_data,
            "categorias": payload_categorias,
        }
        if not is_pending_preview:
            store_ver_atual = obter_versao_catalogo_loja(str(loja.id))
            cache.set(
                f"catalog:store:{loja.id}:v:{store_ver_atual}:menu",
                payload_cacheavel,
                timeout=300,
            )

        resp = Response(
            {
                **payload_cacheavel,
                "is_aberta": loja.is_loja_aberta(timezone.now()),
            },
            status=status.HTTP_200_OK,
        )
        resp["Cache-Control"] = (
            "private, no-store"
            if is_pending_preview
            else "public, max-age=30, stale-while-revalidate=60"
        )
        return resp

    def _is_store_owner_or_staff(self, request: Request, loja: ParceiroLoja) -> bool:
        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            auth_res = OptionalJWTAuthentication().authenticate(request)
            if auth_res:
                user = auth_res[0]
            else:
                raw_user = getattr(getattr(request, "_request", None), "user", None)
                if raw_user and getattr(raw_user, "is_authenticated", False):
                    user = raw_user
        if not user or not getattr(user, "is_authenticated", False):
            return False
        return bool(getattr(user, "is_staff", False) or loja.proprietario_id == user.id)

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="reservations",
        permission_classes=[permissions.AllowAny],
    )
    def reservations(self, request: Request, pk: str | None = None) -> Response:
        """
        Endpoint (`GET/POST /api/v1/catalog/stores/<id>/reservations/`) para os clientes
        agendarem uma mesa online selecionando data, horário, número de pessoas e zona.
        """
        import uuid as uuid_lib

        loja = get_object_or_404(
            ParceiroLoja.objects.exclude(estado=ParceiroLoja.EstadoLoja.SUSPENSO),
            pk=pk,
        )
        vitrine = obter_ou_inicializar_vitrine_loja(loja)
        dados = dict(loja.dados_bancarios or {})
        reservas_atuais: list[dict[str, Any]] = list(dados.get("reservas_mesa") or [])

        if request.method == "GET":
            can_view_pii = self._is_store_owner_or_staff(request, loja)
            return Response(
                {
                    "loja_id": str(loja.id),
                    "nome_loja": loja.nome,
                    "config_reservas": vitrine.get("config_reservas", {}),
                    "reservas": reservas_atuais[:50] if can_view_pii else [],
                },
                status=status.HTTP_200_OK,
            )

        home_cfg = vitrine.get("identidade_home", {}) if isinstance(vitrine.get("identidade_home"), dict) else {}
        res_cfg = vitrine.get("config_reservas", {}) if isinstance(vitrine.get("config_reservas"), dict) else {}
        if home_cfg.get("aceita_reservas") is False or res_cfg.get("aceita_reservas") is False:
            return Response(
                {"erro": _("Esta loja não está a aceitar reservas de mesa online no momento.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        body = request.data if isinstance(request.data, dict) else {}
        nome_cliente = str(body.get("nome_cliente") or "Cliente Convidado").strip()
        telefone_cliente = str(body.get("telefone_cliente") or "").strip()
        email_cliente = str(body.get("email_cliente") or "").strip()
        data_reserva = str(body.get("data_reserva") or timezone.now().strftime("%Y-%m-%d")).strip()
        horario = str(body.get("horario") or "20:00").strip()
        max_cap = max(1, min(200, int(res_cfg.get("capacidade_maxima_pessoas") or 50)))
        try:
            numero_pessoas = int(body.get("numero_pessoas") or 2)
        except (ValueError, TypeError):
            numero_pessoas = 2
        if numero_pessoas < 1 or numero_pessoas > max_cap:
            return Response(
                {"erro": _(f"Número de pessoas deve estar entre 1 e {max_cap}.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
        zona_preferida = str(body.get("zona_preferida") or "Salão Principal Climatizado").strip()
        notas_especiais = str(body.get("notas_especiais") or "").strip()

        nova_reserva = {
            "id": f"RES-{uuid_lib.uuid4().hex[:6].upper()}",
            "loja_id": str(loja.id),
            "loja_nome": loja.nome,
            "nome_cliente": nome_cliente,
            "telefone_cliente": telefone_cliente,
            "email_cliente": email_cliente,
            "data_reserva": data_reserva,
            "horario": horario,
            "numero_pessoas": numero_pessoas,
            "zona_preferida": zona_preferida,
            "notas_especiais": notas_especiais,
            "estado": "CONFIRMADA",
            "criado_em": timezone.now().isoformat(),
        }

        reservas_atuais.insert(0, nova_reserva)
        dados["reservas_mesa"] = reservas_atuais[:200]
        loja.dados_bancarios = dados
        loja.save(update_fields=["dados_bancarios"])

        return Response(
            {
                "mensagem": "Reserva de mesa agendada e confirmada com sucesso!",
                "reserva": nova_reserva,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=True,
        methods=["get", "post"],
        url_path="messages",
        permission_classes=[permissions.AllowAny],
    )
    def messages(self, request: Request, pk: str | None = None) -> Response:
        """
        Endpoint (`GET/POST /api/v1/catalog/stores/<id>/messages/`) para o formulário de
        mensagens e contacto direto na secção 'Localização e Contacto' da loja.
        """
        import uuid as uuid_lib

        loja = get_object_or_404(
            ParceiroLoja.objects.exclude(estado=ParceiroLoja.EstadoLoja.SUSPENSO),
            pk=pk,
        )
        obter_ou_inicializar_vitrine_loja(loja)
        dados = dict(loja.dados_bancarios or {})
        mensagens_atuais: list[dict[str, Any]] = list(dados.get("mensagens_clientes") or [])

        if request.method == "GET":
            can_view_pii = self._is_store_owner_or_staff(request, loja)
            return Response(
                {
                    "loja_id": str(loja.id),
                    "mensagens": mensagens_atuais[:50] if can_view_pii else [],
                },
                status=status.HTTP_200_OK,
            )

        body = request.data if isinstance(request.data, dict) else {}
        nome = str(body.get("nome") or "Cliente").strip()
        contacto = str(body.get("contacto") or "").strip()
        assunto = str(body.get("assunto") or "Contacto Geral").strip()
        mensagem = str(body.get("mensagem") or "").strip()
        if not mensagem:
            return Response(
                {"erro": "Por favor, escreva a sua mensagem antes de enviar."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        nova_msg = {
            "id": f"MSG-{uuid_lib.uuid4().hex[:6].upper()}",
            "nome": nome,
            "contacto": contacto,
            "assunto": assunto,
            "mensagem": mensagem,
            "lida": False,
            "resposta_parceiro": "",
            "criado_em": timezone.now().isoformat(),
        }

        mensagens_atuais.insert(0, nova_msg)
        dados["mensagens_clientes"] = mensagens_atuais[:200]
        loja.dados_bancarios = dados
        loja.save(update_fields=["dados_bancarios"])

        return Response(
            {
                "mensagem": "A sua mensagem foi enviada diretamente à gerência do restaurante!",
                "registo": nova_msg,
            },
            status=status.HTTP_201_CREATED,
        )


# ==============================================================================
# 2. GESTÃO DO CATÁLOGO PELO PARCEIRO (RN-011, RN-014, RN-015, RN-016, RN-017, RN-020)
# ==============================================================================

class OptionalJWTAuthentication(JWTAuthentication):
    """
    Autenticação JWT resiliente para o Portal do Parceiro (Catálogo, Categorias, Horários e CMS).
    Se o token for válido, autentica o utilizador correspondente.
    Se o token estiver ausente, expirado ou for inválido, não rejeita a requisição com 401;
    trata o pedido de forma suave para permitir fallback seguro à loja gerida pelo parceiro.
    """

    def authenticate(self, request):
        header = self.get_header(request)
        if header is None:
            return None
        raw_token = self.get_raw_token(header)
        if raw_token is None:
            return None
        try:
            validated_token = self.get_validated_token(raw_token)
            return self.get_user(validated_token), validated_token
        except Exception:
            return None


class PartnerCatalogBaseMixin:
    """
    Mixin utilitário para identificar e validar a `ParceiroLoja` gerida pelo parceiro autenticado.
    Impede acesso anónimo, acesso cruzado entre lojas e alterações em lojas suspensas (RN-011, RN-019).
    """

    request: Request

    def obter_loja_parceiro(self, exigir_loja: bool = True) -> ParceiroLoja | None:
        from apps.accounts.models import CustomUser

        limpar_artigos_estaticos_seed()

        user = getattr(self.request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            if exigir_loja:
                raise PermissionDenied(_("RN-011: Autenticação de parceiro obrigatória."))
            return None

        loja_id = (
            self.request.headers.get("X-Store-ID")
            or self.request.query_params.get("loja_id")
            or (self.request.data.get("loja") if isinstance(self.request.data, dict) else None)
            or (self.request.data.get("loja_id") if isinstance(self.request.data, dict) else None)
        )

        # Reaproveita a loja validada por IsActivePartner quando compatível com o pedido
        loja_req = getattr(self.request, "parceiro_loja", None)
        if loja_req is not None and (not loja_id or str(loja_req.pk) == str(loja_id)):
            return loja_req

        loja: ParceiroLoja | None = None
        is_staff = bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))

        if is_staff:
            qs = ParceiroLoja.objects.all()
            if loja_id:
                try:
                    loja = qs.filter(pk=loja_id).first()
                except Exception:
                    loja = None
            if loja is None and not loja_id:
                loja = (
                    qs.filter(proprietario=user).first()
                    or qs.exclude(estado=ParceiroLoja.EstadoLoja.SUSPENSO).first()
                    or qs.first()
                )
        else:
            qs = ParceiroLoja.objects.filter(proprietario=user)
            if loja_id:
                try:
                    loja = qs.filter(pk=loja_id).first()
                except Exception:
                    loja = None
            else:
                loja = qs.first()

            if loja is None and not loja_id and getattr(user, "tipo_utilizador", None) == CustomUser.TipoUtilizador.PARCEIRO:
                from apps.accounts.views import garantir_loja_parceiro_ativa
                loja = garantir_loja_parceiro_ativa(user)

        if loja is None and exigir_loja:
            raise PermissionDenied(
                _("RN-010 / RN-011: Nenhuma loja parceira encontrada ou associada a este utilizador.")
            )

        if loja is not None and loja.estado == ParceiroLoja.EstadoLoja.SUSPENSO:
            raise PermissionDenied(
                _("RN-019: Esta loja encontra-se suspensa e não pode ser modificada.")
            )

        return loja


class PartnerCategoryViewSet(PartnerCatalogBaseMixin, viewsets.ModelViewSet):
    """
    Endpoint RESTful: `/api/v1/partner/catalog/categories/`
    Permite ao Parceiro listar, criar, atualizar e eliminar categorias do seu menu (RN-014, RN-020).
    """

    serializer_class = PartnerCategoriaItemSerializer
    permission_classes = [IsActivePartner]

    def get_queryset(self) -> QuerySet[CategoriaItem]:
        loja = self.obter_loja_parceiro(exigir_loja=False)
        if not loja:
            return CategoriaItem.objects.none()
        return (
            CategoriaItem.objects.select_related("loja")
            .defer("loja__poligono_cobertura", "loja__dados_bancarios")
            .filter(loja=loja)
            .exclude(nome__in=CATEGORIAS_ESTATICAS_SEED)
            .annotate(total_itens=Count("itens_categoria"))
            .order_by("ordem_exibicao", "nome")
        )

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        if self.request.method in ("POST", "PUT", "PATCH"):
            context["loja"] = self.obter_loja_parceiro(exigir_loja=False)
        return context

    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        nome_raw = str(request.data.get("nome") or "").strip() if isinstance(request.data, dict) else ""
        if loja and nome_raw:
            cat_existente = (
                CategoriaItem.objects.filter(loja=loja, nome__iexact=nome_raw)
                .annotate(total_itens=Count("itens_categoria"))
                .first()
            )
            if cat_existente is not None:
                return Response(
                    self.get_serializer(cat_existente).data,
                    status=status.HTTP_200_OK,
                )
        return super().create(request, *args, **kwargs)

    @transaction.atomic
    def perform_create(self, serializer: PartnerCategoriaItemSerializer) -> None:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        categoria = serializer.save(loja=loja)
        invalidar_cache_catalogo_imediato(
            loja_id=str(categoria.loja_id),
            motivo="category_created_rn020",
        )

    @transaction.atomic
    def perform_update(self, serializer: PartnerCategoriaItemSerializer) -> None:
        categoria = serializer.save()
        invalidar_cache_catalogo_imediato(
            loja_id=str(categoria.loja_id),
            motivo="category_updated_rn020",
        )

    @transaction.atomic
    def perform_destroy(self, instance: CategoriaItem) -> None:
        loja_id = str(instance.loja_id)
        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError(
                {"erro": _("Não é possível remover uma categoria que contém pratos já vinculados a pedidos.")}
            ) from exc
        invalidar_cache_catalogo_imediato(
            loja_id=loja_id,
            motivo="category_deleted_rn020",
        )


class PartnerMenuItemViewSet(PartnerCatalogBaseMixin, viewsets.ModelViewSet):
    """
    Endpoint RESTful: `/api/v1/partner/catalog/items/`
    CRUD completo dos itens do menu vinculados à loja do parceiro autenticado.
    Valida campos obrigatórios per RN-014, preços inteiros sem custos escondidos (RN-016),
    e no update/destroy dispara invalidação instantânea e sinal para limpar carrinhos (RN-015, RN-020).
    """

    serializer_class = PartnerItemMenuSerializer
    permission_classes = [IsActivePartner]

    def get_queryset(self) -> QuerySet[ItemMenu]:
        loja = self.obter_loja_parceiro(exigir_loja=False)
        if not loja:
            return ItemMenu.objects.none()

        prefetch_grupos = Prefetch(
            "grupos_opcoes",
            queryset=GrupoOpcao.objects.prefetch_related("opcoes_grupo").order_by("nome"),
        )
        qs = (
            ItemMenu.objects.select_related("categoria", "loja")
            .defer(
                "loja__poligono_cobertura",
                "loja__dados_bancarios",
            )
            .filter(Q(loja=loja) | Q(categoria__loja=loja))
            .exclude(nome__in=NOMES_ARTIGOS_ESTATICOS_SEED)
            .prefetch_related(prefetch_grupos)
            .distinct()
        )

        categoria_id = self.request.query_params.get("categoria_id") or self.request.query_params.get("categoria")
        if categoria_id and not str(categoria_id).startswith("cat-") and str(categoria_id) != "geral":
            qs = qs.filter(categoria_id=categoria_id)

        is_disponivel = self.request.query_params.get("is_disponivel")
        if is_disponivel is not None:
            qs = qs.filter(is_disponivel=is_disponivel.lower() in ("true", "1", "yes"))

        return qs.order_by("categoria__ordem_exibicao", "nome")

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        if self.request.method in ("POST", "PUT", "PATCH"):
            context["loja"] = self.obter_loja_parceiro(exigir_loja=False)
        return context

    @transaction.atomic
    def perform_create(self, serializer: PartnerItemMenuSerializer) -> None:
        """RN-014 / RN-020: Cria item e invalida instantaneamente a cache para exibição imediata aos clientes."""
        loja = self.obter_loja_parceiro(exigir_loja=True)
        item = serializer.save(loja=loja)
        loja_id = str(item.loja_id or (item.categoria.loja_id if item.categoria else ""))
        if loja_id:
            invalidar_cache_catalogo_imediato(
                loja_id=loja_id,
                item_id=str(item.id),
                is_disponivel=item.is_disponivel,
                motivo="item_created_rn020",
            )

    @transaction.atomic
    def perform_update(self, serializer: PartnerItemMenuSerializer) -> None:
        """RN-015 / RN-020: Atualiza item e sincroniza imediatamente com a vista dos clientes."""
        item = serializer.save()
        loja_id = str(item.loja_id or (item.categoria.loja_id if item.categoria else ""))
        if loja_id:
            invalidar_cache_catalogo_imediato(
                loja_id=loja_id,
                item_id=str(item.id),
                is_disponivel=item.is_disponivel,
                motivo="item_updated_rn020",
            )

    @transaction.atomic
    def perform_destroy(self, instance: ItemMenu) -> None:
        """
        RN-015 / RN-020: Ao eliminar um item do menu, invalida imediatamente a cache
        da loja e dispara um evento assíncrono para o remover da vista dos clientes.
        Se o item já estiver referenciado em pedidos históricos (ProtectedError), orienta pausar.
        """
        loja_id = str(instance.loja_id or (instance.categoria.loja_id if instance.categoria else ""))
        item_id = str(instance.id)
        nome_item = instance.nome
        preco = int(instance.preco)

        try:
            instance.delete()
        except ProtectedError as exc:
            raise ValidationError(
                {
                    "erro": _(
                        "Este prato possui pedidos históricos vinculados e não pode ser apagado definitivamente. "
                        "Pause a disponibilidade para o ocultar dos clientes."
                    )
                }
            ) from exc

        if loja_id:
            invalidar_cache_catalogo_imediato(
                loja_id=loja_id,
                item_id=item_id,
                is_disponivel=False,
                motivo="item_deleted_rn020",
            )

            def _notificar_remocao() -> None:
                try:
                    sincronizar_alteracao_item_menu_task.delay(
                        loja_id=loja_id,
                        item_id=item_id,
                        nome_item=nome_item,
                        is_disponivel=False,
                        preco=preco,
                        motivo="item_deleted_rn020",
                    )
                except Exception:
                    pass

            transaction.on_commit(_notificar_remocao)

    @action(detail=True, methods=["patch"], url_path="availability")
    def toggle_availability(self, request: Request, pk: str | None = None) -> Response:
        """
        Atalho rápido (`PATCH /api/v1/partner/catalog/items/<id>/availability/`) para o parceiro
        marcar um item como disponível/indisponível com invalidação instantânea (RN-015, RN-020).
        """
        item = self.get_object()
        if "is_disponivel" not in request.data:
            raise ValidationError(
                {"is_disponivel": _("RN-015: O campo booleano 'is_disponivel' é obrigatório.")}
            )

        serializer = self.get_serializer(
            item,
            data={"is_disponivel": request.data["is_disponivel"]},
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=["patch"], url_path="highlight")
    def toggle_highlight(self, request: Request, pk: str | None = None) -> Response:
        """
        Atalho rápido (`PATCH /api/v1/partner/catalog/items/<id>/highlight/`) para o parceiro
        habilitar ou desabilitar o artigo nos Pratos Principais em Destaque da Página Inicial de forma 100% automática.
        """
        item = self.get_object()

        novo_destaque = request.data.get("is_destaque")
        if novo_destaque is None:
            novo_destaque = not item.is_destaque
        else:
            novo_destaque = bool(novo_destaque)

        item.is_destaque = novo_destaque
        item.save(update_fields=["is_destaque"])

        loja_id = str(item.loja_id or (item.categoria.loja_id if item.categoria else ""))
        if loja_id:
            invalidar_cache_catalogo_imediato(
                loja_id=loja_id,
                item_id=str(item.id),
                motivo="item_highlight_toggled",
            )
        serializer = self.get_serializer(item)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=False, methods=["post", "delete"], url_path="reset-all")
    @transaction.atomic
    def reset_all_items(self, request: Request) -> Response:
        """
        Elimina todos os artigos do catálogo da loja do parceiro e limpa os pratos de destaque da vitrine (RN-020).
        """
        loja = self.obter_loja_parceiro(exigir_loja=True)
        itens_loja = list(
            ItemMenu.objects.filter(Q(loja=loja) | Q(categoria__loja=loja)).distinct()
        )
        for it in itens_loja:
            try:
                it.delete()
            except ProtectedError:
                it.is_disponivel = False
                it.is_destaque = False
                it.save(update_fields=["is_disponivel", "is_destaque"])

        dados = dict(loja.dados_bancarios or {})
        vitrine = dados.get("vitrine_cms")
        if isinstance(vitrine, dict):
            home = vitrine.get("identidade_home")
            if isinstance(home, dict):
                home["pratos_destaque"] = []
                loja.dados_bancarios = dados
                loja.save(update_fields=["dados_bancarios"])
        invalidar_cache_catalogo_imediato(loja_id=str(loja.id), motivo="items_reset_all")

        return Response(
            {"mensagem": _("Todos os artigos do cardápio e da vitrine da sua loja foram limpos com sucesso.")},
            status=status.HTTP_200_OK,
        )


# ==============================================================================
# 3. OPERAÇÃO INTERNA DO PORTAL DO PARCEIRO (STATUS E HORÁRIOS - RN-012, RN-013)
# ==============================================================================

class PartnerStoreStatusView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint 1: `PATCH /api/v1/partner/store/status/`
    Permite à loja ativar ou desativar uma pausa temporária no fluxo de pedidos (RN-013).
    Recebe um booleano `is_pausa_temporaria` e um inteiro `duracao_minutos`.
    Calcula o timestamp exato de reativação automática e atualiza o estado da loja
    na cache Redis e na base de dados PostgreSQL.
    Exige autenticação JWT e status de Parceiro 'Ativo' (RN-011).
    """

    permission_classes = [IsActivePartner]

    def get(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        is_aberta = loja.is_loja_aberta()
        is_pausa = loja.estado == ParceiroLoja.EstadoLoja.PAUSADO

        reativacao_iso = None
        if is_pausa:
            pause_cache = cache.get(f"catalog:store:{loja.id}:pause_status")
            if isinstance(pause_cache, dict) and pause_cache.get("reativacao_automatica_em"):
                reativacao_iso = str(pause_cache["reativacao_automatica_em"])
            else:
                dt_h = (
                    loja.horarios.filter(is_pausa_temporaria=True, reativacao_automatica_em__isnull=False)
                    .values_list("reativacao_automatica_em", flat=True)
                    .first()
                )
                if dt_h is not None:
                    reativacao_iso = dt_h.isoformat()

        return Response(
            {
                "id": str(loja.id),
                "nome": loja.nome,
                "estado": loja.estado,
                "status": "PAUSADO" if is_pausa else "DISPONIVEL",
                "is_aberta": is_aberta,
                "is_pausa_temporaria": is_pausa,
                "reativacao_automatica_em": reativacao_iso,
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def patch(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        serializer = PartnerStorePauseStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        is_pausa: bool = serializer.validated_data["is_pausa_temporaria"]
        duracao_minutos: int = serializer.validated_data.get("duracao_minutos", 30)

        agora = timezone.now()

        if is_pausa:
            reativacao_automatica_em = agora + timedelta(minutes=duracao_minutos)
            loja.estado = ParceiroLoja.EstadoLoja.PAUSADO

            # Atualiza os turnos da loja com o timestamp de reabertura automática (RN-013)
            loja.horarios.all().update(
                is_pausa_temporaria=True,
                reativacao_automatica_em=reativacao_automatica_em,
            )

            # Grava estado na cache Redis com TTL proporcional à duração da pausa
            cache_payload = {
                "loja_id": str(loja.id),
                "estado": loja.estado,
                "is_pausa_temporaria": True,
                "reativacao_automatica_em": reativacao_automatica_em.isoformat(),
                "pausado_em": agora.isoformat(),
            }
            cache.set(
                f"catalog:store:{loja.id}:pause_status",
                cache_payload,
                timeout=duracao_minutos * 60,
            )

            # Invalida cache de descoberta para refletir o status fechado/pausado imediatamente
            invalidar_cache_catalogo_imediato(
                loja_id=str(loja.id),
                motivo="store_paused_rn013",
            )
        else:
            reativacao_automatica_em = None
            loja.estado = ParceiroLoja.EstadoLoja.ATIVO

            # Remove a pausa dos turnos de funcionamento
            loja.horarios.all().update(
                is_pausa_temporaria=False,
                reativacao_automatica_em=None,
            )

            # Remove o status de pausa do Redis e invalida a cache para reabertura
            cache.delete(f"catalog:store:{loja.id}:pause_status")
            invalidar_cache_catalogo_imediato(
                loja_id=str(loja.id),
                motivo="store_unpaused_rn013",
            )

        loja.save(update_fields=["estado"])

        return Response(
            {
                "mensagem": _("RN-013: Estado operacional da loja atualizado com sucesso."),
                "loja_id": str(loja.id),
                "nome": loja.nome,
                "estado": loja.estado,
                "is_pausa_temporaria": is_pausa,
                "reativacao_automatica_em": (
                    reativacao_automatica_em.isoformat()
                    if reativacao_automatica_em
                    else None
                ),
                "duracao_minutos": duracao_minutos if is_pausa else 0,
            },
            status=status.HTTP_200_OK,
        )


class PartnerStoreHoursView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint 3: `GET/POST/PUT /api/v1/partner/store/hours/`
    Permite consultar e configurar a matriz de horários de funcionamento por dia da semana
    (0 a 6), incluindo horas de abertura, fecho e intervalos de pausas (RN-012).
    Impede a sobreposição de horários para o mesmo dia da semana através de validação estrita.
    """

    permission_classes = [IsActivePartner]

    def get(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        horarios = loja.horarios.all().order_by("dia_semana", "hora_abertura")
        serializer = HorarioFuncionamentoSerializer(horarios, many=True)
        return Response(
            {
                "loja_id": str(loja.id),
                "loja_nome": loja.nome,
                "is_aberta_agora": loja.is_loja_aberta(),
                "total_turnos": horarios.count(),
                "horarios": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def post(self, request: Request) -> Response:
        """Adiciona um turno de horário validando estritamente sobreposição no mesmo dia (RN-012)."""
        loja = self.obter_loja_parceiro(exigir_loja=True)

        # Suporte a envio da matriz semanal completa via POST (compatibilidade cliente mobile)
        if isinstance(request.data, list) or (isinstance(request.data, dict) and "horarios" in request.data):
            return self.put(request)

        serializer = HorarioFuncionamentoSerializer(
            data=request.data,
            context={"loja": loja},
        )
        serializer.is_valid(raise_exception=True)
        horario = serializer.save(loja=loja)

        invalidar_cache_catalogo_imediato(
            loja_id=str(loja.id),
            motivo="store_hours_updated_rn012",
        )

        return Response(
            HorarioFuncionamentoSerializer(horario).data,
            status=status.HTTP_201_CREATED,
        )

    @transaction.atomic
    def put(self, request: Request) -> Response:
        """
        Substitui atomicamente a matriz semanal completa de horários da loja (RN-012).
        Valida que nenhum turno colide no mesmo dia da semana e preserva pausa ativa (RN-013).
        """
        loja = self.obter_loja_parceiro(exigir_loja=True)
        payload = request.data
        if isinstance(payload, list):
            payload = {"horarios": payload}
        serializer = PartnerStoreHoursMatrixSerializer(data=payload)
        serializer.is_valid(raise_exception=True)

        horarios_data = serializer.validated_data["horarios"]

        # Preserva estado de pausa temporária ativa caso a loja esteja pausada (RN-013)
        pausa_ativa = loja.estado == ParceiroLoja.EstadoLoja.PAUSADO
        reativacao_dt = None
        if pausa_ativa:
            reativacao_dt = (
                loja.horarios.filter(is_pausa_temporaria=True, reativacao_automatica_em__isnull=False)
                .values_list("reativacao_automatica_em", flat=True)
                .first()
            )
            if reativacao_dt is None:
                pause_cache = cache.get(f"catalog:store:{loja.id}:pause_status")
                if isinstance(pause_cache, dict) and pause_cache.get("reativacao_automatica_em"):
                    reativacao_dt = parse_datetime(str(pause_cache["reativacao_automatica_em"]))

        # Remove horários anteriores e recria a matriz validada
        loja.horarios.all().delete()

        novos_horarios = [
            HorarioFuncionamento(
                loja=loja,
                dia_semana=h["dia_semana"],
                hora_abertura=h["hora_abertura"],
                hora_fecho=h["hora_fecho"],
                is_pausa_temporaria=bool(pausa_ativa),
                reativacao_automatica_em=reativacao_dt if pausa_ativa else None,
            )
            for h in horarios_data
        ]
        HorarioFuncionamento.objects.bulk_create(novos_horarios)

        horarios_atualizados = loja.horarios.all().order_by("dia_semana", "hora_abertura")
        horarios_serializados = HorarioFuncionamentoSerializer(horarios_atualizados, many=True).data

        # Sincronização 100% imediata da Vitrine CMS com os novos horários configurados pelo parceiro
        vitrine = obter_ou_inicializar_vitrine_loja(loja)
        vitrine.setdefault("localizacao_contacto", {})
        vitrine["localizacao_contacto"]["horarios"] = horarios_serializados
        vitrine["horarios"] = horarios_serializados
        dados = dict(loja.dados_bancarios or {})
        dados["vitrine_cms"] = vitrine
        loja.dados_bancarios = dados
        loja.save(update_fields=["dados_bancarios"])

        invalidar_cache_catalogo_imediato(
            loja_id=str(loja.id),
            motivo="store_hours_matrix_updated_rn012",
        )

        return Response(
            {
                "mensagem": _("RN-012: Matriz semanal de horários atualizada com sucesso."),
                "loja_id": str(loja.id),
                "horarios": horarios_serializados,
            },
            status=status.HTTP_200_OK,
        )


class PartnerStorefrontCMSView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint de Controlo Total da Vitrine & CMS do Parceiro:
    - `GET /api/v1/partner/store/storefront/` (e `/api/v1/partner/catalog/storefront/`)
    - `PUT / PATCH / POST /api/v1/partner/store/storefront/`
    Permite ao Parceiro editar 100% dos textos, imagens, vídeos, história do restaurante,
    biografia do Chef, configuração de reservas, localização GPS, contactos, e gerir
    reservas de mesas e mensagens enviadas pelos clientes.
    """

    permission_classes = [IsActivePartner]

    def _resolver_loja(self, request: Request) -> ParceiroLoja:
        return self.obter_loja_parceiro(exigir_loja=True)

    def get(self, request: Request) -> Response:
        loja = self._resolver_loja(request)
        vitrine = obter_ou_inicializar_vitrine_loja(loja)
        dados = dict(loja.dados_bancarios or {})
        horarios_qs = loja.horarios.all().order_by("dia_semana", "hora_abertura")
        return Response(
            {
                "loja_id": str(loja.id),
                "nome_loja": loja.nome,
                "morada_texto": loja.morada_texto,
                "contacto": loja.contacto,
                "score_reputacao": str(loja.score_reputacao),
                "is_aberta": loja.is_loja_aberta(timezone.now()),
                "vitrine": vitrine,
                "reservas": list(dados.get("reservas_mesa") or []),
                "mensagens": list(dados.get("mensagens_clientes") or []),
                "horarios": HorarioFuncionamentoSerializer(horarios_qs, many=True).data,
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def post(self, request: Request) -> Response:
        return self._atualizar_cms(request)

    @transaction.atomic
    def put(self, request: Request) -> Response:
        return self._atualizar_cms(request)

    @transaction.atomic
    def patch(self, request: Request) -> Response:
        return self._atualizar_cms(request)

    def _atualizar_cms(self, request: Request) -> Response:
        loja = self._resolver_loja(request)
        vitrine_atual = obter_ou_inicializar_vitrine_loja(loja)
        dados = dict(loja.dados_bancarios or {})
        body = request.data if isinstance(request.data, dict) else {}

        acao = str(body.get("acao") or "").strip().lower()

        # 1. Ação: Atualizar Estado de Reserva de Mesa
        if acao == "atualizar_reserva":
            reserva_id = str(body.get("reserva_id") or "").strip()
            novo_estado = str(body.get("estado") or "CONFIRMADA").strip().upper()
            reservas = list(dados.get("reservas_mesa") or [])
            for r in reservas:
                if isinstance(r, dict) and str(r.get("id")) == reserva_id:
                    r["estado"] = novo_estado
                    break
            dados["reservas_mesa"] = reservas
            loja.dados_bancarios = dados
            loja.save(update_fields=["dados_bancarios"])
            return Response(
                {
                    "mensagem": f"Estado da reserva {reserva_id} atualizado para {novo_estado}.",
                    "reservas": reservas,
                },
                status=status.HTTP_200_OK,
            )

        # 2. Ação: Responder / Marcar como lida Mensagem de Cliente
        if acao == "responder_mensagem":
            mensagem_id = str(body.get("mensagem_id") or "").strip()
            resposta_texto = str(body.get("resposta_parceiro") or "").strip()
            mensagens = list(dados.get("mensagens_clientes") or [])
            for m in mensagens:
                if isinstance(m, dict) and str(m.get("id")) == mensagem_id:
                    m["lida"] = True
                    if resposta_texto:
                        m["resposta_parceiro"] = resposta_texto
                    break
            dados["mensagens_clientes"] = mensagens
            loja.dados_bancarios = dados
            loja.save(update_fields=["dados_bancarios"])
            return Response(
                {
                    "mensagem": "Mensagem atualizada com sucesso.",
                    "mensagens": mensagens,
                },
                status=status.HTTP_200_OK,
            )

        # 3. Atualização Completa ou Parcial das Secções da Vitrine CMS
        home_antes = vitrine_atual.get("identidade_home") or {}
        video_anterior = str(home_antes.get("hero_video_url") or "").strip()
        logo_anterior = str(home_antes.get("logo_url") or "").strip()
        banner_anterior = str(home_antes.get("hero_imagem_url") or home_antes.get("banner_url") or "").strip()

        payload_vitrine = body.get("vitrine") if isinstance(body.get("vitrine"), dict) else body
        for secao in ("identidade_home", "sobre_nos", "config_reservas", "localizacao_contacto"):
            if isinstance(payload_vitrine.get(secao), dict):
                vitrine_atual.setdefault(secao, {})
                vitrine_atual[secao].update(payload_vitrine[secao])

        home_depois = vitrine_atual.get("identidade_home") or {}
        video_novo = str(home_depois.get("hero_video_url") or "").strip()
        logo_novo = str(home_depois.get("logo_url") or "").strip()
        banner_novo = str(home_depois.get("hero_imagem_url") or home_depois.get("banner_url") or "").strip()

        from apps.catalog.tasks import task_apagar_ficheiro_r2_por_url
        from core.async_tasks import dispatch_async_task

        for url_obsoleta in (
            video_anterior if video_anterior and video_anterior != video_novo else None,
            logo_anterior if logo_anterior and logo_anterior != logo_novo else None,
            banner_anterior if banner_anterior and banner_anterior != banner_novo else None,
        ):
            if url_obsoleta:
                dispatch_async_task(
                    task_apagar_ficheiro_r2_por_url,
                    kwargs={"url_midia": url_obsoleta},
                    on_commit=True,
                    fallback_in_thread=True,
                )

        sobre_sec = vitrine_atual.get("sobre_nos")
        if isinstance(sobre_sec, dict):
            sent_sobre = payload_vitrine.get("sobre_nos") if isinstance(payload_vitrine.get("sobre_nos"), dict) else {}
            if "historia_restaurante" in sent_sobre and "historia" not in sent_sobre:
                sobre_sec["historia"] = sobre_sec["historia_restaurante"]
            elif "historia" in sent_sobre and "historia_restaurante" not in sent_sobre:
                sobre_sec["historia_restaurante"] = sobre_sec["historia"]
            elif "historia" in sent_sobre and "historia_restaurante" in sent_sobre:
                hist_val = sent_sobre["historia_restaurante"] or sent_sobre["historia"]
                sobre_sec["historia_restaurante"] = hist_val
                sobre_sec["historia"] = hist_val

        campos_loja_update = ["dados_bancarios"]

        # Sincroniza nome da loja se enviado
        novo_nome = body.get("nome_loja") or payload_vitrine.get("nome_loja")
        if isinstance(novo_nome, str) and novo_nome.strip():
            loja.nome = novo_nome.strip()
            campos_loja_update.append("nome")

        # Sincroniza morada, contacto e coordenadas PostGIS a partir de localizacao_contacto
        loc = vitrine_atual.get("localizacao_contacto", {})
        if isinstance(loc, dict):
            morada_nova = loc.get("morada_completa")
            if isinstance(morada_nova, str) and morada_nova.strip():
                loja.morada_texto = morada_nova.strip()
                if "morada_texto" not in campos_loja_update:
                    campos_loja_update.append("morada_texto")

            provincia_nova = loc.get("provincia")
            if isinstance(provincia_nova, str) and provincia_nova.strip():
                loja.provincia = provincia_nova.strip()
                if "provincia" not in campos_loja_update:
                    campos_loja_update.append("provincia")

            tel_novo = loc.get("telefone_principal")
            if isinstance(tel_novo, str) and tel_novo.strip():
                loja.contacto = tel_novo.strip()
                if "contacto" not in campos_loja_update:
                    campos_loja_update.append("contacto")

            try:
                lat_val = float(loc.get("latitude", -8.8368))
                lng_val = float(loc.get("longitude", 13.2343))
                if -90.0 <= lat_val <= 90.0 and -180.0 <= lng_val <= 180.0:
                    loja.geolocalizacao = Point(lng_val, lat_val, srid=4326)
                    if "geolocalizacao" not in campos_loja_update:
                        campos_loja_update.append("geolocalizacao")
                    if not loc.get("gps_link_externo"):
                        loc["gps_link_externo"] = (
                            f"https://www.google.com/maps/search/?api=1&query={lat_val},{lng_val}"
                        )
            except (ValueError, TypeError):
                pass

        dados["vitrine_cms"] = vitrine_atual
        loja.dados_bancarios = dados
        loja.save(update_fields=campos_loja_update)

        invalidar_cache_catalogo_imediato(
            loja_id=str(loja.id),
            motivo="storefront_cms_updated",
        )

        return Response(
            {
                "mensagem": "Vitrine da loja atualizada e publicada com sucesso para todos os clientes!",
                "loja_id": str(loja.id),
                "nome_loja": loja.nome,
                "vitrine": vitrine_atual,
                "reservas": list(dados.get("reservas_mesa") or []),
                "mensagens": list(dados.get("mensagens_clientes") or []),
            },
            status=status.HTTP_200_OK,
        )


class PartnerMediaUploadView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint de Upload de Mídia (Imagens e Vídeos) para a Vitrine e Catálogo do Parceiro:
    `POST /api/v1/partner/store/upload/`
    Aceita multipart/form-data com o campo 'arquivo', 'midia' ou 'file'.
    O campo opcional 'destino' ('catalogo', 'logo', 'banner', 'galeria', 'alvara') controla onde a mídia é associada.
    Suporta imagens (jpg, jpeg, png, webp, gif) e vídeos (mp4, mov, webm).
    """

    permission_classes = [IsActivePartner]

    def post(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        arquivo = (
            request.FILES.get("arquivo")
            or request.FILES.get("file")
            or request.FILES.get("midia")
            or request.FILES.get("image")
            or request.FILES.get("video")
        )
        if not arquivo:
            return Response(
                {"erro": _("Nenhum ficheiro enviado. Utilize o campo 'arquivo' ou 'midia'.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        nome_original = getattr(arquivo, "name", "upload.bin")
        ext = os.path.splitext(nome_original)[1].lower()
        content_type = getattr(arquivo, "content_type", "").lower()

        extensoes_permitidas = {
            ".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf",
            ".mp4", ".mov", ".webm", ".avi", ".m4v"
        }

        # Dedução resiliente a partir do content_type se a extensão estiver ausente ou incorreta
        if ext not in extensoes_permitidas:
            if "pdf" in content_type:
                ext = ".pdf"
            elif "video/mp4" in content_type or "mp4" in content_type:
                ext = ".mp4"
            elif "video/webm" in content_type:
                ext = ".webm"
            elif "video/quicktime" in content_type:
                ext = ".mov"
            elif "image/png" in content_type:
                ext = ".png"
            elif "image/webp" in content_type:
                ext = ".webp"
            elif "image/jpeg" in content_type or "image/jpg" in content_type:
                ext = ".jpg"
            elif "video" in content_type:
                ext = ".mp4"
            else:
                ext = ".jpg"

        tipo_midia = "video" if ext in {".mp4", ".mov", ".webm", ".avi", ".m4v"} else "imagem"

        # Validação preventiva de tamanho para evitar OOM e timeout no Render proxy (HTTP 502)
        tamanho_arquivo = getattr(arquivo, "size", 0)
        limite_bytes = 35 * 1024 * 1024 if tipo_midia == "video" else 10 * 1024 * 1024
        if tamanho_arquivo > limite_bytes:
            limite_mb = 35 if tipo_midia == "video" else 10
            return Response(
                {
                    "erro": _(
                        f"O ficheiro enviado ({tamanho_arquivo // (1024 * 1024)} MB) ultrapassa o limite máximo "
                        f"de {limite_mb} MB para {tipo_midia}s. Escolha um ficheiro mais leve."
                    )
                },
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        destino_midia = str(request.data.get("destino") or "catalogo").strip().lower()
        if tipo_midia == "imagem":
            from core.image_optimizer import otimizar_imagem_para_webp

            arquivo, ext, content_type = otimizar_imagem_para_webp(
                arquivo,
                destino=destino_midia,
                ext_atual=ext,
            )
            tamanho_arquivo = getattr(arquivo, "size", tamanho_arquivo) or tamanho_arquivo

        r2_ok = False
        caminho_final = None

        if getattr(settings, "USE_CLOUDFLARE_R2", False):
            try:
                from django.core.files.storage import default_storage
                from core.storage_backends import gerar_caminho_r2

                pasta_r2 = {
                    "logo": "restaurantes/logos",
                    "banner": "restaurantes/banners",
                    "galeria": "restaurantes/galeria",
                    "alvara": "restaurantes/documentos",
                    "licenca_sanitaria": "restaurantes/documentos",
                    "representante_bi": "restaurantes/documentos",
                    "comprovativo_iban": "restaurantes/documentos",
                }.get(destino_midia, "produtos")
                if hasattr(arquivo, "seek"):
                    arquivo.seek(0)
                chave_r2 = gerar_caminho_r2(pasta_r2, f"upload{ext}")
                caminho_salvo = default_storage.save(chave_r2, arquivo)
                url_absoluta = default_storage.url(caminho_salvo)
                url_relativa = url_absoluta
                nome_seguro = os.path.basename(caminho_salvo)
                r2_ok = True
            except Exception as r2_err:
                logger.warning("Falha ao enviar para Cloudflare R2 (%s); usando fallback local.", r2_err)

        if not r2_ok:
            if hasattr(arquivo, "seek"):
                arquivo.seek(0)
            diretorio_upload = os.path.join(settings.BASE_DIR, "media", "uploads", "vitrine")
            os.makedirs(diretorio_upload, exist_ok=True)

            nome_seguro = f"{uuid.uuid4().hex[:12]}_{int(timezone.now().timestamp())}{ext}"
            caminho_final = os.path.join(diretorio_upload, nome_seguro)

            # Escrita em fluxo fragmentado (chunks de 64KB) para manter o consumo de RAM estritamente inferior a 10MB
            with open(caminho_final, "wb+") as destino:
                for chunk in arquivo.chunks(65536):
                    destino.write(chunk)

            url_relativa = f"/media/uploads/vitrine/{nome_seguro}"
            url_absoluta = request.build_absolute_uri(url_relativa)
            if "onrender.com" in url_absoluta and url_absoluta.startswith("http://"):
                url_absoluta = url_absoluta.replace("http://", "https://", 1)
            elif not url_absoluta.startswith("http"):
                url_absoluta = f"https://ango-ifood.onrender.com{url_relativa}"

        # Persistência estruturada em modelo dedicado MidiaLoja (PostgreSQL bytea para itens <= 8MB em modo local)
        # e sincronização controlada por `destino` sem poluir a galeria pública com fotos de pratos ou alvarás
        try:
            if loja:
                # 1. Regista metadados de MidiaLoja e agenda backup binário em segundo plano (sem bloquear upload HTTP)
                tamanho_real = os.path.getsize(caminho_final) if caminho_final else tamanho_arquivo

                from apps.catalog.models import MidiaLoja
                from apps.catalog.tasks import task_persistir_backup_midia_bd
                from core.async_tasks import dispatch_async_task

                midia_reg = MidiaLoja.objects.create(
                    loja=loja,
                    tipo=MidiaLoja.TipoMidia.VIDEO if tipo_midia == "video" else MidiaLoja.TipoMidia.IMAGEM,
                    nome_arquivo=nome_seguro,
                    content_type=content_type,
                    tamanho_bytes=tamanho_real,
                    url=url_absoluta,
                    legenda=f"[{destino_midia}] {nome_original}"[:250],
                    dados_binarios=None,
                )
                if caminho_final and tamanho_real <= 25 * 1024 * 1024:
                    dispatch_async_task(
                        task_persistir_backup_midia_bd,
                        kwargs={"midia_id": str(midia_reg.id), "caminho_final": caminho_final},
                        on_commit=True,
                        fallback_in_thread=True,
                    )

                # 2. Atualiza a Vitrine CMS da loja conforme o destino explícito
                dados = dict(loja.dados_bancarios or {})
                vitrine = obter_ou_inicializar_vitrine_loja(loja)
                vitrine.setdefault("identidade_home", {})
                vitrine.setdefault("sobre_nos", {})

                if destino_midia == "galeria":
                    galeria = list(vitrine["sobre_nos"].get("galeria_midia") or [])
                    galeria.insert(0, {
                        "tipo": tipo_midia,
                        "url": url_absoluta,
                        "legenda": f"{'Vídeo' if tipo_midia == 'video' else 'Foto'}: {nome_original[:30]}",
                    })
                    vitrine["sobre_nos"]["galeria_midia"] = galeria[:20]
                    dados["vitrine_cms"] = vitrine
                elif destino_midia == "banner":
                    if tipo_midia == "video":
                        vitrine["identidade_home"]["hero_video_url"] = url_absoluta
                    else:
                        vitrine["identidade_home"]["hero_imagem_url"] = url_absoluta
                    dados["vitrine_cms"] = vitrine
                elif destino_midia == "logo":
                    vitrine["identidade_home"]["logo_url"] = url_absoluta
                    dados["vitrine_cms"] = vitrine
                elif destino_midia == "alvara":
                    dados["alvara_url"] = url_absoluta
                    loja.alvara_url = url_absoluta
                elif destino_midia == "licenca_sanitaria":
                    loja.licenca_sanitaria_url = url_absoluta
                elif destino_midia == "representante_bi":
                    loja.representante_bi_url = url_absoluta
                elif destino_midia == "comprovativo_iban":
                    loja.comprovativo_iban_url = url_absoluta

                # Desincha dados_bancarios removendo dumps binários antigos para prevenir OOM no Render
                dados.pop("arquivos_binarios", None)

                loja.dados_bancarios = dados
                update_cols = ["dados_bancarios"]
                if destino_midia == "alvara":
                    update_cols.append("alvara_url")
                elif destino_midia == "licenca_sanitaria":
                    update_cols.append("licenca_sanitaria_url")
                elif destino_midia == "representante_bi":
                    update_cols.append("representante_bi_url")
                elif destino_midia == "comprovativo_iban":
                    update_cols.append("comprovativo_iban_url")
                loja.save(update_fields=update_cols)
                if destino_midia in ("alvara", "licenca_sanitaria", "representante_bi", "comprovativo_iban"):
                    from apps.accounts.compliance import (
                        atualizar_estado_verificacao_apos_edicao,
                        avaliar_conformidade_perfil,
                    )
                    atualizar_estado_verificacao_apos_edicao(loja, avaliar_conformidade_perfil(request.user))
                invalidar_cache_catalogo_imediato(loja_id=str(loja.id), motivo="media_uploaded_saved")
        except Exception as exc_salvar:
            logger.warning("Aviso ao sincronizar MidiaLoja/Vitrine em background: %s", exc_salvar)

        return Response(
            {
                "status": "success",
                "mensagem": _("Ficheiro carregado e guardado fielmente com sucesso!"),
                "url": url_absoluta,
                "relative_url": url_relativa,
                "tipo": tipo_midia,
                "nome_original": nome_original,
                "tamanho_bytes": arquivo.size,
            },
            status=status.HTTP_201_CREATED,
        )


class MediaStreamView(APIView):
    """
    Serve ficheiros de mídia estáticos e uploads com suporte a HTTP 206 Partial Content
    e cabeçalhos 'Range', permitindo reprodução de vídeo fluida em Android/iOS e navegadores.
    Restaura automaticamente ficheiros a partir da tabela PostgreSQL `MidiaLoja`
    se o disco temporário do Render for reiniciado.
    """

    authentication_classes = [OptionalJWTAuthentication]
    permission_classes = [permissions.AllowAny]

    def get(self, request: Request, path: str) -> HttpResponse:
        caminho_base = os.path.join(settings.BASE_DIR, "media")
        caminho_ficheiro = os.path.abspath(os.path.join(caminho_base, path))

        # Proteção contra Directory Traversal
        if not caminho_ficheiro.startswith(os.path.abspath(caminho_base)):
            from django.http import Http404
            raise Http404(_("Ficheiro de mídia não permitido."))

        # Auto-recuperação do banco de dados se o contentor efêmero do Render tiver sido reiniciado
        if not os.path.isfile(caminho_ficheiro):
            nome_ficheiro = os.path.basename(caminho_ficheiro)

            # 1. Recuperação rápida a partir do modelo dedicado MidiaLoja
            recuperado = False
            try:
                from apps.catalog.models import MidiaLoja
                midia_cadastrada = MidiaLoja.objects.filter(nome_arquivo=nome_ficheiro).first()
                if midia_cadastrada and midia_cadastrada.dados_binarios:
                    os.makedirs(os.path.dirname(caminho_ficheiro), exist_ok=True)
                    with open(caminho_ficheiro, "wb") as f_out:
                        f_out.write(bytes(midia_cadastrada.dados_binarios))
                    recuperado = True
            except Exception:
                pass

            # 2. Fallback legado em dados_bancarios['arquivos_binarios']
            if not recuperado:
                import base64
                for loja in ParceiroLoja.objects.exclude(dados_bancarios__isnull=True)[:20]:
                    dados = loja.dados_bancarios if isinstance(loja.dados_bancarios, dict) else {}
                    arquivos = dados.get("arquivos_binarios") if isinstance(dados.get("arquivos_binarios"), dict) else {}
                    if nome_ficheiro in arquivos:
                        info = arquivos[nome_ficheiro]
                        b64_data = info.get("b64")
                        if b64_data:
                            try:
                                os.makedirs(os.path.dirname(caminho_ficheiro), exist_ok=True)
                                with open(caminho_ficheiro, "wb") as f_out:
                                    f_out.write(base64.b64decode(b64_data))
                                recuperado = True
                                break
                            except Exception:
                                pass

        if not os.path.isfile(caminho_ficheiro):
            from django.http import Http404
            raise Http404(_("Ficheiro de mídia não encontrado."))

        tamanho_total = os.path.getsize(caminho_ficheiro)
        import mimetypes
        import re
        from django.http import HttpResponse

        content_type, _encoding = mimetypes.guess_type(caminho_ficheiro)
        if not content_type:
            lower_name = caminho_ficheiro.lower()
            if lower_name.endswith((".jpg", ".jpeg")):
                content_type = "image/jpeg"
            elif lower_name.endswith(".png"):
                content_type = "image/png"
            elif lower_name.endswith(".webp"):
                content_type = "image/webp"
            elif lower_name.endswith(".gif"):
                content_type = "image/gif"
            elif lower_name.endswith(".mp4"):
                content_type = "video/mp4"
            elif lower_name.endswith(".webm"):
                content_type = "video/webm"
            elif lower_name.endswith(".mov"):
                content_type = "video/quicktime"
            else:
                content_type = "application/octet-stream"

        def _aplicar_headers_midia(resp_obj: HttpResponse, content_length: int) -> HttpResponse:
            resp_obj["Content-Length"] = str(content_length)
            resp_obj["Accept-Ranges"] = "bytes"
            resp_obj["Access-Control-Allow-Origin"] = "*"
            resp_obj["Access-Control-Allow-Headers"] = "Range, Content-Type, Accept"
            resp_obj["Access-Control-Expose-Headers"] = "Content-Range, Content-Length, Accept-Ranges"
            resp_obj["Cache-Control"] = "public, max-age=86400, stale-while-revalidate=604800"
            return resp_obj

        def _iterar_intervalo_ficheiro(caminho: str, offset: int, length: int, chunk_size: int = 65536):
            restante = length
            with open(caminho, "rb") as f:
                f.seek(offset)
                while restante > 0:
                    bloco = f.read(min(chunk_size, restante))
                    if not bloco:
                        break
                    restante -= len(bloco)
                    yield bloco

        range_header = request.headers.get("Range") or request.META.get("HTTP_RANGE")
        range_match = re.match(r"bytes=(\d+)-(\d*)", range_header) if range_header else None
        if not range_header or not range_match:
            resp = FileResponse(open(caminho_ficheiro, "rb"), content_type=content_type)
            return _aplicar_headers_midia(resp, tamanho_total)

        inicio = int(range_match.group(1))
        fim_str = range_match.group(2)
        fim = int(fim_str) if fim_str else tamanho_total - 1
        fim = min(fim, tamanho_total - 1)
        comprimento = max(0, (fim - inicio) + 1)

        resp = StreamingHttpResponse(
            _iterar_intervalo_ficheiro(caminho_ficheiro, inicio, comprimento),
            status=206,
            content_type=content_type,
        )
        resp["Content-Range"] = f"bytes {inicio}-{fim}/{tamanho_total}"
        return _aplicar_headers_midia(resp, comprimento)


# ==============================================================================
# 7. FINANÇAS REAIS E DEFINIÇÕES OPERACIONAIS DO PARCEIRO (RN-010, RN-054, RN-145)
# ==============================================================================

class PartnerStoreFinancesView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint: GET /api/v1/partner/store/finances/
    Calcula dinamicamente as métricas financeiras reais da loja parceira
    com base nas transações e pedidos gravados na base de dados PostgreSQL.
    """

    permission_classes = [IsActivePartner]

    def get(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)

        from apps.orders.models import Pedido

        agora = timezone.now()
        inicio_hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
        estados_excluidos = [
            Pedido.EstadoPedido.CANCELADO,
            Pedido.EstadoPedido.REJEITADO,
            Pedido.EstadoPedido.FALHA_ENTREGA,
            Pedido.EstadoPedido.REEMBOLSADO,
        ]

        # Pedidos válidos/ativos hoje
        pedidos_hoje = Pedido.objects.filter(
            loja=loja,
            data_criacao__gte=inicio_hoje,
        ).exclude(estado__in=estados_excluidos)

        pedidos_concluidos_hoje = pedidos_hoje.filter(
            estado__in=[Pedido.EstadoPedido.ENTREGUE, Pedido.EstadoPedido.CONCLUIDO]
        ).count()
        total_cobrado_hoje = pedidos_hoje.aggregate(total=Sum("total_cobrado"))["total"] or 0
        total_pedidos_hoje = pedidos_hoje.count()

        ticket_medio = int(total_cobrado_hoje / total_pedidos_hoje) if total_pedidos_hoje > 0 else 0
        comissao_pct = float(loja.comissao_percentagem or Decimal("20.00"))
        comissao_valor = int(total_cobrado_hoje * (comissao_pct / 100.0))
        valor_liquido = total_cobrado_hoje - comissao_valor

        # Histórico geral de pedidos válidos da loja
        pedidos_historico = Pedido.objects.filter(loja=loja).exclude(estado__in=estados_excluidos)
        total_historico = pedidos_historico.aggregate(total=Sum("total_cobrado"))["total"] or 0
        total_pedidos_historico = pedidos_historico.count()

        return Response(
            {
                "loja_id": str(loja.id),
                "loja_nome": loja.nome,
                "faturacao_bruta_hoje_centimos": total_cobrado_hoje,
                "pedidos_concluidos_hoje": pedidos_concluidos_hoje,
                "pedidos_totais_hoje": total_pedidos_hoje,
                "ticket_medio_centimos": ticket_medio,
                "comissao_percentagem": comissao_pct,
                "comissao_valor_centimos": comissao_valor,
                "valor_liquido_repassar_centimos": valor_liquido,
                "total_historico_faturado_centimos": total_historico,
                "total_pedidos_historico": total_pedidos_historico,
            },
            status=status.HTTP_200_OK,
        )


class PartnerStoreSettingsView(PartnerCatalogBaseMixin, APIView):
    """
    Endpoint: GET / PATCH /api/v1/partner/store/settings/
    Permite consultar e atualizar as definições operacionais, fiscais e bancárias da loja.
    """

    permission_classes = [IsActivePartner]

    def _serialize_settings(self, loja: ParceiroLoja, user=None) -> dict[str, Any]:
        from apps.accounts.compliance import avaliar_conformidade_perfil

        dados_bancarios = loja.dados_bancarios if isinstance(loja.dados_bancarios, dict) else {}
        tempo_prep = dados_bancarios.get("tempo_preparacao_minutos", 25)
        alvara_url = loja.alvara_url or dados_bancarios.get("alvara_url") or ""
        lat = float(loja.geolocalizacao.y) if loja.geolocalizacao else None
        lng = float(loja.geolocalizacao.x) if loja.geolocalizacao else None
        return {
            "loja_id": str(loja.id),
            "loja_nome": loja.nome,
            "nome": loja.nome,
            "nif": loja.nif,
            "provincia": loja.provincia or "",
            "municipio": loja.municipio or "",
            "morada_texto": loja.morada_texto or "",
            "contacto": loja.contacto or "",
            "latitude": lat,
            "longitude": lng,
            "licenca_sanitaria": loja.licenca_sanitaria or "",
            "licenca_sanitaria_url": loja.licenca_sanitaria_url or "",
            "alvara": loja.alvara or "",
            "alvara_url": alvara_url,
            "representante_nome": loja.representante_nome or "",
            "representante_bi": loja.representante_bi or "",
            "representante_bi_url": loja.representante_bi_url or "",
            "comprovativo_iban_url": loja.comprovativo_iban_url or "",
            "contrato_aceite_em": loja.contrato_aceite_em.isoformat() if loja.contrato_aceite_em else None,
            "status_verificacao": loja.status_verificacao,
            "motivo_rejeicao": loja.motivo_rejeicao or "",
            "is_entrega_gratis": bool(loja.is_entrega_gratis),
            "estado": loja.estado,
            "score_reputacao": str(loja.score_reputacao),
            "comissao_percentagem": float(loja.comissao_percentagem or Decimal("20.00")),
            "tempo_preparacao_padrao_minutos": int(tempo_prep),
            "raio_entrega_km": float(loja.raio_entrega_km or Decimal("7.00")),
            "dados_bancarios": {
                "iban": dados_bancarios.get("iban", ""),
                "banco_nome": dados_bancarios.get("banco_nome", ""),
                "titular_conta": dados_bancarios.get("titular_conta", ""),
            },
            "conformidade_perfil": avaliar_conformidade_perfil(user) if user else None,
        }

    def get(self, request: Request) -> Response:
        loja = self.obter_loja_parceiro(exigir_loja=True)
        return Response(self._serialize_settings(loja, user=request.user), status=status.HTTP_200_OK)

    @transaction.atomic
    def patch(self, request: Request) -> Response:
        from django.contrib.gis.geos import Point
        from apps.accounts.compliance import (
            atualizar_estado_verificacao_apos_edicao,
            avaliar_conformidade_perfil,
        )
        from apps.accounts.validators_ao import (
            normalizar_e_validar_iban_angola,
            normalizar_e_validar_nif_angola,
            validar_bi_angola,
            validar_telemovel_angola,
        )

        loja = self.obter_loja_parceiro(exigir_loja=True)
        dados = request.data if isinstance(request.data, dict) else {}
        dados_bancarios = dict(loja.dados_bancarios or {})
        update_fields = ["dados_bancarios"]

        if "tempo_preparacao_padrao_minutos" in dados:
            try:
                tempo_val = int(dados["tempo_preparacao_padrao_minutos"])
            except (ValueError, TypeError) as exc:
                raise ValidationError(
                    {"tempo_preparacao_padrao_minutos": _("Informe um número inteiro válido para o tempo de preparação.")}
                ) from exc
            if tempo_val < 5 or tempo_val > 180:
                raise ValidationError(
                    {"tempo_preparacao_padrao_minutos": _("O tempo de preparação deve estar entre 5 e 180 minutos.")}
                )
            dados_bancarios["tempo_preparacao_minutos"] = tempo_val

        if "raio_entrega_km" in dados:
            try:
                novo_raio = Decimal(str(dados["raio_entrega_km"]))
            except Exception as exc:
                raise ValidationError(
                    {"raio_entrega_km": _("Informe um valor numérico válido para o raio de entrega.")}
                ) from exc
            if novo_raio < Decimal("0.5") or novo_raio > Decimal("50.0"):
                raise ValidationError(
                    {"raio_entrega_km": _("O raio de entrega deve estar entre 0.5 km e 50.0 km.")}
                )
            loja.raio_entrega_km = novo_raio
            update_fields.append("raio_entrega_km")

        for field_name in (
            "nome",
            "licenca_sanitaria",
            "alvara",
            "morada_texto",
            "provincia",
            "municipio",
            "representante_nome",
            "representante_bi_url",
            "alvara_url",
            "licenca_sanitaria_url",
            "comprovativo_iban_url",
        ):
            if field_name in dados and isinstance(dados[field_name], str) and dados[field_name].strip():
                setattr(loja, field_name, dados[field_name].strip())
                update_fields.append(field_name)

        if "contacto" in dados and isinstance(dados["contacto"], str) and dados["contacto"].strip():
            tel_ok, tel_res = validar_telemovel_angola(dados["contacto"])
            if not tel_ok:
                raise ValidationError({"contacto": tel_res})
            loja.contacto = tel_res
            update_fields.append("contacto")

        if "representante_bi" in dados and isinstance(dados["representante_bi"], str) and dados["representante_bi"].strip():
            bi_ok, bi_res = validar_bi_angola(dados["representante_bi"])
            if not bi_ok:
                raise ValidationError({"representante_bi": bi_res})
            loja.representante_bi = bi_res
            update_fields.append("representante_bi")

        if "nif" in dados and isinstance(dados["nif"], str) and dados["nif"].strip():
            nif_ok, novo_nif = normalizar_e_validar_nif_angola(dados["nif"])
            if not nif_ok:
                raise ValidationError({"nif": novo_nif})
            if ParceiroLoja.objects.filter(nif=novo_nif).exclude(pk=loja.pk).exists():
                raise ValidationError({"nif": _("Já existe outro estabelecimento registado com este NIF.")})
            loja.nif = novo_nif
            update_fields.append("nif")

        if "latitude" in dados and "longitude" in dados and dados["latitude"] is not None and dados["longitude"] is not None:
            try:
                lat_val = float(dados["latitude"])
                lng_val = float(dados["longitude"])
                if -90.0 <= lat_val <= 90.0 and -180.0 <= lng_val <= 180.0:
                    loja.geolocalizacao = Point(lng_val, lat_val, srid=4326)
                    update_fields.append("geolocalizacao")
            except (ValueError, TypeError):
                raise ValidationError({"latitude": _("Coordenadas GPS inválidas.")})

        if dados.get("aceitar_contrato") is True and not loja.contrato_aceite_em:
            loja.contrato_aceite_em = timezone.now()
            update_fields.append("contrato_aceite_em")

        if "is_entrega_gratis" in dados:
            val_gratis = dados["is_entrega_gratis"]
            if isinstance(val_gratis, str):
                loja.is_entrega_gratis = val_gratis.lower() in ("true", "1", "yes")
            else:
                loja.is_entrega_gratis = bool(val_gratis)
            update_fields.append("is_entrega_gratis")

        if "alvara_url" in dados and isinstance(dados["alvara_url"], str) and dados["alvara_url"].strip():
            dados_bancarios["alvara_url"] = dados["alvara_url"].strip()

        if "dados_bancarios" in dados and isinstance(dados["dados_bancarios"], dict):
            banco_in = dados["dados_bancarios"]
            if "iban" in banco_in and isinstance(banco_in["iban"], str) and banco_in["iban"].strip():
                iban_ok, iban_res = normalizar_e_validar_iban_angola(banco_in["iban"])
                if not iban_ok:
                    raise ValidationError({"iban": iban_res})
                dados_bancarios["iban"] = iban_res
            if "banco_nome" in banco_in and isinstance(banco_in["banco_nome"], str):
                dados_bancarios["banco_nome"] = banco_in["banco_nome"].strip()
            if "titular_conta" in banco_in and isinstance(banco_in["titular_conta"], str):
                dados_bancarios["titular_conta"] = banco_in["titular_conta"].strip()

        loja.dados_bancarios = dados_bancarios
        loja.save(update_fields=list(dict.fromkeys(update_fields)))

        conf = avaliar_conformidade_perfil(request.user)
        if atualizar_estado_verificacao_apos_edicao(loja, conf):
            conf = avaliar_conformidade_perfil(request.user)

        invalidar_cache_catalogo_imediato(loja_id=str(loja.id), motivo="partner_settings_updated")

        return Response(
            {
                "sucesso": True,
                "mensagem": _("Definições da loja atualizadas com sucesso."),
                **self._serialize_settings(loja, user=request.user),
            },
            status=status.HTTP_200_OK,
        )


class PublicProductDiscoveryView(APIView):
    """
    GET /api/v1/catalog/products/
    Lista produtos disponíveis de lojas ativas para a aba 'Produtos' na tela inicial.
    Suporta filtros por `q` (pesquisa) e `provincia` (ou `TODAS`).
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [CatalogBrowseThrottle, CatalogTextSearchThrottle]

    def get(self, request: Request) -> Response:
        from apps.catalog.models import ItemMenu
        q = (request.query_params.get("q") or "").strip()[:80]
        provincia_filtro = (request.query_params.get("provincia") or "").strip()[:60]
        try:
            limit = min(max(int(request.query_params.get("limit") or 60), 1), 120)
        except (ValueError, TypeError):
            limit = 60

        global_ver = obter_versao_catalogo_global()
        minute_bucket = timezone.now().strftime("%Y%m%d%H%M")
        prod_sig = f"{global_ver}|{minute_bucket}|{provincia_filtro.upper()}|{q.lower()}|{limit}"
        prod_cache_key = f"catalog:v:{global_ver}:products:{hashlib.md5(prod_sig.encode('utf-8')).hexdigest()}"
        cached_products = cache.get(prod_cache_key)
        if cached_products is not None:
            resp = Response(cached_products, status=status.HTTP_200_OK)
            resp["Cache-Control"] = "public, max-age=30, stale-while-revalidate=60"
            return resp

        qs = (
            ItemMenu.objects.select_related("categoria", "loja")
            .prefetch_related("loja__horarios")
            .defer(
                "alergenos",
                "loja__poligono_cobertura",
                "loja__dados_bancarios",
            )
            .filter(
                is_disponivel=True,
                loja__estado=ParceiroLoja.EstadoLoja.ATIVO,
            )
            .order_by("-id")
        )

        if provincia_filtro and provincia_filtro.upper() != "TODAS":
            qs = qs.filter(
                Q(loja__provincia__iexact=provincia_filtro)
                | Q(loja__provincia="", loja__morada_texto__icontains=provincia_filtro)
            )

        if q:
            qs = qs.filter(
                Q(nome__icontains=q)
                | Q(descricao__icontains=q)
                | Q(categoria__nome__icontains=q)
                | Q(loja__nome__icontains=q)
            )

        itens = list(qs[:limit])
        resultados = []
        loja_aberta_cache: dict[str, bool] = {}
        for item in itens:
            loja = item.loja
            if loja:
                lid = str(loja.id)
                if lid not in loja_aberta_cache:
                    loja_aberta_cache[lid] = bool(loja.is_loja_aberta())
                loja_aberta = loja_aberta_cache[lid]
            else:
                loja_aberta = True
            resultados.append(
                {
                    "id": str(item.id),
                    "nome": item.nome,
                    "descricao": item.descricao or "",
                    "preco_base": int(item.preco or 0),
                    "imagem_url": item.imagem_url or "",
                    "categoria_nome": item.categoria.nome if item.categoria else "Cardápio",
                    "loja_id": str(loja.id) if loja else "",
                    "loja_nome": loja.nome if loja else "Restaurante",
                    "loja_aberta": loja_aberta,
                    "loja_provincia": getattr(loja, "provincia", "") if loja else "",
                }
            )

        payload_out = {"count": len(resultados), "results": resultados}
        cache.set(prod_cache_key, payload_out, timeout=65)
        resp = Response(payload_out, status=status.HTTP_200_OK)
        resp["Cache-Control"] = "public, max-age=30, stale-while-revalidate=60"
        return resp





