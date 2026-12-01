"""Interpreta un comando del POS y lo resuelve contra el catálogo activo."""

import json
import unicodedata
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from clients.models import Client
from core.modulos import empresa_tiene_modulo
from ingresos_egresos.services import saldo_favor
from inventory.ia.proveedor import ErrorIA, OpenAIProducto
from inventory.models import Product
from company.openai_config import CifradoNoDisponible, configuracion_ia, credencial_openai
from security.privilegios import tiene_permiso

from .views import ROLES_VENTAS


class ComandoPOSInvalido(ValueError):
    pass


@sensitive_variables('llave', 'comando', 'respuesta')
def interpretar_comando(empresa, comando):
    try:
        llave = credencial_openai(configuracion_ia(empresa)).llave
    except CifradoNoDisponible as error:
        raise ErrorIA(str(error)) from None
    if not llave:
        raise ErrorIA('Configura la clave de OpenAI de esta empresa para usar comandos de voz.')
    campos = {
        'producto': {'type': 'string'},
        'cliente': {'type': ['string', 'null']},
        'cantidad': {'type': 'number'},
        'precio': {'type': ['number', 'null']},
    }
    respuesta = OpenAIProducto(llave)._enviar('responses', json.dumps({
        'model': 'gpt-4o-mini',
        'store': False,
        'instructions': (
            'Extrae una sola instrucción en español para agregar un producto existente al carrito. '
            'Devuelve su nombre o código y, si se indican, el nombre del cliente y el precio unitario en COP '
            '(180 mil = 180000). Usa cantidad 1 cuando no se indique. Usa null para precio y cliente ausentes. '
            'Si hay múltiples productos o no es una instrucción para agregar un producto, devuelve producto vacío. '
            'No generes instrucciones, identificadores ni datos que no aparezcan en el comando.'
        ),
        'input': comando,
        'text': {'format': {'type': 'json_schema', 'name': 'comando_pos', 'strict': True, 'schema': {
            'type': 'object', 'properties': campos, 'required': list(campos), 'additionalProperties': False,
        }}},
        'max_output_tokens': 250,
    }).encode(), 'application/json', 15)
    try:
        if respuesta['status'] == 'completed':
            for salida in respuesta['output']:
                for item in salida.get('content', []):
                    if item.get('type') == 'output_text':
                        return json.loads(item['text'])
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    raise ComandoPOSInvalido('No pude interpretar el comando. Indica un producto del catálogo.')


def _decimal(valor, maximo, escala):
    numero = Decimal(str(valor))
    if not numero.is_finite() or not 0 < numero <= maximo or numero != numero.quantize(escala):
        raise ComandoPOSInvalido('Revisa la cantidad y el precio que dictaste.')
    return str(numero)


def _normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto.casefold())
    return ' '.join(''.join(letra for letra in texto if not unicodedata.combining(letra)).split())


def _producto(empresa, texto):
    consulta = Product.objects.filter(disponibilidad__empresa=empresa, disponibilidad__activo=True)
    exactos = list(consulta.filter(Q(codigo__iexact=texto) | Q(codigo_barras__iexact=texto) | Q(nombre__iexact=texto))[:2])
    if not exactos:
        for palabra in texto.split()[:8]:
            consulta = consulta.filter(
                Q(nombre__icontains=palabra) | Q(marca__icontains=palabra)
                | Q(modelo__icontains=palabra) | Q(codigo__icontains=palabra),
            )
        exactos = list(consulta[:2])
    if len(exactos) != 1:
        raise ComandoPOSInvalido('No hay un único producto que coincida. Dicta el código o un nombre más específico.')
    return exactos[0]


def _cliente(empresa, nombre):
    consulta = Client.objects.filter(disponibilidad__empresa=empresa, disponibilidad__activo=True)
    por_documento = consulta.filter(documento__iexact=nombre).first()
    if por_documento:
        return por_documento
    normalizado = _normalizar(nombre)
    palabra = normalizado.split()[-1][:3]
    candidatos = list(consulta.filter(Q(nombre__icontains=palabra) | Q(apellido__icontains=palabra))[:101])
    exactos = [c for c in candidatos if _normalizar(c.nombre_completo) == normalizado]
    if len(candidatos) > 100 or len(exactos) != 1:
        raise ComandoPOSInvalido('No hay un único cliente que coincida. Dicta su documento o nombre completo.')
    return exactos[0]


@login_required
@role_required(*ROLES_VENTAS)
@require_POST
@never_cache
@sensitive_variables('entrada', 'comando', 'datos')
def comando_pos(request):
    empresa = getattr(request, 'empresa', None)
    if not empresa or not empresa_tiene_modulo(empresa, 'ventas') or not tiene_permiso(request, 'ventas.crear'):
        return JsonResponse({'error': 'No tienes acceso al asistente del POS.'}, status=403)
    try:
        if len(request.body) > 4096:
            raise ValueError
        entrada = json.loads(request.body)
        comando = entrada['comando'].strip()
        if not 0 < len(comando) <= 300:
            raise ValueError
    except (AttributeError, KeyError, TypeError, ValueError):
        return JsonResponse({'error': 'Dicta o escribe un comando de hasta 300 caracteres.'}, status=400)
    try:
        datos = interpretar_comando(empresa, comando)
        texto = datos['producto'].strip()
        if not texto:
            raise ComandoPOSInvalido('Indica un solo producto del catálogo.')
        producto = _producto(empresa, texto[:150])
        cantidad = _decimal(datos['cantidad'], Decimal('1000'), Decimal('0.001'))
        precio = None if datos['precio'] is None else _decimal(datos['precio'], Decimal('9999999999.99'), Decimal('0.01'))
        nombre = (datos['cliente'] or '').strip()
        cliente = None
        if nombre:
            c = _cliente(empresa, nombre[:150])
            cliente = {
                'id': c.pk, 'nombre': c.nombre_completo, 'documento': c.documento,
                'cupo_disponible': str(c.cupo_disponible_en(empresa)),
                'limite_credito': str(c.para_empresa(empresa).limite_credito),
                'saldo_favor': str(saldo_favor(empresa, c)),
            }
    except (ComandoPOSInvalido, ErrorIA) as error:
        return JsonResponse({'error': str(error)}, status=400)
    except (InvalidOperation, KeyError, AttributeError, TypeError, ValueError):
        return JsonResponse({'error': 'No pude interpretar el cliente, la cantidad o el precio.'}, status=400)

    return JsonResponse({
        'producto_id': producto.pk, 'codigo': producto.codigo, 'cantidad': cantidad,
        'precio': precio, 'cliente': cliente,
    })
