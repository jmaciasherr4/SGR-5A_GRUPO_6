"""
Rutas del módulo Pedidos.
"""

from django.urls import path

from pedidos import views

urlpatterns = [
    path('', views.index, name='pedidos_lista'),
    path('nuevo/', views.nuevo, name='pedidos_nuevo'),
    path('<int:pedido_id>/', views.detalle, name='pedidos_detalle'),
    path('<int:pedido_id>/item/agregar/', views.agregar_item, name='pedidos_item_agregar'),
    path('<int:pedido_id>/item/<int:detalle_id>/cantidad/', views.actualizar_cantidad_item, name='pedidos_item_cantidad'),
    path('<int:pedido_id>/item/<int:detalle_id>/eliminar/', views.eliminar_item, name='pedidos_item_eliminar'),
    path('<int:pedido_id>/cancelar/', views.cancelar, name='pedidos_cancelar'),
    path('<int:pedido_id>/entregar/', views.entregar, name='pedidos_entregar'),
]
