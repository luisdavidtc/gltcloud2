"""
Middleware multiempresa — Fase D del plan GLT ERP Cloud original, y
Fase 2 del rediseño multiempresa (ver
/tenants/PLAN_MULTIPRESA_DESDE_CERO.md, sección 3.3).

Reemplaza la resolución temporal de "empresa actual" que hoy hace cada
app en su propio `tenant_utils.py` (`Empresa.objects.order_by('id').first()`,
ciega al usuario real): a partir de aquí, `request.empresa` es la única
fuente de verdad, resuelta una vez por request. Los `tenant_utils.py` de
cada app ahora son un `return request.empresa` de una línea (ver
ENTREGA_FASE_D.md) — se dejan ahí en vez de borrarlos y tocar cada
vista, para que este cambio de fase no obligue a editar decenas de
vistas de golpe.

## Fase 2 del multiempresa: de dónde sale `request.empresa` ahora

Antes (Fase D original): `request.empresa = user.empresa` — un
usuario, una sola empresa fija en su propio registro.

Ahora: `request.empresa` se resuelve a partir de
`request.session['empresa_activa_id']` (fijada en `accounts.views.
login_view` al momento del login por NIT), validado contra el acceso
real del usuario a esa empresa exacta — nunca se confía en el valor de
sesión por sí solo. Hay dos formas de estar autorizado para una
empresa: ser su empresa principal (`CustomUser.empresa`, relación
directa, sin necesitar ningún registro adicional) o tener un
`tenants.models.EmpresaAcceso` activo para ella (empresas adicionales).
Si la sesión no trae ninguna empresa activa válida (por ejemplo, se le
quitó el acceso mientras tenía la sesión abierta, o es una sesión de
antes de este despliegue), se cae de vuelta a `CustomUser.empresa` (su
empresa principal) si la tiene; si no tiene ninguna, se cierra la
sesión — nunca se deja a alguien navegando el ERP sin ninguna empresa
resuelta.

`request.rol_en_empresa` es nuevo: el rol de este usuario en la
empresa activa (puede ser distinto al de otra empresa a la que también
tenga acceso — ver `CustomUser.rol_en()` en `accounts/models.py`, que
usa `EmpresaAcceso.rol` cuando existe uno específico para esa empresa).
`accounts.decorators`, `core.permissions` y `accounting.permissions`
lo leen en vez de `request.user.role` para las decisiones de acceso
(ver el docstring de `accounts/decorators.py` para el detalle).

`CustomUser.empresa` (el campo original) sigue siendo la fuente de
verdad para la empresa principal (Caso A, arriba); lo que cambió en
esta fase es que ya no es la única empresa posible: `EmpresaAcceso`
permite acceso adicional a otras empresas del grupo (Caso B).

Además de resolver `request.empresa`, este middleware aplica tres
políticas de acceso, todas confirmadas explícitamente antes de
programarlas:

1. **Empresa suspendida o cancelada**: el login nunca se bloquea (se
   valida usuario/contraseña normalmente). Una vez autenticado, si
   `Empresa.estado` es "Suspendida" o "Cancelada" (`not
   empresa.esta_activa`) — ya sea por la acción manual de "Suspender"
   del Superadministrador o porque se sincronizó así al vencer una
   suscripción (ver `platform_admin.views.empresa_cambiar_plan`) — se
   redirige a una pantalla informativa (`tenants:empresa_suspendida`)
   en vez de dejar ver cualquier dato del ERP. Se revisa ANTES que la
   política de licencia vencida (nº 2): si una empresa está suspendida,
   ese es el motivo que se muestra, no el estado de su suscripción.
2. **Licencia vencida**: igual que el punto 1 pero basado en el estado
   de la última `Suscripcion` en vez de `Empresa.estado` directamente
   (cubre el caso de una suscripción vencida que todavía no se
   sincronizó al estado de la empresa).
3. **El Superadministrador no está sujeto a nada de esto**: como no
   pertenece a ninguna empresa, no tiene licencia que vencer ni empresa
   que le suspendan. Además, si por error visita una URL que no sea de
   su propio panel (`/superadmin/`), se le redirige ahí — nunca debería
   terminar en la pantalla (ni con datos vacíos) de una empresa puntual.
"""

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone

from tenants.models import Suscripcion, EmpresaAcceso

# Prefijos de URL que nunca se interceptan: login/logout (para no
# encerrar a nadie fuera de su propia sesión), el panel del
# Superadministrador y /admin/ (para que el propio Superadministrador
# pueda navegarlos), y estáticos/medios (para que las propias pantallas
# de "licencia vencida" / "empresa suspendida" puedan cargar su
# CSS/JS/imágenes sin que la redirección de la política se dispare
# sobre esas peticiones). `/licencia/` cubre ambas pantallas: están
# montadas ahí (ver tenants/urls.py y erp_config/urls.py).
RUTAS_SIEMPRE_PERMITIDAS = (
    '/superadmin/',
    '/admin/',
    '/cuentas/',
    '/registro/',
    '/privacidad/',
    '/terminos/',
    '/licencia/',
    '/consulta/',
    '/tienda/',  # tienda pública: se decide por slug, no por la empresa del usuario ERP
    '/portal/',  # portal ciudadano (demo): público, no depende de la empresa del usuario ERP
    '/static/',
    '/media/',
)


class EmpresaMiddleware:
    """Resuelve `request.empresa`/`request.rol_en_empresa` y aplica las
    políticas de arriba."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.empresa = None
        request.rol_en_empresa = None
        request.empresa_suspendida = False
        request.licencia_vencida = False
        request.modo_soporte = False

        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            if user.es_superadmin_plataforma:
                redireccion = self._resguardar_superadmin(request)
                if redireccion is not None:
                    return redireccion
            else:
                empresa = self._resolver_empresa_activa(request, user)
                if empresa is None:
                    redireccion = self._cerrar_sesion_sin_acceso(request)
                    if redireccion is not None:
                        return redireccion
                else:
                    request.empresa = empresa
                    request.rol_en_empresa = user.rol_en(empresa)
                    redireccion = self._aplicar_gate_suspension(request)
                    if redireccion is not None:
                        return redireccion
                    redireccion = self._aplicar_gate_licencia(request)
                    if redireccion is not None:
                        return redireccion

        if request.empresa is not None and not self._es_ruta_exenta(request.path):
            from django.urls import reverse
            from .onboarding import acceso, estado_inicial

            if acceso(request) and request.path != reverse('company:onboarding'):
                estado = estado_inicial(request.empresa)
                if estado and not estado.anterior_al_asistente and 'empresa' not in estado.completados:
                    return redirect('company:onboarding')
        return self.get_response(request)

    @staticmethod
    def _es_ruta_exenta(path):
        return any(path.startswith(prefijo) for prefijo in RUTAS_SIEMPRE_PERMITIDAS)

    def _resolver_empresa_activa(self, request, user):
        """La `Empresa` activa de la sesión, validada contra el acceso
        real del usuario — o, si la sesión no trae ninguna empresa
        activa válida (revocada mientras tenía la sesión abierta, o
        sesión de antes de esta fase), su empresa principal
        (`user.empresa`), dejando la sesión sincronizada con ese
        resultado para el resto del request y los siguientes."""
        empresa_id = request.session.get('empresa_activa_id')
        empresa = None
        if empresa_id is not None:
            empresa = self._empresa_autorizada(user, empresa_id)

        if empresa is None:
            empresa = user.empresa
            if empresa is not None:
                request.session['empresa_activa_id'] = empresa.id

        return empresa

    @staticmethod
    def _empresa_autorizada(user, empresa_id):
        """`Empresa` de `empresa_id` si `user` puede usarla como
        empresa activa: su empresa principal (Caso A — relación
        directa `CustomUser.empresa`, no requiere `EmpresaAcceso`) o
        una empresa adicional con `EmpresaAcceso.activo=True` (Caso
        B), o una sucursal de su matriz si es administrador (Caso C,
        ver `CustomUser.sucursales_gestionadas`). `None` si no está autorizado para ninguna de las dos."""
        if user.empresa_id == empresa_id:
            return user.empresa
        acceso = EmpresaAcceso.objects.filter(
            usuario=user, empresa_id=empresa_id, activo=True,
        ).select_related('empresa').first()
        if acceso:
            return acceso.empresa
        # Caso C (sucursales): el administrador de una matriz entra a
        # sus sucursales sin necesitar un `EmpresaAcceso` por cada una.
        return user.sucursales_gestionadas.filter(pk=empresa_id).first()

    def _cerrar_sesion_sin_acceso(self, request):
        """Un usuario autenticado sin ninguna empresa activa válida (sin
        empresa principal y sin ningún `EmpresaAcceso` activo — le
        revocaron todos sus accesos, o la migración de datos de la Fase
        1 no le encontró ninguna empresa) no tiene nada que ver en el
        ERP: se cierra la sesión en vez de dejarlo navegar con
        `request.empresa = None` en cualquier vista que no lo espere."""
        if self._es_ruta_exenta(request.path):
            return None
        logout(request)
        messages.error(request, 'Ya no tienes acceso a ninguna empresa. Contacta a tu administrador.')
        return redirect('accounts:login')

    def _resguardar_superadmin(self, request):
        """El Superadministrador (is_superuser=True, empresa=None) no
        pertenece a ninguna empresa: si visita algo que no sea su propio
        panel, /admin/, login/logout o estáticos, se le manda de vuelta
        a `/superadmin/` en vez de dejarlo llegar a una vista que espera
        una empresa que él no tiene.

        Excepción: si está en "modo soporte" (ver
        `platform_admin.views.soporte_entrar`/`soporte_salir`) para una
        empresa concreta, se le resuelve esa empresa como
        `request.empresa` en vez de resguardarlo — así puede navegar el
        ERP de esa empresa igual que cualquier usuario suyo."""
        if self._es_ruta_exenta(request.path):
            return None
        empresa_soporte = self._resolver_modo_soporte(request)
        if empresa_soporte is not None:
            request.empresa = empresa_soporte
            request.rol_en_empresa = request.user.rol_en(empresa_soporte)
            request.modo_soporte = True
            from .saas_services import licencia_de

            licencia = licencia_de(empresa_soporte)
            if licencia is not None and licencia.solo_lectura:
                request.licencia_saas_actual = licencia
                return self._aplicar_solo_lectura(request)
            return None
        return redirect('platform_admin:dashboard')

    @staticmethod
    def _resolver_modo_soporte(request):
        """La `Empresa` de la sesión de "modo soporte" del
        Superadministrador (`session['soporte_empresa_id']`), o `None`
        si no hay ninguna sesión de soporte todavía abierta para ella.
        Solo cuenta un `AccesoSoporte` de este mismo usuario sin
        `fecha_hora_fin` (ver `platform_admin.models.AccesoSoporte`) —
        si se cerró (`soporte_salir`) o nunca existió, no se resuelve
        ninguna empresa."""
        empresa_id = request.session.get('soporte_empresa_id')
        if empresa_id is None:
            return None
        from platform_admin.models import AccesoSoporte
        acceso = AccesoSoporte.objects.filter(
            empresa_id=empresa_id, usuario_soporte=request.user, fecha_hora_fin__isnull=True,
        ).select_related('empresa').first()
        return acceso.empresa if acceso else None

    def _aplicar_gate_suspension(self, request):
        """Bloquea el uso del ERP si `Empresa.estado` es "Suspendida" o
        "Cancelada" (`not empresa.esta_activa`) — independiente de la
        suscripción: cubre el botón "Suspender" del Superadministrador,
        que hasta ahora cambiaba el badge pero no bloqueaba nada."""
        if self._es_ruta_exenta(request.path):
            return None
        request.empresa_suspendida = not request.empresa.esta_activa
        if request.empresa_suspendida:
            return redirect('tenants:empresa_suspendida')
        return None

    def _aplicar_gate_licencia(self, request):
        from .saas_services import licencia_de, mostrar_aviso

        licencia = licencia_de(request.empresa)
        if licencia is not None:
            request.licencia_saas_actual = licencia
            request.licencia_vencida = licencia.solo_lectura
            request.licencia_aviso = mostrar_aviso(request.empresa, licencia)
            if licencia.solo_lectura:
                return self._aplicar_solo_lectura(request)
            return None

        if self._es_ruta_exenta(request.path):
            return None
        suscripcion = request.empresa.suscripciones.order_by('-fecha_creacion').first()
        request.licencia_vencida = self._licencia_esta_vencida(suscripcion)
        if request.licencia_vencida:
            return redirect('tenants:licencia_vencida')
        return None

    @staticmethod
    def _aplicar_solo_lectura(request):
        from django.urls import Resolver404, resolve

        try:
            ruta = resolve(request.path_info).view_name
        except Resolver404:
            return None
        gestion = {
            'tenants:saas_licencia', 'tenants:saas_plan', 'tenants:saas_pagos', 'tenants:cambiar_empresa_activa',
            'accounts:logout', 'accounts:login', 'accounts:login_verificar', 'accounts:login_reenviar_codigo',
            'accounts:login_seleccionar_empresa', 'accounts:cambiar_password_obligatorio',
            'accounts:dispositivos_confiables', 'accounts:revocar_dispositivo', 'accounts:revocar_todos_dispositivos',
        }
        consultas = {
            'dashboard:index', 'sales:sale_list', 'sales:sale_detail',
            'inventory:product_list', 'clients:client_list', 'reports:index',
            'tenants:saas_exportaciones', 'tenants:saas_exportar_catalogo', 'tenants:saas_exportar_formato', 'sales:sale_pdf', 'sales:nota_pdf',
        }
        if ruta in gestion or (request.method in ('GET', 'HEAD') and ruta in consultas):
            return None
        return redirect('tenants:saas_licencia')

    @staticmethod
    def _licencia_esta_vencida(suscripcion):
        """Sin suscripción asignada todavía no se considera "vencida"
        (es un estado distinto — una empresa recién creada sin plan
        elegido — fuera del alcance de esta política, que es sobre
        licencias que sí existieron y expiraron)."""
        if suscripcion is None:
            return False
        if suscripcion.estado == Suscripcion.Estado.VENCIDA:
            return True
        if (
            suscripcion.estado in (Suscripcion.Estado.PRUEBA, Suscripcion.Estado.ACTIVA)
            and suscripcion.fecha_fin is not None
            and suscripcion.fecha_fin < timezone.now()
        ):
            # Auto-corrige el estado en BD, pero de forma idempotente
            # (el `filter` solo alcanza filas todavía no marcadas como
            # vencidas, así que un request posterior ya no vuelve a
            # escribir nada): así el dashboard del Superadministrador y
            # sus "licencias por vencer" reflejan la realidad sin
            # depender de una tarea programada aparte.
            Suscripcion.objects.filter(
                pk=suscripcion.pk,
                estado__in=(Suscripcion.Estado.PRUEBA, Suscripcion.Estado.ACTIVA),
            ).update(estado=Suscripcion.Estado.VENCIDA)
            return True
        return False
