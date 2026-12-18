"""
Rutas del módulo Facturación.
"""

from django.urls import path

from facturacion import views

urlpatterns = [
    path('', views.index, name='facturacion_lista'),
    path('cobrar/<int:pedido_id>/', views.cobrar, name='facturacion_cobrar'),
    path('<int:factura_id>/', views.detalle, name='facturacion_detalle'),
    path('<int:factura_id>/enviar-correo/', views.enviar_correo_factura, name='facturacion_enviar_correo'),
]
