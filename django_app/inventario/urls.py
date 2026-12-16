"""
Rutas del módulo Inventario y Cierre Diario.
"""

from django.urls import path

from inventario import views

urlpatterns = [
    path('', views.index, name='inventario_lista'),
    path('reponer/', views.reponer, name='inventario_reponer'),
    path('cierre/', views.cierre_diario, name='inventario_cierre'),
    path('<int:ingrediente_id>/', views.detalle, name='inventario_detalle'),
]
