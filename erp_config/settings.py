"""
Configuración de Django para el proyecto erp_config.

ERP para empresa de venta y reparación de celulares.
Soporta SQLite (por defecto, para pruebas) y PostgreSQL (configurable por variables de entorno).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Cargar variables de entorno desde un archivo .env (si existe)
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / '.env')


def env_bool(nombre, por_defecto='False'):
    """Convierte una variable de entorno a booleano."""
    return os.getenv(nombre, por_defecto).lower() in ('1', 'true', 'yes', 'on')


# SECURITY WARNING: ¡mantén la clave secreta en producción en secreto!
SECRET_KEY = os.getenv(
    'SECRET_KEY',
    'django-insecure-dj79_yvqm)wknd%gd$$=$v3ldgwdf2b1y0k1ofm60rpgktux7=',
)

# SECURITY WARNING: ¡no ejecutar con debug activado en producción!
DEBUG = env_bool('DEBUG', 'True')

ALLOWED_HOSTS = os.getenv('ALLOWED_HOSTS', 'localhost,127.0.0.1,0.0.0.0').split(',')
CONSULTA_HOST = 'consultaglt.filtrosafar.com'
if CONSULTA_HOST not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(CONSULTA_HOST)
CONSULTA_URL_PUBLICA = os.getenv('CONSULTA_URL_PUBLICA', '').strip()

# Producción con dominio propio: todo queda APAGADO/vacío por defecto y se activa
# desde el .env del servidor, sin tocar el código.
#   CSRF_TRUSTED_ORIGINS=https://tienda.com,https://www.tienda.com
#   USE_HTTPS=True  (solo detrás de un servidor/proxy que envíe X-Forwarded-Proto)
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.getenv('CSRF_TRUSTED_ORIGINS', '').split(',') if o.strip()]
# Vercel asigna un dominio al despliegue y otro a su rama en Preview.
if os.getenv('VERCEL_ENV') == 'preview':
    for variable in ('VERCEL_URL', 'VERCEL_BRANCH_URL'):
        host = os.getenv(variable, '').strip().lower()
        if host.endswith('.vercel.app'):
            if host not in ALLOWED_HOSTS:
                ALLOWED_HOSTS.append(host)
            origen = f'https://{host}'
            if origen not in CSRF_TRUSTED_ORIGINS:
                CSRF_TRUSTED_ORIGINS.append(origen)
if f'https://{CONSULTA_HOST}' not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append(f'https://{CONSULTA_HOST}')
if env_bool('USE_HTTPS', 'False'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True


# Definición de aplicaciones
INSTALLED_APPS = [
    'cotizaciones',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Terceros
    'simple_history',

    # Utilidades compartidas de los módulos nuevos (ver core/apps.py)
    'core',

    # Aplicaciones propias del ERP
    'accounts',
    'dashboard',
    'clients',
    'inventory',
    'sales',
    'pagos_glt.apps.PagosGLTConfig',
    'repairs',
    'company',
    'providers',
    'cashregister',
    'creditos',
    'ingresos_egresos',
    'nomina',
    'purchases',
    'activos',
    'reports',
    'tenants',
    'platform_admin',
    'security',
    'accounting',
    'tienda',
    'gastronomia',

    # GLT Cloud Municipal — Fase 1: SOLO estructura visual (ver municipal/README_MUNICIPAL.md)
    'municipal',
    'portal_ciudadano',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'tienda.consulta_middleware.DominioConsultaMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',  # CSRF habilitado
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    # Contraseña temporal de 6 dígitos (creación de empresa o reseteo desde
    # el Superadministrador, ver platform_admin/views.py): si el usuario
    # todavía no fijó su propia contraseña, lo manda a esa pantalla antes de
    # cualquier otra — incluso antes del gate de empresa/licencia de abajo,
    # para que lo primero que vea sea siempre el cambio de contraseña.
    'accounts.middleware.PasswordObligatorioMiddleware',
    # Multiempresa (Fase D): resuelve request.empresa y aplica el gate de
    # licencia vencida. Va después de AuthenticationMiddleware (necesita
    # request.user) y antes de HistoryRequestMiddleware/MessageMiddleware
    # (para que una redirección de este middleware no deje mensajes o
    # historial a medias de una vista que nunca llegó a ejecutarse).
    'tenants.middleware.EmpresaMiddleware',
    # Roles y privilegios (Configuración > Seguridad): exige el privilegio de
    # cada URL del catálogo security/privilegios.py. Después de EmpresaMiddleware.
    'security.middleware.PrivilegiosMiddleware',
    'tienda.domicilios_middleware.AccesoDomiciliarioMiddleware',
    # Expone el request actual a django-simple-history (para registrar
    # quién hizo el cambio y, vía core.history, desde qué IP).
    'simple_history.middleware.HistoryRequestMiddleware',
    'cashregister.middleware.DailyCashMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'erp_config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'company.context_processors.company_context',
                'cashregister.context_processors.cash_context',
                'core.context_processors.version_context',
                'core.context_processors.modulos_context',
                'platform_admin.context_processors.mensajes_plataforma',
                'security.context_processors.privilegios_context',
                'municipal.context_processors.municipal_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'erp_config.wsgi.application'


# Base de datos
# Por defecto usa SQLite para facilitar las pruebas.
# Si DB_ENGINE=postgresql, usa PostgreSQL con las variables de entorno correspondientes.
if os.getenv('DB_ENGINE', 'sqlite').lower() == 'postgresql':
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.getenv('DB_NAME', 'celulares_erp'),
            'USER': os.getenv('DB_USER', 'postgres'),
            'PASSWORD': os.getenv('DB_PASSWORD', 'postgres'),
            'HOST': os.getenv('DB_HOST', 'localhost'),
            'PORT': os.getenv('DB_PORT', '5432'),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }


# Validación de contraseñas
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internacionalización
LANGUAGE_CODE = 'es'

TIME_ZONE = 'America/Bogota'

# Caja: hora local (zona horaria de cada empresa) a partir de la cual la caja
# del día deja de operar y la tarea programada `manage.py cerrar_cajas_vencidas`
# la cierra automáticamente. Formato 'HH:MM'. Ver CIERRE_AUTOMATICO_CAJA.md.
CAJA_HORA_CIERRE_AUTOMATICO = os.getenv('CAJA_HORA_CIERRE_AUTOMATICO', '23:59')

USE_I18N = True

USE_TZ = True


# Archivos estáticos (CSS, JavaScript, imágenes)
STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

# Archivos de medios (imágenes subidas por el usuario)
MEDIA_URL = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'
PRODUCTO_IA_R2 = {
    'endpoint_url': os.getenv('PRODUCTO_IA_R2_ENDPOINT', '').strip(),
    'bucket_name': os.getenv('PRODUCTO_IA_R2_BUCKET', '').strip(),
    'access_key': os.getenv('PRODUCTO_IA_R2_ACCESS_KEY_ID', '').strip(),
    'secret_key': os.getenv('PRODUCTO_IA_R2_SECRET_ACCESS_KEY', '').strip(),
}
STORAGES = {
    'default': {'BACKEND': 'inventory.ia.almacenamiento.AlmacenamientoProductoIA'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}

# Tipo de campo de clave primaria por defecto
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Modelo de usuario personalizado
AUTH_USER_MODEL = 'accounts.CustomUser'

# Configuración de autenticación / redirecciones
LOGIN_URL = 'accounts:login'
LOGIN_REDIRECT_URL = 'dashboard:index'
LOGOUT_REDIRECT_URL = 'accounts:login'

# Mensajes - clases CSS compatibles con Bootstrap 5
from django.contrib.messages import constants as messages  # noqa: E402

MESSAGE_TAGS = {
    messages.DEBUG: 'secondary',
    messages.INFO: 'info',
    messages.SUCCESS: 'success',
    messages.WARNING: 'warning',
    messages.ERROR: 'danger',
}

# ====== Correo saliente (SMTP) ======
# Preparado para el envío de cotizaciones por correo (Fase 3), sin
# credenciales fijas en el código: todo se lee de variables de entorno.
# Si no se configura EMAIL_HOST en el .env, se usa el backend de
# consola (Django imprime el correo en la terminal en vez de enviarlo),
# para que el proyecto nunca falle por falta de configuración SMTP.
EMAIL_HOST = os.getenv('EMAIL_HOST', '')
if EMAIL_HOST:
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
else:
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# WhatsApp Business Cloud API (Meta). Si no se configuran, el POS ofrece el
# envío manual por enlace wa.me y la venta nunca se bloquea.
WHATSAPP_CLOUD_TOKEN = os.getenv('WHATSAPP_CLOUD_TOKEN', '')
WHATSAPP_CLOUD_PHONE_ID = os.getenv('WHATSAPP_CLOUD_PHONE_ID', '')
WHATSAPP_CLOUD_API_VERSION = os.getenv('WHATSAPP_CLOUD_API_VERSION', 'v21.0')
WHATSAPP_CLOUD_INVOICE_TEMPLATE = os.getenv('WHATSAPP_CLOUD_INVOICE_TEMPLATE', '').strip()
WHATSAPP_CLOUD_INVOICE_LANGUAGE = os.getenv('WHATSAPP_CLOUD_INVOICE_LANGUAGE', 'es').strip()

EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = env_bool('EMAIL_USE_TLS', 'True')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', EMAIL_HOST_USER or 'no-reply@localhost')
TIENDA_ADMIN_BASE_URL = os.getenv('TIENDA_ADMIN_BASE_URL', '').strip()

# ====== Versión del sistema ======
# Fuente única de verdad para la versión mostrada en el pie del menú
# lateral (ver core.context_processors.version_context). Al liberar una
# nueva versión, solo se actualiza este valor — no hay ningún otro lugar
# del código con el número de versión "quemado".
ERP_NOMBRE = 'ERP Celulares'
ERP_VERSION = '1.1.0'


# ====== GLT Cloud Municipal (Fase 1: solo estructura demostrativa) ======
# Ambas banderas se apagan solas fuera de DEBUG: en producción hay que
# activarlas a propósito desde el .env. Ver municipal/README_MUNICIPAL.md.
#   MUNICIPAL_VISTA_PREVIA=True        -> muestra el menú "Gestión Municipal" a
#       todas las empresas (para revisar el diseño). Sin ella, el menú solo
#       aparece en empresas con el módulo `gestion_municipal` activo.
#   PORTAL_CIUDADANO_HABILITADO=True   -> sirve /portal/ (portal ciudadano
#       demostrativo, sin login real). Apagado = 404.
MUNICIPAL_VISTA_PREVIA = env_bool('MUNICIPAL_VISTA_PREVIA', 'True' if DEBUG else 'False')
PORTAL_CIUDADANO_HABILITADO = env_bool('PORTAL_CIUDADANO_HABILITADO', 'True' if DEBUG else 'False')

# Reparto: base HTTPS para enlaces de notificación y plantilla aprobada en Meta.
DOMICILIOS_BASE_URL = os.getenv('DOMICILIOS_BASE_URL', '')
DOMICILIOS_WHATSAPP_PLANTILLA = os.getenv('DOMICILIOS_WHATSAPP_PLANTILLA', '')
DOMICILIOS_WHATSAPP_IDIOMA = os.getenv('DOMICILIOS_WHATSAPP_IDIOMA', 'es')

DOMICILIOS_GOOGLE_MAPS_KEY = os.getenv('DOMICILIOS_GOOGLE_MAPS_KEY', '').strip()

DOMICILIOS_GEOCODER_URL = os.getenv('DOMICILIOS_GEOCODER_URL', '').strip()

# El formulario de compras envía hasta 150 líneas de factura con sus impuestos.
DATA_UPLOAD_MAX_NUMBER_FIELDS = 4000

SAAS_DIAS_AVISO_LICENCIA = 10

GOOGLE_CLIENT_ID = os.getenv('GOOGLE_CLIENT_ID', '').strip()
GOOGLE_CLIENT_SECRET = os.getenv('GOOGLE_CLIENT_SECRET', '').strip()
GOOGLE_REDIRECT_URI = os.getenv('GOOGLE_REDIRECT_URI', '').strip()
