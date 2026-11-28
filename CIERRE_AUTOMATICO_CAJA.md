# Cierre diario obligatorio de caja (23:59) — GLT ERP Cloud

## Qué hace
- A las **23:59 (hora local de cada empresa/sucursal)** toda caja abierta se cierra sola.
- Lo hace una **tarea programada del servidor** (`python manage.py cerrar_cajas_vencidas`), no el navegador.
- El cierre es **automático y sin arqueo**: guarda el efectivo *esperado* (saldo inicial + ingresos − egresos),
  deja `efectivo_contado`, `diferencia` y denominaciones de cierre **vacíos** y marca la caja con
  *"Arqueo físico PENDIENTE de verificación"* (`CashSession.arqueo_pendiente`). Nunca se inventan cantidades.
- Pasada la hora de corte la sesión **no admite** ventas, pagos, facturación de reparaciones, compras de contado
  ni movimientos (mensaje `CAJA CERRADA…`). Tampoco se puede abrir caja entre 23:59 y 00:00; la nueva caja
  se abre desde las 00:00 del día siguiente (nuevo número y nueva fecha de operación).
- Se conserva todo: movimientos, ventas, historial (django-simple-history: estado "cerrada", motivo y origen
  — `tarea programada del servidor` o `detectado al operar (respaldo)` —, usuario nulo = acción del sistema).
- La tesorería (CAJA MAYOR y métodos de pago) se acredita una sola vez, como en el cierre manual.

## Configuración OBLIGATORIA para que funcione de verdad
El cierre solo ocurre "a la hora" si **algo ejecuta el comando periódicamente**. Programa la tarea **cada minuto**
(es idempotente y barata: una consulta cuando no hay nada vencido). Cada minuto cubre empresas con zonas
horarias distintas y recupera cierres si el servidor estuvo apagado.

### Linux (cron)
```
* * * * * cd /ruta/al/proyecto/erp && /ruta/al/venv/bin/python manage.py cerrar_cajas_vencidas >> /var/log/glt/cierre_cajas.log 2>&1
```
Crea `/var/log/glt/` con permisos para el usuario del cron. El entorno debe tener las mismas variables que
el servidor web (`DB_ENGINE=postgresql`, `DB_*`…); si usas `.env` en la carpeta del proyecto, se carga solo.

### Linux (systemd timer, alternativa)
`/etc/systemd/system/glt-cierre-cajas.service`
```
[Service]
Type=oneshot
User=www-data
WorkingDirectory=/ruta/al/proyecto/erp
EnvironmentFile=/ruta/al/proyecto/erp/.env
ExecStart=/ruta/al/venv/bin/python manage.py cerrar_cajas_vencidas
```
`/etc/systemd/system/glt-cierre-cajas.timer`
```
[Timer]
OnCalendar=*:0/1
Persistent=true
[Install]
WantedBy=timers.target
```
`systemctl enable --now glt-cierre-cajas.timer`

### Windows (Programador de tareas, PowerShell como administrador)
```
schtasks /Create /TN "GLT Cierre Cajas" /SC MINUTE /MO 1 /RU SYSTEM /RL HIGHEST /F `
  /TR "cmd /c cd /d C:\ruta\erp && C:\ruta\venv\Scripts\python.exe manage.py cerrar_cajas_vencidas >> C:\ruta\logs\cierre_cajas.log 2>&1"
```
Comprueba con `schtasks /Query /TN "GLT Cierre Cajas" /V /FO LIST` y revisa que "Último resultado" sea 0.

### Hosting sin cron (Render, Railway, Heroku, etc.)
Usa su *Cron Job / Scheduler* con el mismo comando y frecuencia de 1 minuto (en proveedores que solo permiten
cada 5–10 min el cierre se retrasa ese tiempo, pero la caja **ya está bloqueada a las 23:59** por la validación).

### Opcional
- `CAJA_HORA_CIERRE_AUTOMATICO` (variable de entorno / `settings.py`, formato `HH:MM`, defecto `23:59`).
- El huso horario se toma de `Empresa.zona_horaria` (defecto America/Bogota).

## Cómo verificar que está funcionando
1. `python manage.py cerrar_cajas_vencidas --dry-run` → lista lo que cerraría sin modificar nada.
2. Tras las 23:59 revisa el log: `Cierre automático: N caja(s) cerrada(s), 0 error(es).`
3. En el detalle de la caja: Estado *Cerrada*, motivo *Cierre automático diario 23:59*, arqueo *Pendiente*.
4. Si el comando termina con error, devuelve código ≠ 0 (el Programador/monitor puede alertarlo) y las demás
   cajas se cierran igualmente; el siguiente minuto reintenta la fallida.

Opciones: `--empresa <id>` limita a una empresa/sucursal (cada sucursal es una `Empresa`; nunca se mezclan).

## Red de seguridad (si la tarea no corre)
Aunque el cron falle, **nadie puede operar** después de las 23:59: toda escritura revalida hora y estado con la
fila bloqueada. Además el middleware y las consultas de caja ejecutan el mismo cierre (idempotente) en cuanto
alguien usa el ERP; la auditoría lo distingue como `detectado al operar (respaldo)`. Pero un cierre sin cron no
es "a la hora": queda con la hora de detección real en `cierre_automatico_detectado_en` (el límite efectivo
`fecha_cierre` siempre es 23:59).

## Concurrencia y duplicados
- Cada sesión se cierra en su **propia transacción**, con `select_for_update` y re-verificación de estado.
- Una venta en curso que ya bloqueó la caja antes del corte termina y **se incluye** en el cierre (el cierre
  espera su commit). Una venta que sigue procesándose al llegar las 23:59 se **revierte completa** (la venta
  es atómica) con el mensaje `CAJA CERRADA`; no quedan datos a medias.
- Dos ejecuciones simultáneas del comando producen un único cierre (probado con 4 hilos en PostgreSQL).
- **Requiere PostgreSQL en producción** para estas garantías: SQLite no implementa bloqueos de fila.

## Pruebas
```
python manage.py check
python manage.py makemigrations --check --dry-run      # sin cambios: no hay migración nueva
python manage.py test cashregister company.tests_tesoreria
DB_ENGINE=postgresql python manage.py test cashregister.test_cierre_automatico.ConcurrenciaPostgresTests
```
Nota: `python manage.py test` **sin etiquetas** ya fallaba antes de estos cambios (los archivos sueltos
`test_correo_aislado.py` y `test_pos_api_aislado.py` de la raíz reemplazan el módulo `django` al importarse).
Ejecuta las pruebas por aplicación.

## Archivos
Modificados: `cashregister/daily.py`, `cashregister/models.py`, `cashregister/services.py`, `cashregister/pdf.py`,
`erp_config/settings.py`, `templates/cashregister/session_detail.html`, `templates/cashregister/session_close_ticket.html`,
`cashregister/test_daily_cash.py` (3 expectativas: 23:59 en vez de 00:00).
Nuevos: `cashregister/management/commands/cerrar_cajas_vencidas.py` (+ `__init__.py`), `cashregister/test_cierre_automatico.py`.
Sin migraciones ni cambios de esquema.

## Limitaciones conocidas
- No hay aún pantalla para registrar el arqueo físico *después* de un cierre automático: hoy queda como
  pendiente y visible (detalle, PDF y ticket), pero completarlo requiere una vista/servicio adicional.
- Una pestaña abierta puede mostrar la caja "abierta" hasta recargar; el servidor siempre revalida y rechaza.
- Las sesiones cerradas con la regla anterior (00:00) conservan su motivo histórico.
