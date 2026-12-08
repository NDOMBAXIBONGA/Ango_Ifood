"""
Testes unitários e de integração para a API do Portal do Parceiro (RN-011 a RN-020).
"""
from datetime import time, timedelta
from decimal import Decimal

from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import CustomUser
from apps.catalog.models import CategoriaItem, HorarioFuncionamento, ItemMenu, ParceiroLoja


class PartnerPortalApiTests(TestCase):
    def setUp(self) -> None:
        self.client = APIClient()

        # Cria Utilizador Parceiro
        self.user_parceiro = CustomUser.objects.create_user(
            telemovel="+244923777888",
            email="parceiro@test.com",
            nome="Gerente Restaurante",
            estado=CustomUser.EstadoConta.ATIVO,
        )

        # Cria Loja Ativa associada ao Parceiro (RN-010, RN-011)
        self.loja = ParceiroLoja.objects.create(
            nome="Hamburgueria Central Luanda",
            proprietario=self.user_parceiro,
            nif="5000999888",
            morada_texto="Avenida 4 de Fevereiro, Luanda",
            contacto="+244923777888",
            licenca_sanitaria="LIC-2026-999",
            alvara="ALV-2026-888",
            geolocalizacao=Point(13.2345, -8.8123, srid=4326),
            raio_entrega_km=Decimal("7.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )

        # Cria Categoria no Menu
        self.categoria = CategoriaItem.objects.create(
            loja=self.loja,
            nome="Hambúrgueres",
            ordem_exibicao=1,
        )

        # URLs dos endpoints
        self.url_status = reverse("partner-store:store-status")
        self.url_hours = reverse("partner-store:store-hours")
        self.url_items = reverse("partner-catalog:partner-catalog-items-list")

        # Autentica o cliente com o utilizador parceiro
        self.client.force_authenticate(user=self.user_parceiro)

    def test_permission_denied_for_unauthenticated_or_non_partner(self) -> None:
        """RN-011: Utilizadores sem loja ativa recebem 403 Forbidden."""
        self.client.force_authenticate(user=None)
        res = self.client.patch(self.url_status, {"is_pausa_temporaria": True}, format="json")
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

        user_sem_loja = CustomUser.objects.create_user(
            telemovel="+244923000111",
            email="semloja@test.com",
            nome="Sem Loja",
            estado=CustomUser.EstadoConta.ATIVO,
        )
        self.client.force_authenticate(user=user_sem_loja)
        res_sem_loja = self.client.patch(self.url_status, {"is_pausa_temporaria": True}, format="json")
        self.assertEqual(res_sem_loja.status_code, status.HTTP_403_FORBIDDEN)

    def test_patch_store_status_pausa_temporaria_rn013(self) -> None:
        """RN-013: Ativação de pausa temporária calcula timestamp de reativação e atualiza BD/Redis."""
        payload = {
            "is_pausa_temporaria": True,
            "duracao_minutos": 45,
        }
        response = self.client.patch(self.url_status, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["estado"], ParceiroLoja.EstadoLoja.PAUSADO)
        self.assertTrue(response.data["is_pausa_temporaria"])
        self.assertIsNotNone(response.data["reativacao_automatica_em"])

        # Verifica na base de dados
        self.loja.refresh_from_db()
        self.assertEqual(self.loja.estado, ParceiroLoja.EstadoLoja.PAUSADO)

        # Verifica na cache Redis
        cached = cache.get(f"catalog:store:{self.loja.id}:pause_status")
        self.assertIsNotNone(cached)
        self.assertTrue(cached["is_pausa_temporaria"])

    def test_patch_store_status_cancelar_pausa_rn013(self) -> None:
        """RN-013: Cancelar pausa retorna estado para ATIVO e limpa a cache."""
        self.loja.estado = ParceiroLoja.EstadoLoja.PAUSADO
        self.loja.save()

        payload = {"is_pausa_temporaria": False}
        response = self.client.patch(self.url_status, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["estado"], ParceiroLoja.EstadoLoja.ATIVO)

        self.loja.refresh_from_db()
        self.assertEqual(self.loja.estado, ParceiroLoja.EstadoLoja.ATIVO)

    def test_crud_item_menu_e_invalidacao_indisponivel_rn014_rn015_rn016(self) -> None:
        """RN-014, RN-015, RN-016: Cria item e no update is_disponivel=False invalida cache imediatamente."""
        # Cria Item
        payload_create = {
            "categoria": str(self.categoria.id),
            "nome": "Hambúrguer Gourmet",
            "descricao": "Carne bovina 200g, queijo cheddar, bacon e molho especial.",
            "preco": 4500,  # Unidade inteira mínima (4500 Kz)
            "imagem_url": "https://cdn.delivery.local/burger.jpg",
            "alergenos": ["gluten", "lactose"],
            "is_disponivel": True,
        }
        res_create = self.client.post(self.url_items, payload_create, format="json")
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED)
        item_id = res_create.data["id"]

        # Atualiza para indisponível
        url_detail = f"{self.url_items}{item_id}/"
        res_update = self.client.patch(url_detail, {"is_disponivel": False}, format="json")
        self.assertEqual(res_update.status_code, status.HTTP_200_OK)
        self.assertFalse(res_update.data["is_disponivel"])

        # Verifica se o marcador de invalidação de cache foi criado no Redis
        last_invalidation = cache.get(f"catalog:store:{self.loja.id}:last_invalidation")
        self.assertIsNotNone(last_invalidation)
        self.assertEqual(last_invalidation["item_id"], item_id)
        self.assertFalse(last_invalidation["is_disponivel"])

    def test_store_hours_post_and_overlap_validation_rn012(self) -> None:
        """RN-012: Valida sobreposição de horários no mesmo dia da semana."""
        # Cria primeiro turno: 09:00 às 14:00 (Segunda-feira = 0)
        payload_1 = {
            "dia_semana": 0,
            "hora_abertura": "09:00:00",
            "hora_fecho": "14:00:00",
        }
        res_1 = self.client.post(self.url_hours, payload_1, format="json")
        self.assertEqual(res_1.status_code, status.HTTP_201_CREATED)

        # Tenta criar turno com sobreposição: 12:00 às 16:00 na Segunda-feira (colide das 12:00 às 14:00)
        payload_overlap = {
            "dia_semana": 0,
            "hora_abertura": "12:00:00",
            "hora_fecho": "16:00:00",
        }
        res_overlap = self.client.post(self.url_hours, payload_overlap, format="json")
        self.assertEqual(res_overlap.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("RN-012", str(res_overlap.data))

        # Turno válido sem colisão: 18:00 às 23:00 na Segunda-feira
        payload_valido = {
            "dia_semana": 0,
            "hora_abertura": "18:00:00",
            "hora_fecho": "23:00:00",
        }
        res_valido = self.client.post(self.url_hours, payload_valido, format="json")
        self.assertEqual(res_valido.status_code, status.HTTP_201_CREATED)


class StoreDiscoveryViewSetTests(TestCase):
    """
    Testes de integração para a ViewSet de Descoberta Geoespacial de Lojas (RN-025 a RN-030).
    Valida:
    - RN-025: Geofencing espacial PostGIS e validação de parâmetros lat/lng (HTTP 400 se ausentes).
    - RN-026: Disponibilidade operacional dinâmica e parâmetro `show_closed`.
    - RN-027: Algoritmo de ranking unificado (patrocinados, distância, reputação).
    - RN-028 / RN-029: Filtros de categoria, avaliação mínima, entrega grátis e max_eta.
    """

    def setUp(self) -> None:
        self.client = APIClient()
        self.url_discovery = reverse("catalog:store-discovery-list")

        # Ponto central de Luanda (Mutamba / Baixa): Longitude 13.2345, Latitude -8.8123
        self.ponto_centro_luanda = Point(13.2345, -8.8123, srid=4326)

        # Loja 1: Próxima (a ~500m do centro), aberta, com entrega grátis e score 4.90
        self.loja_proxima = ParceiroLoja.objects.create(
            nome="Pizzaria Bella Luanda",
            nif="500111222",
            morada_texto="Rua Rainha Ginga, Luanda",
            contacto="+244923111222",
            licenca_sanitaria="LIC-2026-001",
            alvara="ALV-2026-001",
            geolocalizacao=Point(13.2360, -8.8130, srid=4326),  # ~200 metros
            raio_entrega_km=Decimal("5.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            score_reputacao=Decimal("4.90"),
            is_patrocinado=False,
            is_entrega_gratis=True,
        )
        self.cat_pizza = CategoriaItem.objects.create(
            loja=self.loja_proxima,
            nome="Pizzas Tradicionais",
            ordem_exibicao=1,
        )

        # Horário 24/7 para a loja próxima estar sempre aberta
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=self.loja_proxima,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59, 59),
            )

        # Loja 2: Média distância (~2.5km), aberta, patrocinada (is_patrocinado=True), score 4.50
        self.loja_patrocinada = ParceiroLoja.objects.create(
            nome="Sushi Luanda Premium",
            nif="500222333",
            morada_texto="Ilha de Luanda",
            contacto="+244923222333",
            licenca_sanitaria="LIC-2026-002",
            alvara="ALV-2026-002",
            geolocalizacao=Point(13.2180, -8.7950, srid=4326),  # ~2.5 km
            raio_entrega_km=Decimal("6.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            score_reputacao=Decimal("4.50"),
            is_patrocinado=True,
            is_entrega_gratis=False,
        )
        self.cat_sushi = CategoriaItem.objects.create(
            loja=self.loja_patrocinada,
            nome="Sushi & Sashimi",
            ordem_exibicao=1,
        )
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=self.loja_patrocinada,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59, 59),
            )

        # Loja 3: Fechada (sem turnos de funcionamento), próxima (~800m), score 4.80
        self.loja_fechada = ParceiroLoja.objects.create(
            nome="Hamburgueria Noturna",
            nif="500333444",
            morada_texto="Kinaxixi, Luanda",
            contacto="+244923333444",
            licenca_sanitaria="LIC-2026-003",
            alvara="ALV-2026-003",
            geolocalizacao=Point(13.2380, -8.8180, srid=4326),
            raio_entrega_km=Decimal("4.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            score_reputacao=Decimal("4.80"),
            is_patrocinado=False,
            is_entrega_gratis=False,
        )
        # Não adiciona horários para que esteja sempre fechada

        # Loja 4: Muito distante (~35km em Viana), fora do raio de 5km
        self.loja_fora_do_raio = ParceiroLoja.objects.create(
            nome="Restaurante Viana Express",
            nif="500444555",
            morada_texto="Viana, Luanda",
            contacto="+244923444555",
            licenca_sanitaria="LIC-2026-004",
            alvara="ALV-2026-004",
            geolocalizacao=Point(13.3700, -8.9100, srid=4326),  # ~25 km
            raio_entrega_km=Decimal("5.00"),  # Não cobre o centro
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            score_reputacao=Decimal("5.00"),
            is_patrocinado=True,
            is_entrega_gratis=True,
        )
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=self.loja_fora_do_raio,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59, 59),
            )

    def test_missing_coordinates_returns_http_400_rn025(self) -> None:
        """RN-025: A ausência de lat ou lng deve retornar HTTP 400 Bad Request."""
        # Sem parâmetros
        res_sem_params = self.client.get(self.url_discovery)
        self.assertEqual(res_sem_params.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("lat", res_sem_params.data)
        self.assertIn("lng", res_sem_params.data)

        # Apenas com latitude
        res_sem_lng = self.client.get(self.url_discovery, {"lat": -8.8123})
        self.assertEqual(res_sem_lng.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("lng", res_sem_lng.data)

        # Coordenadas fora dos limites
        res_invalido = self.client.get(self.url_discovery, {"lat": 150.0, "lng": 13.2345})
        self.assertEqual(res_invalido.status_code, status.HTTP_400_BAD_REQUEST)

    def test_geofencing_excludes_out_of_radius_store_rn025(self) -> None:
        """RN-025: Lojas fora do raio de entrega configurado são estritamente excluídas."""
        params = {"lat": -8.8123, "lng": 13.2345}
        res = self.client.get(self.url_discovery, params)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        ids_retornados = [item["id"] for item in res.data["results"]]

        self.assertIn(str(self.loja_proxima.id), ids_retornados)
        self.assertIn(str(self.loja_patrocinada.id), ids_retornados)
        # A loja de Viana está a ~25km e tem raio de 5km -> deve ser excluída
        self.assertNotIn(str(self.loja_fora_do_raio.id), ids_retornados)

    def test_operational_availability_show_closed_rn026(self) -> None:
        """RN-026: Por padrão, lojas fechadas são omitidas. Com show_closed=True surgem no fim."""
        params_abertas = {"lat": -8.8123, "lng": 13.2345, "show_closed": False}
        res_abertas = self.client.get(self.url_discovery, params_abertas)

        self.assertEqual(res_abertas.status_code, status.HTTP_200_OK)
        ids_abertas = [item["id"] for item in res_abertas.data["results"]]
        self.assertNotIn(str(self.loja_fechada.id), ids_abertas)

        # Agora solicitando com show_closed=True
        params_com_fechadas = {"lat": -8.8123, "lng": 13.2345, "show_closed": True}
        res_com_fechadas = self.client.get(self.url_discovery, params_com_fechadas)

        self.assertEqual(res_com_fechadas.status_code, status.HTTP_200_OK)
        resultados = res_com_fechadas.data["results"]
        ids_com_fechadas = [item["id"] for item in resultados]
        self.assertIn(str(self.loja_fechada.id), ids_com_fechadas)

        # Verifica se as abertas vêm primeiro que a fechada
        pos_aberta = next(i for i, item in enumerate(resultados) if item["id"] == str(self.loja_proxima.id))
        pos_fechada = next(i for i, item in enumerate(resultados) if item["id"] == str(self.loja_fechada.id))
        self.assertLess(pos_aberta, pos_fechada)

    def test_unified_ranking_algorithm_rn027(self) -> None:
        """
        RN-027: O ranking unificado prioriza lojas abertas, depois patrocinadas (-is_patrocinado),
        depois distância linear e reputação.
        """
        params = {"lat": -8.8123, "lng": 13.2345}
        res = self.client.get(self.url_discovery, params)

        self.assertEqual(res.status_code, status.HTTP_200_OK)
        resultados = res.data["results"]

        # A loja patrocinada deve vir em 1.º lugar entre as abertas, mesmo estando a 2.5km
        # enquanto a pizzaria não patrocinada está a apenas ~200m
        self.assertEqual(resultados[0]["id"], str(self.loja_patrocinada.id))
        self.assertTrue(resultados[0]["is_patrocinado"])
        self.assertEqual(resultados[0]["etiqueta_patrocinado"], "Patrocinado")

        self.assertEqual(resultados[1]["id"], str(self.loja_proxima.id))
        self.assertFalse(resultados[1]["is_patrocinado"])

    def test_additional_filters_rn028(self) -> None:
        """RN-028: Validação dos filtros de tipo_cozinha, entrega_gratis e avaliacao_min."""
        # 1. Filtro por tipo_cozinha / categoria
        res_pizza = self.client.get(self.url_discovery, {
            "lat": -8.8123,
            "lng": 13.2345,
            "tipo_cozinha": "Pizza",
        })
        ids_pizza = [item["id"] for item in res_pizza.data["results"]]
        self.assertIn(str(self.loja_proxima.id), ids_pizza)
        self.assertNotIn(str(self.loja_patrocinada.id), ids_pizza)

        # 2. Filtro por entrega_gratis
        res_gratis = self.client.get(self.url_discovery, {
            "lat": -8.8123,
            "lng": 13.2345,
            "entrega_gratis": True,
        })
        ids_gratis = [item["id"] for item in res_gratis.data["results"]]
        self.assertIn(str(self.loja_proxima.id), ids_gratis)
        self.assertNotIn(str(self.loja_patrocinada.id), ids_gratis)

        # 3. Filtro por avaliacao_min
        res_reputacao = self.client.get(self.url_discovery, {
            "lat": -8.8123,
            "lng": 13.2345,
            "avaliacao_min": "4.80",
        })
        ids_reputacao = [item["id"] for item in res_reputacao.data["results"]]
        self.assertIn(str(self.loja_proxima.id), ids_reputacao)
        self.assertNotIn(str(self.loja_patrocinada.id), ids_reputacao)


class PartnerStoreComprehensiveFeatureTests(TestCase):
    """
    Cobertura completa e ponta a ponta de todas as funcionalidades do Portal do Parceiro / Loja:
    - Isolamento multi-tenant e RBAC em todos os endpoints
    - Isolamento do cardápio público e destaques por loja
    - Pausa temporária / retoma com duracao_minutos=0 / proteção de garantir_loja_parceiro_ativa
    - Itens + grupos de opções aninhados + ProtectedError + reset-all isolado
    - Vitrine CMS, Reservas de Mesa, Mensagens e ocultação pública de PII
    - Upload de mídia com destino isolado e stream
    - Finanças reais e Definições operacionais/fiscais
    - Terminal KDS (listar, aceitar, pronto, rejeitar, cancelar e histórico)
    - Autorização WebSocket do parceiro (loja__proprietario)
    """

    def setUp(self) -> None:
        self.client_a = APIClient()
        self.client_b = APIClient()
        self.client_cust = APIClient()
        self.client_anon = APIClient()

        self.partner_a = CustomUser.objects.create_user(
            telemovel="+244923111001",
            email="parceiro.a@test.com",
            nome="Parceiro Alfa",
            tipo_utilizador=CustomUser.TipoUtilizador.PARCEIRO,
            estado=CustomUser.EstadoConta.ATIVO,
        )
        self.loja_a = ParceiroLoja.objects.create(
            nome="Restaurante Alfa",
            proprietario=self.partner_a,
            nif="5400000001",
            morada_texto="Ingombota, Luanda",
            contacto="+244923111001",
            licenca_sanitaria="LIC-A-01",
            alvara="ALV-A-01",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
            raio_entrega_km=Decimal("8.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )
        for dia in range(7):
            HorarioFuncionamento.objects.create(
                loja=self.loja_a,
                dia_semana=dia,
                hora_abertura=time(0, 0),
                hora_fecho=time(23, 59, 59),
            )

        self.partner_b = CustomUser.objects.create_user(
            telemovel="+244923111002",
            email="parceiro.b@test.com",
            nome="Parceiro Beta",
            tipo_utilizador=CustomUser.TipoUtilizador.PARCEIRO,
            estado=CustomUser.EstadoConta.ATIVO,
        )
        self.loja_b = ParceiroLoja.objects.create(
            nome="Restaurante Beta",
            proprietario=self.partner_b,
            nif="5400000002",
            morada_texto="Talatona, Luanda",
            contacto="+244923111002",
            licenca_sanitaria="LIC-B-01",
            alvara="ALV-B-01",
            geolocalizacao=Point(13.1900, -8.9200, srid=4326),
            raio_entrega_km=Decimal("8.00"),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
        )

        self.customer = CustomUser.objects.create_user(
            telemovel="+244923111003",
            email="cliente.c@test.com",
            nome="Cliente Gama",
            tipo_utilizador=CustomUser.TipoUtilizador.CLIENTE,
            estado=CustomUser.EstadoConta.ATIVO,
        )

        self.cat_a = CategoriaItem.objects.create(loja=self.loja_a, nome="Grelhados Alfa", ordem_exibicao=1)
        self.item_a = ItemMenu.objects.create(
            loja=self.loja_a,
            categoria=self.cat_a,
            nome="Churrasco Alfa",
            preco=350000,
            is_disponivel=True,
            is_destaque=True,
        )
        self.cat_b = CategoriaItem.objects.create(loja=self.loja_b, nome="Sobremesas Beta", ordem_exibicao=1)
        self.item_b = ItemMenu.objects.create(
            loja=self.loja_b,
            categoria=self.cat_b,
            nome="Bolo Beta",
            preco=150000,
            is_disponivel=True,
            is_destaque=True,
        )

        self.client_a.force_authenticate(user=self.partner_a)
        self.client_b.force_authenticate(user=self.partner_b)
        self.client_cust.force_authenticate(user=self.customer)

    def test_multi_tenant_isolation_and_rbac_on_all_partner_endpoints(self) -> None:
        endpoints_get = [
            "/api/v1/partner/catalog/categories/",
            "/api/v1/partner/catalog/items/",
            "/api/v1/partner/store/hours/",
            "/api/v1/partner/store/storefront/",
            "/api/v1/partner/store/finances/",
            "/api/v1/partner/store/settings/",
            "/api/v1/partner/store/orders/",
        ]
        for url in endpoints_get:
            self.assertEqual(self.client_anon.get(url).status_code, status.HTTP_401_UNAUTHORIZED, msg=url)
            self.assertEqual(self.client_cust.get(url).status_code, status.HTTP_403_FORBIDDEN, msg=url)

        # Parceiro B só vê categorias da Loja B e recebe 403 ao tentar forjar X-Store-ID da Loja A
        res_cats_b = self.client_b.get("/api/v1/partner/catalog/categories/")
        self.assertEqual(res_cats_b.status_code, status.HTTP_200_OK)
        cat_ids_b = [c["id"] for c in (res_cats_b.data if isinstance(res_cats_b.data, list) else res_cats_b.data["results"])]
        self.assertIn(str(self.cat_b.id), cat_ids_b)
        self.assertNotIn(str(self.cat_a.id), cat_ids_b)

        hdr = {"HTTP_X_STORE_ID": str(self.loja_a.id)}
        self.assertEqual(
            self.client_b.get("/api/v1/partner/catalog/categories/", **hdr).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        res_item_patch_forged = self.client_b.patch(
            f"/api/v1/partner/catalog/items/{self.item_a.id}/availability/",
            {"is_disponivel": False},
            format="json",
            **hdr,
        )
        self.assertEqual(res_item_patch_forged.status_code, status.HTTP_403_FORBIDDEN)

        res_item_patch = self.client_b.patch(
            f"/api/v1/partner/catalog/items/{self.item_a.id}/availability/",
            {"is_disponivel": False},
            format="json",
        )
        self.assertEqual(res_item_patch.status_code, status.HTTP_404_NOT_FOUND)
        self.item_a.refresh_from_db()
        self.assertTrue(self.item_a.is_disponivel)

        res_hl = self.client_b.patch(
            f"/api/v1/partner/catalog/items/{self.item_a.id}/highlight/",
            {"is_destaque": False},
            format="json",
        )
        self.assertEqual(res_hl.status_code, status.HTTP_404_NOT_FOUND)

    def test_public_store_menu_strict_isolation_and_suspended_store(self) -> None:
        res = self.client_anon.get(f"/api/v1/catalog/stores/{self.loja_a.id}/menu/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        cat_nomes = [c["nome"] for c in res.data["categorias"]]
        self.assertIn("Grelhados Alfa", cat_nomes)
        self.assertNotIn("Sobremesas Beta", cat_nomes)

        destaques_titulos = [d["titulo"] for d in res.data["vitrine"]["identidade_home"]["pratos_destaque"]]
        self.assertIn("Churrasco Alfa", destaques_titulos)
        self.assertNotIn("Bolo Beta", destaques_titulos)

        # Loja suspensa devolve 404 na montra pública
        self.loja_b.estado = ParceiroLoja.EstadoLoja.SUSPENSO
        self.loja_b.save(update_fields=["estado"])
        res_susp = self.client_anon.get(f"/api/v1/catalog/stores/{self.loja_b.id}/menu/")
        self.assertEqual(res_susp.status_code, status.HTTP_404_NOT_FOUND)

    def test_emergency_pause_resume_and_garantir_loja_safety(self) -> None:
        from apps.accounts.views import garantir_loja_parceiro_ativa

        self.loja_a.raio_entrega_km = Decimal("12.00")
        self.loja_a.save(update_fields=["raio_entrega_km"])

        res_pause = self.client_a.patch(
            "/api/v1/partner/store/status/",
            {"is_pausa_temporaria": True, "duracao_minutos": 30},
            format="json",
        )
        self.assertEqual(res_pause.status_code, status.HTTP_200_OK)
        self.loja_a.refresh_from_db()
        self.assertFalse(self.loja_a.is_loja_aberta())

        res_get = self.client_a.get("/api/v1/partner/store/status/")
        self.assertEqual(res_get.status_code, status.HTTP_200_OK)
        self.assertTrue(res_get.data["is_pausa_temporaria"])
        self.assertIsNotNone(res_get.data["reativacao_automatica_em"])

        # garantir_loja_parceiro_ativa NÃO pode sobrescrever PAUSADO nem raio_entrega_km
        garantir_loja_parceiro_ativa(self.partner_a)
        self.loja_a.refresh_from_db()
        self.assertEqual(self.loja_a.estado, ParceiroLoja.EstadoLoja.PAUSADO)
        self.assertEqual(self.loja_a.raio_entrega_km, Decimal("12.00"))

        # Retoma enviando duracao_minutos=0 (payload do partner_shell.js)
        res_resume = self.client_a.patch(
            "/api/v1/partner/store/status/",
            {"is_pausa_temporaria": False, "duracao_minutos": 0},
            format="json",
        )
        self.assertEqual(res_resume.status_code, status.HTTP_200_OK)
        self.loja_a.refresh_from_db()
        self.assertEqual(self.loja_a.estado, ParceiroLoja.EstadoLoja.ATIVO)
        self.assertTrue(self.loja_a.is_loja_aberta())

        # Sem horários cadastrados, a loja fica fechada
        self.loja_a.horarios.all().delete()
        self.assertFalse(self.loja_a.is_loja_aberta())

    def test_menu_item_nested_options_protected_error_and_scoped_reset(self) -> None:
        from apps.orders.models import LinhaPedido, Pedido

        # Lista de itens funciona sem erro de models.Q
        res_list = self.client_a.get("/api/v1/partner/catalog/items/")
        self.assertEqual(res_list.status_code, status.HTTP_200_OK)

        # Cria item com grupos_opcoes e opcoes aninhadas (RN-014)
        res_create = self.client_a.post(
            "/api/v1/partner/catalog/items/",
            {
                "categoria": str(self.cat_a.id),
                "nome": "Hambúrguer Completo",
                "preco": 280000,
                "is_disponivel": True,
                "grupos_opcoes": [
                    {
                        "nome": "Ponto da Carne",
                        "is_obrigatorio": True,
                        "minimo_escolhas": 1,
                        "maximo_escolhas": 1,
                        "opcoes": [
                            {"nome": "Bem Passado", "preco_adicional": 0, "is_disponivel": True},
                            {"nome": "Queijo Extra", "preco_adicional": 50000, "is_disponivel": True},
                        ],
                    }
                ],
            },
            format="json",
        )
        self.assertEqual(res_create.status_code, status.HTTP_201_CREATED, msg=res_create.data)
        self.assertEqual(len(res_create.data["grupos_opcoes"]), 1)
        self.assertEqual(len(res_create.data["grupos_opcoes"][0]["opcoes"]), 2)

        # Item vinculado a um pedido histórico não gera 500 no DELETE (retorna 400 amigável)
        pedido = Pedido.objects.create(
            cliente=self.customer,
            loja=self.loja_a,
            estado=Pedido.EstadoPedido.ENTREGUE,
            subtotal=350000,
            taxa_entrega=50000,
            taxa_servico=15000,
            total_cobrado=415000,
        )
        LinhaPedido.objects.create(
            pedido=pedido,
            item=self.item_a,
            quantidade=1,
            preco_unitario_no_momento=350000,
        )
        res_del = self.client_a.delete(f"/api/v1/partner/catalog/items/{self.item_a.id}/")
        self.assertEqual(res_del.status_code, status.HTTP_400_BAD_REQUEST)

        # reset-all limpa apenas os itens da Loja A, preservando os da Loja B
        res_reset = self.client_a.post("/api/v1/partner/catalog/items/reset-all/", {}, format="json")
        self.assertEqual(res_reset.status_code, status.HTTP_200_OK)
        self.item_a.refresh_from_db()
        self.assertFalse(self.item_a.is_disponivel)
        self.assertTrue(ItemMenu.objects.filter(pk=self.item_b.id).exists())

    def test_storefront_cms_reservations_messages_and_privacy(self) -> None:
        res_put = self.client_a.put(
            "/api/v1/partner/store/storefront/",
            {
                "nome_loja": "Restaurante Alfa Premium",
                "vitrine": {
                    "identidade_home": {"slogan": "Grelha de Luanda", "aceita_reservas": True},
                    "sobre_nos": {"historia_restaurante": "Desde 2015 em Luanda."},
                    "localizacao_contacto": {
                        "morada_completa": "Marginal, Luanda",
                        "telefone_principal": "+244923999000",
                        "latitude": -8.8100,
                        "longitude": 13.2300,
                    },
                },
            },
            format="json",
        )
        self.assertEqual(res_put.status_code, status.HTTP_200_OK)
        self.loja_a.refresh_from_db()
        self.assertEqual(self.loja_a.nome, "Restaurante Alfa Premium")
        self.assertEqual(self.loja_a.dados_bancarios["vitrine_cms"]["sobre_nos"]["historia"], "Desde 2015 em Luanda.")

        # Cliente envia reserva e mensagem
        r_res = self.client_anon.post(
            f"/api/v1/catalog/stores/{self.loja_a.id}/reservations/",
            {"nome_cliente": "João Mesa", "telefone_cliente": "+244923000111", "numero_pessoas": 4},
            format="json",
        )
        self.assertEqual(r_res.status_code, status.HTTP_201_CREATED)
        res_id = r_res.data["reserva"]["id"]

        r_msg = self.client_anon.post(
            f"/api/v1/catalog/stores/{self.loja_a.id}/messages/",
            {"nome": "Maria", "contacto": "maria@test.com", "mensagem": "Tem opção vegetariana?"},
            format="json",
        )
        self.assertEqual(r_msg.status_code, status.HTTP_201_CREATED)
        msg_id = r_msg.data["registo"]["id"]

        # GET público não vaza PII de clientes
        self.assertEqual(self.client_anon.get(f"/api/v1/catalog/stores/{self.loja_a.id}/reservations/").data["reservas"], [])
        self.assertEqual(self.client_anon.get(f"/api/v1/catalog/stores/{self.loja_a.id}/messages/").data["mensagens"], [])

        # Parceiro dono vê e responde
        sf_a = self.client_a.get("/api/v1/partner/store/storefront/")
        self.assertEqual(len(sf_a.data["reservas"]), 1)
        self.assertEqual(len(sf_a.data["mensagens"]), 1)

        r_upd = self.client_a.patch(
            "/api/v1/partner/store/storefront/",
            {"acao": "atualizar_reserva", "reserva_id": res_id, "estado": "RECUSADA"},
            format="json",
        )
        self.assertEqual(r_upd.status_code, status.HTTP_200_OK)
        self.assertEqual(r_upd.data["reservas"][0]["estado"], "RECUSADA")

        r_rep = self.client_a.patch(
            "/api/v1/partner/store/storefront/",
            {"acao": "responder_mensagem", "mensagem_id": msg_id, "resposta_parceiro": "Sim, temos várias!"},
            format="json",
        )
        self.assertEqual(r_rep.status_code, status.HTTP_200_OK)
        self.assertTrue(r_rep.data["mensagens"][0]["lida"])

        # Desativar reservas bloqueia novas reservas públicas
        self.client_a.patch(
            "/api/v1/partner/store/storefront/",
            {"vitrine": {"identidade_home": {"aceita_reservas": False}}},
            format="json",
        )
        r_res_blocked = self.client_anon.post(
            f"/api/v1/catalog/stores/{self.loja_a.id}/reservations/",
            {"nome_cliente": "Pedro", "numero_pessoas": 2},
            format="json",
        )
        self.assertEqual(r_res_blocked.status_code, status.HTTP_400_BAD_REQUEST)

    def test_media_upload_destino_isolation_and_finances_settings_kds_ws(self) -> None:
        import os
        from asgiref.sync import async_to_sync
        from django.conf import settings
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.orders.consumers import OrderTrackingConsumer
        from apps.orders.models import Pedido

        # 1. Upload para catálogo não polui galeria pública da vitrine
        img_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        f_cat = SimpleUploadedFile("prato.png", img_bytes, content_type="image/png")
        r_up = self.client_a.post(
            "/api/v1/partner/store/upload/",
            {"arquivo": f_cat, "destino": "catalogo"},
            format="multipart",
        )
        self.assertEqual(r_up.status_code, status.HTTP_201_CREATED)
        rel_url = r_up.data["relative_url"]
        uploaded_disk = os.path.join(settings.BASE_DIR, rel_url.lstrip("/"))
        try:
            self.loja_a.refresh_from_db()
            galeria = self.loja_a.dados_bancarios.get("vitrine_cms", {}).get("sobre_nos", {}).get("galeria_midia", [])
            self.assertFalse(any(rel_url in str(g.get("url", "")) for g in galeria))

            # MediaStreamView serve o ficheiro
            r_stream = self.client_anon.get(rel_url)
            self.assertEqual(r_stream.status_code, status.HTTP_200_OK)
        finally:
            if os.path.isfile(uploaded_disk):
                os.remove(uploaded_disk)

        # 2. Settings + Finanças
        r_set = self.client_a.patch(
            "/api/v1/partner/store/settings/",
            {
                "nome": "Restaurante Alfa Atualizado",
                "tempo_preparacao_padrao_minutos": 35,
                "raio_entrega_km": 11.5,
                "is_entrega_gratis": True,
                "dados_bancarios": {"banco_nome": "BFA", "titular_conta": "Alfa Lda", "iban": "AO06000600001234567890123"},
            },
            format="json",
        )
        self.assertEqual(r_set.status_code, status.HTTP_200_OK)
        self.assertEqual(r_set.data["tempo_preparacao_padrao_minutos"], 35)
        self.assertTrue(r_set.data["is_entrega_gratis"])

        # Finanças exclui CANCELADO e REJEITADO
        Pedido.objects.create(
            cliente=self.customer, loja=self.loja_a, estado=Pedido.EstadoPedido.ENTREGUE,
            subtotal=100000, taxa_entrega=0, taxa_servico=5000, total_cobrado=105000,
        )
        Pedido.objects.create(
            cliente=self.customer, loja=self.loja_a, estado=Pedido.EstadoPedido.REJEITADO,
            subtotal=200000, taxa_entrega=0, taxa_servico=10000, total_cobrado=210000,
        )
        r_fin = self.client_a.get("/api/v1/partner/store/finances/")
        self.assertEqual(r_fin.status_code, status.HTTP_200_OK)
        self.assertEqual(r_fin.data["faturacao_bruta_hoje_centimos"], 105000)
        self.assertEqual(r_fin.data["pedidos_concluidos_hoje"], 1)

        # 3. KDS Orders + WebSocket autorização
        p_ativo = Pedido.objects.create(
            cliente=self.customer, loja=self.loja_a, estado=Pedido.EstadoPedido.AGUARDA_PARCEIRO,
            subtotal=300000, taxa_entrega=50000, taxa_servico=15000, total_cobrado=365000,
        )
        p_b = Pedido.objects.create(
            cliente=self.customer, loja=self.loja_b, estado=Pedido.EstadoPedido.AGUARDA_PARCEIRO,
            subtotal=150000, taxa_entrega=50000, taxa_servico=7500, total_cobrado=207500,
        )

        # KDS rejeição sem motivo -> 400
        self.assertEqual(
            self.client_a.post(f"/api/v1/partner/store/orders/{p_ativo.id}/reject/", {"motivo": ""}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        # KDS cross-store -> 404
        self.assertEqual(
            self.client_a.post(f"/api/v1/partner/store/orders/{p_b.id}/accept/", {"tempo_preparacao_minutos": 20}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        # KDS accept -> ready
        self.assertEqual(
            self.client_a.post(f"/api/v1/partner/store/orders/{p_ativo.id}/accept/", {"tempo_preparacao_minutos": 25}, format="json").status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client_a.post(f"/api/v1/partner/store/orders/{p_ativo.id}/ready/", {}, format="json").status_code,
            status.HTTP_200_OK,
        )
        # Enquanto PRONTO (antes da entrega), o pedido continua no KDS ativo (Prontos) e não vai para Histórico
        r_ativos = self.client_a.get("/api/v1/partner/store/orders/")
        self.assertEqual(r_ativos.status_code, status.HTTP_200_OK)
        self.assertTrue(any(o["pedido_id"] == str(p_ativo.id) and o["is_pronto"] for o in r_ativos.data))

        r_hist_pronto = self.client_a.get("/api/v1/partner/store/orders/?historico=true")
        self.assertEqual(r_hist_pronto.status_code, status.HTTP_200_OK)
        self.assertFalse(any(o["pedido_id"] == str(p_ativo.id) for o in r_hist_pronto.data))

        # Após ENTREGUE ao cliente, o pedido sai do KDS ativo (Prontos) e aparece no Histórico
        p_ativo.estado = Pedido.EstadoPedido.ENTREGUE
        p_ativo.save(update_fields=["estado"])

        r_ativos_pos = self.client_a.get("/api/v1/partner/store/orders/")
        self.assertFalse(any(o["pedido_id"] == str(p_ativo.id) for o in r_ativos_pos.data))

        r_hist = self.client_a.get("/api/v1/partner/store/orders/?historico=true")
        self.assertEqual(r_hist.status_code, status.HTTP_200_OK)
        self.assertTrue(any(o["pedido_id"] == str(p_ativo.id) and o["is_entregue"] for o in r_hist.data))

        # WebSocket autorização reconhece parceiro dono da loja (loja__proprietario)
        consumer = OrderTrackingConsumer()
        ok, role, _ = async_to_sync(consumer._verificar_autorizacao_pedido)(self.partner_a.id, str(p_ativo.id))
        self.assertTrue(ok)
        self.assertEqual(role, "parceiro")


