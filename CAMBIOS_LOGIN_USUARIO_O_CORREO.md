# Login con "Usuario o correo electrónico"

## Qué cambia
Un solo campo acepta nombre de usuario **o** correo, con la misma contraseña.

- `accounts/forms.py` — nuevo `LoginIdentificadorForm` (campo `identificador`,
  etiqueta "Usuario o correo electrónico"). `EmailLoginForm` y el resto, intactos.
- `accounts/otp_login.py` — nuevo `resolver_usuario_por_identificador()`.
  Con `@` prueba primero correo (única coincidencia, como antes) y si no
  resuelve prueba usuario; sin `@` prueba usuario (exacto; si no, sin
  distinguir mayúsculas solo si es única). Solo activos.
- `accounts/views.py::login_view` — usa lo anterior. La contraseña se sigue
  validando con `authenticate()`; `_completar_login` (empresa activa, roles,
  cambio obligatorio de clave, superadmin) no se tocó.
- `templates/accounts/login.html` — etiqueta, ícono y texto de ayuda.
- Pruebas: `accounts/tests_login_password.py` (ajustadas + 15 nuevas) y
  mensaje en `tenants/tests.py`.

## Seguridad (sin cambios de fondo)
- Mensaje único: "Usuario o correo, o contraseña incorrectos." (no revela si existe).
- Mismo costo de hash si el usuario no existe.
- Bloqueo por intentos: ahora se cuenta por usuario resuelto, así alternar
  entre usuario y correo no da más intentos.
- Correo con prioridad sobre un usuario que se llame igual (nadie puede
  "robar" un correo poniéndolo como nombre de usuario).

## Compatibilidad
- Sin migraciones ni cambios de modelo.
- Quien entraba con correo sigue entrando igual.
- Si un cliente aún envía el campo antiguo `email`, la vista lo acepta.
- Usuarios sin correo, o con correo repetido, ahora pueden entrar por usuario.
