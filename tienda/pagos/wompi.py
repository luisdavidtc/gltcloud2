"""
Integración con Wompi (https://docs.wompi.co) usando su *Web Checkout*:
el cliente paga en la página segura de Wompi (tarjetas, PSE, Nequi,
Bancolombia…); los datos de pago nunca pasan por este servidor.

Piezas:
* `url_checkout`: arma el enlace de pago con **firma de integridad** (impide que
  el cliente altere monto o referencia).
* `verificar_evento`: valida la firma de los eventos (webhooks) que Wompi envía.
* `consultar_transaccion`: confirma una transacción directamente con la API de
  Wompi (no se confía en lo que diga el navegador al volver).
Solo usa la librería estándar (sin dependencias nuevas).
"""

import hashlib
import hmac
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlencode

CHECKOUT_URL = 'https://checkout.wompi.co/p/'
API = {'sandbox': 'https://sandbox.wompi.co/v1', 'produccion': 'https://production.wompi.co/v1'}
MONEDA = 'COP'
# Campos que SIEMPRE deben ir firmados en un evento para aceptarlo.
PROPIEDADES_OBLIGATORIAS = {'transaction.id', 'transaction.status', 'transaction.amount_in_cents'}
_ID_TRANSACCION = re.compile(r'^[A-Za-z0-9_\-]{5,80}$')

ESTADOS = {'APPROVED': 'aprobado', 'DECLINED': 'rechazado', 'VOIDED': 'anulado', 'ERROR': 'error', 'PENDING': 'pendiente'}


def ambiente_de(llave_publica):
    """'sandbox' | 'produccion' | None según el prefijo de la llave pública."""
    llave = (llave_publica or '').strip()
    if llave.startswith('pub_test_'):
        return 'sandbox'
    if llave.startswith('pub_prod_'):
        return 'produccion'
    return None


def estado_interno(estado_wompi):
    return ESTADOS.get((estado_wompi or '').upper(), 'pendiente')


def id_transaccion_valido(valor):
    return bool(valor and _ID_TRANSACCION.match(valor))


def a_centavos(monto):
    """Monto en pesos (Decimal) → centavos enteros, como exige Wompi."""
    return int((monto * 100).to_integral_value())


def firma_integridad(referencia, monto_centavos, moneda, secreto_integridad):
    """SHA-256 de `<referencia><monto en centavos><moneda><secreto de integridad>`."""
    cadena = f'{referencia}{monto_centavos}{moneda}{secreto_integridad}'
    return hashlib.sha256(cadena.encode('utf-8')).hexdigest()


def url_checkout(llave_publica, secreto_integridad, referencia, monto, url_retorno, cliente=None):
    """Enlace al Web Checkout de Wompi para pagar `monto` (Decimal, pesos)."""
    centavos = a_centavos(monto)
    parametros = {
        'public-key': llave_publica,
        'currency': MONEDA,
        'amount-in-cents': str(centavos),
        'reference': referencia,
        'signature:integrity': firma_integridad(referencia, centavos, MONEDA, secreto_integridad),
        'redirect-url': url_retorno,
    }
    cliente = cliente or {}
    if cliente.get('email'):
        parametros['customer-data:email'] = cliente['email']
    if cliente.get('nombre'):
        parametros['customer-data:full-name'] = cliente['nombre'][:150]
    telefono = re.sub(r'\D', '', cliente.get('telefono', ''))
    if len(telefono) == 10:   # celular colombiano sin indicativo
        parametros['customer-data:phone-number'] = telefono
        parametros['customer-data:phone-number-prefix'] = '+57'
    return f'{CHECKOUT_URL}?{urlencode(parametros)}'


def _valor(data, ruta):
    actual = data
    for parte in ruta.split('.'):
        if not isinstance(actual, dict) or parte not in actual:
            return None
        actual = actual[parte]
    return actual


def verificar_evento(evento, secreto_eventos, checksum_cabecera=None):
    """True solo si la firma del evento es válida y cubre transacción, estado y monto.

    Algoritmo de Wompi: se concatenan los valores de `signature.properties`
    (en ese orden, tomados de `data`), luego `timestamp` y el secreto de
    eventos; el SHA-256 en hexadecimal debe coincidir con `signature.checksum`."""
    if not isinstance(evento, dict) or not secreto_eventos:
        return False
    firma = evento.get('signature') or {}
    propiedades = firma.get('properties')
    checksum = (firma.get('checksum') or checksum_cabecera or '').strip().lower()
    if not isinstance(propiedades, list) or not checksum or evento.get('timestamp') is None:
        return False
    if not PROPIEDADES_OBLIGATORIAS.issubset(set(propiedades)):
        return False
    valores = []
    for propiedad in propiedades:
        valor = _valor(evento.get('data') or {}, propiedad)
        if valor is None:
            return False
        valores.append(str(valor))
    cadena = ''.join(valores) + str(evento['timestamp']) + secreto_eventos
    esperado = hashlib.sha256(cadena.encode('utf-8')).hexdigest()
    return hmac.compare_digest(esperado, checksum)


def _get(url, timeout=8):
    peticion = urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'glt-cloud-tienda/1.0'})
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:   # noqa: S310 (https fijo)
        return json.loads(respuesta.read(512 * 1024).decode('utf-8'))


def consultar_transaccion(llave_publica, id_transaccion, timeout=8):
    """Datos de la transacción según Wompi, o `None` si no se pudo consultar."""
    ambiente = ambiente_de(llave_publica)
    if not ambiente or not id_transaccion_valido(id_transaccion):
        return None
    try:
        return (_get(f'{API[ambiente]}/transactions/{id_transaccion}', timeout) or {}).get('data')
    except (urllib.error.URLError, OSError, ValueError):
        return None


def probar_conexion(llave_publica, timeout=8):
    """(ok, mensaje): confirma que la llave pública existe consultando al comercio."""
    ambiente = ambiente_de(llave_publica)
    if not ambiente:
        return False, 'La llave pública debe empezar por pub_test_ o pub_prod_.'
    try:
        datos = (_get(f'{API[ambiente]}/merchants/{llave_publica}', timeout) or {}).get('data') or {}
    except urllib.error.HTTPError as exc:
        if exc.code in (404, 422):
            return False, 'Wompi no reconoce esa llave pública. Revísala en tu panel de Wompi.'
        return False, f'Wompi respondió con un error ({exc.code}). Intenta de nuevo.'
    except (urllib.error.URLError, OSError, ValueError):
        return False, 'No pudimos comunicarnos con Wompi desde el servidor. Revisa la conexión a internet.'
    nombre = datos.get('name') or datos.get('legal_name') or 'comercio'
    return True, f'Conexión correcta con Wompi ({ambiente}): {nombre}.'
