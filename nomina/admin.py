from django.contrib import admin

from . import models


@admin.register(models.Empleado)
class EmpleadoAdmin(admin.ModelAdmin):
    list_display = ('documento', 'nombres', 'apellidos', 'cargo', 'estado', 'empresa')
    list_filter = ('estado', 'empresa')
    search_fields = ('documento', 'nombres', 'apellidos')


@admin.register(models.Contrato)
class ContratoAdmin(admin.ModelAdmin):
    list_display = ('empleado', 'tipo', 'salario_base', 'fecha_inicio', 'fecha_fin', 'activo')
    list_filter = ('tipo', 'activo')


@admin.register(models.AnticipoNomina)
class AnticipoNominaAdmin(admin.ModelAdmin):
    list_display = ('empleado', 'valor', 'fecha', 'tipo', 'estado', 'gasto')
    list_filter = ('tipo', 'estado')


@admin.register(models.PeriodoNomina)
class PeriodoNominaAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'anio', 'mes', 'tipo_periodo', 'estado')
    list_filter = ('estado', 'tipo_periodo')


@admin.register(models.Liquidacion)
class LiquidacionAdmin(admin.ModelAdmin):
    list_display = ('empleado', 'periodo', 'neto_pagar', 'estado', 'fecha_pago')
    list_filter = ('estado',)
