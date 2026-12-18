"""
Rutas de la aplicación Mesas.
"""

from django.urls import path

from mesas import views

urlpatterns = [
    path('', views.index, name='mesas_lista'),
    path('zonas/', views.zonas, name='mesas_zonas'),
    path('zonas/crear/', views.crear_zona, name='mesas_zonas_crear'),
    path('zonas/renombrar/', views.renombrar_zona, name='mesas_zonas_renombrar'),
    path('zonas/eliminar/', views.eliminar_zona, name='mesas_zonas_eliminar'),
    path('nueva/', views.crear, name='mesas_crear'),
    path('<int:mesa_id>/editar/', views.editar, name='mesas_editar'),
    path('<int:mesa_id>/estado/', views.cambiar_estado, name='mesas_estado'),
    path('<int:mesa_id>/eliminar/', views.eliminar, name='mesas_eliminar'),
]
