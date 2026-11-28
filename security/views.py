"""
Vistas de `security`.

- `gate`: pantalla que se abre al hacer clic en un módulo protegido
  (Contabilidad). Si el usuario no necesita verificarse, redirige
  directo al destino; si sí, muestra el modal Bootstrap del flujo de
  código (envío -> validación), controlado por
  `static/js/security_gate.js`.
- `enviar_codigo` / `validar_codigo_view`: los dos endpoints AJAX que
  usa ese modal.
- `config`, `historial`, `tokens_emitidos`, `auditoria`: las 4
  pantallas del submenú "Seguridad" (solo administradores).
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.decorators import admin_required

from .forms import CodigoVerificacionForm
from .models import ModuloProtegido, SecurityAccessLog, SecurityAuthorization, SecurityToken
from .services import (
    EnvioCodigoError,
    enmascarar_correo,
    generar_y_enviar_codigo,
    obtener_modulo_protegido,
    requiere_verificacion,
    validar_codigo,
)
from .tenant_utils import obtener_empresa_actual


@login_required
def gate(request, codigo):
    """Punto de entrada a un módulo protegido. `next` es la URL final a
    la que se debe llegar una vez concedido el acceso (por defecto, el
    dashboard)."""
    modulo = get_object_or_404(ModuloProtegido, codigo=codigo)
    destino = request.GET.get('next') or reverse('dashboard:index')

    if not requiere_verificacion(request, modulo):
        return redirect(destino)

    return render(request, 'security/gate.html', {
        'modulo': modulo,
        'destino': destino,
        'form_codigo': CodigoVerificacionForm(),
        'correo_enmascarado': enmascarar_correo(request.user.email),
        'seccion_activa': 'seguridad',
    })


@login_required
@require_POST
def enviar_codigo(request, codigo):
    modulo = get_object_or_404(ModuloProtegido, codigo=codigo)

    if not requiere_verificacion(request, modulo):
        # Ya no hace falta código (por ejemplo, otra pestaña lo validó
        # mientras tanto): se informa para que el JS redirija directo.
        return JsonResponse({'ok': True, 'ya_autorizado': True})

    try:
        generar_y_enviar_codigo(request, modulo)
    except EnvioCodigoError as error:
        # El error real (SMTP caído, credenciales inválidas, etc.) ya
        # quedó registrado en el logger del servidor y en
        # SecurityAccessLog dentro de generar_y_enviar_codigo; aquí solo
        # se traduce a una respuesta honesta para el modal, en vez del
        # antiguo `ok: True` falso.
        return JsonResponse({'ok': False, 'mensaje': str(error)})

    return JsonResponse({
        'ok': True,
        'mensaje': f'Código enviado a {enmascarar_correo(request.user.email)}.',
    })


@login_required
@require_POST
def validar_codigo_view(request, codigo):
    modulo = get_object_or_404(ModuloProtegido, codigo=codigo)
    codigo_ingresado = (request.POST.get('codigo') or '').strip()

    if not codigo_ingresado:
        return JsonResponse({'ok': False, 'mensaje': 'Ingresa el código recibido.'})

    ok, mensaje = validar_codigo(request, modulo, codigo_ingresado)
    return JsonResponse({'ok': ok, 'mensaje': mensaje})


@login_required
@require_POST
def cerrar_modulo(request, codigo):
    """Botón "Cerrar módulo" del navbar de un módulo protegido (ver
    `templates/base.html`, visible cuando `seccion_activa` coincide con
    `codigo`): borra cualquier `SecurityAuthorization` vigente del
    usuario para este módulo y lo devuelve al Dashboard.

    Con esto, la próxima vez que quiera entrar de nuevo al módulo se le
    vuelve a evaluar `requiere_verificacion()` desde cero — en vez de
    reutilizar la autorización de los últimos 30 minutos — igual que si
    nunca hubiera entrado. `ModuloProtegido` que no existe en el
    catálogo (por ejemplo, un `codigo` inventado en la URL) se ignora en
    silencio en vez de dar error 404, porque esta acción no tiene nada
    que mostrarle al usuario más allá de mandarlo de vuelta.
    """
    modulo = obtener_modulo_protegido(codigo)
    if modulo is not None:
        SecurityAuthorization.objects.filter(usuario=request.user, modulo=modulo).delete()
        messages.success(request, f'Saliste del módulo de {modulo.nombre}.')
    return redirect('dashboard:index')


# ===================== Pantallas administrativas =====================

@admin_required
def config(request):
    """Seguridad > Configuración de seguridad: alternar qué módulos
    piden código."""
    if request.method == 'POST':
        modulo = get_object_or_404(ModuloProtegido, pk=request.POST.get('modulo_id'))
        modulo.requiere_token = request.POST.get('requiere_token') == 'on'
        modulo.actualizado_por = request.user
        modulo.save(update_fields=['requiere_token', 'actualizado_por', 'actualizado_en'])
        estado = 'ahora requiere' if modulo.requiere_token else 'ya no requiere'
        messages.success(request, f'{modulo.nombre} {estado} código de verificación.')
        return redirect('security:config')

    modulos = ModuloProtegido.objects.all()
    return render(request, 'security/config.html', {
        'modulos': modulos,
        'seccion_activa': 'seguridad',
    })


@admin_required
def historial(request):
    """Seguridad > Historial de accesos: intentos de acceso concedidos
    (código validado con éxito)."""
    logs = SecurityAccessLog.objects.filter(
        resultado=SecurityAccessLog.Resultado.VALIDADO,
    ).select_related('usuario', 'modulo')
    empresa = obtener_empresa_actual(request)
    if empresa is not None:
        logs = logs.filter(empresa=empresa)

    pagina = Paginator(logs, 25).get_page(request.GET.get('page'))
    return render(request, 'security/historial.html', {
        'logs': pagina,
        'seccion_activa': 'seguridad',
    })


@admin_required
def tokens_emitidos(request):
    """Seguridad > Tokens emitidos."""
    tokens = SecurityToken.objects.select_related('usuario', 'modulo')
    empresa = obtener_empresa_actual(request)
    if empresa is not None:
        tokens = tokens.filter(empresa=empresa)

    pagina = Paginator(tokens, 25).get_page(request.GET.get('page'))
    return render(request, 'security/tokens_emitidos.html', {
        'tokens': pagina,
        'seccion_activa': 'seguridad',
    })


@admin_required
def auditoria(request):
    """Seguridad > Auditoría: todos los eventos, con filtro opcional por
    resultado (`?resultado=codigo_incorrecto`, etc.)."""
    logs = SecurityAccessLog.objects.select_related('usuario', 'modulo')
    empresa = obtener_empresa_actual(request)
    if empresa is not None:
        logs = logs.filter(empresa=empresa)

    resultado = request.GET.get('resultado')
    if resultado:
        logs = logs.filter(resultado=resultado)

    pagina = Paginator(logs, 25).get_page(request.GET.get('page'))
    return render(request, 'security/auditoria.html', {
        'logs': pagina,
        'resultado_filtro': resultado or '',
        'opciones_resultado': SecurityAccessLog.Resultado.choices,
        'seccion_activa': 'seguridad',
    })


# ===========================================================================
# Roles y privilegios (solo el Dueño)
# ===========================================================================

def _solo_dueno(vista):
    from functools import wraps
    from django.core.exceptions import PermissionDenied
    from .privilegios import es_dueno

    @wraps(vista)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not es_dueno(request):
            messages.error(request, 'Solo el Dueño puede administrar Roles y privilegios.')
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return _wrapped


@_solo_dueno
def roles_privilegios(request):
    """Matriz de privilegios por rol de la empresa activa. Edita el Dueño."""
    from .models import PrivilegioRol
    from django.db import transaction

    from .privilegios import MODULOS, PERMISOS, ROLES_CONFIGURABLES, permisos_del_rol, restriccion_rol

    empresa = obtener_empresa_actual(request)
    roles = dict(ROLES_CONFIGURABLES)
    rol = request.GET.get('rol') or request.POST.get('rol') or 'admin'
    if rol != 'dueno' and rol not in roles:
        rol = 'admin'

    if request.method == 'POST' and rol != 'dueno':
        permisos_base = permisos_del_rol(empresa.empresa_principal, rol)
        if 'restablecer' in request.POST:
            PrivilegioRol.objects.filter(empresa=empresa, rol=rol).delete()
            msg = f'Privilegios de {roles[rol]} restablecidos.'
            if empresa.empresa_principal_id:
                msg += ' La sucursal vuelve a heredar los permisos de la matriz.' 
            if getattr(empresa, 'es_principal', False) or not getattr(empresa, 'empresa_principal_id', None):
                msg += ' Las sucursales del grupo heredan esta configuración.'
            messages.success(request, msg)
        else:
            marcados = set(request.POST.getlist('permisos'))
            with transaction.atomic():
                for codigo in PERMISOS:
                    quiere = codigo in marcados
                    filas = PrivilegioRol.objects.filter(empresa=empresa, rol=rol, codigo=codigo)
                    if restriccion_rol(rol, codigo) or quiere == (codigo in permisos_base):
                        filas.delete()
                    else:
                        PrivilegioRol.objects.update_or_create(
                            empresa=empresa, rol=rol, codigo=codigo,
                            defaults={'permitido': quiere, 'actualizado_por': request.user},
                        )
            msg = f'Privilegios de {roles[rol]} guardados.'
            if getattr(empresa, 'es_principal', False) or not getattr(empresa, 'empresa_principal_id', None):
                msg += ' Se aplican al volver a cargar la página. Las sucursales los heredan salvo configuración propia.'
            messages.success(request, msg)
        return redirect(f"{reverse('security:roles')}?rol={rol}")

    concedidos = set(PERMISOS) if rol == 'dueno' else permisos_del_rol(empresa, rol)
    modulos = []
    for modulo in MODULOS:
        permisos = [
            {'codigo': p['codigo'], 'etiqueta': p['etiqueta'], 'activo': p['codigo'] in concedidos,
             'restriccion': restriccion_rol(rol, p['codigo']) if rol != 'dueno' else ''}
            for p in modulo['permisos']
        ]
        activos = sum(1 for p in permisos if p['activo'])
        modulos.append({**{k: modulo[k] for k in ('clave', 'nombre', 'icono')}, 'permisos': permisos,
                        'activos': activos, 'total': len(permisos)})
    contexto = {
        'roles': [('dueno', 'Dueño')] + list(ROLES_CONFIGURABLES),
        'rol': rol,
        'rol_nombre': 'Dueño' if rol == 'dueno' else roles[rol],
        'bloqueado': rol == 'dueno',
        'seccion_activa': 'seguridad',
        'modulos': modulos,
    }
    return render(request, 'security/roles_privilegios.html', contexto)
