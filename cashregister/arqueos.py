from decimal import Decimal

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.pin_pos import es_dueno_pos
from company.models import PaymentMethod
from company.utils import obtener_configuracion_empresa
from core.modulos import requiere_modulo
from security.privilegios import tiene_permiso

from .daily import expirar_sesiones, hora_cierre, validar_sesion_actual
from .forms import ArqueoForm, CashSessionOpenForm
from .models import ArqueoParcial, CajaConfigurada, CashMovement, CashSession
from .services import calcular_resumen_movimientos, calcular_ventas_por_metodo
from .tenant_utils import obtener_empresa_actual

ROLES_OPERACION = ('admin', 'vendedor', 'cajero')


def cajas_disponibles(empresa, usuario):
    ocupadas = CashSession.objects.filter(estado=CashSession.Estado.ABIERTA).values('caja_id')
    return CajaConfigurada.objects.filter(empresa=empresa, activa=True).filter(
        Q(responsable=usuario) | Q(operadores=usuario),
    ).exclude(pk__in=ocupadas.exclude(caja_id=None)).distinct()


def administrador(request, empresa):
    return request.user.is_superuser or request.user.rol_en(empresa) == 'admin'


def sesiones_visibles(request, empresa):
    sesiones = CashSession.objects.filter(empresa=empresa)
    return sesiones if administrador(request, empresa) else sesiones.filter(usuario=request.user)


class ConfiguracionCajaForm(forms.ModelForm):
    class Meta:
        model = CajaConfigurada
        fields = ('nombre', 'responsable', 'operadores', 'metodos', 'activa',
                  'efectivo_inicial', 'limite_efectivo', 'exigir_base', 'exigir_denominaciones',
                  'apertura_desde', 'cierre_a_las')
        widgets = {'metodos': forms.CheckboxSelectMultiple}
        help_texts = {'metodos': 'Marca todos los métodos que esta caja puede recibir.'}

    def __init__(self, *args, empresa, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.empresa = empresa
        usuarios = get_user_model().objects.filter(is_active=True, is_superuser=False).filter(
            Q(empresa=empresa)
            | Q(accesos_empresa__empresa=empresa, accesos_empresa__activo=True)
            | Q(empresa_id=empresa.empresa_principal_id, role='admin'),
        ).distinct()
        ids = [usuario.pk for usuario in usuarios if
               usuario.rol_en(empresa) in ROLES_OPERACION
               and usuario.empresas_accesibles.filter(pk=empresa.pk).exists()]
        autorizados = usuarios.filter(pk__in=ids)
        self.fields['responsable'].queryset = autorizados
        self.fields['operadores'].queryset = autorizados
        self.fields['metodos'].queryset = PaymentMethod.objects.filter(company__empresa=empresa, activo=True)

    def clean(self):
        datos = super().clean()
        nombre = datos.get('nombre')
        duplicadas = CajaConfigurada.objects.filter(empresa=self.instance.empresa, nombre__iexact=nombre)
        if nombre and duplicadas.exclude(pk=self.instance.pk).exists():
            self.add_error('nombre', 'Ya existe una caja con este nombre en la sucursal.')
        base, limite = datos.get('efectivo_inicial'), datos.get('limite_efectivo')
        if limite is not None and base is not None and base > limite:
            self.add_error('limite_efectivo', 'El límite debe ser igual o superior al efectivo inicial.')
        apertura, cierre = datos.get('apertura_desde'), datos.get('cierre_a_las')
        if cierre and cierre > hora_cierre():
            self.add_error('cierre_a_las', 'El cierre debe quedar dentro del horario general de caja.')
        if apertura and apertura >= (cierre or hora_cierre()):
            self.add_error('apertura_desde', 'La apertura debe ser anterior al cierre.')
        return datos


@login_required
@requiere_modulo('caja')
@require_http_methods(['GET', 'POST'])
def configuracion(request, pk=None):
    empresa = obtener_empresa_actual(request)
    if not administrador(request, empresa):
        raise PermissionDenied
    cajas = CajaConfigurada.objects.filter(empresa=empresa)
    caja = get_object_or_404(cajas, pk=pk) if pk is not None else None
    form = ConfiguracionCajaForm(request.POST if request.method == 'POST' else None, instance=caja, empresa=empresa)
    if request.method == 'POST' and form.is_valid():
        expirar_sesiones(empresa)
        try:
            with transaction.atomic():
                if caja:
                    caja_vigente = CajaConfigurada.objects.select_for_update().get(pk=caja.pk)
                    caja.requiere_pin_eliminacion = caja_vigente.requiere_pin_eliminacion
                    caja.pin_eliminacion_intentos = caja_vigente.pin_eliminacion_intentos
                    caja.pin_eliminacion_bloqueado_hasta = caja_vigente.pin_eliminacion_bloqueado_hasta
                    if CashSession.objects.filter(caja=caja, estado=CashSession.Estado.ABIERTA).exists():
                        raise ValueError('Cierra la sesión de esta caja antes de cambiar su configuración.')
                form.save()
        except (IntegrityError, ValueError) as error:
            form.add_error(None, str(error) if isinstance(error, ValueError) else 'Ya existe una caja con ese nombre.')
        else:
            messages.success(request, 'Configuración de caja guardada.')
            return redirect('cashregister:configuracion')
    return render(request, 'cashregister/configuracion.html', {
        'cajas': cajas.select_related('responsable').prefetch_related('metodos'), 'empresa_caja': empresa, 'form': form,
        'caja_editada': caja, 'seccion_activa': 'configuracion_empresa',
        'puede_configurar_pin': es_dueno_pos(request),
    })


@login_required
@requiere_modulo('caja')
@require_POST
def configuracion_pin(request, pk):
    if not es_dueno_pos(request):
        raise PermissionDenied
    with transaction.atomic():
        caja = get_object_or_404(
            CajaConfigurada.objects.select_for_update(), empresa=obtener_empresa_actual(request), pk=pk,
        )
        caja.requiere_pin_eliminacion = request.POST.get('requiere_pin') == '1'
        caja.save(update_fields=['requiere_pin_eliminacion'])
    messages.success(request, 'Protección del carrito actualizada.')
    return redirect('cashregister:configuracion')


@login_required
@requiere_modulo('caja')
@require_http_methods(['GET', 'POST'])
def arqueos(request):
    empresa = obtener_empresa_actual(request)
    if request.user.rol_en(empresa) not in ROLES_OPERACION and not administrador(request, empresa):
        raise PermissionDenied
    puede_abrir = tiene_permiso(request, 'caja.abrir')
    if request.method == 'POST' and not puede_abrir:
        raise PermissionDenied
    expirar_sesiones(empresa)
    sesiones = sesiones_visibles(request, empresa).select_related('usuario', 'caja')
    cajas = cajas_disponibles(empresa, request.user)
    propia = sesiones.filter(usuario=request.user, estado=CashSession.Estado.ABIERTA).first()
    form = CashSessionOpenForm(request.POST if request.method == 'POST' else None)
    form.fields['caja'] = forms.ModelChoiceField(queryset=cajas, label='Caja', required=True)
    form.order_fields(['caja'])
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                caja = CajaConfigurada.objects.select_for_update().get(pk=form.cleaned_data['caja'].pk)
                sesion = form.save(commit=False)
                sesion.empresa, sesion.usuario, sesion.caja = empresa, request.user, caja
                sesion.save()
        except (IntegrityError, ValueError) as error:
            form.add_error(None, str(error) if isinstance(error, ValueError) else 'La caja o el usuario ya tienen una sesión abierta.')
        else:
            return redirect('cashregister:session_detail', pk=sesion.pk)
    return render(request, 'cashregister/arqueos.html', {
        'pagina': Paginator(sesiones.annotate(
            ingresos=Sum('movimientos__valor', filter=Q(movimientos__tipo__in=CashMovement.TIPOS_QUE_SUMAN), default=0),
            egresos=Sum('movimientos__valor', filter=Q(movimientos__tipo__in=CashMovement.TIPOS_QUE_RESTAN), default=0),
        ).order_by('-fecha_apertura', '-pk'), 30).get_page(request.GET.get('pagina')),
        'propia': propia, 'form': form, 'hay_cajas': cajas.exists(),
        'puede_abrir': puede_abrir, 'puede_configurar': administrador(request, empresa), 'seccion_activa': 'caja',
    })


class ArqueoParcialForm(ArqueoForm):
    observaciones = forms.CharField(required=False, max_length=2000, widget=forms.Textarea)


GRUPOS_PAGO_POS = {
    'efectivo': 'efectivo',
    'bancolombia': 'transferencias',
    'banco-bancolombia': 'transferencias',
    'addi': 'transferencias',
    'datafono': 'transferencias',
}


def grupo_pago_pos(metodo):
    return grupo_pago_por_codigo_nombre(metodo.codigo, metodo.nombre)


def grupo_pago_por_codigo_nombre(codigo, nombre):
    return GRUPOS_PAGO_POS.get(codigo) or GRUPOS_PAGO_POS.get(slugify(nombre))


class ArqueoPOSForm(ArqueoParcialForm):
    def __init__(self, *args, metodos, **kwargs):
        super().__init__(*args, **kwargs)
        self.metodos = metodos
        for metodo in metodos:
            self.fields[f'recibido_{metodo.pk}'] = forms.DecimalField(
                label=metodo.nombre, min_value=0, max_digits=14, decimal_places=2, initial=0,
                widget=forms.NumberInput(attrs={'class': 'form-control form-control-sm', 'inputmode': 'decimal'}),
            )

    def clean(self):
        data = super().clean()
        recibidos = {nombre for nombre in self.data if nombre.startswith('recibido_')}
        if recibidos - self.fields.keys():
            raise forms.ValidationError('Los medios habilitados cambiaron. Revisa los importes e inténtalo nuevamente.')
        return data

    def filas(self, totales):
        return [
            (metodo, self[f'recibido_{metodo.pk}'], totales.get(metodo.pk, Decimal('0.00')))
            for metodo in self.metodos
        ]


def guardar_arqueo_parcial(sesion, usuario, form, resumen, pagos=()):
    return ArqueoParcial.objects.create(
        sesion=sesion, usuario=usuario, cantidades=form.cantidades, contado=form.total,
        inicial=resumen['saldo_inicial'], ingresos=resumen['total_ingresos'],
        egresos=resumen['total_egresos'], esperado=resumen['saldo_actual'],
        observaciones=form.cleaned_data['observaciones'], pagos_registrados=list(pagos),
    )


@login_required
@requiere_modulo('caja')
@require_http_methods(['GET', 'POST'])
def arqueo_pos(request, pk):
    empresa = obtener_empresa_actual(request)
    if not tiene_permiso(request, 'caja.movimientos'):
        raise PermissionDenied
    expirar_sesiones(empresa, request.user)
    sesion = get_object_or_404(CashSession, pk=pk, empresa=empresa, usuario=request.user, caja__isnull=False)
    registro = None
    try:
        with transaction.atomic():
            sesion = validar_sesion_actual(sesion, request.user, empresa, roles=ROLES_OPERACION)
            metodos = [
                metodo for metodo in sesion.filtrar_metodos(PaymentMethod.activos_de(empresa))
                if grupo_pago_pos(metodo) == 'transferencias'
            ]
            form = ArqueoPOSForm(request.POST if request.method == 'POST' else None, metodos=metodos)
            resumen, _ = calcular_resumen_movimientos(sesion)
            ventas, _ = calcular_ventas_por_metodo(sesion)
            totales = {fila['metodo_pago']: fila['total'] for fila in ventas}
            filas = form.filas(totales)
            if request.method == 'POST' and form.is_valid():
                pagos = []
                for metodo, campo, esperado in filas:
                    recibido = form.cleaned_data[campo.name]
                    pagos.append({
                        'metodo_id': metodo.pk, 'nombre': metodo.nombre,
                        'esperado': f'{esperado:.2f}', 'recibido': f'{recibido:.2f}',
                        'diferencia': f'{recibido - esperado:.2f}',
                    })
                registro = guardar_arqueo_parcial(sesion, request.user, form, resumen, pagos)
    except ValueError as error:
        return JsonResponse({'error': str(error)}, status=409)
    if registro:
        return JsonResponse({'ok': True})
    return render(request, 'cashregister/_arqueo_pos_form.html', {
        'sesion': sesion, 'form': form, 'filas': filas, 'esperado': resumen['saldo_actual'],
        'convenios': [fila for fila in ventas if fila.get('es_convenio')],
    }, status=422 if request.method == 'POST' else 200)


@login_required
@requiere_modulo('caja')
@require_http_methods(['GET', 'POST'])
def parcial(request, pk):
    empresa = obtener_empresa_actual(request)
    expirar_sesiones(empresa)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    puede_registrar = tiene_permiso(request, 'caja.movimientos')
    if request.method == 'POST' and not puede_registrar:
        raise PermissionDenied
    form = ArqueoParcialForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        try:
            with transaction.atomic():
                sesion = validar_sesion_actual(sesion, request.user, empresa, roles=ROLES_OPERACION, permitir_admin=True)
                resumen, _ = calcular_resumen_movimientos(sesion)
                guardar_arqueo_parcial(sesion, request.user, form, resumen)
        except ValueError as error:
            form.add_error(None, str(error))
        else:
            messages.success(request, 'Arqueo parcial guardado.')
            return redirect('cashregister:parcial', pk=pk)
    return render(request, 'cashregister/parcial.html', {
        'sesion': sesion, 'form': form, 'arqueos': sesion.arqueos_parciales.select_related('usuario'),
        'puede_registrar': puede_registrar, 'seccion_activa': 'caja',
    })


@login_required
@requiere_modulo('caja')
@require_GET
def parcial_ticket(request, pk, arqueo_pk):
    empresa = obtener_empresa_actual(request)
    sesion = get_object_or_404(sesiones_visibles(request, empresa), pk=pk)
    registro = get_object_or_404(sesion.arqueos_parciales.select_related('usuario'), pk=arqueo_pk)
    return render(request, 'cashregister/parcial_ticket.html', {
        'sesion': sesion, 'arqueo': registro, 'empresa_caja': empresa,
        'impresion': obtener_configuracion_empresa(empresa)['impresion'],
    })
