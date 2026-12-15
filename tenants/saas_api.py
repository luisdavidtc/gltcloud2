"""API de consulta de catálogo. Activación explícita por entorno y contrato."""

import hashlib
import os
import re
import secrets

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from platform_admin.models import RegistroAuditoria
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core.modulos import empresa_tiene_modulo
from inventory.models import ProductoEmpresa

from .models import ConsumoAPI, CredencialAPI, Empresa
from .saas_services import auditar, licencia_de
from .saas_views import empresa_autorizada


class CredencialForm(forms.Form):
    nombre = forms.CharField(max_length=80)
    vence = forms.DateTimeField(widget=forms.DateTimeInput(attrs={'type': 'datetime-local'}))
    permite_stock = forms.BooleanField(label='Puede consultar existencias', required=False)

    def clean_vence(self):
        fecha = self.cleaned_data['vence']
        if fecha <= timezone.now():
            raise forms.ValidationError('El vencimiento debe ser futuro.')
        return fecha


def habilitada():
    return os.environ.get('SAAS_API_HABILITADA') == '1'


def limite_contratado(empresa):
    licencia = licencia_de(empresa)
    if not licencia or licencia.solo_lectura or not empresa.esta_activa:
        return 0
    contrato = empresa.suscripciones.first()
    if not contrato or contrato.estado not in ('activa', 'prueba'):
        return 0
    if contrato.fecha_fin and contrato.fecha_fin <= timezone.now():
        return 0
    return contrato.condiciones_contratadas.get('max_api_por_dia', 0)


def huella(valor):
    return hashlib.sha256(valor.encode('ascii')).hexdigest()


def catalogo(empresa):
    return ProductoEmpresa.objects.filter(empresa=empresa, activo=True).select_related('producto').order_by('pk')


def datos_producto(fila, stock=False):
    datos = {'id': fila.pk, 'codigo': fila.producto.codigo, 'nombre': fila.producto.nombre,
             'precio_venta': str(fila.precio_venta)}
    if stock:
        datos['stock'] = str(fila.stock)
    return datos


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def panel_api(request):
    empresa = empresa_autorizada(request, 'saas.api')
    if request.modo_soporte:
        raise PermissionDenied
    form = CredencialForm(request.POST if request.method == 'POST' else None)
    clave = None
    limite = limite_contratado(empresa)
    if request.method == 'POST':
        if request.POST.get('empresa') != str(empresa.pk):
            raise PermissionDenied
        with transaction.atomic():
            Empresa.objects.select_for_update().get(pk=empresa.pk)
            credenciales = CredencialAPI.objects.filter(empresa=empresa)
            if request.POST.get('accion') == 'revocar':
                selector = request.POST.get('selector', '')
                credencial = get_object_or_404(credenciales, selector=selector)
                if credencial.revocada is None:
                    credencial.revocada = timezone.now()
                    credencial.save(update_fields=['revocada'])
                    auditar(request, credencial, 'Revocó credencial API')
                return redirect('tenants:saas_api')
            if request.POST.get('accion') != 'crear' or not habilitada() or not limite:
                raise PermissionDenied
            if form.is_valid():
                selector = secrets.token_hex(16)
                clave = f'{selector}.{secrets.token_urlsafe(32)}'
                credencial = credenciales.create(empresa=empresa, selector=selector, huella=huella(clave), **form.cleaned_data)
                auditar(request, credencial, 'Creó credencial API', nuevo={'permite_stock': credencial.permite_stock})
    hoy = timezone.now().date()
    consumo = ConsumoAPI.objects.filter(empresa=empresa, fecha=hoy).values_list('admitidas', flat=True).first()
    return render(request, 'company/saas_api.html', {
        'form': form, 'clave': clave, 'limite': limite, 'uso': consumo or 0,
        'disponible': habilitada() and bool(limite),
        'credenciales': CredencialAPI.objects.filter(empresa=empresa).defer('huella').order_by('-creada')[:100],
    })


@require_safe
@never_cache
def productos(request):
    if not habilitada():
        raise Http404
    esquema_auth, _, valor = request.headers.get('Authorization', '').partition(' ')
    if esquema_auth.lower() != 'bearer' or not re.fullmatch(r'[0-9a-f]{32}\.[A-Za-z0-9_-]{43}', valor, flags=re.ASCII):
        return JsonResponse({'error': 'Credencial inválida.'}, status=401)
    credencial = CredencialAPI.objects.filter(selector=valor[:32]).first()
    if not credencial or not secrets.compare_digest(credencial.huella, huella(valor)):
        return JsonResponse({'error': 'Credencial inválida.'}, status=401)
    try:
        cursor = forms.IntegerField(min_value=0, max_value=2**63 - 1).clean(request.GET.get('despues', '0'))
        cantidad = forms.IntegerField(min_value=1, max_value=100).clean(request.GET.get('cantidad', '25'))
    except forms.ValidationError:
        return JsonResponse({'error': 'Paginación inválida.'}, status=400)
    with transaction.atomic():
        empresa = Empresa.objects.select_for_update().get(pk=credencial.empresa_id)
        credencial.refresh_from_db()
        if credencial.revocada or credencial.vence <= timezone.now():
            return JsonResponse({'error': 'Credencial inválida.'}, status=401)
        limite = limite_contratado(empresa)
        if not limite or not empresa_tiene_modulo(empresa, 'inventario'):
            return JsonResponse({'error': 'Este recurso no está habilitado.'}, status=403)
        consumo, _ = ConsumoAPI.objects.get_or_create(empresa=empresa, fecha=timezone.now().date())
        if consumo.admitidas >= limite:
            return JsonResponse({'error': 'Alcanzaste el límite diario en UTC.'}, status=429)
        consumo.admitidas += 1
        consumo.save(update_fields=['admitidas'])
        credencial.ultimo_uso = timezone.now()
        credencial.save(update_fields=['ultimo_uso'])
        filas = list(catalogo(empresa).filter(pk__gt=cursor)[:cantidad + 1])
        siguiente = filas[cantidad - 1].pk if len(filas) > cantidad else None
        return JsonResponse({
            'resultados': [datos_producto(fila, credencial.permite_stock) for fila in filas[:cantidad]],
            'siguiente': siguiente,
        })


@login_required
@require_safe
@never_cache
def exportar_catalogo(request, formato='json'):
    import csv
    import json
    from tempfile import SpooledTemporaryFile

    from django.http import FileResponse
    from openpyxl import Workbook

    empresa = empresa_autorizada(request, 'saas.exportar')
    if formato not in ('json', 'csv', 'xlsx'):
        raise Http404
    if request.modo_soporte or not empresa_tiene_modulo(empresa, 'inventario'):
        raise PermissionDenied
    RegistroAuditoria.objects.create(empresa=empresa, usuario=request.user, modelo='inventory.ProductoEmpresa',
                                     accion='Solicitó exportar catálogo', valor_nuevo={'formato': formato})

    def registros():
        yield '['
        for i, fila in enumerate(catalogo(empresa).iterator(chunk_size=200)):
            if i:
                yield ','
            yield json.dumps(datos_producto(fila, True), ensure_ascii=False)
        yield ']'

    def filas_tabulares():
        yield ('Código', 'Nombre', 'Precio de venta', 'Stock')
        for fila in catalogo(empresa).iterator(chunk_size=200):
            valores = (fila.producto.codigo, fila.producto.nombre)
            textos = tuple("'" + valor if valor.lstrip().startswith(('=', '+', '-', '@')) else valor
                           for valor in valores)
            yield (*textos, fila.precio_venta, fila.stock)

    if formato == 'xlsx':
        libro = Workbook(write_only=True)
        hoja = libro.create_sheet('Catálogo')
        for fila in filas_tabulares():
            hoja.append(fila)
        archivo = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        try:
            libro.save(archivo)
            archivo.seek(0)
        except Exception:
            archivo.close()
            raise
        return FileResponse(archivo, as_attachment=True, filename='catalogo.xlsx')
    if formato == 'csv':
        class LineaCSV:
            def write(self, valor):
                return valor

        escritor = csv.writer(LineaCSV())
        respuesta = StreamingHttpResponse((escritor.writerow(fila) for fila in filas_tabulares()),
                                          content_type='text/csv; charset=utf-8')
    else:
        respuesta = StreamingHttpResponse(registros(), content_type='application/json')
    respuesta['Content-Disposition'] = f'attachment; filename="catalogo.{formato}"'
    return respuesta


@require_safe
def esquema(request):
    return JsonResponse({
        'openapi': '3.0.3',
        'info': {'title': 'GLT Cloud · Consulta de catálogo', 'version': '1.0.0'},
        'paths': {
            reverse('tenants:saas_api_productos'): {
                'get': {
                    'summary': 'Consulta productos de la empresa y stock si la credencial lo autoriza',
                    'security': [{'clave': []}],
                    'parameters': [
                        {'name': 'despues', 'in': 'query', 'schema': {'type': 'integer', 'minimum': 0}},
                        {'name': 'cantidad', 'in': 'query', 'schema': {'type': 'integer', 'minimum': 1, 'maximum': 100}},
                    ],
                    'responses': {
                        '200': {'description': 'Página de productos y cursor siguiente'},
                        '400': {'description': 'Parámetros inválidos'},
                        '401': {'description': 'Credencial inválida, revocada o vencida'},
                        '403': {'description': 'Recurso deshabilitado'},
                        '404': {'description': 'API deshabilitada en este entorno'},
                        '429': {'description': 'Límite diario en UTC alcanzado'},
                    },
                },
            },
        },
        'components': {'securitySchemes': {'clave': {'type': 'http', 'scheme': 'bearer'}}},
    })
