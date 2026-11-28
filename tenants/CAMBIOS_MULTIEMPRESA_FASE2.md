# Rediseño multiempresa — FASE 2: login por NIT + middleware + roles por empresa

Alcance exacto de esta entrega: la Fase 2 confirmada
("Fase 2 del multiempresa: login por NIT + middleware con
UsuarioEmpresa"). No se tocó el selector visual de empresa activa ni
la vista de cambio de empresa (eso es la Fase 4), ni la corrección de
consecutivos únicos por empresa (Fase 3).

## Archivos modificados

- **`accounts/forms.py`** — nuevo `LoginEmpresaForm` (NIT opcional +
  usuario + contraseña). `LoginForm` (el de usuario+contraseña de
  antes) se deja intacto, sin usarse, por si sirve de referencia — no
  se borró nada.
- **`accounts/views.py`** — `login_view` reescrita con los 3 pasos
  exactos que pediste (NIT → `UsuarioEmpresa` activa → contraseña),
  más `_autenticar_por_empresa` y `_autenticar_superadministrador`
  como funciones de apoyo. El resto de la vista (2FA/TOTP,
  `_destino_post_login`, `logout_view`, gestión de usuarios) no se
  tocó.
- **`tenants/middleware.py`** — `EmpresaMiddleware` ya no hace
  `request.empresa = user.empresa`: resuelve la empresa activa desde
  `request.session['empresa_activa_id']` + una `UsuarioEmpresa` activa
  que lo confirme, con reglas de respaldo explícitas (ver abajo). Nuevo
  atributo `request.rol_en_empresa`. Las 3 políticas que ya existían
  (empresa suspendida, licencia vencida, resguardo del
  Superadministrador) no cambiaron en absoluto — solo cambió de dónde
  sale `request.empresa` antes de aplicarlas.
- **`accounts/decorators.py`** — `role_required`, `admin_required`,
  `RoleRequiredMixin`, `AdminRequiredMixin` ahora leen
  `rol_efectivo(request)` (la nueva función que lee
  `request.rol_en_empresa`) en vez de `request.user.role`/`es_admin`.
  `is_superuser` sigue siendo el comodín universal en los cuatro,
  exactamente igual que antes.
- **`core/permissions.py`** — `permission_required_ui` actualizado al
  mismo criterio (mismo motivo: es un decorador de permisos que
  también dependía del rol global).
- **`accounting/permissions.py`** — `contabilidad_required` actualizado
  al mismo criterio. **No se tocó nada de la seguridad del módulo**:
  el flujo de token/verificación (`security.decorators`,
  `security.views.cerrar_modulo`) y el 2FA por TOTP de la cuenta
  siguen exactamente igual — este cambio es solo sobre CUÁL rol se
  consulta para decidir si puede entrar, no sobre la capa de
  verificación adicional.
- **`templates/accounts/login.html`** — se agregó el campo "Empresa /
  NIT" arriba de "Usuario", mismo estilo visual que los otros dos
  campos (no se rediseñó nada más de la pantalla).

## Cómo funciona ahora el login (los 3 pasos, en ese orden)

1. **`Empresa.objects.filter(nit=nit).first()`** — si no existe
   ninguna empresa con ese NIT, se corta ahí.
2. **`UsuarioEmpresa.objects.filter(empresa=empresa, usuario__username=username, activo=True)`**
   — si el usuario no tiene una relación activa con esa empresa
   exacta, se corta ahí (aunque el usuario exista y la contraseña que
   mandó sea correcta en otra empresa — nunca se revela eso).
3. **`django.contrib.auth.authenticate(username=username, password=password)`**
   — solo si pasó los dos pasos anteriores se valida la contraseña
   (por el backend estándar de Django, no a mano), y se confirma que
   el usuario autenticado es exactamente el mismo que resolvió el paso
   2.

Cualquier fallo en cualquiera de los tres pasos cae en el mismo
mensaje: **"Empresa, usuario o contraseña incorrectos."** — nunca se
distingue cuál de los tres datos fue el incorrecto.

Si el paso 3 tiene éxito y `user.two_factor_enabled` es `True`, el
flujo sigue exactamente igual que antes: redirige a
`verificar_totp_login` (paso 2 del login, el código de la app
autenticadora) — la empresa activa ya quedó guardada en la sesión
desde el paso 1, así que al completar el TOTP no hace falta volver a
resolverla.

**El Superadministrador de la plataforma** (`is_superuser=True`,
`empresa=None`) entra dejando el campo NIT vacío: no pertenece a
ninguna empresa, así que no tiene un NIT que escribir. Se probó
explícitamente que un usuario normal (con empresa) que también deje el
NIT vacío **no** se cuela por este camino — se rechaza igual que
cualquier otro dato incorrecto.

## Cómo resuelve ahora `request.empresa` el middleware

```
request.session['empresa_activa_id']
        │
        ▼
¿Hay una UsuarioEmpresa activa del usuario para esa empresa?
        │                                   │
       Sí                                  No
        │                                   │
request.empresa = esa empresa      ¿Tiene alguna UsuarioEmpresa
request.rol_en_empresa = su rol     es_principal=True activa?
                                            │                │
                                           Sí                No
                                            │                │
                              Cae a esa empresa      Se cierra la
                              (y sincroniza la        sesión, mensaje
                              sesión con ese valor)    de error, vuelve
                                                        al login
```

Este último caso (cerrar sesión) es nuevo — antes no podía pasar
porque `user.empresa` siempre era un valor fijo; ahora sí es posible
(a alguien le revocan todos sus accesos mientras tiene la sesión
abierta), así que se maneja explícitamente en vez de dejarlo navegar
con `request.empresa = None` en una vista que no lo espera.

## Rol efectivo por empresa (punto 7 de tu pedido)

`request.rol_en_empresa` viene de `UsuarioEmpresa.rol` de la empresa
activa — no de `CustomUser.role`. Un mismo usuario con acceso a dos
empresas puede tener "Administrador" en una y "Vendedor" en otra, y
los decoradores (`admin_required`, `role_required`, etc.) responden
según cuál empresa esté activa en ese momento, no según un valor fijo
del usuario.

**Alcance de este cambio, para que sepas exactamente hasta dónde
llega**: se actualizaron los 3 archivos que son, literalmente,
decoradores de control de acceso a vistas
(`accounts/decorators.py`, `core/permissions.py`,
`accounting/permissions.py`). **No se tocaron** los usos de
`user.es_admin`/`user.role` que aparecen sueltos en algunos templates
(el sidebar de `base.html`, `dashboard/index.html`,
`clients/client_list.html`, `providers/provider_*.html`) ni en un par
de vistas (`repairs/views.py`, `cashregister/views.py`) — esos son,
en su mayoría, para mostrar/ocultar un botón del menú, no para
decidir si la vista responde o no (la vista de todas formas está
protegida por el decorador ya corregido). Es un pendiente cosmético de
bajo riesgo, no un hueco de seguridad: lo dejo anotado en vez de
tocarlo sin que me lo pidas, para no salirme del alcance acordado.

## Pruebas ejecutadas (contra una copia de tu base de datos real, con datos reales — no sintéticos)

Las 12 que pediste, una por una:

1. ✅ **Login correcto con NIT + usuario + contraseña** — autentica,
   guarda `empresa_activa_id` correcto en sesión.
2. ✅ **NIT incorrecto** — rechazado, mensaje genérico.
3. ✅ **Usuario incorrecto** (NIT válido) — rechazado.
4. ✅ **Contraseña incorrecta** (NIT y usuario válidos) — rechazado.
5. ✅ **Usuario válido pero sin acceso a ese NIT** — un usuario de
   Eagle Technology intentando entrar con el NIT de Eagle Future
   (usando su propia contraseña, correcta) → rechazado.
6. ✅ **Usuario con acceso a dos empresas** — se le dio a
   `eagletechnology` una segunda `UsuarioEmpresa` en Eagle Future con
   rol `vendedor` (siendo `admin` en su empresa principal): entra
   correctamente con el NIT de cualquiera de las dos, y
   `rol_en_empresa` cambia según cuál NIT usó para entrar.
7. ✅ **Cambio correcto entre empresas** — cambiando
   `empresa_activa_id` en la sesión (lo que hará la vista de cambio de
   empresa de la Fase 4), el middleware resuelve la empresa y el rol
   nuevos en el siguiente request.
8. ✅ **Intento de cambiar a una empresa no autorizada** — se forzó
   `empresa_activa_id` a una empresa donde el usuario NO tiene
   `UsuarioEmpresa` → el middleware no la concede, cae de vuelta a su
   empresa principal automáticamente.
9. ✅ **Intento de acceder por URL a un registro de otra empresa** —
   usuario de Eagle Technology pidiendo `/clientes/<id>/` de un
   cliente real de Eagle Future → `404` (el patrón de aislamiento que
   ya existía en `clients/views.py` sigue intacto, no se tocó).
10. ✅ **2FA/TOTP** — se activó TOTP real (con `pyotp`) para un
    usuario de prueba: el paso 1 (NIT+usuario+contraseña) redirige al
    paso 2 sin autenticar todavía; el código TOTP correcto sí
    autentica, con la empresa activa ya resuelta correctamente.
11. ✅ **Superadministrador** — entra con NIT vacío, cae a
    `/superadmin/`, `request.empresa` es `None` para él (sin cambios
    de comportamiento); y se confirmó que un usuario normal con NIT
    vacío **no** puede colarse por ese mismo camino.
12. ✅ **Roles diferentes en distintas empresas** — el mismo usuario
    con `admin_required` sobre `/cuentas/usuarios/`: `200` (permitido)
    en la empresa donde es Administrador, `403` (rechazado) en la
    empresa donde es Vendedor — el decorador respeta la empresa activa
    en tiempo real.

**Regresión general**: `python manage.py check` limpio,
`makemigrations --check --dry-run` sin cambios pendientes (esta fase
no agrega ninguna migración — todo el cambio es de vistas, formularios,
middleware y decoradores, sin tocar ningún modelo).

**27/27 aserciones individuales de las 12 pruebas pasaron correctamente.**

## Qué NO se tocó en esta fase

- Selector visual de empresa activa / vista de cambio de empresa
  (Fase 4) — el cambio de empresa se probó a nivel de sesión +
  middleware (prueba 7), que es exactamente lo que esa vista futura
  va a usar por debajo.
- `Sale.invoice_number`, `CashSession.numero`, `RepairOrder.numero_orden`
  siguen únicos globalmente (Fase 3).
- `ProductoMaestro`, `ProductoEmpresa`, `TransferenciaInventario`,
  `DistribucionCompra`, catálogo compartido — sin tocar, como en todas
  las fases anteriores.
- Los usos cosméticos de `user.es_admin`/`user.role` en templates y un
  par de vistas puntuales (ver la sección de arriba) — documentado
  como pendiente, no oculto.
- El módulo `localization` (multipaís) — nada de esta fase lo toca ni
  depende de él; siguen siendo dos líneas de trabajo independientes
  hasta que decidas conectarlas.

## Pendiente de tu parte

- Esta fase no agrega ninguna migración nueva — no hay nada que correr
  con `python manage.py migrate` que no estuviera ya pendiente de
  entregas anteriores.
- Probar el login real en tu navegador con al menos una empresa real
  antes de dar por cerrada esta fase, ya que cambia la pantalla que
  usa todo el mundo para entrar al sistema.

Quedo a la espera de tu validación de esta Fase 2 antes de continuar
con la Fase 3 (consecutivos por empresa) o la Fase 4 (selector visual
+ vista de cambio de empresa).
