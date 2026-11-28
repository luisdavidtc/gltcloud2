from django.contrib import admin

from . import models


@admin.register(models.CuentaContable)
class CuentaContableAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'clase', 'naturaleza', 'acepta_movimiento', 'activa', 'empresa')
    list_filter = ('clase', 'activa', 'acepta_movimiento', 'empresa')
    search_fields = ('codigo', 'nombre')
    raw_id_fields = ('padre', 'empresa')


@admin.register(models.PeriodoContable)
class PeriodoContableAdmin(admin.ModelAdmin):
    list_display = ('anio', 'mes', 'estado', 'fecha_inicio', 'fecha_fin', 'empresa')
    list_filter = ('estado', 'anio', 'empresa')


@admin.register(models.ConfiguracionContable)
class ConfiguracionContableAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'moneda', 'prefijo_asiento', 'fecha_actualizacion')


@admin.register(models.ImpuestoContable)
class ImpuestoContableAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'nombre', 'tipo', 'tarifa', 'activo', 'empresa')
    list_filter = ('tipo', 'activo', 'empresa')
    search_fields = ('codigo', 'nombre')



@admin.register(models.AsientoContable)
class AsientoContableAdmin(admin.ModelAdmin):
    list_display = ('numero_completo', 'fecha', 'concepto', 'total_debito', 'estado', 'empresa')
    list_filter = ('estado', 'tipo', 'origen')
    search_fields = ('numero_completo', 'concepto', 'referencia')


@admin.register(models.ComprobanteContable)
class ComprobanteContableAdmin(admin.ModelAdmin):
    list_display = ('numero_completo', 'tipo', 'fecha', 'valor', 'estado', 'empresa')
    list_filter = ('tipo', 'estado')


@admin.register(models.ExtractoBancario)
class ExtractoBancarioAdmin(admin.ModelAdmin):
    list_display = ('metodo_pago', 'fecha_inicio', 'fecha_fin', 'estado', 'empresa')
    list_filter = ('estado',)
