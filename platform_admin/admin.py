from django.contrib import admin

from .models import AccesoSoporte, ConsentimientoAceptado, EmpresaModulo, Modulo, RegistroAuditoria


@admin.register(Modulo)
class ModuloAdmin(admin.ModelAdmin):
    list_display = ('nombre', 'codigo', 'disponible', 'orden')
    list_filter = ('disponible',)
    search_fields = ('nombre', 'codigo')
    prepopulated_fields = {'codigo': ('nombre',)}


@admin.register(EmpresaModulo)
class EmpresaModuloAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'modulo', 'activo', 'fecha_activacion', 'activado_por')
    list_filter = ('activo', 'modulo')
    search_fields = ('empresa__nombre_comercial', 'modulo__nombre')
    autocomplete_fields = ('empresa', 'modulo')


@admin.register(ConsentimientoAceptado)
class ConsentimientoAceptadoAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'tipo', 'version', 'usuario', 'fecha_hora', 'direccion_ip')
    list_filter = ('tipo',)
    search_fields = ('empresa__nombre_comercial',)
    readonly_fields = ('fecha_hora',)


@admin.register(AccesoSoporte)
class AccesoSoporteAdmin(admin.ModelAdmin):
    list_display = ('empresa', 'usuario_soporte', 'motivo', 'fecha_hora_inicio', 'fecha_hora_fin')
    list_filter = ('empresa',)
    search_fields = ('empresa__nombre_comercial', 'usuario_soporte__username', 'motivo')
    readonly_fields = ('fecha_hora_inicio',)


@admin.register(RegistroAuditoria)
class RegistroAuditoriaAdmin(admin.ModelAdmin):
    list_display = ('fecha_hora', 'usuario', 'empresa', 'accion', 'modelo')
    list_filter = ('modelo',)
    search_fields = ('accion', 'usuario__username', 'empresa__nombre_comercial')
    readonly_fields = ('fecha_hora',)

    def has_change_permission(self, request, obj=None):
        # La auditoría se puede consultar pero nunca editar (integridad
        # del registro: "nunca eliminar el historial" incluye no alterarlo).
        return False
