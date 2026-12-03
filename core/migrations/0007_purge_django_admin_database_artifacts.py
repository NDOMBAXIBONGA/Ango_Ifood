"""
Migração de purga total dos artefactos residuais do Django Admin na base de dados
(executada após a migração 0006 ter preservado os dados históricos em `core_admin_audit_log`).
Remove:
1. Permissões e ligações associadas ao `app_label='admin'`.
2. ContentTypes com `app_label='admin'`.
3. Registos da app `admin` em `django_migrations`.
4. Tabela física `django_admin_log`.
"""
from django.db import migrations


def purge_django_admin_database_artifacts(apps, schema_editor):
    connection = schema_editor.connection
    existing_tables = set(connection.introspection.table_names())

    with connection.cursor() as cursor:
        # 1. Localiza ContentTypes do Django Admin ('admin') e limpa permissões ligadas
        if "django_content_type" in existing_tables:
            cursor.execute("SELECT id FROM django_content_type WHERE app_label = 'admin'")
            ct_ids = [row[0] for row in cursor.fetchall()]

            if ct_ids and "auth_permission" in existing_tables:
                placeholders = ", ".join(["%s"] * len(ct_ids))
                cursor.execute(
                    f"SELECT id FROM auth_permission WHERE content_type_id IN ({placeholders})",
                    ct_ids,
                )
                perm_ids = [row[0] for row in cursor.fetchall()]

                if perm_ids:
                    perm_placeholders = ", ".join(["%s"] * len(perm_ids))
                    if "auth_group_permissions" in existing_tables:
                        cursor.execute(
                            f"DELETE FROM auth_group_permissions WHERE permission_id IN ({perm_placeholders})",
                            perm_ids,
                        )
                    if "accounts_custom_user_user_permissions" in existing_tables:
                        cursor.execute(
                            f"DELETE FROM accounts_custom_user_user_permissions WHERE permission_id IN ({perm_placeholders})",
                            perm_ids,
                        )
                    cursor.execute(
                        f"DELETE FROM auth_permission WHERE id IN ({perm_placeholders})",
                        perm_ids,
                    )

            cursor.execute("DELETE FROM django_content_type WHERE app_label = 'admin'")

        # 2. Remove histórico de migrações da app 'admin'
        if "django_migrations" in existing_tables:
            cursor.execute("DELETE FROM django_migrations WHERE app = 'admin'")

        # 3. Remove definitivamente a tabela física django_admin_log
        if "django_admin_log" in existing_tables:
            if connection.vendor == "postgresql":
                cursor.execute("DROP TABLE IF EXISTS django_admin_log CASCADE")
            else:
                cursor.execute("DROP TABLE IF EXISTS django_admin_log")


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_migrate_legacy_admin_log"),
    ]

    operations = [
        migrations.RunPython(purge_django_admin_database_artifacts, noop_reverse),
    ]
