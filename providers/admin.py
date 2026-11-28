from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Proveedor


@admin.register(Proveedor)
class ProveedorAdmin(SimpleHistoryAdmin):
    list_display = ('razon_social', 'nombre_comercial', 'nit', 'empresa', 'ciudad', 'estado', 'fecha_creacion')
    list_filter = ('empresa', 'estado', 'ciudad', 'departamento', 'pais')
    search_fields = ('razon_social', 'nombre_comercial', 'nit', 'documento', 'persona_contacto')
