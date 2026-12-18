"""
Rutas del módulo Reportes.
"""

from django.urls import path

from reportes import views

urlpatterns = [
    path('', views.index, name='reportes_index'),
    path('predicciones/', views.predicciones, name='reportes_predicciones'),
]
