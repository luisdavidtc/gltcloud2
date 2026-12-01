"""Autorización del POS y bloqueo temporal por caja."""

import json
from datetime import timedelta
from math import ceil

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.pin_pos import codigo_valido, dueno_del_pin, pin_valido
from cashregister.models import CajaConfigurada, CashSession
from cashregister.services import caja_abierta_de

from .tenant_utils import obtener_empresa_actual
from .views import ROLES_VENTAS


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
@never_cache
@sensitive_variables('datos', 'pin', 'codigo')
def validar_pin_eliminacion(request):
    try:
        datos = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse({'valido': False}, status=400)
    if not isinstance(datos, dict) or 'caja_id' not in datos:
        return JsonResponse({'valido': False}, status=400)
    caja_id = datos['caja_id']
    if caja_id is not None and (type(caja_id) is not int or caja_id <= 0):
        return JsonResponse({'valido': False}, status=400)

    empresa = obtener_empresa_actual(request)
    with transaction.atomic():
        sesion = caja_abierta_de(request.user, empresa)
        if not sesion or sesion.caja_id != caja_id:
            return JsonResponse({'valido': False}, status=403)
        if caja_id is None:
            estado = sesion
            modelo = CashSession
        else:
            estado = CajaConfigurada.objects.select_for_update().get(pk=caja_id, empresa=empresa)
            modelo = CajaConfigurada
            if not estado.requiere_pin_eliminacion:
                return JsonResponse({'valido': True})

        dueño = dueno_del_pin(empresa)
        disponible = bool(dueño and dueño.codigo_pos_hash)
        ahora = timezone.now()
        if estado.pin_eliminacion_bloqueado_hasta and estado.pin_eliminacion_bloqueado_hasta > ahora:
            segundos = ceil((estado.pin_eliminacion_bloqueado_hasta - ahora).total_seconds())
            return JsonResponse({'valido': False, 'requiere_pin': True, 'segundos': segundos,
                                 **({'codigo_disponible': True} if disponible else {})}, status=429)
        pin = datos.get('pin')
        codigo = datos.get('codigo')
        if pin is None and codigo is None:
            datos = {'valido': False, 'requiere_pin': True}
            if disponible:
                datos['codigo_disponible'] = True
            return JsonResponse(datos)
        if not dueño or not (dueño.pin_pos_hash or disponible):
            return JsonResponse({'valido': False, 'requiere_pin': True, 'sin_pin': True}, status=409)
        valido = codigo_valido(codigo, dueño) if codigo is not None else pin_valido(pin, dueño)
        intentos = 0 if valido else estado.pin_eliminacion_intentos + 1
        bloqueo = 30 if intentos >= 3 else 0
        # Actualiza solo el estado operativo del bloqueo, sin crear historial.
        modelo.objects.filter(pk=estado.pk).update(
            pin_eliminacion_intentos=0 if bloqueo else intentos,
            pin_eliminacion_bloqueado_hasta=timezone.now() + timedelta(seconds=bloqueo) if bloqueo else None,
        )
        return JsonResponse(
            {'valido': valido, 'requiere_pin': True, 'segundos': bloqueo},
            status=429 if bloqueo else 200,
        )
