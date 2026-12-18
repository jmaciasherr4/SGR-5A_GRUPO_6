"""
Rutas del módulo Inventario y Cierre Diario.
"""

from django.urls import path

from inventario import views

urlpatterns = [
    path('', views.index, name='inventario_lista'),
    path('reponer/', views.reponer, name='inventario_reponer'),
    path('cierre/', views.cierre_diario, name='inventario_cierre'),
    path('ingrediente/crear/', views.ingrediente_crear, name='inventario_ingrediente_crear'),
    path('<int:ingrediente_id>/editar/', views.ingrediente_editar, name='inventario_ingrediente_editar'),
    path('<int:ingrediente_id>/eliminar/', views.ingrediente_eliminar, name='inventario_ingrediente_eliminar'),
    path('<int:ingrediente_id>/', views.detalle, name='inventario_detalle'),
]
