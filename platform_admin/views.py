"""
Vistas de `platform_admin` — panel `/superadmin/` (Fase C del plan GLT
ERP Cloud, ver `tenants/PLAN_GLT_ERP_CLOUD.md`).

Todas las vistas están protegidas con `@superadmin_required`
(`platform_admin.decorators`): solo entra un `CustomUser` con
`is_superuser=True` y `empresa=None`. Ningún administrador de una
empresa (por muy `es_admin` que sea dentro de su empresa) puede
acceder a nada de este módulo.

Este panel **no muestra información operativa de cada empresa**
(ventas, clientes, inventario) — deliberadamente, tal como pide el
enunciado de la Fase C. Solo administra la plataforma: empresas,
usuario administrador de cada una, planes/suscripciones, módulos
activos y un dashboard con indicadores agregados.
"""

from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.views.decorators.http import require_http_methods
from django.db import transaction
from django.db.models import OuterRef, Q, Subquery
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import CustomUser
from tenants.models import Empresa, Plan, Suscripcion
from tenants.services import IdentidadDuplicada, crear_empresa_con_prueba, modulos_plan_alta

from .decorators import superadmin_required
from .forms import AdminUsuarioForm, AsignarPlanForm, CambiarPlanForm, EmpresaForm, generar_password_temporal
from .comercial import grupos, seleccion
from .forms import LimitesForm
from tenants.saas_services import usuarios_locales

from .models import AccesoSoporte, EmpresaModulo, Modulo, RegistroAuditoria

DIAS_ALERTA_VENCIMIENTO = 15


def _registrar_auditoria(request, empresa, accion, *, modelo='', objeto_id='', valor_anterior=None, valor_nuevo=None):
    """Deja constancia en `RegistroAuditoria` de una acción administrativa
    del Superadministrador. Nunca lanza excepción por sí misma más allá
    de lo que ya haría un `.create()` normal — se llama siempre dentro
    de la misma transacción que el cambio que audita, para que ninguna
    de las dos cosas quede a medias."""
    RegistroAuditoria.objects.create(
        empresa=empresa,
        usuario=request.user,
        accion=accion,
        modelo=modelo,
        objeto_id=str(objeto_id) if objeto_id else '',
        valor_anterior=valor_anterior,
        valor_nuevo=valor_nuevo,
    )


def _suscripcion_vigente(empresa):
    """Última `Suscripcion` de la empresa (la más reciente por fecha de
    creación), o `None` si nunca se le ha asignado un plan."""
    return empresa.suscripciones.order_by('-fecha_creacion').first()


def _modulos_resultantes_vacios(plan, empresa=None):
    """True si, tras aplicar `plan`, la empresa quedaría sin **ningún**
    módulo activo — ya sea porque no se eligió plan, porque el plan no
    tiene módulos configurados, o (al cambiar de plan) porque ni los
    módulos que la empresa ya tenía activos ni los del plan nuevo cubren
    nada. Pulido pedido explícitamente: "evitar que una empresa quede
    sin módulos activos al crearla o cambiar de plan"."""
    ids_del_plan = set(plan.modulos.values_list('id', flat=True)) if plan else set()
    if empresa is None:
        # Alta de empresa: todavía no tiene módulos propios, así que lo
        # único que puede aportarle son los del plan elegido.
        return not ids_del_plan
    ids_ya_activos = set(
        EmpresaModulo.objects.filter(empresa=empresa, activo=True).values_list('modulo_id', flat=True)
    )
    return not (ids_del_plan | ids_ya_activos)


@superadmin_required
def dashboard(request):
    """Dashboard del Superadministrador: indicadores globales de la
    plataforma. No incluye ventas, clientes ni inventario de ninguna
    empresa puntual — solo cifras de administración del SaaS."""
    hoy = timezone.now()
    inicio_mes = hoy.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    limite_vencimiento = hoy + timedelta(days=DIAS_ALERTA_VENCIMIENTO)

    empresas = Empresa.objects.all()
    empresas_activas = empresas.filter(estado=Empresa.Estado.ACTIVA).count()
    empresas_suspendidas = empresas.filter(estado=Empresa.Estado.SUSPENDIDA).count()
    empresas_prueba = empresas.filter(estado=Empresa.Estado.PRUEBA).count()
    empresas_este_mes = empresas.filter(fecha_creacion__gte=inicio_mes).count()
    usuarios_registrados = CustomUser.objects.filter(is_superuser=False).count()

    # Última suscripción de cada empresa (subquery portátil entre
    # PostgreSQL y SQLite; `.distinct('campo')` de Django solo funciona
    # en PostgreSQL, y este proyecto corre en ambos motores según el
    # entorno, ver erp_config/settings.py).
    ultima_suscripcion_id = (
        Suscripcion.objects.filter(empresa=OuterRef('pk')).order_by('-fecha_creacion').values('id')[:1]
    )
    ids_ultimas_suscripciones = list(
        Empresa.objects.annotate(ultima_susc_id=Subquery(ultima_suscripcion_id))
        .exclude(ultima_susc_id=None)
        .values_list('ultima_susc_id', flat=True)
    )
    licencias_por_vencer = Suscripcion.objects.filter(
        id__in=ids_ultimas_suscripciones,
        estado__in=(Suscripcion.Estado.PRUEBA, Suscripcion.Estado.ACTIVA),
        fecha_fin__isnull=False,
        fecha_fin__gte=hoy,
        fecha_fin__lte=limite_vencimiento,
    ).select_related('empresa', 'plan').order_by('fecha_fin')

    empresas_recientes = Empresa.objects.order_by('-fecha_creacion')[:8]
    auditoria_reciente = RegistroAuditoria.objects.select_related('empresa', 'usuario')[:10]

    from django.db.models import Sum
    from tenants.models import ConsumoAPI, Licencia, SolicitudServicio

    licencias = Licencia.objects.filter(estado=Licencia.Estado.ACTIVA)
    solicitudes = SolicitudServicio.objects.filter(
        estado__in=(SolicitudServicio.Estado.PENDIENTE, SolicitudServicio.Estado.REVISION),
    )
    contexto = {
        'empresas_registradas': empresas.count(),
        'saas_licencias_operativas': licencias.filter(
            Q(vence__isnull=True) | Q(vence__gt=hoy),
        ).count(),
        'saas_licencias_por_vencer': licencias.filter(vence__gt=hoy, vence__lte=limite_vencimiento).count(),
        'saas_solicitudes_abiertas': solicitudes.count(),
        'saas_api_hoy': ConsumoAPI.objects.filter(fecha=hoy.date()).aggregate(total=Sum('admitidas'))['total'] or 0,
        'empresas_activas': empresas_activas,
        'empresas_suspendidas': empresas_suspendidas,
        'empresas_prueba': empresas_prueba,
        'empresas_este_mes': empresas_este_mes,
        'usuarios_registrados': usuarios_registrados,
        'licencias_por_vencer': licencias_por_vencer,
        'dias_alerta_vencimiento': DIAS_ALERTA_VENCIMIENTO,
        'empresas_recientes': empresas_recientes,
        'auditoria_reciente': auditoria_reciente,
        'seccion_activa': 'dashboard',
    }
    return render(request, 'platform_admin/dashboard.html', contexto)


@superadmin_required
def empresa_list(request):
    """Listado de empresas con búsqueda y filtro por estado."""
    busqueda = request.GET.get('q', '').strip()
    estado = request.GET.get('estado', '').strip()

    empresas = Empresa.objects.select_related('asistente_inicial')
    if busqueda:
        empresas = empresas.filter(
            Q(nombre_comercial__icontains=busqueda)
            | Q(razon_social__icontains=busqueda)
            | Q(nit__icontains=busqueda)
            | Q(email__icontains=busqueda)
            | Q(ciudad__icontains=busqueda)
        )
    if estado in dict(Empresa.Estado.choices):
        empresas = empresas.filter(estado=estado)

    # Última suscripción de cada empresa, para pintar el plan actual en
    # el listado sin una consulta N+1 por fila.
    ultima_suscripcion_id = (
        Suscripcion.objects.filter(empresa=OuterRef('pk')).order_by('-fecha_creacion').values('id')[:1]
    )
    empresas = empresas.annotate(ultima_susc_id=Subquery(ultima_suscripcion_id))
    suscripciones_por_empresa = {
        s.empresa_id: s
        for s in Suscripcion.objects.filter(
            id__in=[e.ultima_susc_id for e in empresas if e.ultima_susc_id]
        ).select_related('plan')
    }

    paginator = Paginator(empresas.order_by('-fecha_creacion'), 20)
    pagina = paginator.get_page(request.GET.get('page'))
    for empresa in pagina:
        empresa.suscripcion_actual = suscripciones_por_empresa.get(empresa.id)

    contexto = {
        'empresas': pagina,
        'busqueda': busqueda,
        'estado_filtro': estado,
        'estados': Empresa.Estado.choices,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_list.html', contexto)


@superadmin_required
@transaction.atomic
def empresa_create(request):
    """Crea una empresa nueva junto con su usuario administrador,
    contraseña temporal y (opcionalmente) su plan inicial, todo dentro
    de una única transacción: si algo falla, no queda ni la empresa, ni
    el usuario, ni la suscripción a medias."""
    if request.method == 'POST':
        empresa_form = EmpresaForm(request.POST, request.FILES)
        admin_form = AdminUsuarioForm(request.POST)
        plan_form = AsignarPlanForm(request.POST)

        if empresa_form.is_valid() and admin_form.is_valid() and plan_form.is_valid():
            plan = plan_form.cleaned_data.get('plan')

            if not modulos_plan_alta(plan) and not plan_form.cleaned_data.get('confirmar_sin_modulos'):
                mensaje = (
                    f'El plan "{plan}" no tiene módulos habilitables para el alta.' if plan
                    else 'No se eligió ningún plan.'
                )
                messages.warning(
                    request,
                    f'{mensaje} Si continúas así, la empresa quedará creada sin ningún módulo '
                    'activo. Marca la casilla de confirmación si de verdad quieres continuar, '
                    'o elige/edita un plan con módulos.',
                )
                contexto = {
                    'empresa_form': empresa_form, 'admin_form': admin_form, 'plan_form': plan_form,
                    'titulo': 'Nueva empresa', 'seccion_activa': 'empresas',
                    'advertencia_sin_modulos': True,
                }
                return render(request, 'platform_admin/empresa_form.html', contexto)

            password_temporal = generar_password_temporal()

            empresa = empresa_form.save(commit=False)
            admin_user = CustomUser(
                username=admin_form.cleaned_data['admin_username'],
                first_name=admin_form.cleaned_data['admin_first_name'],
                last_name=admin_form.cleaned_data['admin_last_name'],
                email=admin_form.cleaned_data['admin_email'],
                telefono=admin_form.cleaned_data['admin_telefono'],
            )
            try:
                crear_empresa_con_prueba(empresa, admin_user, password_temporal, actor=request.user, plan=plan)
            except IdentidadDuplicada:
                messages.error(request, 'El NIT, el correo o el usuario ya están registrados.')
                return render(request, 'platform_admin/empresa_form.html', {
                    'empresa_form': empresa_form, 'admin_form': admin_form, 'plan_form': plan_form,
                    'titulo': 'Nueva empresa', 'seccion_activa': 'empresas',
                })

            # Se guarda una sola vez en la sesión para mostrarla en la
            # pantalla de confirmación; `empresa_created` la retira de la
            # sesión al leerla (no sobrevive a un segundo refresh), para
            # no dejar la contraseña en texto plano dando vueltas.
            request.session['empresa_creada_credenciales'] = {
                'empresa_id': empresa.pk,
                'username': admin_user.username,
                'password_temporal': password_temporal,
            }
            messages.success(request, f'Empresa "{empresa}" creada correctamente.')
            return redirect('platform_admin:empresa_created', pk=empresa.pk)

        messages.error(request, 'Corrige los errores del formulario.')
    else:
        empresa_form = EmpresaForm()
        admin_form = AdminUsuarioForm()
        plan_form = AsignarPlanForm()

    contexto = {
        'empresa_form': empresa_form,
        'admin_form': admin_form,
        'plan_form': plan_form,
        'titulo': 'Nueva empresa',
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_form.html', contexto)


@superadmin_required
def empresa_created(request, pk):
    """Pantalla de confirmación tras crear una empresa: muestra el
    usuario y la contraseña temporal **una sola vez** (se retira de la
    sesión al leerla)."""
    empresa = get_object_or_404(Empresa, pk=pk)
    credenciales = request.session.pop('empresa_creada_credenciales', None)
    if credenciales and credenciales.get('empresa_id') != empresa.pk:
        credenciales = None
    contexto = {
        'empresa': empresa,
        'credenciales': credenciales,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_created.html', contexto)


@superadmin_required
def empresa_detail(request, pk):
    """Ficha de una empresa: datos, suscripción vigente, módulos
    activos y usuarios — sin ningún dato operativo (ventas, clientes,
    inventario) de esa empresa."""
    empresa = get_object_or_404(Empresa, pk=pk)
    suscripcion_actual = _suscripcion_vigente(empresa)
    modulos_activos = (
        EmpresaModulo.objects.filter(empresa=empresa, activo=True)
        .select_related('modulo')
        .order_by('modulo__orden')
    )
    usuarios = CustomUser.objects.filter(empresa=empresa).order_by('-date_joined')
    auditoria = RegistroAuditoria.objects.filter(empresa=empresa).select_related('usuario')[:20]

    usados, limite = usuarios_locales(empresa, suscripcion_actual)
    contexto = {
        'usuarios_usados': usados, 'limite_efectivo': limite,
        'asistente_consultas': empresa.asistentegltregistro_set.filter(creado__gte=timezone.now() - timedelta(days=30)).count(),
        'empresa': empresa,
        'suscripcion_actual': suscripcion_actual,
        'modulos_activos': modulos_activos,
        'tarifa_heredada': not empresa.modulos_activos.filter(modulo__codigo='mayorista').exists(),
        'usuarios': usuarios,
        'auditoria': auditoria,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_detail.html', contexto)


@superadmin_required
def soporte_entrar(request, pk):
    """Entra en "modo soporte" a la empresa `pk`: el Superadministrador
    empieza a ver el ERP como si fuera un admin de esa empresa, hasta
    que salga explícitamente (`soporte_salir`). Deja constancia en
    `AccesoSoporte` (motivo obligatorio) — ver `tenants.middleware.
    EmpresaMiddleware._resguardar_superadmin`, que es quien realmente
    aplica el modo soporte en cada request a partir de la sesión."""
    empresa = get_object_or_404(Empresa, pk=pk)
    if request.method == 'POST':
        motivo = request.POST.get('motivo', '').strip()
        if not motivo:
            messages.error(request, 'Indica el motivo del acceso de soporte.')
            return redirect('platform_admin:empresa_detail', pk=pk)
        acceso = AccesoSoporte.objects.create(
            empresa=empresa, usuario_soporte=request.user, motivo=motivo,
        )
        request.session['soporte_empresa_id'] = empresa.pk
        request.session['soporte_acceso_id'] = acceso.pk
        messages.success(request, f'Entraste en modo soporte a {empresa.nombre_comercial}. Recuerda salir cuando termines.')
        return redirect('dashboard:index')
    return render(request, 'platform_admin/soporte_entrar.html', {'empresa': empresa, 'seccion_activa': 'empresas'})


@login_required
def soporte_salir(request):
    """Sale del modo soporte y vuelve al panel del Superadministrador.
    Solo tiene efecto si había un acceso de soporte activo en la
    sesión — cierra `AccesoSoporte.fecha_hora_fin` para que quede
    registrada la duración exacta."""
    acceso_id = request.session.pop('soporte_acceso_id', None)
    request.session.pop('soporte_empresa_id', None)
    if acceso_id:
        AccesoSoporte.objects.filter(pk=acceso_id, fecha_hora_fin__isnull=True).update(
            fecha_hora_fin=timezone.now(),
        )
        messages.info(request, 'Saliste del modo soporte.')
    return redirect('platform_admin:dashboard')


@superadmin_required
@transaction.atomic
def empresa_update(request, pk):
    """Edita los datos de una empresa (no su estado ni su plan: eso se
    hace con las acciones dedicadas de suspender/reactivar/cambiar plan,
    para que cada una quede su propio registro de auditoría claro)."""
    empresa = get_object_or_404(Empresa.objects.select_for_update(), pk=pk)
    if request.method == 'POST':
        form = EmpresaForm(request.POST, request.FILES, instance=empresa)
        if form.is_valid():
            reemplazo_principal = (
                form.cleaned_data['es_principal']
                and Empresa.objects.filter(es_principal=True).exclude(pk=empresa.pk).exists()
            )
            form.save()
            if reemplazo_principal:
                messages.warning(request, f'{empresa.nombre_comercial} es ahora la empresa principal; se quitó la marca a la anterior.')
            _registrar_auditoria(
                request, empresa, 'Editó los datos de la empresa',
                modelo='tenants.Empresa', objeto_id=empresa.pk,
            )
            messages.success(request, 'Empresa actualizada correctamente.')
            return redirect('platform_admin:empresa_detail', pk=empresa.pk)
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = EmpresaForm(instance=empresa)

    contexto = {
        'empresa_form': form,
        'empresa': empresa,
        'titulo': f'Editar {empresa.nombre_comercial}',
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_form.html', contexto)


@superadmin_required
def empresa_suspender(request, pk):
    """Suspende una empresa (bloquea su operación; ver Fase D para el
    bloqueo real de acceso vía middleware). Nunca borra nada — solo
    cambia `estado`, tal como exige el histórico del plan (sección
    1.5/1.2 de `tenants/PLAN_GLT_ERP_CLOUD.md`)."""
    empresa = get_object_or_404(Empresa, pk=pk)
    if request.method == 'POST':
        estado_anterior = empresa.estado
        empresa.estado = Empresa.Estado.SUSPENDIDA
        empresa.save(update_fields=['estado'])
        _registrar_auditoria(
            request, empresa, 'Suspendió la empresa',
            modelo='tenants.Empresa', objeto_id=empresa.pk,
            valor_anterior={'estado': estado_anterior}, valor_nuevo={'estado': empresa.estado},
        )
        messages.success(request, f'La empresa "{empresa}" fue suspendida.')
    return redirect('platform_admin:empresa_detail', pk=empresa.pk)


@superadmin_required
def empresa_reactivar(request, pk):
    """Reactiva una empresa suspendida o cancelada."""
    empresa = get_object_or_404(Empresa, pk=pk)
    if request.method == 'POST':
        estado_anterior = empresa.estado
        empresa.estado = Empresa.Estado.ACTIVA
        empresa.save(update_fields=['estado'])
        _registrar_auditoria(
            request, empresa, 'Reactivó la empresa',
            modelo='tenants.Empresa', objeto_id=empresa.pk,
            valor_anterior={'estado': estado_anterior}, valor_nuevo={'estado': empresa.estado},
        )
        messages.success(request, f'La empresa "{empresa}" fue reactivada.')
    return redirect('platform_admin:empresa_detail', pk=empresa.pk)


@superadmin_required
@transaction.atomic
def empresa_cambiar_plan(request, pk):
    """Asigna o cambia el plan de una empresa. Cada cambio crea una fila
    nueva de `Suscripcion` (nunca edita la anterior), para conservar el
    historial completo de planes contratados.

    También sincroniza `Empresa.estado` (el badge "Prueba gratuita" /
    "Activa" / etc. que se ve junto al nombre en la ficha) con el estado
    elegido para la suscripción — antes quedaban desincronizados: se
    podía marcar la suscripción como "Activa" desde este formulario y la
    empresa seguía mostrando "Prueba gratuita" arriba, porque ese campo
    solo lo tocaban las acciones de Suspender/Reactivar."""
    empresa = get_object_or_404(Empresa.objects.select_for_update(), pk=pk)
    suscripcion_actual = _suscripcion_vigente(empresa)

    # Suscripcion.Estado -> Empresa.Estado. "Vencida" no tiene un estado
    # de empresa equivalente exacto: se refleja como "Suspendida" (el
    # tenant deja de poder operar), igual que si el Superadministrador
    # la hubiera suspendido manualmente.
    MAPA_ESTADO_SUSCRIPCION_A_EMPRESA = {
        Suscripcion.Estado.PRUEBA: Empresa.Estado.PRUEBA,
        Suscripcion.Estado.ACTIVA: Empresa.Estado.ACTIVA,
        Suscripcion.Estado.VENCIDA: Empresa.Estado.SUSPENDIDA,
        Suscripcion.Estado.CANCELADA: Empresa.Estado.CANCELADA,
    }

    if request.method == 'POST':
        form = CambiarPlanForm(request.POST)
        if form.is_valid():
            plan_elegido = form.cleaned_data['plan']

            if _modulos_resultantes_vacios(plan_elegido, empresa=empresa) and not form.cleaned_data.get('confirmar_sin_modulos'):
                messages.warning(
                    request,
                    f'El plan "{plan_elegido}" no tiene módulos configurados y la empresa tampoco '
                    'tiene ninguno activo hoy: si continúas así, quedará sin ningún módulo activo. '
                    'Marca la casilla de confirmación si de verdad quieres continuar, o elige un '
                    'plan con módulos.',
                )
                contexto = {
                    'empresa': empresa, 'form': form, 'suscripcion_actual': suscripcion_actual,
                    'seccion_activa': 'empresas', 'advertencia_sin_modulos': True,
                }
                return render(request, 'platform_admin/empresa_cambiar_plan.html', contexto)

            suscripcion = form.save(commit=False)
            suscripcion.empresa = empresa
            suscripcion.creada_por = request.user
            suscripcion.save()

            for modulo in suscripcion.plan.modulos.all():
                EmpresaModulo.objects.get_or_create(
                    empresa=empresa, modulo=modulo,
                    defaults={'activo': True, 'activado_por': request.user},
                )

            estado_empresa_anterior = empresa.estado
            estado_empresa_nuevo = MAPA_ESTADO_SUSCRIPCION_A_EMPRESA.get(suscripcion.estado)
            if estado_empresa_nuevo and estado_empresa_nuevo != empresa.estado:
                empresa.estado = estado_empresa_nuevo
                empresa.save(update_fields=['estado'])

            _registrar_auditoria(
                request, empresa, f'Asignó/cambió el plan a "{suscripcion.plan}"',
                modelo='tenants.Suscripcion', objeto_id=suscripcion.pk,
                valor_anterior={'plan': str(suscripcion_actual.plan)} if suscripcion_actual else None,
                valor_nuevo={'plan': str(suscripcion.plan), 'estado': suscripcion.estado},
            )
            if estado_empresa_nuevo and estado_empresa_nuevo != estado_empresa_anterior:
                _registrar_auditoria(
                    request, empresa,
                    f'Actualizó el estado de la empresa a "{empresa.get_estado_display()}" '
                    'según el estado de la nueva suscripción',
                    modelo='tenants.Empresa', objeto_id=empresa.pk,
                    valor_anterior={'estado': estado_empresa_anterior}, valor_nuevo={'estado': empresa.estado},
                )
            messages.success(request, 'Plan de la empresa actualizado correctamente.')
            return redirect('platform_admin:empresa_detail', pk=empresa.pk)
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        initial = {}
        if suscripcion_actual:
            initial = {'plan': suscripcion_actual.plan_id, 'estado': suscripcion_actual.estado}
        form = CambiarPlanForm(initial=initial)

    contexto = {
        'empresa': empresa,
        'form': form,
        'suscripcion_actual': suscripcion_actual,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_cambiar_plan.html', contexto)


@superadmin_required
@transaction.atomic
def empresa_modulos(request, pk):
    """Activa/desactiva módulos puntuales por empresa, independiente del
    plan contratado (ver `platform_admin.models.EmpresaModulo`)."""
    empresa = get_object_or_404(Empresa.objects.select_for_update(), pk=pk)
    # Instalaciones existentes pueden tener el catálogo incompleto.
    # Registrar la opción global no concede acceso a ninguna empresa.
    Modulo.objects.get_or_create(
        codigo='creditos',
        defaults={'nombre': 'Créditos', 'icono': 'bi-credit-card', 'orden': 6},
    )
    catalogo = list(Modulo.objects.filter(disponible=True).order_by('orden'))
    activos_ids = set(
        EmpresaModulo.objects.filter(empresa=empresa, activo=True).values_list('modulo_id', flat=True)
    )

    # Antes del catálogo mayorista la tarifa estaba disponible por defecto.
    if not empresa.modulos_activos.filter(modulo__codigo='mayorista').exists():
        activos_ids.update(m.pk for m in catalogo if m.codigo == 'mayorista')

    if request.method == 'POST':
        try:
            conservados = empresa.modulos_activos.filter(activo=True, modulo__disponible=False)
            seleccionados = {m.pk for m in seleccion(
                request.POST, catalogo, conservados.values_list('modulo__codigo', flat=True),
            )}
        except ValidationError as error:
            messages.error(request, error.messages[0])
            return redirect('platform_admin:empresa_modulos', pk=empresa.pk)
        cambios = []
        for modulo in catalogo:
            debe_activarse = modulo.id in seleccionados
            registro, creado = EmpresaModulo.objects.get_or_create(
                empresa=empresa, modulo=modulo,
                defaults={'activo': debe_activarse, 'activado_por': request.user},
            )
            if not creado and registro.activo != debe_activarse:
                registro.activo = debe_activarse
                registro.activado_por = request.user
                registro.save(update_fields=['activo', 'activado_por'])
                cambios.append(f'{modulo.nombre}: {"activado" if debe_activarse else "desactivado"}')
            elif creado and modulo.id in activos_ids and not debe_activarse:
                cambios.append(f'{modulo.nombre}: desactivado')
            elif creado and debe_activarse and modulo.id not in activos_ids:
                cambios.append(f'{modulo.nombre}: activado')

        if cambios:
            _registrar_auditoria(
                request, empresa, 'Actualizó módulos activos',
                modelo='platform_admin.EmpresaModulo', valor_nuevo={'cambios': cambios},
            )
        messages.success(request, 'Módulos de la empresa actualizados correctamente.')
        return redirect('platform_admin:empresa_detail', pk=empresa.pk)

    contexto = {
        'empresa': empresa,
        'grupos': grupos(catalogo),
        'activos_ids': activos_ids,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_modulos.html', contexto)


@superadmin_required
def empresa_suscripciones(request, pk):
    """Historial completo de suscripciones de una empresa (todas las
    filas de `Suscripcion`, no solo la vigente), de más reciente a más
    antigua."""
    empresa = get_object_or_404(Empresa, pk=pk)
    suscripciones = (
        empresa.suscripciones.select_related('plan', 'creada_por').order_by('-fecha_creacion')
    )
    contexto = {
        'empresa': empresa,
        'suscripciones': suscripciones,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_suscripciones.html', contexto)


@superadmin_required
def empresa_usuario_resetear_password(request, pk, user_id):
    """Restablece la contraseña de un usuario de la empresa: genera un
    código temporal de 6 dígitos (mismo generador que al crear la
    empresa), lo aplica y registra la acción en `RegistroAuditoria`. Solo
    admite usuarios que de verdad pertenecen a esta empresa — evita que
    alguien resetee, vía URL, la contraseña de un usuario de otra
    empresa o la del propio Superadministrador."""
    empresa = get_object_or_404(Empresa, pk=pk)
    usuario = get_object_or_404(CustomUser, pk=user_id, empresa=empresa)

    if request.method == 'POST':
        password_temporal = generar_password_temporal()
        usuario.set_password(password_temporal)
        # Mismo criterio que al crear la empresa: la próxima vez que
        # este usuario entre con el código de 6 dígitos, se le pide de
        # una vez su propia contraseña (ver
        # `accounts.middleware.PasswordObligatorioMiddleware`).
        usuario.debe_cambiar_password = True
        usuario.save(update_fields=['password', 'debe_cambiar_password'])

        # Cambio crítico de seguridad: invalida cualquier dispositivo
        # confiable que este usuario tuviera para el login por correo
        # + OTP (ver accounts/otp_login.py) — con la contraseña
        # reseteada por el Superadministrador, sus sesiones "sin OTP"
        # tampoco deberían seguir vigentes.
        from accounts import otp_login as _otp_login
        _otp_login.revocar_todos_los_dispositivos(request, usuario)

        _registrar_auditoria(
            request, empresa, f'Restableció la contraseña del usuario "{usuario.username}"',
            modelo='accounts.CustomUser', objeto_id=usuario.pk,
        )

        # Igual que al crear la empresa: se guarda en sesión para
        # mostrarse una sola vez, nunca en texto plano en ningún modelo.
        request.session['password_reseteada_credenciales'] = {
            'empresa_id': empresa.pk,
            'usuario_id': usuario.pk,
            'username': usuario.username,
            'password_temporal': password_temporal,
        }
        messages.success(request, f'Se restableció la contraseña de "{usuario.username}".')
        return redirect('platform_admin:empresa_usuario_password_reseteada', pk=empresa.pk, user_id=usuario.pk)

    return redirect('platform_admin:empresa_detail', pk=empresa.pk)


@superadmin_required
def empresa_usuario_password_reseteada(request, pk, user_id):
    """Pantalla de confirmación tras restablecer una contraseña: muestra
    la contraseña temporal **una sola vez** (se retira de la sesión al
    leerla), igual que `empresa_created`."""
    empresa = get_object_or_404(Empresa, pk=pk)
    usuario = get_object_or_404(CustomUser, pk=user_id, empresa=empresa)
    credenciales = request.session.pop('password_reseteada_credenciales', None)
    if credenciales and (credenciales.get('empresa_id') != empresa.pk or credenciales.get('usuario_id') != usuario.pk):
        credenciales = None
    contexto = {
        'empresa': empresa,
        'usuario': usuario,
        'credenciales': credenciales,
        'seccion_activa': 'empresas',
    }
    return render(request, 'platform_admin/empresa_usuario_password_reseteada.html', contexto)


@superadmin_required
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def empresa_limites(request, pk):
    empresa = get_object_or_404(Empresa.objects.select_for_update(), pk=pk)
    form = LimitesForm(empresa, request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        if form.has_changed():
            Empresa.objects.filter(pk=pk).update(**form.cleaned_data)
            _registrar_auditoria(
                request, empresa, 'Actualizó límites de empresa', modelo='tenants.Empresa',
                objeto_id=str(pk), valor_anterior=form.initial, valor_nuevo=form.cleaned_data,
            )
        messages.success(request, 'Límites guardados.')
        return redirect('platform_admin:empresa_detail', pk=pk)
    return render(request, 'platform_admin/limites.html', {
        'empresa': empresa, 'form': form, 'seccion_activa': 'empresas',
    })
