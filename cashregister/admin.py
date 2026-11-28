from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import CashMovement, CashSession


@admin.register(CashSession)
class CashSessionAdmin(SimpleHistoryAdmin):
    list_display = ('numero', 'empresa', 'usuario', 'fecha_apertura', 'saldo_inicial', 'fecha_cierre', 'saldo_final', 'estado')
    list_filter = ('empresa', 'estado')
    search_fields = ('numero', 'usuario__username', 'usuario__first_name', 'usuario__last_name')


@admin.register(CashMovement)
class CashMovementAdmin(SimpleHistoryAdmin):
    list_display = ('sesion', 'fecha_hora', 'tipo', 'concepto', 'valor', 'usuario', 'origen')
    list_filter = ('tipo', 'origen')
    search_fields = ('concepto', 'sesion__numero', 'usuario__username')
