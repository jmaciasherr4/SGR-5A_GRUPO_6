"""
Rutas de la aplicación Menú y Categorías.
"""

from django.urls import path

from menu import views

urlpatterns = [
    path('', views.index, name='menu_lista'),
    path('nuevo/', views.crear_plato, name='menu_crear'),
    path('<int:plato_id>/editar/', views.editar_plato, name='menu_editar'),
    path('<int:plato_id>/receta/guardar/', views.receta_plato_guardar, name='menu_receta_guardar'),
    path('<int:plato_id>/receta/eliminar/<int:ingrediente_id>/', views.receta_plato_eliminar, name='menu_receta_eliminar'),
    path('<int:plato_id>/estado/', views.cambiar_estado_plato, name='menu_estado'),
    path('<int:plato_id>/eliminar/', views.eliminar_plato, name='menu_eliminar'),
    path('categorias/', views.categorias, name='menu_categorias'),
    path('categorias/<int:categoria_id>/editar/', views.editar_categoria, name='menu_categoria_editar'),
    path('categorias/<int:categoria_id>/eliminar/', views.eliminar_categoria, name='menu_categoria_eliminar'),
]
