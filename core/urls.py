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

    # Gestión de Horarios
    path('gestion-horarios/', views.gestion_horarios, name='gestion_horarios'),
    path('gestion-horarios/aprobar-desaprobador/', views.aprobar_desaprobador_horario, name='aprobar_desaprobador_horario'),
    path('horarios/<int:usuario_id>/detalle/', views.detalle_horario, name='detalle_horario'),
    path('horario-general/', views.horario_general, name='horario_general'),
    path('horario/pdf/', views.horario_general_pdf, name='horario_general_pdf'),

     # Horario del practicante
    path('horario-practicante/', views.horario_practicante, name='horario_practicante'),
    path('registrar-horario/', views.registrar_horario, name='registrar_horario'),
    path('horario-practicante/enviar/', views.enviar_horario_coordinador, name='enviar_horario_coordinador'),
    path('horarios/crear/', views.crear_horario, name='crear_horario'),
    path('editar_horario/<int:id>/', views.editar_horario, name='editar_horario'),
    path('horarios/<int:id>/eliminar/', views.eliminar_horario, name='eliminar_horario'),

     # Gestión de Asistencia
    path('gestion-asistencias/', views.detalle_asistencias, name='detalle_asistencias'),
    path('gestion-asistencias/pdf/', views.detalle_asistencias_pdf, name='detalle_asistencias_pdf'),

     # Asistencia del practicante
    path('asistencia/', views.asistencia, name='asistencia'),
    path('asistencia/registrar_asistencia/', views.registrar_asistencia, name='registrar_asistencia'),
    path('asistencias-por-dia/', views.asistencias_por_dia, name='asistencias_por_dia'),

    # Gestión de Capacitaciones
    path('gestion-capacitaciones/', views.gestion_capacitaciones, name='gestion_capacitaciones'),
    path('gestion-capacitaciones/crear/', views.crear_capacitacion, name='crear_capacitacion'),
    path('gestion-capacitaciones/editar/<int:id>/', views.editar_capacitacion, name='editar_capacitacion'),
    path('gestion-capacitaciones/eliminar/<int:id>/', views.eliminar_capacitacion, name='eliminar_capacitacion'),
    path('gestion-capacitaciones/inscritos/<int:id>/', views.lista_inscritos_capacitacion, name='lista_inscritos_capacitacion'),
    path('gestion-capacitaciones/inscritos/<int:id>/pdf/', views.lista_inscritos_capacitacion_pdf, name='lista_inscritos_capacitacion_pdf'),

     # Capacitacion del practicante
    path('capacitaciones/', views.capacitaciones_practicante, name='capacitaciones_practicante'),

     # Configuración
    path('configuracion/', views.configuracion, name='configuracion'),
    path('configuracion-practicante/', views.configuracion_practicante, name='configuracion_practicante'),
    
]
