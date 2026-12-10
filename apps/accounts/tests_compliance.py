"""
Testes Automatizados de Conformidade Legal de Perfis em Angola:
- Validadores oficiais (BI, NIF AGT, IBAN AO06, Matrícula, Telemóvel +244, Placeholders)
- Registo simples mantido + acesso limitado enquanto < 100%
- Desbloqueio imediato para Cliente ao confirmar morada real
- Transição INCOMPLETO -> EM_ANALISE -> APROVADO (via Admin KYC) para Parceiro e Estafeta (Mota vs Bicicleta)
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.gis.geos import Point
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.compliance import avaliar_conformidade_perfil
from apps.accounts.models import Morada, PerfilConsentimento
from apps.accounts.validators_ao import (
    is_placeholder_texto,
    normalizar_e_validar_iban_angola,
    normalizar_e_validar_nif_angola,
    validar_bi_angola,
    validar_matricula_angola,
    validar_telemovel_angola,
)
from apps.catalog.models import CategoriaItem, ItemMenu, ParceiroLoja
from apps.logistics.models import Estafeta

User = get_user_model()


class ValidadoresAngolaTest(TestCase):
    def test_validadores_rejeitam_placeholders_e_aceitam_formatos_reais(self) -> None:
        self.assertTrue(is_placeholder_texto("Luanda, Angola"))
        self.assertTrue(is_placeholder_texto("LD-00-00-AA"))
        self.assertTrue(is_placeholder_texto("NIF-12345678"))
        self.assertFalse(is_placeholder_texto("Churrasqueira Marginal Lda"))

        ok_bi, val_bi = validar_bi_angola("004512890la042")
        self.assertTrue(ok_bi)
        self.assertEqual(val_bi, "004512890LA042")
        self.assertFalse(validar_bi_angola("000000000LA000")[0])
        self.assertFalse(validar_bi_angola("12345")[0])

        ok_nif_emp, val_nif_emp = normalizar_e_validar_nif_angola("5401234567")
        self.assertTrue(ok_nif_emp)
        self.assertEqual(val_nif_emp, "5401234567")
        self.assertTrue(normalizar_e_validar_nif_angola("004512890LA042")[0])
        self.assertFalse(normalizar_e_validar_nif_angola("NIF-AB123456")[0])
        self.assertFalse(normalizar_e_validar_nif_angola("5400000000")[0])

        ok_iban, val_iban = normalizar_e_validar_iban_angola("AO06.0040.0000.1234.5678.9012.3")
        self.assertTrue(ok_iban)
        self.assertEqual(val_iban, "AO06004000001234567890123")
        self.assertFalse(normalizar_e_validar_iban_angola("AO06.0040.0000.0000.0000.0000.0")[0])
        self.assertFalse(normalizar_e_validar_iban_angola("PT50000201231234567890154")[0])

        ok_mat, val_mat = validar_matricula_angola("ld 44 99 af")
        self.assertTrue(ok_mat)
        self.assertEqual(val_mat, "LD-44-99-AF")
        self.assertFalse(validar_matricula_angola("LD-00-00-AA")[0])

        ok_tel, val_tel = validar_telemovel_angola("923 456 789")
        self.assertTrue(ok_tel)
        self.assertEqual(val_tel, "+244923456789")
        self.assertFalse(validar_telemovel_angola("999999999")[0])


class ConformidadeAcessoLimitadoTest(TestCase):
    def setUp(self) -> None:
        self.api = APIClient()
        self.admin = User.objects.create_superuser(
            telemovel="+244923999000",
            email="admin.kyc@angoifood.ao",
            nome="Admin Conformidade",
            password="Password123!",
        )

    def test_cliente_registo_simples_bloqueado_no_checkout_ate_confirmar_morada_real(self) -> None:
        # Registo simples sem fricção
        reg = self.api.post(
            "/api/v1/auth/complete-registration/",
            {
                "nome": "Joao Paulo Silva",
                "email": "joao.silva@angoifood.ao",
                "telemovel": "+244923111222",
                "data_nascimento": "1995-05-10",
                "password": "Password123!",
                "tipo_utilizador": "CLIENTE",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            },
            format="json",
        )
        self.assertEqual(reg.status_code, 201, reg.content)
        conf = reg.data["conformidade_perfil"]
        self.assertFalse(conf["completo"])
        self.assertFalse(conf["aprovado_operacao"])
        self.assertEqual(conf["url_completar"], "/moradas/")

        token = reg.data["tokens"]["access"]
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        # Cria uma loja ativa de teste para tentar checkout
        dono = User.objects.create_user(
            telemovel="+244923111333",
            email="dono.ativo@angoifood.ao",
            nome="Dono Ativo",
            password="Password123!",
            tipo_utilizador="PARCEIRO",
        )
        loja = ParceiroLoja.objects.create(
            proprietario=dono,
            nome="Restaurante Teste Ativo",
            nif="5401234999",
            morada_texto="Rua da Missão 12",
            contacto="+244923111333",
            geolocalizacao=Point(13.2343, -8.8368, srid=4326),
            estado=ParceiroLoja.EstadoLoja.ATIVO,
            status_verificacao=ParceiroLoja.StatusVerificacao.APROVADO,
        )
        cat = CategoriaItem.objects.create(loja=loja, nome="Pratos")
        item = ItemMenu.objects.create(categoria=cat, nome="Muamba", preco=350000)

        # Pode navegar no catálogo normalmente
        self.assertEqual(self.api.get("/api/v1/catalog/stores/?lat=-8.8368&lng=13.2343&show_closed=true").status_code, 200)

        # Checkout bloqueado com 403 PROFILE_INCOMPLETE enquanto não tiver morada real
        prev_block = self.api.post(
            "/api/v1/orders/checkout/preview/",
            {
                "loja_id": str(loja.id),
                "morada_id": "morada_principal",
                "itens": [{"item_id": str(item.id), "quantidade": 1}],
            },
            format="json",
        )
        self.assertEqual(prev_block.status_code, 403)
        self.assertEqual(prev_block.data["codigo"], "PROFILE_INCOMPLETE")

        # Cliente adiciona a sua morada real -> desbloqueio imediato (100%)
        m_resp = self.api.post(
            "/api/v1/auth/moradas/",
            {
                "texto_endereco": "Rua Comandante Valódia 45, Luanda",
                "provincia": "Luanda",
                "municipio": "Ingombota",
                "latitude": -8.8360,
                "longitude": 13.2340,
            },
            format="json",
        )
        self.assertEqual(m_resp.status_code, 201, m_resp.content)

        comp_after = self.api.get("/api/v1/auth/profile-compliance/")
        self.assertEqual(comp_after.status_code, 200)
        self.assertTrue(comp_after.data["completo"])
        self.assertTrue(comp_after.data["aprovado_operacao"])
        self.assertEqual(comp_after.data["percentagem"], 100)

    def test_parceiro_acesso_limitado_em_analise_e_aprovacao_admin(self) -> None:
        reg = self.api.post(
            "/api/v1/auth/complete-registration/",
            {
                "nome": "Maria Fernanda Costa",
                "email": "maria.parceiro@angoifood.ao",
                "telemovel": "+244923222111",
                "data_nascimento": "1988-03-15",
                "password": "Password123!",
                "tipo_utilizador": "PARCEIRO",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            },
            format="json",
        )
        self.assertEqual(reg.status_code, 201, reg.content)
        self.assertFalse(reg.data["conformidade_perfil"]["aprovado_operacao"])
        self.assertEqual(reg.data["conformidade_perfil"]["estado_verificacao"], "INCOMPLETO")

        token = reg.data["tokens"]["access"]
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        # Em modo limitado PODE criar categorias no cardápio
        cat_resp = self.api.post("/api/v1/partner/catalog/categories/", {"nome": "Grelhados"}, format="json")
        self.assertEqual(cat_resp.status_code, 201, cat_resp.content)

        # Loja NÃO aparece no catálogo público enquanto PENDENTE
        loja = ParceiroLoja.objects.get(proprietario__email="maria.parceiro@angoifood.ao")
        self.assertEqual(loja.estado, ParceiroLoja.EstadoLoja.PENDENTE)

        # Preenche 100% dos dados legais angolanos
        upd = self.api.patch(
            "/api/v1/partner/store/settings/",
            {
                "nome": "Sabores da Ilha Lda",
                "nif": "5401234567",
                "provincia": "Luanda",
                "municipio": "Ingombota",
                "morada_texto": "Av. Murtala Mohamed 88, Ilha de Luanda",
                "contacto": "+244923222111",
                "latitude": -8.8050,
                "longitude": 13.2250,
                "alvara": "ALV-2026-0091",
                "alvara_url": "/media/uploads/vitrine/alvara.jpg",
                "licenca_sanitaria": "LIC-ANIESA-2026-44",
                "licenca_sanitaria_url": "/media/uploads/vitrine/licenca.jpg",
                "representante_nome": "Maria Fernanda Costa",
                "representante_bi": "004512890LA042",
                "representante_bi_url": "/media/uploads/vitrine/bi.jpg",
                "comprovativo_iban_url": "/media/uploads/vitrine/iban.jpg",
                "aceitar_contrato": True,
                "dados_bancarios": {
                    "banco_nome": "Banco Angolano de Investimentos (BAI)",
                    "titular_conta": "Sabores da Ilha Lda",
                    "iban": "AO06004000001234567890123",
                },
            },
            format="json",
        )
        self.assertEqual(upd.status_code, 200, upd.content)
        self.assertTrue(upd.data["conformidade_perfil"]["completo"])
        self.assertEqual(upd.data["conformidade_perfil"]["estado_verificacao"], "EM_ANALISE")
        self.assertFalse(upd.data["conformidade_perfil"]["aprovado_operacao"])

        # Admin aprova na fila KYC -> loja passa a ATIVO + APROVADO
        self.client.force_login(self.admin)
        dec = self.client.post(
            f"/painel-admin/verificacao/parceiro/{loja.id}/decidir/",
            {"acao": "aprovar", "filtro": "EM_ANALISE"},
        )
        self.assertEqual(dec.status_code, 302)
        loja.refresh_from_db()
        self.assertEqual(loja.estado, ParceiroLoja.EstadoLoja.ATIVO)
        self.assertEqual(loja.status_verificacao, ParceiroLoja.StatusVerificacao.APROVADO)

    def test_estafeta_bicicleta_isento_de_carta_seguro_e_bloqueado_ate_aprovacao_admin(self) -> None:
        reg = self.api.post(
            "/api/v1/auth/complete-registration/",
            {
                "nome": "Carlos Manuel Neto",
                "email": "carlos.estafeta@angoifood.ao",
                "telemovel": "+244923333444",
                "data_nascimento": "1993-07-22",
                "password": "Password123!",
                "tipo_utilizador": "ESTAFETA",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            },
            format="json",
        )
        self.assertEqual(reg.status_code, 201, reg.content)
        token = reg.data["tokens"]["access"]
        self.api.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        # Bloqueado ao tentar ficar online antes de completar dados
        onl_block = self.api.post(
            "/api/v1/logistics/couriers/availability/",
            {"is_online": True, "latitude": -8.8368, "longitude": 13.2343},
            format="json",
        )
        self.assertEqual(onl_block.status_code, 403)
        self.assertEqual(onl_block.data["codigo"], "PROFILE_INCOMPLETE")

        # Muda para BICICLETA e preenche apenas os dados exigidos para bicicleta (sem carta/seguro/livrete)
        upd = self.api.patch(
            "/api/v1/logistics/couriers/me/",
            {
                "tipo_veiculo": "BICICLETA",
                "numero_bi": "005612345LA031",
                "nif": "005612345LA031",
                "bi_frente_url": "/media/uploads/estafetas/bi_f.jpg",
                "bi_verso_url": "/media/uploads/estafetas/bi_v.jpg",
                "selfie_verificacao_url": "/media/uploads/estafetas/selfie.jpg",
                "provincia": "Luanda",
                "municipio": "Talatona",
                "morada_residencia": "Bairro Benfica, Rua 4",
                "banco_nome": "BFA",
                "titular_conta": "Carlos Manuel Neto",
                "iban": "AO06000600009876543210987",
                "aceitar_contrato": True,
            },
            format="json",
        )
        self.assertEqual(upd.status_code, 200, upd.content)
        self.assertTrue(upd.data["conformidade_perfil"]["completo"])
        self.assertEqual(upd.data["conformidade_perfil"]["estado_verificacao"], "EM_ANALISE")

        # Enquanto EM_ANALISE, tentar ficar online devolve 403 VERIFICATION_PENDING
        onl_pend = self.api.post(
            "/api/v1/logistics/couriers/availability/",
            {"is_online": True, "latitude": -8.8368, "longitude": 13.2343},
            format="json",
        )
        self.assertEqual(onl_pend.status_code, 403)
        self.assertEqual(onl_pend.data["codigo"], "VERIFICATION_PENDING")

        # Admin aprova -> pode ficar online imediatamente!
        est = Estafeta.objects.get(utilizador__email="carlos.estafeta@angoifood.ao")
        self.client.force_login(self.admin)
        self.client.post(
            f"/painel-admin/verificacao/estafeta/{est.id}/decidir/",
            {"acao": "aprovar", "filtro": "EM_ANALISE"},
        )
        onl_ok = self.api.post(
            "/api/v1/logistics/couriers/availability/",
            {"is_online": True, "latitude": -8.8368, "longitude": 13.2343},
            format="json",
        )
        self.assertEqual(onl_ok.status_code, 200, onl_ok.content)


class HistoricoSenhaNaoReutilizavelTest(TestCase):
    def test_nao_permite_reutilizar_senhas_anteriores(self) -> None:
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        user = User.objects.create_user(
            email="seguranca.senha@angoifood.ao",
            telemovel="+244923888777",
            nome="Seguranca Teste",
            password="SenhaInicial123!",
            tipo_utilizador="PARCEIRO",
        )
        api = APIClient()
        uid = urlsafe_base64_encode(force_bytes(user.pk))

        # 1. Tentar redefinir para a mesma senha atual -> bloqueado (400 senha_ja_utilizada)
        tok1 = default_token_generator.make_token(user)
        r_same = api.post(
            "/api/v1/auth/password-reset/confirm-link/",
            {"uid": uid, "token": tok1, "nova_senha": "SenhaInicial123!", "confirmar_senha": "SenhaInicial123!"},
            format="json",
        )
        self.assertEqual(r_same.status_code, 400)
        self.assertEqual(r_same.data["erro"], "senha_ja_utilizada")

        # 2. Redefinir para uma senha nova -> sucesso (200)
        tok2 = default_token_generator.make_token(user)
        r_new = api.post(
            "/api/v1/auth/password-reset/confirm-link/",
            {"uid": uid, "token": tok2, "nova_senha": "NovaSenha456!", "confirmar_senha": "NovaSenha456!"},
            format="json",
        )
        self.assertEqual(r_new.status_code, 200)

        # 3. Tentar voltar para a primeira senha -> bloqueado (400 senha_ja_utilizada)
        user.refresh_from_db()
        tok3 = default_token_generator.make_token(user)
        r_reuse = api.post(
            "/api/v1/auth/password-reset/confirm-link/",
            {"uid": uid, "token": tok3, "nova_senha": "SenhaInicial123!", "confirmar_senha": "SenhaInicial123!"},
            format="json",
        )
        self.assertEqual(r_reuse.status_code, 400)
        self.assertEqual(r_reuse.data["erro"], "senha_ja_utilizada")


class ToggleKycAngolaTest(TestCase):
    def test_desativar_kyc_desbloqueia_tudo_e_reativar_volta_a_bloquear(self) -> None:
        from apps.orders.models import Pedido

        admin = User.objects.create_superuser(
            telemovel="+244923999111",
            email="admin.toggle@angoifood.ao",
            nome="Admin Toggle",
            password="Password123!",
        )
        api = APIClient()

        # Cria Parceiro (PENDENTE) e Estafeta (PENDENTE)
        r_par = api.post(
            "/api/v1/auth/complete-registration/",
            {
                "nome": "Loja Teste Toggle",
                "email": "parceiro.toggle@angoifood.ao",
                "telemovel": "+244923444111",
                "data_nascimento": "1990-01-01",
                "password": "Password123!",
                "tipo_utilizador": "PARCEIRO",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            },
            format="json",
        )
        self.assertEqual(r_par.status_code, 201)
        tok_par = r_par.data["tokens"]["access"]
        loja = ParceiroLoja.objects.get(proprietario__email="parceiro.toggle@angoifood.ao")

        r_est = api.post(
            "/api/v1/auth/complete-registration/",
            {
                "nome": "Estafeta Teste Toggle",
                "email": "estafeta.toggle@angoifood.ao",
                "telemovel": "+244923444222",
                "data_nascimento": "1991-01-01",
                "password": "Password123!",
                "tipo_utilizador": "ESTAFETA",
                "termos_utilizacao": True,
                "politica_privacidade": True,
            },
            format="json",
        )
        self.assertEqual(r_est.status_code, 201)
        tok_est = r_est.data["tokens"]["access"]

        cli = User.objects.create_user(
            email="cli.toggle@angoifood.ao",
            telemovel="+244923444333",
            nome="Cliente Toggle",
            password="Password123!",
            tipo_utilizador="CLIENTE",
        )
        pedido = Pedido.objects.create(
            cliente=cli,
            loja=loja,
            estado=Pedido.EstadoPedido.AGUARDA_PARCEIRO,
            subtotal=100000,
            taxa_entrega=50000,
            taxa_servico=5000,
            total_cobrado=155000,
        )

        # 1. Com KYC ATIVO -> Parceiro e Estafeta são bloqueados (403)
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_par}")
        self.assertEqual(
            api.post(f"/api/v1/partner/store/orders/{pedido.id}/accept/", {"tempo_preparacao_minutos": 20}, format="json").status_code,
            403,
        )
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_est}")
        self.assertEqual(
            api.post("/api/v1/logistics/couriers/availability/", {"is_online": True, "latitude": -8.8368, "longitude": 13.2343}, format="json").status_code,
            403,
        )

        # 2. Admin DESATIVA KYC -> Parceiro e Estafeta ficam 100% disponíveis
        self.client.force_login(admin)
        self.assertEqual(self.client.post("/painel-admin/verificacao/toggle/", {"filtro": "EM_ANALISE"}).status_code, 302)

        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_par}")
        self.assertEqual(
            api.post(f"/api/v1/partner/store/orders/{pedido.id}/accept/", {"tempo_preparacao_minutos": 20}, format="json").status_code,
            200,
        )
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_est}")
        self.assertEqual(
            api.post("/api/v1/logistics/couriers/availability/", {"is_online": True, "latitude": -8.8368, "longitude": 13.2343}, format="json").status_code,
            200,
        )
        self.assertEqual(api.get("/api/v1/auth/profile-compliance/").data["aprovado_operacao"], True)

        # 3. Admin REATIVA KYC -> Volta a bloquear tudo imediatamente (403)
        self.assertEqual(self.client.post("/painel-admin/verificacao/toggle/", {"filtro": "EM_ANALISE"}).status_code, 302)

        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_par}")
        self.assertEqual(
            api.post(f"/api/v1/partner/store/orders/{pedido.id}/ready/", {}, format="json").status_code,
            403,
        )
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {tok_est}")
        self.assertEqual(api.get("/api/v1/logistics/trips/available/").status_code, 403)
        self.assertEqual(api.get("/api/v1/auth/profile-compliance/").data["aprovado_operacao"], False)
