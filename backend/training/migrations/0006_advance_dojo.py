from django.db import migrations

# Advance Dojo: the level training after L4. Opens at L4, gives no new level.
ORDER = ["L1", "L2", "L3", "L4", "ADVANCE_DOJO", "QUALITY", "HR", "EXTERNAL"]


def add(apps, schema_editor):
    TrainingModule = apps.get_model("training", "TrainingModule")
    TrainingModule.objects.update_or_create(
        code="ADVANCE_DOJO",
        defaults=dict(title="Advance Dojo", description="Advanced dojo practice for L4 experts.",
                      category="LEVEL", required_level="L4", awards_level=None, is_optional=False),
    )
    for i, code in enumerate(ORDER, start=1):
        TrainingModule.objects.filter(code=code).update(order=i)


def remove(apps, schema_editor):
    TrainingModule = apps.get_model("training", "TrainingModule")
    TrainingModule.objects.filter(code="ADVANCE_DOJO").delete()
    for i, code in enumerate([c for c in ORDER if c != "ADVANCE_DOJO"], start=1):
        TrainingModule.objects.filter(code=code).update(order=i)


class Migration(migrations.Migration):
    dependencies = [("training", "0005_flexible_materials")]
    operations = [migrations.RunPython(add, remove)]
