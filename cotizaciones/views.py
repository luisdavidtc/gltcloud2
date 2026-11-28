from datetime import timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from accounts.decorators import role_required
from core.modulos import requiere_modulo, empresa_tiene_modulo
from core.permissions import permission_required_ui
from inventory.models import ProductoEmpresa, TipoIVA
from .access import exigir
from .forms import CotizacionForm, DetalleFormSet
from .models import Cotizacion, EnvioCotizacion
from .services import documento, guardar, validar_convertible, cambiar_estado
from .pdf import generar_pdf
from .correo import intentar_envio, enviar_cotizacion

def protegida(accion):
    def decorar(view):
        return login_required(role_required('admin','vendedor')(requiere_modulo('cotizaciones')(
            permission_required_ui('cotizaciones.' + accion)(view))))
    return decorar

@protegida('view_cotizacion')
def listado(request):
    empresa = exigir(request, 'view_cotizacion')
    qs = Cotizacion.objects.filter(empresa=empresa).select_related('cliente')
    q = request.GET.get('q', '').strip()[:100]
    estado = request.GET.get('estado', '')
    if estado in Cotizacion.Estado.values: qs = qs.filter(estado=estado)
    if q:
        filtro = Q(cliente__nombre__icontains=q) | Q(cliente__apellido__icontains=q) | Q(cliente__documento__icontains=q)
        numero = q.upper().removeprefix('COT-')
        if numero.isdigit() and len(numero) <= 12: filtro |= Q(numero=int(numero))
        qs = qs.filter(filtro)
    return render(request, 'cotizaciones/listado.html', {'pagina':Paginator(qs,20).get_page(request.GET.get('page')),
                'estados':Cotizacion.Estado.choices, 'q':q, 'estado':estado, 'seccion_activa':'cotizaciones'})

def formulario(request, pk=None):
    empresa = exigir(request, 'change_cotizacion' if pk else 'add_cotizacion')
    cot = documento(request, pk) if pk else Cotizacion(empresa=empresa, vendedor=request.user,
        fecha_validez=timezone.localdate() + timedelta(days=15))
    if pk and cot.estado != Cotizacion.Estado.PENDIENTE:
        messages.error(request, 'Solo se pueden editar cotizaciones pendientes.')
        return redirect('cotizaciones:detalle', pk=pk)
    data = request.POST if request.method == 'POST' else None
    form = CotizacionForm(data, instance=cot, empresa=empresa)
    detalles = DetalleFormSet(data, instance=cot, prefix='lineas', form_kwargs={'empresa':empresa})
    if request.method == 'POST' and form.is_valid() and detalles.is_valid():
        try:
            guardada = guardar(request, form, detalles, pk)
            if pk is None:
                resultado = intentar_envio(request, guardada)
                if resultado['correo_enviado']:
                    messages.success(request, 'Cotización guardada y enviada con éxito al correo del cliente ' + resultado['correo_destinatario'])
                else:
                    messages.warning(request, 'Cotización guardada. ' + resultado['correo_error'])
            return redirect('cotizaciones:detalle', pk=guardada.pk)
        except ValidationError as exc:
            form.add_error(None, exc)
    return render(request, 'cotizaciones/formulario.html', {'form':form, 'detalles':detalles,
        'cot':cot, 'seccion_activa':'cotizaciones'})

@protegida('add_cotizacion')
def crear(request): return formulario(request)
@protegida('change_cotizacion')
def editar(request, pk): return formulario(request, pk)
@protegida('view_cotizacion')
def detalle(request, pk):
    cot = documento(request, pk)
    return render(request, 'cotizaciones/detalle.html', {'cot':cot, 'seccion_activa':'cotizaciones'})

@protegida('aprobar_cotizacion')
@require_POST
def estado(request, pk):
    try: cambiar_estado(request, pk, request.POST.get('estado'))
    except ValidationError as exc: messages.error(request, '; '.join(exc.messages))
    return redirect('cotizaciones:detalle', pk=pk)

@protegida('convertir_cotizacion')
@require_POST
def convertir(request, pk):
    empresa = exigir(request, 'convertir_cotizacion')
    cot = documento(request, pk)
    if not empresa_tiene_modulo(empresa, 'ventas'):
        messages.error(request, 'Ventas debe estar activo para convertir la cotización.')
        return redirect('cotizaciones:detalle', pk=pk)
    try: validar_convertible(cot)
    except ValidationError as exc:
        messages.error(request, '; '.join(exc.messages))
        return redirect('cotizaciones:detalle', pk=pk)
    # No crea ventas ni descuenta stock: se confirma al cobrar en el POS.
    return redirect(reverse('sales:sale_create') + f'?cotizacion={cot.pk}')

@protegida('view_cotizacion')
def productos(request):
    empresa = exigir(request, 'view_cotizacion')
    q = request.GET.get('q','').strip()[:100]
    qs = ProductoEmpresa.objects.filter(empresa=empresa, activo=True).select_related('producto')
    if q: qs = qs.filter(Q(producto__nombre__icontains=q)|Q(producto__codigo__icontains=q))
    data = []
    for pe in qs.order_by('producto__nombre')[:25]:
        p = pe.producto
        data.append({'id':p.pk, 'nombre':p.nombre, 'precio':str(pe.precio_venta),
            'iva':str(p.impuesto_venta_porcentaje if p.tipo_iva_venta == TipoIVA.GRAVADO else 0)})
    return JsonResponse({'resultados':data})

@protegida('view_cotizacion')
def pdf(request, pk):
    cot = documento(request, pk)
    respuesta = HttpResponse(generar_pdf(cot), content_type='application/pdf')
    modo = 'inline' if request.GET.get('imprimir') == '1' else 'attachment'
    respuesta['Content-Disposition'] = f'{modo}; filename="{cot.codigo}.pdf"'
    return respuesta

@protegida('enviar_cotizacion')
@require_POST
def enviar(request, pk):
    cot = documento(request, pk)
    resultado = enviar_cotizacion(request, cot)
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse(resultado, status=200 if resultado['correo_enviado'] else 502)
    if resultado['correo_enviado']:
        messages.success(request, 'Cotización enviada al correo ' + resultado['correo_destinatario'])
    else:
        messages.warning(request, resultado['correo_error'])
    return redirect('cotizaciones:detalle', pk=pk)
