from dataclasses import dataclass

from core.modulos import empresa_tiene_modulo

from .programas import Programa


@dataclass(frozen=True)
class Paso:
    clave: str
    titulo: str
    descripcion: str
    enlaces: tuple = ()


EMPRESA = Paso('empresa', 'Datos de la empresa', 'Confirma tu NIT y completa los datos de contacto y del régimen tributario.')
COMUNES = (
    Paso('identidad', 'Identidad y documentos', 'Configura tus logos y los formatos de impresión.',
         (('Logos', 'company:config', 'tab=identidad', ''), ('Impresión', 'company:config', 'tab=impresion', ''))),
    Paso('importar', 'Importar información', 'Descarga la plantilla en Migraciones, valida las filas y confirma la importación.',
         (('Importar clientes', 'company:migraciones', '', ''), ('Importar inventario', 'inventory:product_import', '', 'inventario'),)),
    Paso('saldos', 'Saldos iniciales', 'Usa la misma fecha de corte en los lotes de cartera y tesorería. Para inventario, revisa los movimientos de apertura disponibles.',
         (('Inventario', 'inventory:product_import', '', 'inventario'),)),
    Paso('factura', 'Facturación electrónica', 'Ten a mano tu proveedor, resolución y prefijo. Puedes retomar este paso cuando esté habilitada.',
         (('Resolución y consecutivos', 'company:config', 'tab=facturacion', ''),)),
)
COMERCIO = (
    ('Categorías', 'inventory:category_list', '', 'inventario'),
    ('Unidades y configuración de inventario', 'inventory:configuracion', '', 'inventario'),
    ('Medios de pago', 'company:config', 'tab=metodos_pago', ''),
    ('Caja', 'cashregister:configuracion', '', 'caja'),
    ('Consecutivos de venta', 'company:config', 'tab=facturacion', ''),
)
PROGRAMAS = {
    Programa.TIENDA: (Paso('tienda', 'Tienda sencilla', 'Configura los elementos que usarás en el punto de venta.', COMERCIO),),
    Programa.GASTRONOMIA: (Paso('restaurante', 'Restaurante', 'Crea mesas de una zona y configura tu menú.',
        (('Zonas, mesas y cocina', 'gastronomia:configurar_salon', '', 'gastronomia'),
         ('Platos y estaciones', 'gastronomia:menu', '', 'gastronomia'),
         ('Recetas', 'gastronomia:recetas', '', 'gastronomia'))),),
    Programa.MAYORISTA: (Paso('mayorista', 'Tienda mayorista', 'Revisa precios, clientes y condiciones comerciales.',
        (*COMERCIO, ('Productos y precios', 'inventory:product_list', '', 'inventario'),
         ('Clientes y cupos', 'clients:client_list', '', 'clientes'),
         ('Cupones', 'company:config', 'tab=metodos_pago', 'ventas'))),),
    Programa.SERVICIOS: (Paso('servicio', 'Servicio técnico', 'Revisa equipos, órdenes y garantías del taller.',
        (('Equipos', 'repairs:equipo_list', '', 'reparaciones'),
         ('Orden de servicio', 'repairs:order_create', '', 'reparaciones'),
         ('Garantías', 'repairs:garantia_list', '', 'reparaciones'))),),
}
USUARIOS = Paso('usuarios', 'Usuarios', 'Crea los accesos de tu equipo y asígnales un rol.',
                (('Administrar usuarios', 'accounts:user_list', '', ''),))
FINAL = Paso('final', 'Resumen', 'Revisa tus avances. Puedes retomar los pasos pendientes desde Configuración.')


def pasos(empresa):
    return (EMPRESA, *COMUNES, *PROGRAMAS.get(empresa.programa, ()), USUARIOS, FINAL)


def enlaces_disponibles(paso, empresa):
    return [enlace[:3] for enlace in paso.enlaces if not enlace[3] or empresa_tiene_modulo(empresa, enlace[3])]


def pendientes(empresa, estado):
    if not estado or estado.anterior_al_asistente:
        return []
    return [paso for paso in pasos(empresa)[:-1] if paso.clave not in estado.completados]
