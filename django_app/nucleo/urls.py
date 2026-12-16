"""
Rutas del módulo núcleo y rutas base protegidas por rol hasta su fase correspondiente.
"""

from django.urls import path

from nucleo import views

urlpatterns = [
    path('', views.landing, name='landing'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('panel/', views.panel, name='panel'),
    path('salud/', views.salud, name='salud'),
]
