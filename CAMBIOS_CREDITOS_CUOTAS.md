# Créditos: Registrar crédito + Cuotas (plan de amortización, mora, cartera)

## Qué se agregó (sobre la app `creditos` existente, sin app paralela)
- **Plan de cuotas** (semanal/quincenal/mensual, interés % mensual, mora % mensual, días de gracia, tabla de amortización).
  Se define en el POS (panel «Financiar en cuotas», opcional) o en **Créditos → Registrar crédito → Definir plan** (con simulación previa).
- **Cuotas**: listado con filtros (por cobrar, vencidas, próximas a vencer 7 días, pagadas).
- **Pagos**: pago de cuota / abono parcial; aplica a la cuota más antigua primero. Reutiliza `registrar_abono` (caja si es efectivo, tesorería si no, referencia anti-duplicado).
- **Mora**: se liquida al pagar y con `python manage.py liquidar_mora_creditos` (o botón en Mora). Idempotente.
- **Historial** (global y por crédito), **Reporte de cartera** por edades (Excel/PDF/impresión), **Estados de cuenta** (crédito: HTML/PDF/Excel; cliente: HTML).
- Menú: Registrar crédito, Cuotas, Pagos, Mora, Historial y Reporte de cartera ya son pantallas reales (sin «Próximamente» en Créditos).
- Permisos nuevos en Roles y privilegios: `creditos.registrar`, `creditos.reportes` (y `creditos.ver`/`creditos.abonar` ampliados).

## Menú Inventario
Se eliminó «Marcas · Próximamente» de `templates/base.html` (solo ese bloque; el resto del menú no cambia).

## Archivos
Nuevos: `creditos/amortizacion.py`, `creditos/migrations/0003_plan_cuotas.py`, `creditos/tests_cuotas.py`,
`creditos/management/commands/liquidar_mora_creditos.py`, plantillas `templates/creditos/*` (11 nuevas).
Modificados: `creditos/{models,services,views,urls}.py`, `security/privilegios.py`, `templates/base.html`,
`templates/creditos/credito_detail.html`, `templates/sales/sale_form.html`, `static/js/sale_form.js`,
`ingresos_egresos/services.py` (+sincronizar cuotas, tope de reverso incluye intereses), `sales/notas.py` (+sincronizar cuotas).

## Migración
`python manage.py migrate` — 100 % aditiva (campos con default + 2 tablas nuevas). Créditos existentes quedan con 0 cuotas y funcionan igual.
Después: `collectstatic` (sale_form.js) y Ctrl+F5.

## Decisiones / límites
- Todo crédito nace de una venta a un cliente real (trazabilidad con ventas, inventario, caja, facturación). «Registrar crédito» define el plan de una venta a crédito existente o lleva al POS.
- Lo pagado de cada cuota = total abonado − abonado antes del plan (inmune a notas débito/crédito, Ingresos y mora).
- Pagos hechos desde el módulo Ingresos aplican a cuotas, pero no liquidan mora en ese instante (se liquida en el siguiente pago o con el comando/botón).
- Contabilidad: el módulo `accounting` aún no tiene modelos (Fase 1), por lo que no hay asientos; la trazabilidad queda en `MovimientoCredito`, `AbonoCredito`, caja y tesorería.
- Un plan no se puede editar una vez registrado (se anula la venta si fue error y no tiene abonos).

## Pruebas
`python manage.py test creditos` (incluye `tests_cuotas`), más `security`, `ingresos_egresos`, `sales`.
