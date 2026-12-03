# Interruptores de Contabilidad

## Entregado

Configuración → Empresa permite activar cuentas contables y, de forma dependiente, asientos automáticos. Ambos indicadores se guardan por empresa y la base impide activar asientos con las cuentas apagadas. El estado inicial de la migración es desactivado, también para empresas existentes. Para recuperar su acceso y automatización deben habilitar los interruptores correspondientes.

El control central de módulos oculta las entradas de menú que consultan el módulo de Contabilidad y bloquea sus rutas protegidas. El formulario de producto omite la edición de perfiles contables mientras el módulo esté apagado. Con asientos desactivados se omiten los eventos del integrador y el registro directo de compra y abonos desde `purchases/contabilizacion.py`. La fecha de inicio de la integración sigue siendo necesaria en los flujos que ya la usaban. Los asientos y perfiles existentes se conservan.

## Archivos

Se actualizaron `company/models.py`, `company/forms.py`, `templates/company/config.html`, `core/modulos.py`, `accounting/perfiles.py`, `accounting/integraciones.py` y `purchases/contabilizacion.py`. Se reutilizó el guardado de Configuración de Empresa.

Se agregaron `company/migrations/0018_interruptores_contabilidad.py` y `company/tests_interruptores_contables.py`. La migración agrega dos columnas y una restricción.

## Verificación

Se ejecutaron `company.tests_interruptores_contables` e `inventory.tests_variantes` con 6 pruebas aprobadas. Se comprobó el guardado desde Configuración, los tres estados, un asiento de tesorería cuadrado, la preservación del asiento al apagar el módulo y el aislamiento entre empresas. La migración se aplicó en la base de pruebas.

## Integraciones pendientes de autorización

La anulación de compras y algunas operaciones de Activos usan el registrador contable directamente. Deben revisarse para definir la reversión de documentos ya contabilizados cuando la automatización esté suspendida. También quedan pendientes las opciones específicas de contabilización en pantallas de otros módulos, los campos en Ingresos y Egresos y el maestro tributario por vigencia y municipio.
