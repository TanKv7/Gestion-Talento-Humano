from django.urls import path
from . import views

urlpatterns = [
    # Autenticación
    path('', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # Dashboards
    path('home_admin/', views.home_admin, name='home_admin'),
    path('home_practicante/', views.home_practicante, name='home_practicante'),

    # Gestión de usuarios
    path('usuarios/', views.gestion_usuarios, name='gestion_usuarios'),
    path('usuarios/crear/<str:tipo>/', views.crear_usuario, name='crear_usuario'),
    path('usuarios/editar/<int:usuario_id>/', views.editar_usuario, name='editar_usuario'),
    path('usuarios/eliminar/<int:usuario_id>/', views.eliminar_usuario, name='eliminar_usuario'),

    # Gestión de áreas
    path('areas/crear/', views.crear_area, name='crear_area'),
    path('areas/editar/<int:area_id>/', views.editar_area, name='editar_area'),
    path('areas/eliminar/<int:area_id>/', views.eliminar_area, name='eliminar_area'),

    path('configuracion/', views.configuracion, name='configuracion'),
    path('configuracion-practicante/', views.configuracion_practicante, name='configuracion_practicante'),
]
