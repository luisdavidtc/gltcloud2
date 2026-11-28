"""
Vistas del perfil de usuario -> sección "Seguridad": activar,
desactivar y regenerar el 2FA por TOTP, y mostrar/descargar los
códigos de recuperación.

Todas requieren `@login_required` únicamente (cualquier usuario
gestiona su PROPIO segundo factor; no hace falta ser administrador).
La lógica de cifrado/verificación vive en `accounts/totp.py` — aquí
solo se traduce HTTP <-> esas funciones, mismo criterio que el resto
del proyecto (ver `security/views.py` vs `security/services.py`).
"""

from django.contrib import messages
from django.contrib.auth import authenticate
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils import timezone

from company.utils import generar_qr_data_uri

from . import totp
from .company_display import nombre_empresa_actual
from .forms import CodigoTOTPForm
from .models import TwoFactorAuditLog
from .twofactor_pdf import generar_pdf_codigos_recuperacion
from .views import _registrar_evento_totp

SESION_SECRETO_PENDIENTE = 'totp_secreto_pendiente'
SESION_CODIGOS_RECUPERACION = 'totp_codigos_recuperacion_pendientes'


@login_required
def perfil_seguridad(request):
    """Página principal de la sección "Seguridad" del perfil: estado
    del 2FA y accesos a activar / desactivar / regenerar."""
    usuario = request.user
    contexto = {
        'usuario': usuario,
        'codigos_disponibles': totp.contar_codigos_recuperacion_disponibles(usuario) if usuario.two_factor_enabled else 0,
        'ultimos_eventos': usuario.totp_logs.all()[:8],
    }
    return render(request, 'accounts/perfil_seguridad.html', contexto)


@login_required
def activar_2fa(request):
    """Activación (o regeneración) del 2FA.

    GET: genera un secreto nuevo (si todavía no hay uno pendiente en
    la sesión de esta misma visita) y muestra el QR + la clave en
    texto para respaldo.
    POST: valida el código de 6 dígitos contra ese secreto pendiente;
    si es válido, recién ahí se cifra y se guarda en la base de datos,
    se activa el 2FA y se generan los 10 códigos de recuperación.
    """
    usuario = request.user
    regenerando = usuario.two_factor_enabled

    if request.method == 'POST':
        form = CodigoTOTPForm(request.POST)
        secreto_pendiente = request.session.get(SESION_SECRETO_PENDIENTE)
        if not secreto_pendiente:
            messages.error(request, 'La configuración expiró. Vuelve a empezar.')
            return redirect('accounts:activar_2fa')

        if form.is_valid() and totp.verificar_codigo_totp(secreto_pendiente, form.cleaned_data['codigo']):
            usuario.two_factor_secret = totp.cifrar_secreto(secreto_pendiente)
            usuario.two_factor_enabled = True
            usuario.two_factor_confirmed_at = timezone.now()
            codigos_planos = totp.generar_codigos_recuperacion()
            usuario.two_factor_recovery_codes = totp.hashear_codigos_recuperacion(codigos_planos)
            usuario.failed_totp_attempts = 0
            usuario.locked_until = None
            usuario.save(update_fields=[
                'two_factor_secret', 'two_factor_enabled', 'two_factor_confirmed_at',
                'two_factor_recovery_codes', 'failed_totp_attempts', 'locked_until',
            ])

            del request.session[SESION_SECRETO_PENDIENTE]
            request.session[SESION_CODIGOS_RECUPERACION] = codigos_planos

            _registrar_evento_totp(
                request, usuario,
                TwoFactorAuditLog.Evento.SECRETO_REGENERADO if regenerando
                else TwoFactorAuditLog.Evento.ACTIVADO,
            )
            messages.success(request, 'Autenticación en dos pasos activada correctamente.')
            return redirect('accounts:codigos_recuperacion')

        messages.error(request, 'El código no es válido. Verifica la hora de tu dispositivo e inténtalo de nuevo.')
    else:
        secreto_pendiente = totp.generar_secreto()
        request.session[SESION_SECRETO_PENDIENTE] = secreto_pendiente
        form = CodigoTOTPForm()

    secreto_pendiente = request.session[SESION_SECRETO_PENDIENTE]
    contexto = {
        'form': form,
        'regenerando': regenerando,
        'secreto_formateado': ' '.join(secreto_pendiente[i:i + 4] for i in range(0, len(secreto_pendiente), 4)),
        'qr_data_uri': totp.uri_aprovisionamiento(usuario, secreto_pendiente),
    }
    # El QR se genera a partir de la URI otpauth:// (ver totp.py);
    # la conversión a imagen reutiliza company.utils.generar_qr_data_uri
    # (mismo generador que usan los comprobantes de venta/reparación).
    contexto['qr_data_uri'] = generar_qr_data_uri(contexto['qr_data_uri'])
    return render(request, 'accounts/activar_totp.html', contexto)


@login_required
def codigos_recuperacion(request):
    """Muestra los 10 códigos de recuperación una sola vez, justo
    después de activarlos (`activar_2fa`). Si el usuario refresca esta
    página seguirán apareciendo hasta que confirme con el botón "Ya los
    guardé" (POST) — ahí se limpian de la sesión. Si nunca confirma,
    la sesión los descarta de todas formas al cerrarla."""
    codigos = request.session.get(SESION_CODIGOS_RECUPERACION)
    if not codigos:
        return redirect('accounts:perfil_seguridad')

    if request.method == 'POST':
        del request.session[SESION_CODIGOS_RECUPERACION]
        messages.success(request, 'Listo. Guarda esos códigos en un lugar seguro.')
        return redirect('accounts:perfil_seguridad')

    return render(request, 'accounts/codigos_recuperacion.html', {'codigos': codigos})


@login_required
def descargar_codigos_pdf(request):
    """PDF de los códigos de recuperación, mientras sigan disponibles
    en la sesión (ver `codigos_recuperacion`)."""
    codigos = request.session.get(SESION_CODIGOS_RECUPERACION)
    if not codigos:
        messages.error(request, 'Los códigos ya no están disponibles para descargar. Regenera la clave si los perdiste.')
        return redirect('accounts:perfil_seguridad')
    return generar_pdf_codigos_recuperacion(request.user, codigos, nombre_empresa_actual(request))


@login_required
def desactivar_2fa(request):
    """Desactiva el 2FA. Pide la contraseña actual como confirmación
    (acción sensible: sin esto, con una sesión abierta desatendida
    alcanzaría para quitar la protección del segundo factor)."""
    usuario = request.user
    if request.method == 'POST':
        contrasena = request.POST.get('password', '')
        if authenticate(request, username=usuario.username, password=contrasena) is None:
            messages.error(request, 'Contraseña incorrecta.')
            return redirect('accounts:perfil_seguridad')

        usuario.two_factor_enabled = False
        usuario.two_factor_secret = ''
        usuario.two_factor_confirmed_at = None
        usuario.two_factor_recovery_codes = []
        usuario.failed_totp_attempts = 0
        usuario.locked_until = None
        usuario.save(update_fields=[
            'two_factor_enabled', 'two_factor_secret', 'two_factor_confirmed_at',
            'two_factor_recovery_codes', 'failed_totp_attempts', 'locked_until',
        ])
        _registrar_evento_totp(request, usuario, TwoFactorAuditLog.Evento.DESACTIVADO)
        messages.success(request, 'Autenticación en dos pasos desactivada.')
        return redirect('accounts:perfil_seguridad')

    return redirect('accounts:perfil_seguridad')
