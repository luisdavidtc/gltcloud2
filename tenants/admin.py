from django.contrib import admin

from .models import Empresa, Plan, Suscripcion


@admin.register(Empresa)
class EmpresaAdmin(admin.ModelAdmin):
    list_display = ('nombre_comercial', 'nit', 'ciudad', 'estado', 'fecha_creacion')
    list_filter = ('estado', 'pais', 'departamento')
    search_fields = ('nombre_comercial', 'razon_social', 'nit', 'email')
    prepopulated_fields = {'slug': ('nombre_comercial',)}
    readonly_fields = ('fecha_creacion',)


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ('nombre_comercial', 'codigo', 'precio_mensual', 'max_usuarios', 'max_facturas_mes', 'activo')
    list_filter = ('activo',)
    search_fields = ('codigo', 'nombre_comercial')


@admin.register(Suscripcion)
class SuscripcionAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'plan', 'estado', 'fecha_inicio', 'fecha_fin')
    list_filter = ('estado', 'plan')
    search_fields = ('empresa__nombre_comercial', 'empresa__nit')
    autocomplete_fields = ('empresa', 'plan')
