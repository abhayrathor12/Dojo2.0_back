from django.contrib import admin

from .models import Option, Question, TrainingMaterial, TrainingModule


class MaterialInline(admin.TabularInline):
    model = TrainingMaterial
    extra = 0


@admin.register(TrainingModule)
class TrainingModuleAdmin(admin.ModelAdmin):
    list_display = ["order", "code", "title", "category", "required_level", "awards_level", "is_optional", "is_active"]
    list_display_links = ["code", "title"]
    inlines = [MaterialInline]


class OptionInline(admin.TabularInline):
    model = Option
    extra = 0


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["module", "order", "text"]
    list_filter = ["module"]
    inlines = [OptionInline]
