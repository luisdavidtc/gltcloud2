import csv
import re
import unicodedata
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from xml.etree.ElementTree import ParseError

MAX_ARCHIVO = 5 * 1024 * 1024
MAX_FILAS = 2000
MAX_COLUMNAS = 60
MAX_CELDA = 2000


def clave_encabezado(texto):
    plano = unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '_', plano.lower()).strip('_')


def _texto_excel(celda):
    if celda.data_type in ('f', 'e'):
        raise ValueError(f'La celda {celda.coordinate} contiene una fórmula o un error de Excel. Usa valores.')
    valor = celda.value
    if valor is None:
        return ''
    if isinstance(valor, datetime):
        return valor.date().isoformat() if not valor.time().isoformat().strip('0:') else valor.isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    if celda.data_type == 'n' and re.fullmatch(r'0+', celda.number_format or '') and int(valor) == valor:
        return f'{int(valor):0{len(celda.number_format)}d}'
    return str(valor)


def _excel(datos):
    try:
        with ZipFile(BytesIO(datos)) as comprimido:
            if len(comprimido.infolist()) > 500 or sum(i.file_size for i in comprimido.infolist()) > 40 * 1024 * 1024:
                raise ValueError('El archivo Excel supera el tamaño permitido al abrirlo.')
        libro = load_workbook(BytesIO(datos), read_only=True, data_only=False, keep_links=False)
        try:
            hoja = libro.worksheets[0]
            if (hoja.max_column or 0) > MAX_COLUMNAS or (hoja.max_row or 0) > MAX_FILAS + 1:
                raise ValueError(f'La primera hoja admite hasta {MAX_FILAS} filas y {MAX_COLUMNAS} columnas.')
            for fila in hoja.iter_rows():
                yield [_texto_excel(celda) for celda in fila]
        finally:
            libro.close()
    except (BadZipFile, InvalidFileException, KeyError, IndexError, ParseError, OSError) as exc:
        raise ValueError('No se pudo abrir el archivo Excel.') from exc


def _csv(datos):
    try:
        texto = datos.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            texto = datos.decode('cp1252')
        except UnicodeDecodeError as exc:
            raise ValueError('Guarda el CSV en UTF-8 y vuelve a cargarlo.') from exc
    if '\x00' in texto:
        raise ValueError('El archivo no parece un CSV de texto.')
    try:
        separador = csv.Sniffer().sniff(texto[:8192], delimiters=',;\t').delimiter
    except csv.Error:
        primera = texto.splitlines()[0] if texto else ''
        separador = max((';', ',', '\t'), key=primera.count)
    try:
        yield from csv.reader(StringIO(texto, newline=''), delimiter=separador, strict=True)
    except csv.Error as exc:
        raise ValueError('El CSV tiene filas o comillas mal formadas.') from exc


def leer_archivo(nombre, datos):
    if not datos or len(datos) > MAX_ARCHIVO:
        raise ValueError('Carga un archivo de hasta 5 MB.')
    extension = Path(nombre).suffix.lower()
    if extension not in ('.xlsx', '.csv'):
        raise ValueError('Usa un archivo Excel .xlsx o CSV.')
    lector = iter(_excel(datos) if extension == '.xlsx' else _csv(datos))
    encabezados = [col.strip() for col in next(lector, [])]
    if not any(encabezados) or len(encabezados) > MAX_COLUMNAS or any(len(c) > MAX_CELDA for c in encabezados):
        raise ValueError('La primera fila debe contener los nombres de las columnas.')
    filas = []
    for numero, fila in enumerate(lector, 2):
        if numero > MAX_FILAS + 1:
            raise ValueError(f'El archivo admite hasta {MAX_FILAS} filas de datos.')
        if any(len(valor) > MAX_CELDA for valor in fila):
            raise ValueError(f'Fila {numero}: una celda supera {MAX_CELDA} caracteres.')
        if not any(valor.strip() for valor in fila):
            continue
        if any(valor.strip() for valor in fila[len(encabezados):]):
            raise ValueError(f'Fila {numero}: hay datos fuera de las columnas del encabezado.')
        filas.append({'numero': numero, 'valores': (fila + [''] * len(encabezados))[:len(encabezados)]})
    if not filas:
        raise ValueError('El archivo no contiene registros.')
    return encabezados, filas
