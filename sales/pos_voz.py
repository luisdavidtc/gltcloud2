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


EDICIONES_POS = {
    'cambiar_precio', 'cambiar_cantidad', 'aplicar_descuento', 'cambiar_total',
    'eliminar_producto', 'limpiar_carrito', 'cambiar_metodo_pago',
}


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
    campos['producto'] = {'type': ['string', 'null']}
    campos['cantidad'] = {'type': ['number', 'null']}
    campos['tipo'] = {'type': 'string', 'enum': ['agregar_producto', 'asignar_cliente', *sorted(EDICIONES_POS)]}
    campos.update({campo: {'type': ['number', 'null']} for campo in ('total', 'descuento')})
    campos['metodo_pago'] = {'type': ['string', 'null']}
    respuesta = OpenAIProducto(llave)._enviar('responses', json.dumps({
        'model': 'gpt-4o-mini',
        'store': False,
        'instructions': (
            'Interpreta un comando de POS en español colombiano. Devuelve una acción agregar_producto por '
            'cada producto y una acción asignar_cliente si se menciona un cliente, incluso sin productos. '
            'Extrae nombres o códigos y precios unitarios en COP (180 mil = 180000). Asume cantidad 1 '
            'al agregar si no se indica. Usa null en campos que no aplican. '
            'También reconoce cambios de precio unitario, cantidad absoluta, descuento global porcentual, '
            'total final, eliminación de una línea, vaciado del carrito y selección de método de pago. '
            'Ejemplos: ponle dos al Honor = cambiar_cantidad; déjalo en 350 mil = cambiar_total; '
            'hazle el diez por ciento = aplicar_descuento; paga por Nequi = cambiar_metodo_pago. '
            'Conserva la referencia textual al producto, incluso último producto. '
            'Normaliza palabras de modelos dictados, como Honor equis seis a Honor X6 y cuatro ka a 4K. '
            'Usa el campo descuento solo para un porcentaje explícito. Devuelve las acciones pedidas, '
            'incluso si son de tipos distintos. No inventes datos ni interpretes una orden de facturar o cobrar.'
        ),
        'input': comando,
        'text': {'format': {'type': 'json_schema', 'name': 'comando_pos', 'strict': True, 'schema': {
            'type': 'object', 'required': ['acciones'], 'additionalProperties': False,
            'properties': {'acciones': {'type': 'array', 'items': {
                'type': 'object', 'properties': campos, 'required': list(campos), 'additionalProperties': False,
            }}},
        }}},
        'max_output_tokens': 900,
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


def _decimal(valor, maximo, escala, minimo=Decimal('0.001')):
    numero = Decimal(str(valor))
    if not numero.is_finite() or not minimo <= numero <= maximo or numero != numero.quantize(escala):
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
    if not exactos:
        exactos = [c for c in candidatos if f' {normalizado} ' in f' {_normalizar(c.nombre_completo)} ']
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
        acciones = datos['acciones']
        if not isinstance(acciones, list) or not 1 <= len(acciones) <= 11:
            raise ComandoPOSInvalido('Dicta productos, un cliente o un cambio al carrito o al método de pago.')
        ediciones = [accion for accion in acciones if accion['tipo'] in EDICIONES_POS]
        if ediciones:
            if len(acciones) != 1:
                raise ComandoPOSInvalido('Dicta un cambio al carrito o al pago a la vez.')
            accion = ediciones[0]
            tipo = accion['tipo']
            edicion = {'tipo': tipo}
            if tipo in ('cambiar_precio', 'cambiar_cantidad', 'eliminar_producto'):
                edicion['producto'] = (accion.get('producto') or '').strip()[:150]
            if tipo == 'cambiar_cantidad':
                edicion['cantidad'] = _decimal(accion['cantidad'], Decimal('1000'), Decimal('0.001'))
            if tipo in ('cambiar_precio', 'cambiar_total'):
                campo = 'precio' if tipo == 'cambiar_precio' else 'total'
                edicion[campo] = _decimal(accion[campo], Decimal('9999999999.99'), Decimal('0.01'), Decimal('0'))
            if tipo == 'aplicar_descuento':
                edicion['descuento'] = _decimal(accion['descuento'], Decimal('100'), Decimal('0.01'), Decimal('0'))
            if tipo == 'cambiar_metodo_pago':
                edicion['metodo_pago'] = (accion.get('metodo_pago') or '').strip()[:100]
                if not edicion['metodo_pago']:
                    raise ComandoPOSInvalido('Indica el método de pago, por ejemplo efectivo o Nequi.')
            return JsonResponse({'productos': [], 'cliente': None, 'edicion': edicion})
        productos = []
        productos_ids = set()
        cliente = None
        for accion in acciones:
            tipo = accion['tipo']
            if tipo == 'asignar_cliente':
                nombre = (accion['cliente'] or '').strip()
                if not nombre or cliente is not None:
                    raise ComandoPOSInvalido('Indica un solo cliente.')
                c = _cliente(empresa, nombre[:150])
                cliente = {
                    'id': c.pk, 'nombre': c.nombre_completo, 'documento': c.documento,
                    'cupo_disponible': str(c.cupo_disponible_en(empresa)),
                    'limite_credito': str(c.para_empresa(empresa).limite_credito),
                    'saldo_favor': str(saldo_favor(empresa, c)),
                }
                continue
            if tipo != 'agregar_producto':
                raise ComandoPOSInvalido('Este asistente permite agregar productos y asignar un cliente.')
            texto = (accion['producto'] or '').strip()
            if not texto or len(productos) >= 10:
                raise ComandoPOSInvalido('Indica hasta diez productos del catálogo.')
            producto = _producto(empresa, texto[:150])
            if producto.pk in productos_ids:
                raise ComandoPOSInvalido('Dicta cada producto una sola vez con su cantidad total.')
            productos_ids.add(producto.pk)
            cantidad = _decimal(accion['cantidad'], Decimal('1000'), Decimal('0.001'))
            precio = accion['precio']
            if precio is not None:
                precio = _decimal(precio, Decimal('9999999999.99'), Decimal('0.01'))
            productos.append({
                'producto_id': producto.pk, 'codigo': producto.codigo, 'cantidad': cantidad, 'precio': precio,
            })
    except (ComandoPOSInvalido, ErrorIA) as error:
        return JsonResponse({'error': str(error)}, status=400)
    except (InvalidOperation, KeyError, AttributeError, TypeError, ValueError):
        return JsonResponse({'error': 'No pude interpretar el cliente, la cantidad o el precio.'}, status=400)

    respuesta = {'productos': productos, 'cliente': cliente}
    if len(productos) == 1:
        respuesta.update(productos[0])
    return JsonResponse(respuesta)
