"""
Vistas de la app clients: CRUD de clientes.

Entrega 2 del plan multiempresa (ver /tenants/ROADMAP.md): cada vista
resuelve la empresa actual con `clients.tenant_utils.obtener_empresa_actual`,
filtra el listado por disponibilidad en esa empresa (`ClienteEmpresa`),
asigna esa empresa a los clientes que crea, y busca el objeto a
editar/eliminar **ya filtrado por empresa creadora** cuando corresponde.

Compartir catálogo: la matriz puede marcar alcance (propia / seleccionadas /
todas las del grupo) para que el mismo cliente se vea en las sucursales
elegidas, sin duplicar el maestro.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render

from accounts.decorators import puede_compartir_catalogo, role_required
from core.modulos import requiere_modulo
from tenants.models import Alcance, Empresa
from django.views.decorators.http import require_http_methods
from security.privilegios import tiene_permiso

from .forms import ClientForm
from .models import Client, ClienteEmpresa
from .tenant_utils import obtener_empresa_actual

# Roles que pueden modificar clientes (el técnico solo tiene consulta)
ROLES_EDITAR_CLIENTES = ('admin', 'vendedor')


def _empresas_disponibles_para_compartir(empresa):
    """Otras empresas del mismo grupo empresarial (matriz + sucursales),
    excluyendo la empresa activa. Usado en el selector de alcance."""
    grupo = empresa.grupo_empresarial
    return [e for e in grupo if e.pk != empresa.pk and e.esta_activa]


def _resolver_empresas_a_compartir(request, alcance, empresas_seleccionadas):
    """A qué empresas debe quedar disponible un cliente según el `alcance`.
    Validado en backend: si quien guarda no puede compartir catálogo,
    solo queda la empresa activa."""
    empresa_activa = request.empresa
    if not puede_compartir_catalogo(request):
        return [empresa_activa]

    if alcance == Alcance.TODAS:
        # Todas las del grupo (matriz + sucursales activas)
        return [e for e in empresa_activa.grupo_empresarial if e.esta_activa]
    if alcance == Alcance.SELECCIONADAS:
        seleccionadas = list(empresas_seleccionadas)
        if empresa_activa not in seleccionadas:
            seleccionadas.append(empresa_activa)
        return seleccionadas
    return [empresa_activa]


def _clientes_disponibles(empresa):
    """Clientes habilitados en `empresa` (propios o compartidos vía ClienteEmpresa)."""
    return Client.objects.filter(
        pk__in=ClienteEmpresa.objects.filter(empresa=empresa, activo=True).values('cliente_id'),
    )


@login_required
@requiere_modulo('clientes')
def client_list(request):
    """Lista de clientes disponibles en la empresa actual (propios + compartidos)."""
    empresa = obtener_empresa_actual(request)
    busqueda = request.GET.get('q', '').strip()
    clientes = _clientes_disponibles(empresa)
    if busqueda:
        clientes = clientes.filter(
            Q(nombre__icontains=busqueda)
            | Q(apellido__icontains=busqueda)
            | Q(documento__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
            | Q(email__icontains=busqueda)
        )
    pagina = Paginator(clientes.order_by('nombre', 'apellido'), 25).get_page(request.GET.get('page'))
    for c in pagina.object_list:
        c.es_propio = (c.empresa_id == empresa.pk)
    contexto = {
        'clientes': pagina,
        'busqueda': busqueda,
        'seccion_activa': 'clientes',
    }
    return render(request, 'clients/client_list.html', contexto)


@login_required
@role_required(*ROLES_EDITAR_CLIENTES)
def client_create(request):
    """Crear un nuevo cliente (queda asignado a la empresa actual) y, si
    aplica, compartirlo con las sucursales según el alcance elegido."""
    empresa = obtener_empresa_actual(request)
    empresas_disp = _empresas_disponibles_para_compartir(empresa)
    qs_emp = Empresa.objects.filter(pk__in=[e.pk for e in empresas_disp])
    if request.method == 'POST':
        form = ClientForm(request.POST, empresa=empresa, empresas_disponibles=qs_emp)
        if form.is_valid():
            cliente = form.save(commit=False)
            cliente.empresa = empresa
            if puede_compartir_catalogo(request):
                cliente.alcance = form.cleaned_data.get('alcance') or Alcance.PROPIO
            else:
                cliente.alcance = Alcance.PROPIO
            cliente.save()
            destinos = _resolver_empresas_a_compartir(
                request, cliente.alcance, form.cleaned_data.get('empresas_seleccionadas') or [],
            )
            cliente.compartir_con(destinos)
            messages.success(request, 'Cliente creado correctamente.')
            return redirect('clients:client_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ClientForm(empresa=empresa, empresas_disponibles=qs_emp)
    contexto = {
        'form': form,
        'titulo': 'Nuevo cliente',
        'seccion_activa': 'clientes',
        'puede_compartir_catalogo': puede_compartir_catalogo(request),
    }
    return render(request, 'clients/client_form.html', contexto)


@login_required
@role_required(*ROLES_EDITAR_CLIENTES)
def client_update(request, pk):
    """Editar un cliente propio (empresa creadora). Las sucursales que
    solo lo tienen por compartición no editan el maestro desde aquí."""
    empresa = obtener_empresa_actual(request)
    cliente = get_object_or_404(Client, pk=pk, empresa=empresa)
    empresas_disp = _empresas_disponibles_para_compartir(empresa)
    qs_emp = Empresa.objects.filter(pk__in=[e.pk for e in empresas_disp])
    if request.method == 'POST':
        form = ClientForm(
            request.POST, instance=cliente, empresa=empresa, empresas_disponibles=qs_emp,
        )
        if form.is_valid():
            cliente = form.save(commit=False)
            if puede_compartir_catalogo(request):
                cliente.alcance = form.cleaned_data.get('alcance') or Alcance.PROPIO
            cliente.save()
            destinos = _resolver_empresas_a_compartir(
                request, cliente.alcance, form.cleaned_data.get('empresas_seleccionadas') or [],
            )
            cliente.compartir_con(destinos)
            messages.success(request, 'Cliente actualizado correctamente.')
            return redirect('clients:client_list')
        messages.error(request, 'Corrige los errores del formulario.')
    else:
        form = ClientForm(instance=cliente, empresa=empresa, empresas_disponibles=qs_emp)
    contexto = {
        'form': form,
        'titulo': f'Editar cliente: {cliente.nombre_completo}',
        'seccion_activa': 'clientes',
        'puede_compartir_catalogo': puede_compartir_catalogo(request),
    }
    return render(request, 'clients/client_form.html', contexto)


@login_required
@requiere_modulo('clientes')
def client_modal_list(request):
    """Lista/búsqueda en vivo de clientes para el modal del POS (JSON)."""
    empresa = obtener_empresa_actual(request)
    busqueda = request.GET.get('q', '').strip()
    clientes = _clientes_disponibles(empresa)
    if busqueda:
        clientes = clientes.filter(
            Q(nombre__icontains=busqueda)
            | Q(apellido__icontains=busqueda)
            | Q(documento__icontains=busqueda)
            | Q(telefono__icontains=busqueda)
            | Q(celular__icontains=busqueda)
        )
    clientes = clientes.order_by('nombre', 'apellido')[:30]
    data = [
        {
            'id': c.id,
            'documento': c.documento,
            'nombre': c.nombre_completo,
            'tipo_persona': c.get_tipo_persona_display(),
            'telefono': c.celular or c.telefono,
            'ciudad': c.ciudad,
            'cupo_disponible': str(c.cupo_disponible_en(empresa)),
            'limite_credito': str(c.para_empresa(empresa).limite_credito),
        }
        for c in clientes
    ]
    return JsonResponse({'resultados': data})


@login_required
@role_required(*ROLES_EDITAR_CLIENTES)
def client_create_ajax(request):
    """Crear un cliente por AJAX desde el modal rápido del POS (JSON)."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido.'}, status=405)

    empresa = obtener_empresa_actual(request)
    form = ClientForm(request.POST, empresa=empresa)
    if form.is_valid():
        cliente = form.save(commit=False)
        cliente.empresa = empresa
        cliente.alcance = Alcance.PROPIO
        cliente.save()
        cliente.compartir_con([empresa])
        return JsonResponse({
            'ok': True,
            'cliente': {
                'id': cliente.id,
                'documento': cliente.documento,
                'nombre': cliente.nombre_completo,
                'telefono': cliente.celular or cliente.telefono,
                'cupo_disponible': str(cliente.cupo_disponible_en(empresa)),
                'limite_credito': str(cliente.para_empresa(empresa).limite_credito),
            },
        })

    errores = {campo: [str(e) for e in errores] for campo, errores in form.errors.items()}
    return JsonResponse({'ok': False, 'errores': errores}, status=400)


@login_required
@role_required(*ROLES_EDITAR_CLIENTES)
def client_delete(request, pk):
    """Eliminar un cliente (solo si pertenece a la empresa actual como creadora)."""
    empresa = obtener_empresa_actual(request)
    cliente = get_object_or_404(Client, pk=pk, empresa=empresa)
    if request.method == 'POST':
        cliente.delete()
        messages.success(request, 'Cliente eliminado correctamente.')
        return redirect('clients:client_list')
    contexto = {'cliente': cliente, 'seccion_activa': 'clientes'}
    return render(request, 'clients/client_confirm_delete.html', contexto)


@login_required
@role_required(*ROLES_EDITAR_CLIENTES)
@require_http_methods(['GET', 'POST'])
def client_update_ajax(request, pk):
    """Edita los datos de contacto sin cambiar disponibilidad ni cartera."""
    if not tiene_permiso(request, 'clientes.editar'):
        raise PermissionDenied
    empresa = obtener_empresa_actual(request)
    cliente = get_object_or_404(
        Client, pk=pk, empresa=empresa, disponibilidad__empresa=empresa,
        disponibilidad__activo=True,
    )
    if cliente.documento == 'CF-000000':
        raise PermissionDenied
    campos = (
        'tipo_persona', 'tipo_identificacion', 'documento', 'digito_verificacion',
        'nombre', 'apellido', 'email', 'telefono', 'celular', 'ciudad',
        'direccion', 'observaciones',
    )
    if request.method == 'GET':
        return JsonResponse({'campos': {campo: getattr(cliente, campo) for campo in campos}})

    form = ClientForm(request.POST, instance=cliente, empresa=empresa)
    for campo in list(form.fields):
        if campo not in campos:
            form.fields.pop(campo)
    if not form.is_valid():
        return JsonResponse({'ok': False, 'errores': dict(form.errors)}, status=400)

    cliente = form.save(commit=False)
    cliente.save(update_fields=campos)
    from ingresos_egresos.services import saldo_favor
    return JsonResponse({'ok': True, 'cliente': {
        'id': cliente.pk, 'nombre': cliente.nombre_completo, 'documento': cliente.documento,
        'telefono': cliente.celular or cliente.telefono,
        'cupo_disponible': str(cliente.cupo_disponible_en(empresa)),
        'limite_credito': str(cliente.para_empresa(empresa).limite_credito),
        'saldo_favor': str(saldo_favor(empresa, cliente)),
    }})
