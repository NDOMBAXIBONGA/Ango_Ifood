"""
Comando de Gestão do Django para Manipular as Cores Visuais do Painel Admin Personalizado.

Uso:
    python manage.py set_admin_color list
    python manage.py set_admin_color red
    python manage.py set_admin_color emerald
    python manage.py set_admin_color blue
    python manage.py set_admin_color purple
    python manage.py set_admin_color amber
    python manage.py set_admin_color midnight
    python manage.py set_admin_color bronze
    python manage.py set_admin_color "#FF5722"
"""
from django.core.management.base import BaseCommand
from apps.custom_admin.theme import list_available_themes, set_admin_theme


class Command(BaseCommand):
    help = "Manipula e configura o tema visual do Painel Admin Personalizado em tempo real."

    def add_arguments(self, parser):
        parser.add_argument(
            "cor_ou_tema",
            type=str,
            help="Nome do preset (red, emerald, blue, purple, amber, midnight, bronze), código HEX (#RRGGBB) ou 'list'.",
        )

    def handle(self, *args, **options):
        escolha = options["cor_ou_tema"].strip()

        if escolha.lower() == "list":
            self.stdout.write(self.style.SUCCESS("Temas visuais disponíveis para o Painel Admin Personalizado:"))
            for t in list_available_themes():
                self.stdout.write(f"  • {t['id']:<10} -> {t['name']:<34} (HEX: {t['hex']})")
            self.stdout.write("\nTambém pode passar qualquer código hexadecimal, ex: '#FF5722'")
            return

        try:
            ok = set_admin_theme(escolha)
            if ok:
                self.stdout.write(
                    self.style.SUCCESS(f"Cor visual do Painel Admin atualizada com sucesso para: '{escolha}'!")
                )
                self.stdout.write(self.style.NOTICE("Recarregue /painel-admin/ para visualizar a alteração."))
            else:
                self.stdout.write(self.style.ERROR(f"Tema ou código HEX inválido: '{escolha}'."))
        except Exception as exc:
            self.stdout.write(self.style.ERROR(f"Erro ao atualizar cor do painel: {exc}"))
