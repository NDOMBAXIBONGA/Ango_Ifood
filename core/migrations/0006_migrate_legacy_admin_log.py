"""
Migração de dados para preservar qualquer histórico existente da tabela `django_admin_log`
para a nova tabela imutável `core_admin_audit_log` antes do descarte do Django Admin.
"""
from django.db import migrations
from django.utils import timezone


def copy_legacy_admin_logs(apps, schema_editor):
    connection = schema_editor.connection
    existing_tables = set(connection.introspection.table_names())
    if "django_admin_log" not in existing_tables or "core_admin_audit_log" not in existing_tables:
        return

    AdminAuditLog = apps.get_model("core", "AdminAuditLog")
    CustomUser = apps.get_model("accounts", "CustomUser")
    user_map = {
        str(u.pk): (getattr(u, "nome", "") or getattr(u, "telemovel", "") or getattr(u, "email", "") or str(u.pk))
        for u in CustomUser.objects.all().only("id", "nome", "telemovel", "email")
    }

    action_map = {
        1: "CREATE",
        2: "UPDATE",
        3: "DELETE",
    }

    has_ct = "django_content_type" in existing_tables
    with connection.cursor() as cursor:
        if has_ct:
            cursor.execute(
                """
                SELECT l.action_time, l.user_id, l.object_id, l.object_repr,
                       l.action_flag, l.change_message, ct.app_label, ct.model
                FROM django_admin_log l
                LEFT JOIN django_content_type ct ON l.content_type_id = ct.id
                ORDER BY l.action_time ASC
                """
            )
        else:
            cursor.execute(
                """
                SELECT l.action_time, l.user_id, l.object_id, l.object_repr,
                       l.action_flag, l.change_message, 'legacy', 'unknown'
                FROM django_admin_log l
                ORDER BY l.action_time ASC
                """
            )
        rows = cursor.fetchall()

    if not rows:
        return

    to_create = []
    for action_time, user_id, object_id, object_repr, action_flag, change_message, app_label, model_name in rows:
        actor_id_str = str(user_id) if user_id is not None else None
        actor_label = user_map.get(actor_id_str, f"User#{actor_id_str}" if actor_id_str else "Sistema")
        obj = AdminAuditLog(
            actor_id=user_id if actor_id_str in user_map else None,
            actor_label=actor_label,
            ip_address="legacy-import",
            app_label=(app_label or "legacy")[:100],
            model_name=(model_name or "unknown")[:100],
            object_id=str(object_id or "")[:255],
            object_repr=str(object_repr or "")[:255],
            action_type=action_map.get(action_flag, "UPDATE"),
            message=str(change_message or "Registo importado do histórico anterior do Django Admin."),
            changes_json={"legacy_action_flag": action_flag, "imported_from": "django_admin_log"},
        )
        to_create.append(obj)

    created = AdminAuditLog.objects.bulk_create(to_create, batch_size=200)
    # Preserva timestamps históricos originais quando disponíveis
    for idx, (action_time, *_rest) in enumerate(rows):
        if action_time and idx < len(created) and created[idx].pk:
            if isinstance(action_time, str):
                from django.utils.dateparse import parse_datetime
                action_time = parse_datetime(action_time)
            if action_time is not None:
                if timezone.is_naive(action_time):
                    action_time = timezone.make_aware(action_time, timezone.get_default_timezone())
                AdminAuditLog.objects.filter(pk=created[idx].pk).update(criado_em=action_time)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0005_adminauditlog"),
    ]

    operations = [
        migrations.RunPython(copy_legacy_admin_logs, noop_reverse),
    ]
