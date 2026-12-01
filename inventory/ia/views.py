import json
import os
from difflib import get_close_matches
from functools import wraps
from io import BytesIO
from pathlib import PurePath
from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from accounts.decorators import puede_compartir_catalogo
from core.modulos import empresa_tiene_modulo
from security.privilegios import tiene_permiso
from tenants.models import Empresa

from ..forms import ProductForm
from ..models import Category
from ..views import _contexto_variantes, product_create
from .almacenamiento import ErrorAlmacenamientoIA
from .fotos import MAX_BLOQUE, MAX_BYTES, MAX_FOTOS, MEDIDAS, abrir_foto, foto_para_proveedor, normalizar_generada
from .models import BorradorProductoIA, FotoProductoIA, UsoProductoIA
from .proveedor import ESTILOS, ErrorIA, proveedor_de

FORMATOS = {'cuadrada': 'Cuadrada · 1080 × 1080', 'vertical': 'Vertical · 1080 × 1350'}
NOMBRES_ESTILO = {'blanco': 'Blanco de catálogo', 'degradado': 'Degradado', 'lifestyle': 'Ambiente lifestyle'}


class RevisionForm(forms.Form):
    titulo = forms.CharField(label='Título comercial', max_length=150, widget=forms.TextInput(attrs={'class': 'form-control'}))
    descripcion_corta = forms.CharField(label='Descripción corta', max_length=260, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}))
    descripcion_larga = forms.CharField(label='Descripción larga', max_length=2500, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 5}))
    categoria = forms.ModelChoiceField(queryset=Category.objects.none(), required=False, widget=forms.Select(attrs={'class': 'form-select'}))
    formato = forms.ChoiceField(label='Foto principal del producto', widget=forms.Select(attrs={'class': 'form-select'}))

    def __init__(self, *args, empresa, formatos, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['categoria'].queryset = Category.objects.filter(empresa=empresa)
        self.fields['formato'].choices = [(clave, FORMATOS[clave]) for clave in formatos]


def acceso_ia(vista):
    @login_required
    @never_cache
    @wraps(vista)
    def protegida(request, *args, **kwargs):
        empresa = getattr(request, 'empresa', None)
        if not empresa or not tiene_permiso(request, 'inventario.crear') or not empresa_tiene_modulo(empresa, 'inventario'):
            raise PermissionDenied
        return vista(request, *args, **kwargs)
    return protegida


def _borrador(request, pk, *, bloquear=False):
    consulta = BorradorProductoIA.objects.filter(empresa=request.empresa, usuario=request.user)
    if bloquear:
        consulta = consulta.select_for_update()
    return get_object_or_404(consulta, pk=pk)


def _cuota(empresa):
    try:
        general = max(0, int(os.getenv('PRODUCTO_IA_CUOTA_MENSUAL', '30')))
    except ValueError:
        general = 30
    try:
        excepciones = json.loads(os.getenv('PRODUCTO_IA_CUOTAS_EMPRESA', '{}'))
    except ValueError:
        return general
    valor = excepciones.get(str(empresa.pk)) if isinstance(excepciones, dict) else None
    return valor if type(valor) is int and valor >= 0 else general


def _usos_del_mes(empresa):
    ahora = timezone.localtime(timezone.now())
    inicio = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return UsoProductoIA.objects.filter(empresa=empresa, fecha__gte=inicio)


def _reservar(request, tipo):
    with transaction.atomic():
        # El bloqueo serializa las reservas incluso cuando todavía no hay consumos.
        Empresa.objects.select_for_update().get(pk=request.empresa.pk)
        usos = _usos_del_mes(request.empresa).count()
        if usos >= _cuota(request.empresa):
            raise ErrorIA('La empresa alcanzó su cuota mensual de operaciones de IA.')
        return UsoProductoIA.objects.create(empresa=request.empresa, usuario=request.user, tipo=tipo)


@acceso_ia
@require_http_methods(['GET'])
def uso(request):
    por_tipo = {
        fila['tipo']: fila['total']
        for fila in _usos_del_mes(request.empresa).values('tipo').annotate(total=Count('pk'))
    }
    consumidas = sum(por_tipo.values())
    limite = _cuota(request.empresa)
    return render(request, 'inventory/ia_uso.html', {
        'consumidas': consumidas,
        'limite': limite,
        'disponibles': max(0, limite - consumidas),
        'analisis': por_tipo.get('analisis', 0),
        'imagenes': por_tipo.get('imagen', 0),
        'periodo': timezone.localtime(timezone.now()),
        'seccion_activa': 'inventario',
    })


@acceso_ia
@require_http_methods(['GET', 'POST'])
def inicio(request):
    try:
        proveedor_de(request.empresa)
        aviso = ''
    except ErrorIA as error:
        aviso = str(error)
    if request.method == 'POST':
        if aviso:
            return JsonResponse({'error': aviso}, status=400)
        contexto = request.POST.get('contexto', '').strip()
        if len(contexto) > 600:
            return JsonResponse({'error': 'El contexto admite hasta 600 caracteres.'}, status=400)
        borrador = BorradorProductoIA.objects.create(empresa=request.empresa, usuario=request.user, contexto=contexto)
        return JsonResponse({
            'subir': reverse('inventory:ia_subir', args=[borrador.pk]),
            'revision': reverse('inventory:ia_revision', args=[borrador.pk]),
        }, status=201)
    borradores = BorradorProductoIA.objects.filter(empresa=request.empresa, usuario=request.user).order_by('-fecha')
    return render(request, 'inventory/ia_inicio.html', {
        'aviso': aviso, 'borradores': Paginator(borradores, 10).get_page(request.GET.get('pagina')), 'seccion_activa': 'inventario',
    })


@acceso_ia
@require_POST
@transaction.atomic
def subir(request, pk):
    borrador = _borrador(request, pk, bloquear=True)
    archivo = request.FILES.get('bloque')
    try:
        indice = int(request.POST.get('indice', ''))
        offset = int(request.POST.get('offset', ''))
        total = int(request.POST.get('total', ''))
    except ValueError:
        return JsonResponse({'error': 'Datos de subida inválidos.'}, status=400)
    if (
        borrador.titulo or borrador.guardado or not archivo or not 0 < archivo.size <= MAX_BLOQUE
        or not 0 <= indice < MAX_FOTOS or not 0 <= offset < total <= MAX_BYTES or offset + archivo.size > total
    ):
        return JsonResponse({'error': 'Se admiten hasta 5 fotos de 8 MB cada una.'}, status=400)

    clave = f'original-{indice}'
    foto = borrador.fotos.filter(clave=clave).first()
    if foto is None:
        foto = FotoProductoIA(borrador=borrador, clave=clave, tamano=total)
    if foto.lista or foto.tamano != total or len(foto.datos) != offset:
        return JsonResponse({'error': 'La subida quedó incompleta. Vuelve a seleccionar las fotos.'}, status=409)
    datos = bytes(foto.datos) + archivo.read()
    if len(datos) == total:
        try:
            _, foto.mime = abrir_foto(datos)
        except ValueError as error:
            if foto.pk:
                foto.delete()
            return JsonResponse({'error': str(error)}, status=400)
        foto.lista = True
    foto.datos = datos
    foto.save()
    return JsonResponse({'lista': foto.lista})


def _analizar(request, borrador):
    proveedor = proveedor_de(request.empresa)
    fotos = borrador.fotos.filter(clave__startswith='original-').order_by('clave')
    if not fotos.exists() or fotos.filter(lista=False).exists():
        raise ErrorIA('Completa la subida de al menos una foto antes de analizar.')
    categorias = {slugify(nombre): pk for pk, nombre in Category.objects.filter(
        empresa=request.empresa,
    ).values_list('pk', 'nombre')}
    uso = _reservar(request, 'analisis')
    try:
        datos = proveedor.analizar_producto(
            [foto_para_proveedor(foto.datos) for foto in fotos.iterator()], borrador.contexto,
        )
        textos = {campo: datos[campo].strip()[:limite] for campo, limite in (
            ('titulo', 150), ('descripcion_corta', 260), ('descripcion_larga', 2500),
        )}
        if not all(textos.values()):
            raise ValueError
        sugerencia = slugify(datos['categoria_sugerida'])
        coincidencias = get_close_matches(sugerencia, categorias, n=1, cutoff=0.78)
        textos['categoria_id'] = categorias[coincidencias[0]] if coincidencias else None
        BorradorProductoIA.objects.filter(pk=borrador.pk, titulo='', guardado=False).update(**textos)
    except (ErrorIA, KeyError, TypeError, AttributeError, ValueError) as error:
        UsoProductoIA.objects.filter(pk=uso.pk).update(estado='fallida')
        if isinstance(error, ErrorIA):
            raise
        raise ErrorIA('La IA no devolvió una descripción válida. Intenta de nuevo.') from None
    UsoProductoIA.objects.filter(pk=uso.pk).update(estado='completa')


def _generar(request, borrador):
    formato = request.POST.get('formato', '')
    estilo = request.POST.get('estilo', '')
    if formato not in MEDIDAS or estilo not in ESTILOS or not borrador.titulo or borrador.guardado:
        raise ErrorIA('Elige un fondo y un formato válidos para generar la foto.')
    proveedor = proveedor_de(request.empresa)
    foto = get_object_or_404(borrador.fotos, clave=request.POST.get('original'), clave__startswith='original-', lista=True)
    uso = _reservar(request, 'imagen')
    try:
        datos = proveedor.generar_imagen(foto_para_proveedor(foto.datos), estilo, formato)
        datos = normalizar_generada(datos, formato)
        borrador.fotos.update_or_create(clave=formato, defaults={
            'mime': 'image/jpeg', 'datos': datos, 'tamano': len(datos), 'lista': True,
        })
    except (ErrorIA, ValueError) as error:
        UsoProductoIA.objects.filter(pk=uso.pk).update(estado='fallida')
        if isinstance(error, ErrorIA):
            raise
        raise ErrorIA('La IA no devolvió una imagen válida. Intenta de nuevo.') from None
    UsoProductoIA.objects.filter(pk=uso.pk).update(estado='completa')


@acceso_ia
@require_http_methods(['GET', 'POST'])
def revision(request, pk):
    borrador = _borrador(request, pk)
    formatos = list(borrador.fotos.filter(clave__in=MEDIDAS).values_list('clave', flat=True))
    form = None
    if request.method == 'POST' and not borrador.guardado:
        accion = request.POST.get('accion')
        try:
            if accion == 'analizar' and not borrador.titulo:
                _analizar(request, borrador)
            elif accion == 'generar':
                _generar(request, borrador)
            elif accion == 'continuar' and borrador.titulo:
                form = RevisionForm(request.POST, empresa=request.empresa, formatos=formatos)
                if form.is_valid():
                    campos = {k: form.cleaned_data[k] for k in ('titulo', 'descripcion_corta', 'descripcion_larga', 'categoria')}
                    BorradorProductoIA.objects.filter(pk=pk, guardado=False).update(**campos)
                    return redirect('inventory:ia_producto', pk=pk, formato=form.cleaned_data['formato'])
            if form is None:
                return redirect('inventory:ia_revision', pk=pk)
        except ErrorIA as error:
            messages.error(request, str(error))
            return redirect('inventory:ia_revision', pk=pk)

    if borrador.titulo and form is None:
        form = RevisionForm(empresa=request.empresa, formatos=formatos, initial={
            'titulo': borrador.titulo, 'descripcion_corta': borrador.descripcion_corta,
            'descripcion_larga': borrador.descripcion_larga, 'categoria': borrador.categoria_id,
        })
    return render(request, 'inventory/ia_revision.html', {
        'borrador': borrador, 'form': form, 'formatos': FORMATOS, 'generadas': formatos,
        'estilos': NOMBRES_ESTILO, 'originales': borrador.fotos.filter(clave__startswith='original-', lista=True).defer('datos'),
        'seccion_activa': 'inventario',
    })


@acceso_ia
@require_http_methods(['GET'])
def foto(request, pk, clave):
    borrador = _borrador(request, pk)
    imagen = get_object_or_404(borrador.fotos, clave=clave, lista=True)
    if clave.startswith('original-'):
        # Una vista previa liviana evita el límite de respuesta del hosting.
        respuesta = FileResponse(BytesIO(foto_para_proveedor(imagen.datos)), content_type='image/jpeg')
        respuesta['X-Content-Type-Options'] = 'nosniff'
        return respuesta
    ext = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}[imagen.mime]
    respuesta = FileResponse(BytesIO(imagen.datos), content_type=imagen.mime, filename=f'producto-{clave}.{ext}',
                             as_attachment=request.GET.get('descargar') == '1')
    respuesta['X-Content-Type-Options'] = 'nosniff'
    return respuesta


@acceso_ia
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def producto(request, pk, formato):
    borrador = _borrador(request, pk, bloquear=request.method == 'POST')
    if borrador.guardado:
        return redirect('inventory:ia_revision', pk=pk)
    if formato not in MEDIDAS or not borrador.titulo:
        raise PermissionDenied
    imagen = get_object_or_404(borrador.fotos, clave=formato, lista=True)
    request.producto_ia = {'pk': pk, 'formato': formato}
    if request.method == 'POST':
        if not request.FILES.get('imagen'):
            request.FILES['imagen'] = SimpleUploadedFile(f'producto-{formato}.jpg', bytes(imagen.datos), content_type=imagen.mime)
        medios_r2 = settings.PRODUCTO_IA_R2
        if any(medios_r2.values()) or os.getenv('VERCEL_ENV') == 'production':
            archivo = request.FILES['imagen']
            extension = PurePath(archivo.name).suffix.lower()
            if extension and extension[1:].isascii() and extension[1:].isalnum() and len(extension) <= 11:
                archivo.name = f'ia-{uuid4().hex}{extension}'
        try:
            respuesta = product_create(request)
        except ErrorAlmacenamientoIA as error:
            messages.error(request, f'{error} El borrador sigue disponible.')
        except OSError:
            messages.error(request, 'No se pudo guardar la imagen. Verifica la configuración y los permisos de R2. El borrador sigue disponible.')
        else:
            if respuesta.status_code == 302 and respuesta.url == reverse('inventory:product_list'):
                borrador.guardado = True
                borrador.save(update_fields=['guardado'])
            return respuesta

    empresa = request.empresa
    categoria = Category.objects.filter(empresa=empresa, pk=borrador.categoria_id).first()
    form = ProductForm(
        request.POST if request.method == 'POST' else None, empresa=empresa,
        empresas_disponibles=Empresa.objects.exclude(pk=empresa.pk), initial={
            'nombre': borrador.titulo,
            'descripcion': f'{borrador.descripcion_corta}\n\n{borrador.descripcion_larga}',
            'categoria': categoria,
        },
    )
    return render(request, 'inventory/product_form.html', {
        'form': form, 'titulo': 'Nuevo producto', 'variantes_ui': _contexto_variantes(form, empresa),
        'seccion_activa': 'inventario', 'cargos_adicionales_existentes': [],
        'puede_compartir_catalogo': puede_compartir_catalogo(request),
    })
