"""
Generación de documentos PDF con reportlab, compartida por los módulos
que necesiten exportar/imprimir en PDF (ej. Cotizaciones, Fase 3).

Este archivo solo trae la plomería genérica (crear el documento, cerrar
el buffer, devolver la respuesta HTTP); el contenido específico de cada
documento (tablas, textos, logo) se arma en cada módulo con los
'flowables' propios de reportlab (Paragraph, Table, Spacer, etc.) sobre
el documento que devuelve `crear_documento_pdf`.
"""

import io

from django.http import HttpResponse
from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate


def crear_documento_pdf(pagesize=letter, **kwargs):
    """Crea un buffer en memoria y un SimpleDocTemplate de reportlab.

    Devuelve (buffer, documento). El llamador construye su lista de
    'flowables' y ejecuta documento.build(flowables); luego pasa el
    buffer a `respuesta_pdf` para convertirlo en descarga.
    """
    buffer = io.BytesIO()
    documento = SimpleDocTemplate(buffer, pagesize=pagesize, **kwargs)
    return buffer, documento


def respuesta_pdf(buffer, nombre_archivo):
    """Convierte un buffer ya construido (después de documento.build(...))
    en un HttpResponse descargable como PDF."""
    buffer.seek(0)
    respuesta = HttpResponse(buffer.read(), content_type='application/pdf')
    respuesta['Content-Disposition'] = f'attachment; filename="{nombre_archivo}.pdf"'
    return respuesta
