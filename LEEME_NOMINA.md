# Módulo de Nómina Electrónica — GLT

## Qué se entregó

Módulo completo de **Nómina electrónica** integrado con el módulo de **Gastos**, respetando el diseño, colores, menú y estructura visual actuales de GLT.

### Funcionalidades

1. **Empleados**
   - Alta, edición y consulta de empleados
   - Contratos (salario, auxilio, EPS, pensión, ARL, % aportes)
   - Historial de anticipos y liquidaciones por empleado

2. **Integración con Gastos**
   - Al elegir la categoría **«Nómina y honorarios»** aparece el selector de empleado y el tipo (Anticipo / Adelanto / Otro)
   - El egreso se registra una sola vez en caja/tesorería (sin duplicar movimientos)
   - Se crea automáticamente el registro en el historial del empleado (`AnticipoNomina`)

3. **Novedades**
   - Horas extras, bonificaciones, deducciones y otros conceptos
   - Se aplican al calcular la liquidación del período

4. **Períodos y liquidaciones**
   - Períodos mensuales / quincenales
   - Cálculo de neto a pagar (salario + novedades − salud/pensión − anticipos pendientes)
   - Pago de liquidación → genera el `Gasto` correspondiente
   - Comprobantes PDF individuales y descarga ZIP de todos los del período

5. **Preparación DIAN**
   - Campos `cune`, `estado_dian`, `xml_nomina`, `fecha_envio_dian`, `respuesta_dian` en `Liquidacion`
   - **No** se simulan validaciones ni envíos a la DIAN

### Archivos nuevos

```
nomina/
  __init__.py
  apps.py
  admin.py
  models.py
  services.py
  views.py
  urls.py
  migrations/0001_initial.py
templates/nomina/
  dashboard.html
  empleado_list.html, empleado_form.html, empleado_detail.html
  contrato_form.html
  anticipo_list.html
  novedad_list.html, novedad_form.html
  periodo_list.html, periodo_form.html, periodo_detail.html
  liquidacion_detail.html
  reportes.html
```

### Archivos modificados

- `ingresos_egresos/models.py` — campos `empleado` y `tipo_gasto_nomina` en `Gasto`
- `ingresos_egresos/services.py` — vinculación automática a historial de nómina
- `ingresos_egresos/views.py` — paso de empleado/tipo en el formulario de gasto
- `templates/ingresos_egresos/gasto_form.html` — selector de empleado + JS
- `ingresos_egresos/migrations/0003_gasto_empleado_nomina.py`
- `erp_config/settings.py` — app `nomina` en `INSTALLED_APPS`
- `erp_config/urls.py` — ruta `/nomina/`
- `templates/base.html` — menú apunta a `nomina:dashboard`
- `security/privilegios.py` — privilegios `nomina.ver`, `nomina.empleados`, `nomina.liquidar`

## Cómo aplicar

1. Copiar la carpeta `nomina/` y las plantillas `templates/nomina/` al proyecto.
2. Aplicar los cambios en los archivos modificados (o usar el diff/patch si se genera).
3. Ejecutar migraciones:

```bash
python manage.py migrate nomina
python manage.py migrate ingresos_egresos
```

4. Asegurar que el módulo `nomina` esté activo para la empresa (ya existe en `seed_modulos`).
5. Reiniciar el servidor.

## Flujo típico

1. Activar módulo Nómina en la empresa.
2. Registrar empleados y contratos.
3. Desde **Gastos → Nuevo gasto** → categoría «Nómina y honorarios» → seleccionar empleado y tipo Anticipo → registrar.
4. Crear período → Calcular liquidaciones → Revisar / pagar → Descargar PDFs.

## Notas de diseño

- No se alteran colores, clases CSS (`erp-card`, `erp-btn-accent`) ni la estructura del sidebar.
- El dinero siempre se mueve por el mecanismo existente de `ingresos_egresos` + caja/tesorería.
- Los anticipos pendientes se descuentan automáticamente al liquidar.
