# Configuración, menú Ventas y métodos de pago

## Configuración

El menú lateral sigue este orden: Empresa, Caja, Usuario, API, Sucursales, Licencia, Plan contratado, Respaldos y Variables del sistema. El grupo principal de Seguridad da acceso a su configuración, roles, historial, tokens y auditoría.

API, Licencia, Plan contratado, Respaldos y Variables del sistema mantienen sus pantallas informativas actuales.

## Ventas

El menú muestra **Venta POS**, **Historial**, **Factura electrónica**, **Cuentas por cobrar** y **Créditos**, según los módulos y permisos de la empresa. Cuentas por cobrar abre el informe de Contabilidad y Créditos abre el listado operativo.

El superadministrador puede activar o desactivar **Créditos** en **Empresas → empresa → Administrar módulos**. Al activarlo, los usuarios autorizados pueden abrir el detalle desde **Ventas → Créditos**, registrar abonos o pagar el saldo completo. El botón **Anular venta y crédito** reutiliza el flujo de anulación de Ventas, con sus permisos y validaciones.

Se retiraron accesos directos del menú lateral. Sus rutas y permisos se conservan:

| Acceso retirado | Ruta de Django |
| --- | --- |
| Cotizaciones | `cotizaciones:listado` |
| Facturación, Impresión, Correo y WhatsApp | `company:config` con `?tab=facturacion`, `?tab=impresion`, `?tab=correo` o `?tab=whatsapp` |
| Inventario | `inventory:configuracion` |
| Compras | `purchases:gestion` |
| Migraciones | `company:migraciones` |
| Integraciones | `core:en_desarrollo` con `config-integraciones` |
| Pantalla informativa de Seguridad | `core:en_desarrollo` con `config-seguridad` |
| Registrar crédito, Cuotas, Pagos, Mora, Historial y Reporte de cartera | `creditos:credito_registrar`, `creditos:cuota_list`, `creditos:pago_list`, `creditos:mora_list`, `creditos:historial_list` y `creditos:cartera`. Los enlaces se encuentran ahora dentro de **Créditos**. |

## Métodos de pago

- Las empresas nuevas comienzan con el catálogo vacío. Abrir Configuración, el POS, Bancos o los formularios de ingresos y egresos ya no agrega métodos de pago.
- En **Configuración → Caja → Métodos de pago**, el dueño con acceso de administración crea los métodos. En la configuración de cada caja selecciona cuáles puede recibir.
- Para facturar reparaciones en efectivo, configura un método activo con código `efectivo` y marca **Afecta caja**.
- Si se consolida efectivo de cierres, crea un método activo con código `caja-mayor` y deja **Afecta caja** desmarcado. Los cierres funcionan sin esa cuenta y, una vez configurada, la acción existente de sincronización permite acreditar cierres pendientes.
- Los métodos internos de créditos, saldo a favor y Wompi conservan su comportamiento al procesar sus respectivas operaciones.
- En una empresa existente, el dueño puede usar **Desactivar todos** para vaciar el catálogo activo. **Ver inactivos** permite consultar los métodos anteriores y reactivarlos o editarlos. Se conservan los movimientos, saldos, asignaciones y comprobantes. Para usar un código existente, edita o reactiva el registro correspondiente.

## Integración

Aplica juntos los cambios de `templates/base.html`, `templates/cashregister/configuracion.html`, `templates/company/config.html`, `templates/creditos/credito_list.html`, `company/models.py`, `company/views.py`, `company/tesoreria.py`, `ingresos_egresos/services.py`, `sales/views.py` y `repairs/models.py`. Los archivos de prueba preparan de forma explícita los métodos que necesita cada escenario.

Esta actualización no añade migraciones ni rutas. Tras integrarla, comprueba el menú con un dueño y con un operador, crea un método en una empresa de prueba y asígnalo a una caja antes de probar el POS.
