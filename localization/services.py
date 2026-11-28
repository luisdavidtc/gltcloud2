"""
Capa de servicios de `localization` — el único lugar del proyecto que
debe saber "para Colombia la configuración fiscal vive en
`company.Company`, para Venezuela vive en `ConfiguracionFiscalVenezuela`".

Punto 18 del pedido de multipaís: "cuando un if sea inevitable,
centralízalo dentro de la capa de localización" — este archivo es
exactamente ese lugar. Ninguna vista de `sales`, `accounting`,
`purchases`, etc. debería importar `ConfiguracionFiscalVenezuela` ni
`company.Company` directamente para decidir qué mostrar según el país:
todas pasan por las funciones de aquí.

Agregar un país nuevo (Ecuador, Perú...) más adelante implica, en esta
capa, extender `_RESOLUTORES_CONFIGURACION_FISCAL` con su propio
resolutor — no tocar cada vista que hoy llama a
`configuracion_fiscal_de(empresa_pais)`.
"""

from company.models import Company

from .models import ConfiguracionFiscalVenezuela, EmpresaPais, Pais


def pais_predeterminado_de(empresa):
    """El país que se preselecciona para esta empresa (Fase 2 lo usará
    en el login). `None` si la empresa todavía no tiene ningún país
    habilitado (no debería pasar tras la migración de datos de esta
    fase, pero una empresa creada después, antes de que exista la Fase
    2, sí podría llegar aquí sin ninguno)."""
    empresa_pais = EmpresaPais.objects.filter(
        empresa=empresa, es_predeterminado=True, activo=True,
    ).select_related('pais', 'moneda_operativa').first()
    return empresa_pais


def paises_habilitados_de(empresa):
    """Los países activos de una empresa, para el selector de país
    (Fase 2) — nunca se ofrece un país en el que la empresa no tiene
    una fila `EmpresaPais` explícita (punto 3 del pedido)."""
    return (
        EmpresaPais.objects.filter(empresa=empresa, activo=True)
        .select_related('pais', 'moneda_operativa')
        .order_by('pais__orden')
    )


def configuracion_fiscal_de(empresa_pais):
    """Devuelve el objeto de configuración fiscal correspondiente al
    país de `empresa_pais` (una instancia de `company.Company` si es
    Colombia, de `ConfiguracionFiscalVenezuela` si es Venezuela), o
    `None` si esa empresa todavía no la ha completado.

    Es el único punto del proyecto que distingue por código de país
    para esto — ninguna otra función en ninguna otra app debe repetir
    `if pais.codigo == 'CO': ... elif pais.codigo == 'VE': ...`.
    """
    resolutor = _RESOLUTORES_CONFIGURACION_FISCAL.get(empresa_pais.pais.codigo)
    if resolutor is None:
        return None
    return resolutor(empresa_pais)


def configuracion_fiscal_completa(empresa_pais):
    """True si `empresa_pais` ya tiene configuración fiscal utilizable
    para facturar/operar. Centraliza el punto 20 del pedido ("si falta
    información obligatoria, mostrar 'Complete la configuración fiscal
    de [país]'"): la Fase 2 llama a esta función antes de dejar operar
    los módulos fiscales, sin repetir la regla de "qué cuenta como
    completo" en cada vista."""
    configuracion = configuracion_fiscal_de(empresa_pais)
    if configuracion is None:
        return False

    validador = _VALIDADORES_CONFIGURACION_COMPLETA.get(empresa_pais.pais.codigo)
    if validador is None:
        return False
    return validador(configuracion)


def _resolver_configuracion_colombia(empresa_pais):
    return Company.objects.filter(empresa=empresa_pais.empresa).first()


def _resolver_configuracion_venezuela(empresa_pais):
    return ConfiguracionFiscalVenezuela.objects.filter(empresa_pais=empresa_pais).first()


def _configuracion_colombia_completa(company):
    # Company ya modela esto hoy: NIT + régimen tributario son los dos
    # datos sin los que no tiene sentido dejar facturar. No se inventa
    # ninguna regla nueva, se reutiliza el modelo tal como está.
    return bool(company.nit and company.regimen_tributario)


def _configuracion_venezuela_completa(configuracion):
    return configuracion.configuracion_minima_completa


# Mapear por `Pais.codigo` (no por instancia) para que quede desacoplado
# de qué fila exacta de `Pais` haya en la base de datos de cada entorno.
_RESOLUTORES_CONFIGURACION_FISCAL = {
    'CO': _resolver_configuracion_colombia,
    'VE': _resolver_configuracion_venezuela,
}

_VALIDADORES_CONFIGURACION_COMPLETA = {
    'CO': _configuracion_colombia_completa,
    'VE': _configuracion_venezuela_completa,
}
