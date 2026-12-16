"""
Rutas de la aplicación Mesas.
"""

from django.urls import path

from mesas import views

urlpatterns = [
    path('', views.index, name='mesas_lista'),
    path('nueva/', views.crear, name='mesas_crear'),
    path('<int:mesa_id>/editar/', views.editar, name='mesas_editar'),
    path('<int:mesa_id>/estado/', views.cambiar_estado, name='mesas_estado'),
    path('<int:mesa_id>/eliminar/', views.eliminar, name='mesas_eliminar'),
]
