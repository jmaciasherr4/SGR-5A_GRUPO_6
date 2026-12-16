"""
Enrutamiento principal del proyecto restaurante_web.
"""

from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path, re_path

from nucleo import views as nucleo_views

urlpatterns = [
    path('', include('nucleo.urls')),
    path('clientes/', include('clientes.urls')),
    path('mesas/', include('mesas.urls')),
    path('menu/', include('menu.urls')),
    path('pedidos/', include('pedidos.urls')),
    path('cocina/', include('pedidos.cocina_urls')),
    path('facturacion/', include('facturacion.urls')),
    path('usuarios/', include('usuarios.urls')),
    path('administracion/', include('administracion.urls')),
    path('inventario/', include('inventario.urls')),
    path('reservas/', include('reservas.urls')),
    path('reportes/', include('reportes.urls')),
]

handler404 = 'nucleo.views.error_404'

# Servir archivos multimedia subidos por el administrador únicamente en desarrollo (DEBUG=True)
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Captura amable de rutas inexistentes también en desarrollo sin exponer trazas técnicas
urlpatterns += [
    re_path(r'^.*$', nucleo_views.error_404, name='error_404'),
]
