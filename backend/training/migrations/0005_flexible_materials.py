"""Fixed slots (PDF1/PDF2/VIDEO) -> flexible ordered materials with per-material completions."""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models

import training.models

SLOT_ORDER = {"PDF1": 1, "PDF2": 2, "VIDEO": 3}
SLOT_FIELD = {"PDF1": "pdf1_done_at", "PDF2": "pdf2_done_at", "VIDEO": "video_done_at"}


def forwards(apps, schema_editor):
    Material = apps.get_model("training", "TrainingMaterial")
    Progress = apps.get_model("training", "ModuleProgress")
    Completion = apps.get_model("training", "MaterialCompletion")
    by_module = {}
    for m in Material.objects.all():
        m.kind = "VIDEO" if m.slot == "VIDEO" else "PDF"
        m.source = "FILE"
        m.order = SLOT_ORDER.get(m.slot, 0)
        m.save(update_fields=["kind", "source", "order"])
        by_module.setdefault(m.module_id, {})[m.slot] = m.id
    for p in Progress.objects.all():
        for slot, field in SLOT_FIELD.items():
            done = getattr(p, field)
            material_id = by_module.get(p.module_id, {}).get(slot)
            if done and material_id:
                Completion.objects.create(progress_id=p.id, material_id=material_id, done_at=done)


class Migration(migrations.Migration):
    dependencies = [("training", "0004_moduleprogress_testattempt_attemptanswer_and_more")]

    operations = [
        migrations.AddField("trainingmaterial", "kind",
                            models.CharField(choices=[("PDF", "PDF"), ("VIDEO", "Video")], default="PDF", max_length=5),
                            preserve_default=False),
        migrations.AddField("trainingmaterial", "source",
                            models.CharField(choices=[("FILE", "Uploaded file"), ("LINK", "Link")], default="FILE", max_length=4)),
        migrations.AddField("trainingmaterial", "url", models.URLField(blank=True, max_length=500)),
        migrations.AddField("trainingmaterial", "order", models.PositiveIntegerField(default=0)),
        migrations.AddField("trainingmaterial", "created_at",
                            models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
                            preserve_default=False),
        migrations.AlterField("trainingmaterial", "file",
                              models.FileField(blank=True, upload_to=training.models.material_path)),
        migrations.CreateModel(
            name="MaterialCompletion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("done_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("material", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="completions", to="training.trainingmaterial")),
                ("progress", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="completions", to="training.moduleprogress")),
            ],
            options={"constraints": [models.UniqueConstraint(fields=("progress", "material"), name="unique_material_completion")]},
        ),
        migrations.RunPython(forwards, migrations.RunPython.noop),
        migrations.RemoveConstraint("trainingmaterial", "unique_material_slot"),
        migrations.RemoveField("trainingmaterial", "slot"),
        migrations.RemoveField("moduleprogress", "pdf1_done_at"),
        migrations.RemoveField("moduleprogress", "pdf2_done_at"),
        migrations.RemoveField("moduleprogress", "video_done_at"),
        migrations.AlterModelOptions("trainingmaterial", {"ordering": ["order", "id"]}),
    ]
