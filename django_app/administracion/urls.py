"""
Rutas del módulo Administración, Configuración y Catálogos.
"""

from django.urls import path

from administracion import views

urlpatterns = [
    path('configuracion/', views.configuracion_sistema, name='configuracion_sistema'),
    path('landing-modulos/crear/', views.landing_modulo_crear, name='landing_modulo_crear'),
    path('landing-modulos/<int:modulo_id>/editar/', views.landing_modulo_editar, name='landing_modulo_editar'),
    path('landing-modulos/<int:modulo_id>/visibilidad/', views.landing_modulo_visibilidad, name='landing_modulo_visibilidad'),
    path('landing-modulos/<int:modulo_id>/orden/', views.landing_modulo_orden, name='landing_modulo_orden'),
    path('landing-modulos/<int:modulo_id>/eliminar/', views.landing_modulo_eliminar, name='landing_modulo_eliminar'),
    path('catalogos/', views.catalogos, name='administracion_catalogos'),
    path('catalogos/ingredientes/crear/', views.ingrediente_crear, name='admin_ingrediente_crear'),
    path('catalogos/ingredientes/<int:ingrediente_id>/eliminar/', views.ingrediente_eliminar, name='admin_ingrediente_eliminar'),
    path('catalogos/recetas/guardar/', views.receta_guardar, name='admin_receta_guardar'),
    path('catalogos/recetas/<int:plato_id>/<int:ingrediente_id>/eliminar/', views.receta_eliminar, name='admin_receta_eliminar'),
    path('catalogos/dias/crear/', views.dia_especial_crear, name='admin_dia_crear'),
    path('catalogos/dias/<int:dia_id>/eliminar/', views.dia_especial_eliminar, name='admin_dia_eliminar'),
]
