"""
Rutas de la aplicación Clientes.
"""

from django.urls import path

from clientes import views

urlpatterns = [
    path('', views.index, name='clientes_lista'),
    path('<int:cliente_id>/editar/', views.editar, name='clientes_editar'),
    path('<int:cliente_id>/eliminar/', views.eliminar, name='clientes_eliminar'),
]
