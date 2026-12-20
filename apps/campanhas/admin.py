from django.contrib import admin

# Register your models here.
from django.contrib import admin
from .models import Campanha, CampanhaAgente, CampanhaCliente, TagMessageWp, Chamada
from django.utils.html import format_html
import json

# ========================
# Inline CampanhaAgente
# ========================
class CampanhaAgenteInline(admin.TabularInline):
    model = CampanhaAgente
    extra = 0
    fields = ('agente', 'ativo')


# ========================
# Inline CampanhaCliente
# ========================
class CampanhaClienteInline(admin.TabularInline):
    model = CampanhaCliente
    extra = 0
    fields = ('cliente', 'agente_responsavel', 'situacao', 'prioridade', 'tentativas', 'ultima_tentativa')
    readonly_fields = ('tentativas', 'ultima_tentativa')
    show_change_link = True


# ========================
# Admin Campanha
# ========================
@admin.register(Campanha)
class CampanhaAdmin(admin.ModelAdmin):
    list_display = ('nome', 'empresa', 'carteira', 'modo_atendimento', 'metodo_distribuicao', 'distribuicao_ativa', 'texto_whatsapp', 'created_at')
    list_filter = ('empresa', 'carteira', 'modo_atendimento', 'metodo_distribuicao', 'distribuicao_ativa')
    search_fields = ('nome', 'carteira__nome', 'empresa__nome')
    readonly_fields = ('created_at',)
    ordering = ('-created_at',)
    inlines = [CampanhaAgenteInline, CampanhaClienteInline]


# ========================
# Admin Campanha
# ========================
@admin.register(TagMessageWp)
class TagMessageWpAdmin(admin.ModelAdmin):
    list_display = ('tag', 'content_type', 'campo')


# ========================
# Admin CampanhaAgente
# ========================
@admin.register(CampanhaAgente)
class CampanhaAgenteAdmin(admin.ModelAdmin):
    list_display = ('campanha', 'agente', 'ativo')
    list_filter = ('ativo', 'campanha__carteira', 'campanha')
    search_fields = ('campanha__nome', 'agente__usuario__username', 'agente__usuario__first_name')
    list_editable = ('ativo',)


# ========================
# Admin CampanhaCliente
# ========================
@admin.register(CampanhaCliente)
class CampanhaClienteAdmin(admin.ModelAdmin):
    list_display = ('campanha', 'cliente', 'agente_responsavel', 'situacao', 'prioridade', 'tentativas', 'ultima_tentativa')
    list_filter = ('campanha', 'situacao', 'campanha__carteira')
    search_fields = ('cliente__nome', 'cliente__documento', 'campanha__nome')
    readonly_fields = ('tentativas', 'ultima_tentativa')
    ordering = ('campanha', 'prioridade')


@admin.register(Chamada)
class ChamadaAdmin(admin.ModelAdmin):

    list_display = (
        "call_id",
        "numero",
        "usuario",
        "direction",
        "status_badge",
        "chamada_ativa",
        "data_hora_inicio",
        "data_hora_atendida",
        "data_hora_fim",
    )

    list_filter = (
        "status",
        "direction",
        "chamada_ativa",
        "data_hora_inicio",
    )

    search_fields = (
        "call_id",
        "leg_id",
        "conversation_space_id",
        "line_id",
        "userkey",
        "numero",
        "usuario__username",
    )

    ordering = ("-data_hora_inicio",)

    date_hierarchy = "data_hora_inicio"

    list_per_page = 50

    readonly_fields = (
        "created_at",
        "updated_at",
        "raw_payload_pretty",
    )

    fieldsets = (
        ("Identificação", {
            "fields": (
                "call_id",
                "leg_id",
                "conversation_space_id",
                "line_id",
                "userkey",
                "usuario",
            )
        }),
        ("Dados da chamada", {
            "fields": (
                "numero",
                "direction",
                "status",
                "chamada_ativa",
                "hangup_originator_id",
            )
        }),
        ("Horários", {
            "fields": (
                "data_hora_inicio",
                "data_hora_atendida",
                "data_hora_fim",
            )
        }),
        ("Auditoria", {
            "fields": (
                "ultimo_sequence",
                "created_at",
                "updated_at",
                "raw_payload_pretty",
            ),
            "classes": ("collapse",),
        }),
    )

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {
            "RINGING": "#f0ad4e",
            "CONNECTED": "#0275d8",
            "NO_ANSWER": "#777",
            "FAILED": "#d9534f",
            "COMPLETED": "#5cb85c",
            "CANCELED": "#777",
        }

        color = colors.get(obj.status, "#777")

        return format_html(
            '<span style="background:{}; color:white; '
            'padding:4px 9px; border-radius:5px; font-weight:bold;">'
            '{}</span>',
            color,
            obj.get_status_display(),
        )

    @admin.display(description="Payload JSON")
    def raw_payload_pretty(self, obj):
        if not obj.raw_payload:
            return "Sem payload"

        payload = json.dumps(
            obj.raw_payload,
            indent=4,
            ensure_ascii=False,
        )

        return format_html(
            '<pre style="white-space:pre-wrap; max-width:900px;">{}</pre>',
            payload,
        )