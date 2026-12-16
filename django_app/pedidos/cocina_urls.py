"""
Rutas del tablero de Cocina (dentro de la app pedidos).
"""

from django.urls import path

from pedidos import views

urlpatterns = [
    path('', views.cocina, name='cocina_tablero'),
    path('json/', views.cocina_json, name='cocina_json'),
    path('<int:pedido_id>/avanzar/', views.avanzar_estado, name='cocina_avanzar'),
]
