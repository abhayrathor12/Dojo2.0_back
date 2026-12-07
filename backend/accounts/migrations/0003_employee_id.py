from django.db import migrations, models


def backfill(apps, schema_editor):
    """Give existing employees EMP001, EMP002, ... in the order they joined."""
    User = apps.get_model("accounts", "User")
    for n, user in enumerate(User.objects.filter(role="EMPLOYEE").order_by("date_joined", "id"), start=1):
        user.employee_id = f"EMP{n:03d}"
        user.save(update_fields=["employee_id"])


class Migration(migrations.Migration):
    dependencies = [("accounts", "0002_id_proof_state_pincode")]
    operations = [
        migrations.AddField(
            model_name="user",
            name="employee_id",
            field=models.CharField(blank=True, editable=False, max_length=20, null=True, unique=True),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
