from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .models import ConfiguracionIA
from .openai_config import (
    CifradoNoDisponible, cifrador, configuracion_ia, credencial_openai, modelo_facturas, puede_configurar_ia,
)


@sensitive_variables('credencial', 'solicitud')
def probar_openai(credencial):
    modelo = quote(modelo_facturas(), safe='')
    solicitud = Request(
        f'https://api.openai.com/v1/models/{modelo}',
        headers={'Authorization': f'Bearer {credencial.llave}'},
    )
    try:
        with urlopen(solicitud, timeout=10):
            return True, 'Conexión exitosa'
    except HTTPError as exc:
        if exc.code == 401:
            return False, 'Llave inválida'
        if exc.code in (403, 404):
            return False, 'La llave no tiene acceso al modelo configurado.'
    except OSError:
        pass
    return False, 'No se pudo comprobar la conexión con OpenAI. Intenta de nuevo.'


@sensitive_post_parameters('openai_api_key')
@sensitive_variables('llave', 'credencial')
@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def inteligencia_artificial(request):
    if not puede_configurar_ia(request):
        raise PermissionDenied
    empresa = request.empresa
    if request.method == 'POST':
        accion = request.POST.get('accion')
        try:
            if accion == 'probar':
                config = configuracion_ia(empresa)
                credencial = credencial_openai(config)
                if not credencial.llave:
                    messages.error(request, 'Guarda una llave antes de probar la conexión.')
                else:
                    ok, mensaje = probar_openai(credencial)
                    # Un cambio concurrente de credencial invalida esta prueba.
                    ConfiguracionIA.objects.get_or_create(empresa=empresa)
                    ConfiguracionIA.objects.filter(empresa=empresa, openai_api_key=config.openai_api_key).update(
                        conexion_verificada=credencial.huella if ok else '',
                    )
                    (messages.success if ok else messages.error)(request, mensaje)
            elif accion in ('guardar', 'eliminar', 'escaneo'):
                cambios = {}
                if accion == 'guardar':
                    llave = request.POST.get('openai_api_key', '').strip()
                    if not llave.startswith('sk-') or not 12 <= len(llave) <= 512 or any(c.isspace() for c in llave):
                        messages.error(request, 'Introduce una llave de OpenAI válida.')
                        return redirect('company:inteligencia_artificial')
                    cambios = {'openai_api_key': cifrador().encrypt(llave.encode()).decode(), 'conexion_verificada': ''}
                elif accion == 'eliminar':
                    cambios = {'openai_api_key': '', 'conexion_verificada': ''}
                else:
                    cambios = {'escaneo_activo': request.POST.get('escaneo_activo') == '1'}
                with transaction.atomic():
                    config, _ = ConfiguracionIA.objects.get_or_create(empresa=empresa)
                    ConfiguracionIA.objects.filter(pk=config.pk).update(**cambios)
                messages.success(request, {
                    'guardar': 'Llave guardada.', 'eliminar': 'Llave guardada eliminada.',
                    'escaneo': 'Configuración de escaneo actualizada.',
                }[accion])
        except CifradoNoDisponible as exc:
            messages.error(request, str(exc))
        return redirect('company:inteligencia_artificial')

    config = configuracion_ia(empresa)
    contexto = {'escaneo_activo': config.escaneo_activo, 'llave_guardada': bool(config.openai_api_key),
                'seccion_activa': 'configuracion_empresa'}
    try:
        credencial = credencial_openai(config)
        if credencial.llave:
            contexto.update(llave_enmascarada='…' + credencial.llave[-4:], fuente=credencial.fuente,
                            conectada=config.conexion_verificada == credencial.huella)
    except CifradoNoDisponible as exc:
        contexto['error_cifrado'] = str(exc)
    return render(request, 'company/inteligencia_artificial.html', contexto)
