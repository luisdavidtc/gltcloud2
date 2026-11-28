"""Utilidades geográficas de Domicilios GLT: cobertura por polígono, por radio y por distancia máxima.

Sin dependencias externas. Las coordenadas se tratan como (latitud, longitud) y la
geometría GeoJSON como [longitud, latitud], tal como la entrega Nominatim.
"""
import math

# Caja envolvente aproximada de Colombia continental e insular (incluye San Andrés y Leticia).
COLOMBIA = {'lat': (-4.3, 13.6), 'lon': (-81.8, -66.8)}
MAX_PUNTOS = 3000


def en_colombia(latitud, longitud):
    lat, lon = float(latitud), float(longitud)
    return COLOMBIA['lat'][0] <= lat <= COLOMBIA['lat'][1] and COLOMBIA['lon'][0] <= lon <= COLOMBIA['lon'][1]


def distancia_km(lat1, lon1, lat2, lon2):
    """Distancia ortodrómica (haversine) en kilómetros."""
    f1, f2 = math.radians(float(lat1)), math.radians(float(lat2))
    df = f2 - f1
    dl = math.radians(float(lon2) - float(lon1))
    a = math.sin(df / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(a))


def _en_anillo(lat, lon, anillo):
    dentro = False
    j = len(anillo) - 1
    for i in range(len(anillo)):
        xi, yi = anillo[i]
        xj, yj = anillo[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            dentro = not dentro
        j = i
    return dentro


def _en_poligono(lat, lon, poligono):
    if not poligono or not _en_anillo(lat, lon, poligono[0]):
        return False
    return not any(_en_anillo(lat, lon, hueco) for hueco in poligono[1:])


def punto_en_geometria(latitud, longitud, geometria):
    lat, lon = float(latitud), float(longitud)
    tipo = (geometria or {}).get('type')
    coords = (geometria or {}).get('coordinates') or []
    if tipo == 'Polygon':
        return _en_poligono(lat, lon, coords)
    if tipo == 'MultiPolygon':
        return any(_en_poligono(lat, lon, p) for p in coords)
    return False


def _simplificar_linea(puntos, tolerancia):
    """Douglas-Peucker iterativo (sin recursión, apto para anillos grandes)."""
    if len(puntos) < 3:
        return puntos
    conservar = [False] * len(puntos)
    conservar[0] = conservar[-1] = True
    pila = [(0, len(puntos) - 1)]
    while pila:
        ini, fin = pila.pop()
        (x1, y1), (x2, y2) = puntos[ini], puntos[fin]
        dx, dy = x2 - x1, y2 - y1
        largo = math.hypot(dx, dy)
        mayor, indice = 0.0, None
        for k in range(ini + 1, fin):
            x, y = puntos[k]
            d = math.hypot(x - x1, y - y1) if largo == 0 else abs(dy * x - dx * y + x2 * y1 - y2 * x1) / largo
            if d > mayor:
                mayor, indice = d, k
        if indice is not None and mayor > tolerancia:
            conservar[indice] = True
            pila.extend([(ini, indice), (indice, fin)])
    return [p for p, c in zip(puntos, conservar) if c]


def _anillo_valido(anillo):
    if not isinstance(anillo, list) or len(anillo) < 4:
        raise ValueError('Anillo inválido.')
    limpio = []
    for punto in anillo:
        if not isinstance(punto, (list, tuple)) or len(punto) < 2:
            raise ValueError('Punto inválido.')
        lon, lat = float(punto[0]), float(punto[1])
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Coordenada fuera de rango.')
        limpio.append((lon, lat))
    if limpio[0] != limpio[-1]:
        limpio.append(limpio[0])
    return limpio


def _poligonos(geometria):
    tipo = geometria.get('type')
    coords = geometria.get('coordinates')
    if tipo == 'Polygon':
        return [coords]
    if tipo == 'MultiPolygon':
        return list(coords)
    raise ValueError('Solo se admiten polígonos.')


def normalizar_geometria(geometria):
    """Valida y simplifica un GeoJSON Polygon/MultiPolygon.

    Devuelve un MultiPolygon/Polygon con coordenadas redondeadas a 5 decimales
    (~1 m) y a lo sumo `MAX_PUNTOS` puntos. Lanza ValueError si no es utilizable.
    """
    if not isinstance(geometria, dict):
        raise ValueError('Geometría inválida.')
    try:
        poligonos = [[_anillo_valido(a) for a in p] for p in _poligonos(geometria)]
    except (TypeError, KeyError) as exc:
        raise ValueError('Geometría inválida.') from exc
    if not poligonos or any(not p for p in poligonos):
        raise ValueError('Geometría vacía.')
    tolerancia = 0.0002
    for _ in range(8):
        simples = []
        for poligono in poligonos:
            anillos = []
            for anillo in poligono:
                s = _simplificar_linea(anillo, tolerancia)
                if len(s) < 4:
                    s = anillo if len(anillo) <= 4 else s
                if len(s) >= 4:
                    anillos.append(s)
            if anillos:
                simples.append(anillos)
        total = sum(len(a) for p in simples for a in p)
        if simples and total <= MAX_PUNTOS:
            break
        tolerancia *= 2
    else:
        raise ValueError('La geometría es demasiado compleja.')
    redondeados = [[[[round(x, 5), round(y, 5)] for x, y in anillo] for anillo in p] for p in simples]
    if len(redondeados) == 1:
        return {'type': 'Polygon', 'coordinates': redondeados[0]}
    return {'type': 'MultiPolygon', 'coordinates': redondeados}


def fuera_de_cobertura(zona, config, latitud, longitud):
    """None si el punto está cubierto; si no, el motivo para mostrar al cliente.

    Prioridad: límites de la zona (polígono) → centro y radio de la zona →
    distancia máxima al local (solo si el local tiene coordenadas).
    """
    nombre = zona.barrio or zona.ciudad
    if zona.geometria:
        if punto_en_geometria(latitud, longitud, zona.geometria):
            return None
        return f'El punto marcado está fuera de la zona de cobertura ({nombre}).'
    if zona.latitud is not None and zona.longitud is not None and zona.radio_km:
        if distancia_km(latitud, longitud, zona.latitud, zona.longitud) <= float(zona.radio_km):
            return None
        return f'El punto marcado está fuera de la zona de cobertura ({nombre}).'
    if config.latitud is not None and config.longitud is not None and config.radio_maximo_km:
        if distancia_km(latitud, longitud, config.latitud, config.longitud) <= float(config.radio_maximo_km):
            return None
        return f'El punto marcado queda a más de {config.radio_maximo_km.normalize():f} km del establecimiento.'
    return None
