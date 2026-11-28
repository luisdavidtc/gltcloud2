from dataclasses import dataclass

from clients.models import Client
from providers.models import Proveedor

from .models import MigracionEmpresa


@dataclass(frozen=True)
class Campo:
    clave: str
    etiqueta: str
    obligatorio: bool = False
    alias: tuple = ()


def campos_modelo(modelo, claves, obligatorios, alias):
    return tuple(Campo(clave, str(modelo._meta.get_field(clave).verbose_name), clave in obligatorios,
                       alias.get(clave, ())) for clave in claves.split())


T = MigracionEmpresa.Tipo
CLIENTE = 'documento tipo_identificacion tipo_persona nombre apellido digito_verificacion telefono celular email direccion ciudad departamento observaciones'
PROVEEDOR = 'nit razon_social nombre_comercial documento persona_contacto cargo_contacto telefono celular whatsapp correo direccion ciudad departamento pais pagina_web observaciones estado'
DOCUMENTO = (
    Campo('factura', 'Factura o documento', True, ('numero_factura', 'numero_documento', 'referencia')),
    Campo('emision', 'Fecha de emisión', True, ('fecha_factura',)),
    Campo('vencimiento', 'Fecha de vencimiento', True),
    Campo('saldo', 'Saldo pendiente', True, ('valor', 'saldo_pendiente')),
)
CAMPOS = {
    T.CLIENTES: campos_modelo(Client, CLIENTE, ('documento', 'nombre'), {
        'documento': ('identificacion', 'cedula', 'nit', 'numero_identificacion'),
        'tipo_identificacion': ('tipo_documento',),
        'nombre': ('nombres', 'razon_social', 'nombre_completo'),
        'apellido': ('apellidos',), 'email': ('correo', 'correo_electronico'),
    }) + (Campo('limite_credito', 'Cupo de crédito', alias=('cupo_credito',)),),
    T.PROVEEDORES: campos_modelo(Proveedor, PROVEEDOR, ('nit', 'razon_social'), {
        'nit': ('rut', 'identificacion'), 'razon_social': ('proveedor', 'nombre'),
        'persona_contacto': ('contacto',), 'correo': ('email', 'correo_electronico'),
    }) + (Campo('condicion_pago_dias', 'Plazo de pago en días', alias=('dias_credito',)),
          Campo('cupo_credito', 'Cupo de crédito')),
    T.COBRAR: (Campo('tercero', 'Documento del cliente', True, ('documento_cliente', 'documento', 'cedula')),) + DOCUMENTO,
    T.PAGAR: (Campo('tercero', 'NIT del proveedor', True, ('nit', 'nit_proveedor')),) + DOCUMENTO,
    T.TESORERIA: (
        Campo('cuenta', 'Código del método de pago', True, ('codigo', 'metodo_pago', 'banco')),
        Campo('saldo', 'Saldo inicial', True, ('valor',)),
        Campo('concepto', 'Concepto'),
    ),
    T.CONTABILIDAD: (
        Campo('cuenta', 'Código de cuenta contable', True, ('codigo', 'codigo_cuenta')),
        Campo('debito', 'Débito', alias=('debe',)),
        Campo('credito', 'Crédito', alias=('haber',)),
        Campo('concepto', 'Concepto'),
    ),
}
TIPOS_SALDOS = frozenset((T.COBRAR, T.PAGAR, T.TESORERIA, T.CONTABILIDAD))
