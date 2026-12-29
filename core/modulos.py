"""
Control de acceso por módulo (Fase D del plan GLT ERP Cloud, ver
/tenants/PLAN_GLT_ERP_CLOUD.md sección 1.4).

Vive en `core` (utilidades compartidas) y no en `platform_admin`, a
propósito: la dependencia va en un solo sentido — `platform_admin` ya
depende de `tenants`, y aquí `core` depende de `platform_admin.models`
(import local, dentro de la función, para no acoplar el arranque de la
app) — pero ninguna app de negocio (`inventory`, `sales`, etc.) importa
nada de `platform_admin` directamente: solo usan este decorador de `core`,
que internamente consulta el catálogo. Mismo motivo por el que
`cash_context` importa `CashSession` dentro de la función y no a nivel
de módulo (ver `cashregister/context_processors.py`).
"""

from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect


DEPENDENCIAS_GASTRONOMIA = frozenset({'inventario', 'ventas', 'caja'})


def cuentas_contables_habilitadas(empresa):
    from company.models import Company

    return Company.objects.filter(empresa=empresa, cuentas_contables_activas=True).exists()


def asientos_automaticos_habilitados(empresa):
    from company.models import Company

    return (
        empresa_tiene_modulo(empresa, 'contabilidad')
        and Company.objects.filter(empresa=empresa, asientos_automaticos_activos=True).exists()
    )


def empresa_tiene_modulo(empresa, codigo_modulo):
    """Comprueba la activación para una empresa; no concede permisos de usuario.

    Sin empresa o sin código devuelve False. Consulta la misma fuente de
    verdad que modulos_activos_codigos: platform_admin.models.EmpresaModulo.
    No aplica excepciones por rol ni por superusuario.
    """
    if empresa is None or not codigo_modulo:
        return False
    if codigo_modulo == 'mayorista':
        # Las instalaciones anteriores ofrecían la tarifa sin interruptor.
        return not empresa.modulos_activos.filter(modulo__codigo='mayorista', activo=False).exists()
    if codigo_modulo == 'gastronomia':
        return (DEPENDENCIAS_GASTRONOMIA | {codigo_modulo}).issubset(_codigos_activos(empresa))
    if codigo_modulo == 'contabilidad' and not cuentas_contables_habilitadas(empresa):
        return False

    from platform_admin.models import EmpresaModulo

    return EmpresaModulo.objects.filter(
        empresa=empresa, modulo__codigo=codigo_modulo, activo=True,
    ).exists()


def _codigos_activos(empresa):
    from platform_admin.models import EmpresaModulo

    return set(EmpresaModulo.objects.filter(empresa=empresa, activo=True)
               .values_list('modulo__codigo', flat=True))


def modulos_activos_codigos(request):
    """Códigos efectivos de los módulos activos de la empresa de la solicitud."""
    empresa = getattr(request, 'empresa', None)
    if empresa is None:
        return set()

    codigos = _codigos_activos(empresa)
    if not DEPENDENCIAS_GASTRONOMIA.issubset(codigos):
        codigos.discard('gastronomia')
    if 'contabilidad' in codigos and not cuentas_contables_habilitadas(empresa):
        codigos.remove('contabilidad')
    return codigos


def requiere_modulo(codigo_modulo):
    """Decorador de vista: exige que la empresa del usuario tenga activo
    el módulo `codigo_modulo` (ver `platform_admin.models.Modulo.codigo`,
    catálogo poblado por `python manage.py seed_modulos`).

    Uso:
        @requiere_modulo('inventario')
        def product_list(request):
            ...

    Si el usuario no tiene empresa asociada (por ejemplo, el
    Superadministrador de la plataforma) se le deja pasar sin más: este
    decorador protege el acceso *de una empresa* a sus propios módulos
    contratados, no es un control de la plataforma en sí (para eso ya
    está `platform_admin.decorators.superadmin_required`, y el
    middleware ya mantiene al Superadministrador dentro de
    `/superadmin/` de todas formas — ver `tenants/middleware.py`).
    """

    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('accounts:login')

            empresa = getattr(request, 'empresa', None)
            if empresa is None:
                return view_func(request, *args, **kwargs)

            tiene_modulo_activo = empresa_tiene_modulo(empresa, codigo_modulo)
            if tiene_modulo_activo:
                return view_func(request, *args, **kwargs)

            messages.error(
                request,
                'Este módulo no está activo para tu empresa. Contacta al '
                'Superadministrador de la plataforma para activarlo.',
            )
            raise PermissionDenied

        return _wrapped

    return decorador
