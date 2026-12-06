"""Respuestas del bot a partir de datos autorizados de una empresa."""

import json
import logging
import os
import re
from unicodedata import normalize
from urllib.parse import urlencode

from company.openai_config import CifradoNoDisponible
from core.modulos import empresa_tiene_modulo
from inventory.models import ProductoEmpresa
from repairs.models import RepairOrder
from sales.documentos import normalizar_telefono
from tienda.services import productos_publicados

from .transporte import clasificar

logger = logging.getLogger(__name__)
ORDEN = re.compile(r'\bOS-\d{1,12}\b', re.IGNORECASE)
OPCIONES = {
    'reparacion': 'Cotizar reparación',
    'estado': 'Consultar mi servicio',
    'producto': 'Consultar producto',
    'asesor': 'Hablar con un asesor',
}


def normal(texto):
    return ' '.join(re.findall(r'[a-z0-9]+', normalize('NFKD', texto).encode('ascii', 'ignore').decode().lower()))


def menu(servicio):
    filas = [{'id': clave, 'title': titulo} for clave, titulo in OPCIONES.items()
             if servicio or clave not in ('reparacion', 'estado')]
    return {
        'type': 'list',
        'body': {'text': 'Hola. ¿En qué te podemos ayudar? También puedes escribirnos tu consulta.'},
        'action': {'button': 'Ver opciones', 'sections': [{'rows': filas}]},
    }


def asesor(contexto):
    telefono = normalizar_telefono(os.getenv('WHATSAPP_BOT_ADVISOR_PHONE', ''))
    if not telefono:
        return 'Comunícate con la tienda para que un asesor pueda ayudarte.'
    detalles = ' · '.join(contexto.get(c, '') for c in ('modelo', 'servicio', 'orden')).strip(' ·')
    mensaje = 'Hola, necesito ayuda de un asesor' + (f' con {detalles}.' if detalles else '.')
    return 'Puedes contactar a un asesor aquí: https://wa.me/' + telefono + '?' + urlencode({'text': mensaje})


def estado_orden(empresa, telefono, numero):
    orden = RepairOrder.objects.filter(empresa=empresa, numero_orden__iexact=numero).select_related('cliente').first()
    if orden and telefono in {normalizar_telefono(orden.cliente.telefono), normalizar_telefono(orden.cliente.celular)}:
        return f'La orden {orden.numero_orden} está en estado: {orden.get_estado_display()}.'
    return 'No pude verificar esa orden con este número de WhatsApp. Escribe «asesor» si necesitas ayuda.'


def precio(importe, moneda):
    valor = f'{importe:,.2f}'.replace(',', '_').replace('.', ',').replace('_', '.').removesuffix(',00')
    return f'{valor} {moneda}'


def cotizar(empresa, contexto):
    modelo = contexto.get('modelo')
    servicio = contexto.get('servicio')
    if not modelo:
        return '¿Qué marca y modelo de celular tienes?'
    if not servicio:
        return f'¿Qué falla tiene tu {modelo}?'
    catalogo = json.loads(os.getenv('WHATSAPP_BOT_REPAIR_CATALOG', '{}'))
    calidades = catalogo.get(f'{normal(modelo)}|{normal(servicio)}', {})
    if not calidades:
        return f'No tengo una tarifa publicada para esa reparación. {asesor(contexto)}'
    registros = {
        fila.producto.codigo: fila for fila in ProductoEmpresa.objects.select_related('producto').filter(
            empresa=empresa, activo=True, precio_venta__gt=0, producto__codigo__in=list(calidades.values())[:8],
        )
    }
    opciones = []
    for calidad, codigo in list(calidades.items())[:8]:
        fila = registros.get(codigo)
        if fila:
            disponibilidad = 'Disponible' if fila.stock > 0 else 'Sin existencias'
            opciones.append(f'• {calidad}: {precio(fila.precio_venta, empresa.moneda)} · {disponibilidad}')
    if not opciones:
        return f'No tengo una tarifa publicada para esa reparación. {asesor(contexto)}'
    return f'Opciones para {modelo} ({servicio}):\n' + '\n'.join(opciones)


def buscar_productos(empresa, consulta):
    palabras = normal(consulta).split()[:7]
    productos = productos_publicados(empresa)
    if not palabras:
        return '¿Qué producto buscas? Puedes escribir su nombre.'
    for palabra in palabras:
        productos = productos.filter(producto__nombre__icontains=palabra)
    opciones = [
        f'• {fila.producto.nombre}: {precio(fila.precio_venta, empresa.moneda)}'
        f' · {"Disponible" if fila.stock > 0 else "Sin existencias"}'
        for fila in productos.order_by('producto__nombre', 'pk')[:5]
    ]
    return '\n'.join(opciones) or 'No encontré ese producto en el catálogo público. Escribe «asesor» para consultar.'


def responder(empresa, telefono, mensaje, opcion, anterior):
    servicio_activo = empresa_tiene_modulo(empresa, 'reparaciones')
    limpio = normal(mensaje)
    if not opcion and limpio in ('', 'hola', 'menu', 'inicio', 'buenas'):
        return menu(servicio_activo), {}
    numero = ORDEN.search(mensaje)
    if opcion in OPCIONES or opcion is None and limpio in ('asesor', 'humano'):
        datos = {'intencion': opcion or 'asesor'}
    elif numero:
        datos = {'intencion': 'estado', 'orden': numero.group()}
    else:
        redactado = re.sub(r'\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b|\b\d{7,}\b', '[dato omitido]', mensaje[:600])
        try:
            datos = clasificar(empresa, redactado, {k: v for k, v in anterior.items() if k != 'orden'})
        except (CifradoNoDisponible, KeyError, ValueError, TypeError, IndexError, OSError) as exc:
            logger.warning('Bot WhatsApp: IA no disponible (%s)', type(exc).__name__)
            datos = {}
    intencion = datos.get('intencion')
    if intencion not in OPCIONES and intencion != 'menu':
        intencion = anterior.get('intencion')
    contexto = dict(anterior) if intencion == anterior.get('intencion') or intencion == 'asesor' else {}
    contexto.update({k: v for k, v in datos.items() if v})
    contexto['intencion'] = intencion
    if intencion == 'asesor':
        return asesor(contexto), {}
    if intencion in ('estado', 'reparacion') and not servicio_activo:
        return f'Servicio Técnico no está disponible por este canal. {asesor({})}', {}
    if intencion == 'estado':
        numero = ORDEN.fullmatch(contexto.get('orden', ''))
        if numero:
            return estado_orden(empresa, telefono, numero.group()), {}
        return 'Escribe el número de orden, por ejemplo OS-00123.', contexto
    if intencion == 'reparacion':
        return cotizar(empresa, contexto), contexto
    if intencion == 'producto':
        consulta = datos.get('busqueda') or (mensaje if not opcion else '')
        return buscar_productos(empresa, consulta), contexto
    return menu(servicio_activo), {}
