"""
Vistas de la app accounts: autenticación y gestión de usuarios.

## Login por correo + OTP (reemplaza NIT + usuario + contraseña)

Flujo en tres pasos, cada uno su propia vista (ver
`accounts/otp_login.py` para la lógica de negocio):

1. `login_view` (`accounts:login`) — el usuario escribe su correo.
   Si hay un dispositivo confiable reconocido para ese correo, entra
   directo (sin pedir OTP). Si no, se genera y envía el código, y se
   pasa a...
2. `login_verificar` (`accounts:login_verificar`) — el usuario escribe
   el código de 6 dígitos (y opcionalmente marca "no volver a
   solicitar código en este dispositivo"). Al validarse, se llama a
   `django.contrib.auth.login()`.
3. `login_seleccionar_empresa` (`accounts:login_seleccionar_empresa`)
   — solo si el usuario tiene acceso a más de una empresa; si tiene
   una sola, se salta este paso y se fija directo como empresa activa
   de la sesión.

Todo el intercambio de "qué correo está en proceso de verificación"
vive en la sesión (`request.session['login_otp_email_id']`, guarda el
`pk` del usuario resuelto, nunca el correo en texto — ver
`_usuario_pendiente`), nunca en la URL ni en un campo oculto del
formulario, para que no se pueda saltar el paso 2 armando el POST del
paso 3 a mano.

Nunca se revela si un correo existe o no en la base de datos: el
mensaje tras el paso 1 es siempre el mismo, exista o no el usuario
(ver `login_view`).

Auditoría de aislamiento multiempresa: `user_list`, `user_create`,
`user_update` y `user_delete` ahora resuelven la empresa actual con
`accounts.tenant_utils.obtener_empresa_actual`, filtran el listado por
esa empresa, asignan esa empresa al usuario que crean, y buscan el
usuario a editar/eliminar **ya filtrado por empresa**
(`get_object_or_404(CustomUser, pk=pk, empresa=empresa)`) — mismo
patrón que `clients`/`inventory`/`providers`/etc. Antes de esta
auditoría, un administrador de una empresa podía ver, editar y eliminar
usuarios de cualquier otra empresa.
"""

from security.privilegios import es_dueno
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render

from . import otp_login, google_auth
from .decorators import admin_required
from .forms import (
    CambioPasswordObligatorioForm,
    LoginIdentificadorForm,
    UserCreateForm,
    UserUpdateForm,
    VerificarOTPLoginForm,
)
from .models import CustomUser, LoginAccessLog, TrustedDevice
from .tenant_utils import obtener_empresa_actual
from tenants.models import EmpresaAcceso

SESION_OTP_USUARIO_ID = 'login_otp_usuario_id'


def _destino_post_login(user, request=None, empresa=None):
    """A dónde redirigir después de iniciar sesión, según el tipo de
    usuario. El Superadministrador de la plataforma (Fase C,
    `is_superuser=True` y `empresa=None`) no tiene datos de ninguna
    empresa que ver en el dashboard normal, así que entra directo a su
    propio panel (`/superadmin/`)."""
    if user.es_superadmin_plataforma:
        return 'platform_admin:dashboard'
    if request is not None:
        from tenants.programas import destino_programa

        empresa = empresa or user.empresas_accesibles.filter(
            pk=request.session.get('empresa_activa_id'),
        ).first()
        if empresa and user.es_dueno and user.rol_en(empresa) == 'admin':
            from tenants.models import AsistenteEmpresa

            if AsistenteEmpresa.objects.filter(
                empresa=empresa, anterior_al_asistente=False, estado__in=('pendiente', 'progreso'),
            ).exists():
                return 'company:onboarding'
        if empresa and user.rol_en(empresa) == user.Roles.MESERO:
            from core.modulos import empresa_tiene_modulo
            from gastronomia.models import ConfiguracionSalon

            if empresa_tiene_modulo(empresa, 'gastronomia'):
                if ConfiguracionSalon.objects.filter(empresa=empresa, activo=True).exists():
                    return 'gastronomia:tablero_salon'
                return 'gastronomia:panel'
        return destino_programa(empresa) or 'dashboard:index'
    return 'dashboard:index'


def _destino_domiciliario(request, user):
    from django.urls import Resolver404, resolve, reverse

    siguiente = request.GET.get('next', '')
    if user.role != user.Roles.DOMICILIARIO or not siguiente.startswith('/'):
        return None
    try:
        ruta = resolve(siguiente)
    except Resolver404:
        return None
    if ruta.view_name == 'tienda:domiciliario_servicio':
        return reverse(ruta.view_name, kwargs=ruta.kwargs)
    return None


def _empresas_login(user, google):
    return [e for e in user.empresas_para_login if not google or e.esta_activa]


def _completar_login(request, user, *, google=False):
    """Llama a `django.contrib.auth.login()` y decide a dónde ir
    después, según cuántas empresas tenga accesibles `user` (ver
    docstring del módulo, paso 3). El Superadministrador nunca pasa
    por la resolución de empresa — no tiene ninguna."""
    request.session.pop('google_alta', None)
    request.session.pop('google_otp', None)
    login(request, user)
    request.session['acceso_google'] = google
    request.session.pop(SESION_OTP_USUARIO_ID, None)
    messages.success(request, f'Bienvenido, {user.get_full_name() or user.username}.')

    if user.es_superadmin_plataforma:
        return redirect(_destino_post_login(user))

    empresas = _empresas_login(user, google)
    if len(empresas) == 1:
        request.session['empresa_activa_id'] = empresas[0].pk
        destino = _destino_domiciliario(request, user) or _destino_post_login(user, request, empresas[0])
        return redirect(destino)
    if len(empresas) > 1:
        return redirect('accounts:login_seleccionar_empresa')

    # Sin ninguna empresa accesible: no hay nada que ver en el ERP.
    otp_login.registrar_evento(request, 'empresa_no_autorizada', usuario=user)
    logout(request)
    messages.error(request, 'Tu usuario no tiene ninguna empresa asignada. Contacta al administrador.')
    return redirect('accounts:login')


def _usuario_pendiente(request):
    """El `CustomUser` que está a mitad del paso 2 (código enviado,
    todavía no validado), o `None` si no hay ninguno pendiente en esta
    sesión (por ejemplo, se llegó a `login_verificar` directamente por
    URL sin pasar antes por el paso 1)."""
    usuario_id = request.session.get(SESION_OTP_USUARIO_ID)
    if not usuario_id:
        return None
    user = CustomUser.objects.filter(pk=usuario_id, is_active=True).first()
    if 'google_otp' in request.session:
        if not user or user.is_superuser or user.email != request.session['google_otp']:
            return None
        if not _empresas_login(user, True):
            return None
    return user


# Límite de intentos fallidos de contraseña (sin código OTP, esta es la
# única barrera contra adivinar claves). Se cuenta por correo + IP y,
# aparte, por IP sola; al superarlo se bloquea el intento por un rato.
MAX_INTENTOS_CLAVE = 5
MAX_INTENTOS_CLAVE_POR_IP = 20
BLOQUEO_CLAVE_SEGUNDOS = 15 * 60


def _claves_intentos(email, ip):
    return f'login_clave:{email}:{ip}', f'login_clave_ip:{ip}'


def _login_bloqueado(email, ip):
    por_correo, por_ip = _claves_intentos(email, ip)
    return (
        cache.get(por_correo, 0) >= MAX_INTENTOS_CLAVE
        or cache.get(por_ip, 0) >= MAX_INTENTOS_CLAVE_POR_IP
    )


def _registrar_fallo_login(email, ip):
    for clave in _claves_intentos(email, ip):
        cache.add(clave, 0, BLOQUEO_CLAVE_SEGUNDOS)
        try:
            cache.incr(clave)
        except ValueError:  # la clave expiró entre add e incr
            cache.set(clave, 1, BLOQUEO_CLAVE_SEGUNDOS)


def _limpiar_fallos_login(email, ip):
    cache.delete(_claves_intentos(email, ip)[0])


def login_view(request):
    """Inicio de sesión con **usuario o correo electrónico** y clave.

    El mismo campo acepta ambos (ver
    `otp_login.resolver_usuario_por_identificador`); la clave es la
    misma de siempre y se valida con `authenticate()`, así que la
    sesión, empresa activa, roles, permisos, 2FA y cambio obligatorio de
    clave siguen exactamente igual (`_completar_login`).

    Ya no se envía código OTP (los pasos `login_verificar` y
    `login_reenviar_codigo` quedan en el código pero este login nunca
    los activa).

    Seguridad:
    - Mensaje único ("Usuario o correo, o contraseña incorrectos") tanto
      si el usuario/correo no existe como si la clave es errónea o la
      cuenta está inactiva: nunca se revela qué usuarios o correos están
      registrados. Cuando no existe se gasta el mismo tiempo de hash que
      con uno real, para que el tiempo de respuesta tampoco lo delate.
    - Tras `MAX_INTENTOS_CLAVE` fallos (o `MAX_INTENTOS_CLAVE_POR_IP`
      desde una misma IP) se bloquea por `BLOQUEO_CLAVE_SEGUNDOS`, y el
      bloqueo queda en la auditoría de acceso como "Bloqueado por
      intentos". El contador se lleva por usuario resuelto (no por el
      texto escrito), para que alternar entre usuario y correo no
      duplique los intentos permitidos.
    - La clave nunca se vuelve a mostrar en el formulario.
    """
    if request.user.is_authenticated:
        return redirect(_destino_post_login(request.user, request))

    if request.method == 'POST':
        datos = request.POST
        if 'identificador' not in datos and 'email' in datos:
            # Compatibilidad con clientes que aún envíen el campo antiguo.
            datos = datos.copy()
            datos['identificador'] = datos['email']
        form = LoginIdentificadorForm(datos)
        password = request.POST.get('password', '')
        if form.is_valid():
            identificador = form.cleaned_data['identificador'].strip()
            ip = otp_login._ip_cliente(request) or ''

            usuario = otp_login.resolver_usuario_por_identificador(identificador)
            clave_intentos = f'pk{usuario.pk}' if usuario is not None else identificador.lower()

            if _login_bloqueado(clave_intentos, ip):
                otp_login.registrar_evento(
                    request, LoginAccessLog.Evento.BLOQUEADO, email_intentado=identificador,
                )
                messages.error(
                    request,
                    'Demasiados intentos fallidos. Espera unos minutos antes de volver a intentarlo.',
                )
                return render(request, 'accounts/login.html', {'form': form, 'google': google_auth.disponible(request)})

            autenticado = None
            if usuario is not None and password:
                autenticado = authenticate(request, username=usuario.username, password=password)
            elif usuario is None:
                CustomUser().set_password(password or 'x')  # mismo costo de tiempo que un usuario real

            if autenticado is not None:
                _limpiar_fallos_login(clave_intentos, ip)
                otp_login.registrar_evento(
                    request, LoginAccessLog.Evento.VALIDADO, usuario=autenticado,
                )
                return _completar_login(request, autenticado)

            _registrar_fallo_login(clave_intentos, ip)
            messages.error(request, 'Usuario o correo, o contraseña incorrectos.')
    else:
        form = LoginIdentificadorForm()

    return render(request, 'accounts/login.html', {'form': form, 'google': google_auth.disponible(request)})


def login_verificar(request):
    """Paso 2 del login: código de 6 dígitos. Si no hay ningún login
    pendiente en la sesión (nadie pasó por el paso 1, o el usuario
    resuelto no existía — correo no encontrado), se muestra el mismo
    formulario pero cualquier código se rechaza con el mensaje
    genérico, sin distinguir el motivo."""
    if request.user.is_authenticated:
        return redirect(_destino_post_login(request.user, request))

    usuario = _usuario_pendiente(request)

    if request.method == 'POST':
        form = VerificarOTPLoginForm(request.POST)
        if form.is_valid():
            if usuario is None:
                messages.error(request, 'Código incorrecto o expirado.')
                return render(request, 'accounts/login_verificar.html', {'form': form})

            ok, mensaje = otp_login.validar_codigo(request, usuario, form.cleaned_data['codigo'])
            if not ok:
                messages.error(request, mensaje)
                return render(request, 'accounts/login_verificar.html', {'form': form})

            respuesta = _completar_login(request, usuario, google='google_otp' in request.session)
            if form.cleaned_data['confiar_dispositivo']:
                _, valor_cookie = otp_login.crear_dispositivo_confiable(request, usuario)
                otp_login.establecer_cookie_dispositivo(respuesta, request, valor_cookie)
            return respuesta
    else:
        form = VerificarOTPLoginForm()

    contexto = {
        'form': form,
        'correo_enmascarado': otp_login.enmascarar_correo(usuario.email) if usuario else None,
    }
    return render(request, 'accounts/login_verificar.html', contexto)


def login_reenviar_codigo(request):
    """Reenvía el código al correo del login pendiente (respeta el
    mismo límite de solicitudes que el envío inicial). Sin
    `@login_required` a propósito: en este punto el usuario todavía
    NO está autenticado (está a mitad del paso 2, ver docstring del
    módulo) — depende únicamente de `_usuario_pendiente`, que valida
    contra la sesión de OTP, no contra `request.user`. Si no hay
    ningún login pendiente, manda de vuelta al paso 1 en silencio."""
    usuario = _usuario_pendiente(request)
    if usuario is None:
        return redirect('accounts:login')
    if request.method == 'POST':
        try:
            otp_login.generar_y_enviar_codigo(request, usuario)
            messages.success(request, 'Código reenviado.')
        except (otp_login.EnvioCodigoError, otp_login.SolicitudLimitadaError) as error:
            messages.error(request, str(error))
    return redirect('accounts:login_verificar')


@login_required
def logout_view(request):
    """Cierra la sesión del usuario."""
    logout(request)
    messages.info(request, 'Has cerrado sesión correctamente.')
    return redirect('accounts:login')


@login_required
def login_seleccionar_empresa(request):
    """Paso 3 del login (solo si el usuario tiene acceso a más de una
    empresa): selector de empresa activa. Ya autenticado
    (`django.contrib.auth.login()` corrió en `_completar_login`), así
    que esta vista requiere `@login_required` en vez de depender de la
    sesión de OTP pendiente.

    Revalida server-side que la empresa elegida esté en
    `user.empresas_accesibles` — mismo criterio que
    `tenants.views.cambiar_empresa_activa` — nunca confía en que el
    formulario solo mostró las opciones permitidas."""
    if request.user.es_superadmin_plataforma:
        return redirect(_destino_post_login(request.user, request))

    google = request.session.get('acceso_google', False)
    empresas = _empresas_login(request.user, google)
    if google and not empresas:
        logout(request)
        return redirect('accounts:login')
    if len(empresas) <= 1:
        # Ya no aplica (por ejemplo, le quitaron el acceso extra
        # mientras decidía): no tiene sentido elegir entre 0 o 1 opción.
        if len(empresas) == 1:
            request.session['empresa_activa_id'] = empresas[0].pk
        return redirect(_destino_post_login(request.user, request))

    if request.method == 'POST':
        empresa_id = request.POST.get('empresa_id')
        if google:
            empresa = next((e for e in empresas if str(e.pk) == empresa_id), None)
        else:
            empresa = request.user.empresas_accesibles.filter(pk=empresa_id).first()
        if empresa is None:
            otp_login.registrar_evento(request, 'empresa_no_autorizada', usuario=request.user)
            messages.error(request, 'No tienes acceso a esa empresa.')
            return render(request, 'accounts/login_seleccionar_empresa.html', {'empresas': empresas})

        request.session['empresa_activa_id'] = empresa.pk
        return redirect(_destino_post_login(request.user, request))

    return render(request, 'accounts/login_seleccionar_empresa.html', {'empresas': empresas})


@login_required
def dispositivos_confiables(request):
    """Perfil > Dispositivos confiables: lista los dispositivos
    vigentes del usuario, con opción de revocar uno o todos."""
    dispositivos = TrustedDevice.objects.filter(
        usuario=request.user, revocado=False,
    ).order_by('-ultimo_uso')
    return render(request, 'accounts/dispositivos_confiables.html', {'dispositivos': dispositivos})


@login_required
def revocar_dispositivo_view(request, pk):
    if request.method == 'POST':
        if otp_login.revocar_dispositivo(request, request.user, pk):
            messages.success(request, 'Dispositivo revocado. Se pedirá código de nuevo la próxima vez.')
        else:
            messages.error(request, 'Ese dispositivo ya no está disponible.')
    return redirect('accounts:dispositivos_confiables')


@login_required
def revocar_todos_dispositivos_view(request):
    if request.method == 'POST':
        cantidad = otp_login.revocar_todos_los_dispositivos(request, request.user)
        if cantidad:
            messages.success(request, f'Se revocaron {cantidad} dispositivo(s) confiable(s).')
        else:
            messages.info(request, 'No tenías dispositivos confiables activos.')
    return redirect('accounts:dispositivos_confiables')


@login_required
def cambiar_password_obligatorio(request):
    """Pantalla bloqueante a la que `accounts.middleware.
    PasswordObligatorioMiddleware` redirige a cualquier usuario con
    `debe_cambiar_password=True` (se le asignó una contraseña temporal
    de 6 dígitos al crear la empresa o al resetear su contraseña desde
    el panel del Superadministrador, ver `platform_admin/views.py`):
    pide una contraseña propia de mínimo 8 caracteres, con letras y
    números, y su confirmación, antes de dejarlo ver cualquier otra
    pantalla del ERP.

    Si el usuario llega aquí sin tener el flag activo (por ejemplo,
    escribiendo la URL directamente después de ya haber cambiado su
    contraseña), se le manda de vuelta a su pantalla normal en vez de
    pedirle el formulario de nuevo.
    """
    if not request.user.debe_cambiar_password:
        return redirect(_destino_post_login(request.user, request))

    if request.method == 'POST':
        form = CambioPasswordObligatorioForm(request.user, request.POST)
        if form.is_valid():
            usuario = form.save()
            usuario.debe_cambiar_password = False
            usuario.save(update_fields=['debe_cambiar_password'])
            # Guarda la nueva contraseña sin cerrar la sesión que ya
            # está activa (form.save() cambia el hash de `user.password`
            # en la base de datos; sin esto, Django invalidaría la
            # sesión actual en la siguiente petición).
            update_session_auth_hash(request, usuario)
            # Cambio crítico de seguridad: invalida los dispositivos
            # confiables del login por correo + OTP (ver
            # requerimiento 4 — "al cambiar datos críticos de
            # seguridad, permitir invalidar todos los dispositivos").
            otp_login.revocar_todos_los_dispositivos(request, usuario)
            messages.success(request, 'Tu contraseña se actualizó correctamente.')
            return redirect(_destino_post_login(usuario, request))
    else:
        form = CambioPasswordObligatorioForm(request.user)

    return render(request, 'accounts/cambiar_password_obligatorio.html', {'form': form})


@admin_required
def user_list(request):
    """Usuarios y responsables comerciales de la empresa activa."""
    if request.GET.get('tab') == 'tecnicos':
        from repairs.views_comisiones import tecnicos

        return tecnicos(request)
    if request.GET.get('tab') == 'responsables':
        from sales.views_responsables import responsables

        return responsables(request)
    empresa = obtener_empresa_actual(request)
    busqueda = request.GET.get('q', '').strip()
    usuarios = CustomUser.objects.filter(empresa=empresa).order_by('username')
    if busqueda:
        usuarios = usuarios.filter(
            Q(username__icontains=busqueda)
            | Q(first_name__icontains=busqueda)
            | Q(last_name__icontains=busqueda)
            | Q(email__icontains=busqueda)
        )
    contexto = {'usuarios': usuarios, 'busqueda': busqueda}
    return render(request, 'accounts/user_list.html', contexto)


@admin_required
def user_create(request):
    """Crear un nuevo usuario (solo administradores; queda asignado a
    la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    if request.method == 'POST':
        form = UserCreateForm(request.POST, puede_asignar_dueno=es_dueno(request))
        if form.is_valid():
            usuario = form.save(commit=False)
            usuario.empresa = empresa
            from tenants.saas_services import guardar_usuario_local

            try:
                guardar_usuario_local(usuario)
            except ValueError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(request, 'Usuario creado correctamente.')
                return redirect('accounts:user_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = UserCreateForm(puede_asignar_dueno=es_dueno(request))
    contexto = {'form': form, 'titulo': 'Nuevo usuario'}
    return render(request, 'accounts/user_form.html', contexto)


@admin_required
def user_update(request, pk):
    """Editar un usuario existente (solo administradores, solo si
    pertenece a la empresa actual).

    Fase L (ver tenants/PLAN_CATALOGO_MAESTRO_MULTIEMPRESA.md, sección
    7): si quien edita está viendo la empresa principal como su
    empresa activa, también puede otorgar/quitar acceso multiempresa
    a este usuario — pero únicamente hacia empresas a las que el
    propio `request.user` ya tiene acceso (`empresas_accesibles`),
    nunca hacia una lista abierta de todas las empresas del sistema:
    así el Superadministrador sigue siendo quien decide qué empresas
    entran al "grupo" (dándole acceso primero al admin de la
    principal), y la principal solo redistribuye ese acceso ya
    otorgado entre su propio equipo."""
    empresa = obtener_empresa_actual(request)
    usuario = get_object_or_404(CustomUser, pk=pk, empresa=empresa)
    era_dueno = usuario.es_dueno  # antes de que el formulario modifique la instancia
    if era_dueno and not es_dueno(request):
        messages.error(request, 'Solo el Dueño puede editar al Dueño.')
        return redirect('accounts:user_list')

    puede_gestionar_accesos = bool(empresa and empresa.es_principal)
    empresas_para_compartir = (
        request.user.empresas_accesibles.exclude(pk=usuario.empresa_id)
        if puede_gestionar_accesos else EmpresaAcceso.objects.none()
    )
    accesos_actuales_ids = set(
        EmpresaAcceso.objects.filter(usuario=usuario).values_list('empresa_id', flat=True)
    )

    if request.method == 'POST':
        form = UserUpdateForm(request.POST, instance=usuario, puede_asignar_dueno=es_dueno(request))
        if form.is_valid():
            otros_duenos = CustomUser.objects.filter(
                empresa=empresa, role='admin', es_dueno=True).exclude(pk=usuario.pk).exists()
            nuevo = form.cleaned_data
            sigue_dueno = nuevo.get('es_dueno', usuario.es_dueno) and nuevo.get('role') == 'admin'
            if era_dueno and not sigue_dueno and not otros_duenos:
                form.add_error(None, 'La empresa debe conservar al menos un Dueño.')
                messages.error(request, 'La empresa debe conservar al menos un Dueño.')
                return render(request, 'accounts/user_form.html', {
                    'form': form, 'titulo': f'Editar usuario: {usuario.username}',
                    'puede_gestionar_accesos': puede_gestionar_accesos,
                    'empresas_para_compartir': empresas_para_compartir,
                    'accesos_actuales_ids': accesos_actuales_ids,
                })
            from tenants.saas_services import guardar_usuario_local

            try:
                guardar_usuario_local(form.save(commit=False))
            except ValueError as exc:
                form.add_error(None, str(exc))
                return render(request, 'accounts/user_form.html', {
                    'form': form, 'titulo': f'Editar usuario: {usuario.username}',
                    'puede_gestionar_accesos': puede_gestionar_accesos,
                    'empresas_para_compartir': empresas_para_compartir,
                    'accesos_actuales_ids': accesos_actuales_ids,
                })
            if puede_gestionar_accesos:
                seleccionadas_ids = {int(x) for x in request.POST.getlist('empresas_acceso') if x.isdigit()}
                # Nunca se otorga acceso a una empresa fuera de lo que el
                # propio admin puede compartir (revalidado server-side,
                # ignora cualquier id que venga por fuera de esa lista).
                seleccionadas_ids &= set(empresas_para_compartir.values_list('id', flat=True))
                EmpresaAcceso.objects.filter(usuario=usuario).exclude(empresa_id__in=seleccionadas_ids).delete()
                for empresa_id in seleccionadas_ids:
                    EmpresaAcceso.objects.get_or_create(
                        usuario=usuario, empresa_id=empresa_id,
                        defaults={'otorgado_por': request.user},
                    )
            messages.success(request, 'Usuario actualizado correctamente.')
            return redirect('accounts:user_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = UserUpdateForm(instance=usuario, puede_asignar_dueno=es_dueno(request))
    contexto = {
        'form': form,
        'titulo': f'Editar usuario: {usuario.username}',
        'puede_gestionar_accesos': puede_gestionar_accesos,
        'empresas_para_compartir': empresas_para_compartir,
        'accesos_actuales_ids': accesos_actuales_ids,
    }
    return render(request, 'accounts/user_form.html', contexto)


@admin_required
def user_delete(request, pk):
    """Eliminar un usuario (solo administradores, solo si pertenece a
    la empresa actual)."""
    empresa = obtener_empresa_actual(request)
    usuario = get_object_or_404(CustomUser, pk=pk, empresa=empresa)
    if usuario.es_dueno and not es_dueno(request):
        messages.error(request, 'Solo el Dueño puede eliminar al Dueño.')
        return redirect('accounts:user_list')
    if usuario == request.user:
        messages.error(request, 'No puedes eliminar tu propia cuenta.')
        return redirect('accounts:user_list')
    if request.method == 'POST':
        usuario.delete()
        messages.success(request, 'Usuario eliminado correctamente.')
        return redirect('accounts:user_list')
    contexto = {'usuario': usuario}
    return render(request, 'accounts/user_confirm_delete.html', contexto)
