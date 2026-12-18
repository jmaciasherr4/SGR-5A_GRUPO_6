"""
Configuración de Django para el proyecto Restaurante Web.
Lee las credenciales y parámetros de entorno exclusivamente desde .env.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Directorio base de la aplicación Django (django_app/)
BASE_DIR = Path(__file__).resolve().parent.parent

# Cargar variables de entorno desde django_app/.env
load_dotenv(BASE_DIR / '.env')

# Clave secreta y modo de depuración controlados por .env
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY', 'clave-temporal-solo-desarrollo-local')
DEBUG = os.getenv('DJANGO_DEBUG', 'False').strip().lower() in ('1', 'true', 'yes', 'si')

ALLOWED_HOSTS = [
    h.strip()
    for h in os.getenv('DJANGO_ALLOWED_HOSTS', '127.0.0.1,localhost').split(',')
    if h.strip()
]

# Mostrar cuentas de prueba en login (por defecto desactivado)
MOSTRAR_CUENTAS_PRUEBA = os.getenv('MOSTRAR_CUENTAS_PRUEBA', 'false').strip().lower() in ('1', 'true', 'yes', 'si')

# Aplicaciones instaladas: sin django.contrib.auth, admin ni contenttypes.
# Al ejecutar migrate solo se crean django_session y django_migrations.
INSTALLED_APPS = [
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'nucleo',
    'clientes',
    'mesas',
    'menu',
    'pedidos',
    'facturacion',
    'usuarios',
    'administracion',
    'inventario',
    'reservas',
    'reportes',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'nucleo.middleware.UsuarioSesionMiddleware',
]

ROOT_URLCONF = 'restaurante_web.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.messages.context_processors.messages',
                'nucleo.configuracion.configuracion_sitio',
            ],
        },
    },
]

WSGI_APPLICATION = 'restaurante_web.wsgi.application'

# Base de datos PostgreSQL (Docker local o Supabase según .env)
DB_SSLMODE = os.getenv('DB_SSLMODE', 'prefer').strip()
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_DATABASE', 'restaurante'),
        'USER': os.getenv('DB_USERNAME', 'restaurante_user'),
        'PASSWORD': os.getenv('DB_PASSWORD', ''),
        'HOST': os.getenv('DB_HOST', '127.0.0.1'),
        'PORT': os.getenv('DB_PORT', '5434'),
        'OPTIONS': {
            'sslmode': DB_SSLMODE,
        } if DB_SSLMODE else {},
    }
}

# Sesiones y cookies seguras
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
MESSAGE_STORAGE = 'django.contrib.messages.storage.session.SessionStorage'
CSRF_FAILURE_VIEW = 'nucleo.views.csrf_error_view'

# Internacionalización: Ecuador (America/Guayaquil)
LANGUAGE_CODE = 'es-ec'
TIME_ZONE = 'America/Guayaquil'
USE_I18N = True
USE_TZ = True

# Archivos estáticos y multimedia
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Correo electrónico para comprobantes (por defecto consola en desarrollo)
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend').strip()
EMAIL_HOST = os.getenv('EMAIL_HOST', 'localhost').strip()
try:
    EMAIL_PORT = int(os.getenv('EMAIL_PORT', '587').strip())
except ValueError:
    EMAIL_PORT = 587
EMAIL_HOST_USER = os.getenv('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = os.getenv('EMAIL_HOST_PASSWORD', '').strip()
EMAIL_USE_TLS = os.getenv('EMAIL_USE_TLS', 'True').strip().lower() in ('1', 'true', 'yes', 'si')
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL', 'no-reply@restaurante.local').strip()

# Registro básico de errores sin exponer detalles sensibles en consola/logs
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
}
