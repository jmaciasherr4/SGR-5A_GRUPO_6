"""
Rutas del módulo Usuarios y roles.
"""

from django.urls import path

from usuarios import views

urlpatterns = [
    path('', views.index, name='usuarios_lista'),
    path('nuevo/', views.crear, name='usuarios_crear'),
    path('<int:usuario_id>/editar/', views.editar, name='usuarios_editar'),
    path('<int:usuario_id>/clave/', views.restablecer_clave, name='usuarios_clave'),
    path('<int:usuario_id>/estado/', views.toggle_activo, name='usuarios_estado'),
    path('<int:usuario_id>/eliminar/', views.eliminar, name='usuarios_eliminar'),
]
