from django.db import migrations

MODULES = [
    # code, title, description, category, required_level, awards_level, optional
    ("L1", "L1 Training", "Foundation skills and workplace basics.", "LEVEL", "L0", "L1", False),
    ("L2", "L2 Training", "Intermediate operations and processes.", "LEVEL", "L1", "L2", False),
    ("L3", "L3 Training", "Advanced techniques and problem solving.", "LEVEL", "L2", "L3", False),
    ("L4", "L4 Training", "Expert practices and leadership on the floor.", "LEVEL", "L3", "L4", False),
    ("QUALITY", "Quality Training", "Quality standards, inspection and best practices.", "GENERAL", None, None, False),
    ("HR", "HR Training", "Company policies, conduct and employee welfare.", "GENERAL", None, None, True),
    ("EXTERNAL", "External Training", "Training delivered by external partners.", "GENERAL", None, None, False),
]


def seed(apps, schema_editor):
    TrainingModule = apps.get_model("training", "TrainingModule")
    for order, (code, title, desc, cat, req, award, optional) in enumerate(MODULES, start=1):
        TrainingModule.objects.update_or_create(
            code=code,
            defaults=dict(title=title, description=desc, category=cat, required_level=req,
                          awards_level=award, is_optional=optional, order=order),
        )


def unseed(apps, schema_editor):
    apps.get_model("training", "TrainingModule").objects.filter(
        code__in=[m[0] for m in MODULES]
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("training", "0001_initial")]
    operations = [migrations.RunPython(seed, unseed)]
