"""
Rutas del módulo Reservas.
"""

from django.urls import path

from reservas import views

urlpatterns = [
    path('', views.index, name='reservas_lista'),
    path('disponibilidad/', views.disponibilidad_json, name='reservas_disponibilidad'),
    path('crear/', views.crear, name='reservas_crear'),
    path('cerrar-vencidas/', views.cerrar_vencidas, name='reservas_cerrar_vencidas'),
    path('<int:reserva_id>/asistencia/', views.registrar_asistencia, name='reservas_asistencia'),
]
