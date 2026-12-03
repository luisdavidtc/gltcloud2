# Contabilidad de GLT Cloud · Fase 1

## Funcionalidades entregadas

- Perfiles contables independientes por empresa para categorías de su catálogo y productos editables en Inventario.
- Herencia por campo. El producto prevalece sobre su categoría y, para las cuentas PUC, sobre las cuentas por defecto de la empresa. Para IVA de venta, el último respaldo es el tratamiento operativo del producto.
- Cuenta interna, cuentas PUC de ingresos, inventario, costo y devoluciones, tratamiento y tarifa de IVA de venta, y referencias a reglas existentes de retención en la fuente, ReteIVA y ReteICA. Cada retención se puede excluir del perfil efectivo.
- La parametrización no determina todavía la aplicación de impuestos en una operación. Los flujos operativos conservan su IVA y contabilización actuales.
- Selección validada de cuentas activas que aceptan movimiento y reglas activas del tipo correspondiente. Los selectores están acotados a la empresa y el módulo conserva la verificación de acceso.

## Archivos nuevos

- `accounting/modelos_perfil.py`, `accounting/perfiles.py` y `accounting/vistas_perfiles.py`.
- `accounting/migrations/0008_perfiles_contables_inventario.py` crea una tabla. No requiere reescribir datos.
- `templates/accounting/perfiles_inventario.html` y `templates/accounting/_campos_perfil_inventario.html`.
- `accounting/tests_perfiles_inventario.py` y este informe.

## Cambios autorizados

- `accounting/models.py` registra el modelo. `accounting/urls.py` y `security/privilegios.py` conectan la pantalla a los permisos existentes.
- `templates/accounting/configuracion.html` enlaza la pantalla desde **Integraciones**.
- `inventory/views.py` valida y guarda el perfil dentro de la transacción de alta o edición del producto. `templates/inventory/product_form.html` muestra los campos y su origen efectivo.

## Verificación

Se ejecutaron 13 pruebas con Django y SQLite de desarrollo mediante los módulos `accounting.tests_perfiles_inventario`, `accounting.tests_operacion` e `inventory.tests_variantes`. Pasaron las 13 y Django no reportó errores de configuración. La verificación incluye alta de un producto con perfil, herencia, rechazo de cuentas y categorías ajenas, e incompatibilidad entre IVA exento y tarifa positiva. Queda pendiente la aplicación de la migración y la prueba en el entorno de despliegue.

## Uso

1. Ejecutar `python manage.py migrate` con la configuración del entorno.
2. Abrir **Contabilidad → Parametrización → Integraciones → Perfiles contables de inventario** y guardar un perfil de categoría.
3. Crear o editar un producto autorizado en Inventario y abrir **Información contable y tributaria**. Dejar los campos vacíos para heredar o asignar una alternativa explícita. El perfil efectivo muestra el origen de los datos vigentes.

La ampliación del maestro tributario, la resolución por tercero y operación, la copia histórica, la separación de causación y recaudo y los auxiliares quedan para fases posteriores.
