import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth import update_session_auth_hash
from django.contrib import messages
import core.models as m
from django.db.models import Q
from .forms import CoordinadorEdicionForm, PracticanteEdicionForm, AreaForm, CoordinadorForm, PracticanteForm, ConfiguracionForm, HorarioForm
from datetime import datetime, date, time, timedelta
from django.views.decorators.http import require_POST
from django.core.serializers.json import DjangoJSONEncoder
import json
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Max, F, ExpressionWrapper, DurationField
from collections import defaultdict
from django.template.loader import render_to_string
from weasyprint import HTML
import qrcode
import base64
import requests
from io import BytesIO
from datetime import datetime
from django.core.cache import cache
import pytz
import secrets

def es_coordinador(user):
    return user.rol == "COORDINADOR" and hasattr(user, "coordinador")

def es_practicante(user):
    return user.rol == "PRACTICANTE" and hasattr(user, "practicante")

# LOGIN
def login_view(request):
    error = None
    next_url = request.GET.get('next')  # ← Capturamos el parámetro "next"

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            if user.is_active:
                login(request, user)

                # 🔁 Si hay una URL "next", redirigimos allí
                if next_url:
                    return redirect(next_url)

                # Redirigir según el rol
                if user.rol == "COORDINADOR":
                    if hasattr(user, "coordinador"):
                        if user.coordinador.nivel_acceso in ["ADMIN", "SUPERVISOR"]:
                            return redirect('home_admin')
                elif user.rol == "PRACTICANTE":
                    return redirect('home_practicante')

                return redirect('home_admin')

            else:
                error = "Tu cuenta está desactivada."
        else:
            error = "Usuario o contraseña incorrectos."

    # Enviamos 'next' también al template por si se necesita en el form action
    return render(request, 'core/login.html', {'error': error, 'next': next_url})

# LOGOUT
def logout_view(request):
    logout(request)
    return redirect('login')

# VISTA PRINCIPAL (COORDINADOR: ADMIN o SUPERVISOR)
@login_required
@user_passes_test(lambda u: u.rol == "COORDINADOR" and hasattr(u, "coordinador"))
def home_admin(request):
    coordinador = request.user.coordinador  # accede al perfil Coordinador

    context = {
        "usuario": request.user,
        "nivel_acceso": coordinador.nivel_acceso,  # puede ser ADMIN o SUPERVISOR
        "tiene_datos": False,
        "todos_los_usuarios": m.Usuario.objects.all(),
    }

    return render(request, "core/admin_dashboard.html", context)

# VISTA PRINCIPAL (PRACTICANTE)
@login_required
@user_passes_test(es_practicante)
def home_practicante(request):
    usuario = request.user
    context = {
        "usuario": usuario, 
        "mes_actual": date.today().strftime("%Y-%m"),  
        # Datos vacíos para mostrar la pantalla "sin registros"
        "total_asistencias": 0,
        "tardanzas": 0,
        "faltas": 0,
        "salidas_anticipadas": 0,
        "puntualidad": 0,
        "labels_asistencia": [],
        "data_asistencia": [],
        "data_tardanzas": [],
        "data_faltas": [],
    }

    return render(request, "core/home_practicante.html", context)

# Gestión de usuarios
@login_required
@user_passes_test(es_coordinador)
def gestion_usuarios(request):
    user = request.user

    # Obtener las áreas dependiendo del nivel de acceso del coordinador
    if user.coordinador.nivel_acceso == "ADMIN":
        areas = m.Area.objects.all().order_by('id')
    else:
        areas = m.Area.objects.filter(creado_por=user.coordinador).order_by('id')

    if user.coordinador.nivel_acceso == "ADMIN":
        usuarios = m.Usuario.objects.exclude(id=user.id).order_by('id')
    else:
        usuarios = m.Usuario.objects.filter(
            rol="PRACTICANTE",
            practicante__area__creado_por=user.coordinador
        ).exclude(id=user.id).distinct().order_by('id')

    # Pasar tanto 'areas' como 'usuarios' al contexto
    return render(request, 'core/gestion_usuarios.html', {'records': usuarios, 'areas': areas, 'usuario': user})

@login_required
@user_passes_test(es_coordinador)
def crear_usuario(request, tipo):
    # Verificar si el tipo de usuario es válido
    if tipo not in ['coordinador', 'practicante']:
        messages.error(request, "Tipo de usuario no válido.")
        return redirect('gestion_usuarios')

    # Definir el formulario según el tipo de usuario
    form_class = CoordinadorForm if tipo == "coordinador" else PracticanteForm

    if request.method == "POST":
        form = form_class(request.POST)

        # Limitar áreas si es SUPERVISOR y es practicante
        if tipo == "practicante" and hasattr(request.user, 'coordinador') and request.user.coordinador.nivel_acceso == "SUPERVISOR":
            form.fields['area'].queryset = m.Area.objects.filter(creado_por=request.user.coordinador)

        form.instance.rol = tipo.upper()  # Convertir el valor del rol a mayúsculas (COORDINADOR o PRACTICANTE)

        if form.is_valid():
            usuario_creado = form.save()  # Guardamos el usuario

            # Lógica para enviar correo si es necesario
            messages.success(request, f"{tipo.capitalize()} creado correctamente.")
            return redirect('gestion_usuarios')  # Redirigir a la gestión de usuarios después de la creación
        else:
            # Si el formulario no es válido, mostrar errores
            messages.error(request, f"Hubo un error al crear el usuario: {form.errors}")
    else:
        form = form_class()

        # Si el usuario es un coordinador con nivel "SUPERVISOR", limitamos las áreas para los practicantes
        if tipo == "practicante" and hasattr(request.user, 'coordinador') and request.user.coordinador.nivel_acceso == "SUPERVISOR":
            form.fields['area'].queryset = m.Area.objects.filter(creado_por=request.user.coordinador)

        form.instance.rol = tipo.upper()  # Asignamos el valor 'COORDINADOR' o 'PRACTICANTE' en mayúsculas

    return render(request, 'core/crear_usuario.html', {'form': form, 'tipo': tipo})

@login_required
@user_passes_test(es_coordinador)
def editar_usuario(request, usuario_id):
    user_obj = get_object_or_404(m.Usuario, id=usuario_id)

    if user_obj.rol == "COORDINADOR":
        form_class = CoordinadorEdicionForm
        tipo = "coordinador"
    else:
        tipo = "practicante"
        # 🔹 Asegurar que exista el objeto Practicante
        if not hasattr(user_obj, 'practicante'):
            m.Practicante.objects.create(usuario=user_obj)
        form_class = PracticanteEdicionForm

    if request.method == "POST":
        form = form_class(request.POST, instance=user_obj)
        if form.is_valid():
            form.instance.rol = tipo.upper()  # asegurar que rol no cambie
            form.save()
            messages.success(request, f"{tipo.capitalize()} actualizado correctamente.")
            return redirect('gestion_usuarios')
    else:
        form = form_class(instance=user_obj)

    return render(request, 'core/editar_usuario.html', {
        'form': form,
        'tipo': tipo,
        'nombre_usuario': user_obj.username,
        'usuario_id': user_obj.id,
        'usuario': user_obj,
    })


@login_required
@user_passes_test(es_coordinador)
def eliminar_usuario(request, usuario_id):
    user_obj = get_object_or_404(m.Usuario, id=usuario_id)
    tipo = "coordinador" if user_obj.rol == "COORDINADOR" else "practicante"

    if request.method == "POST":
        user_obj.delete()
        messages.success(request, f"{tipo.capitalize()} eliminado correctamente.")
        return redirect('gestion_usuarios')

    return render(request, 'core/eliminar_usuario.html', {'tipo': tipo, 'nombre_usuario': user_obj.username})

@login_required
@user_passes_test(es_coordinador)
def crear_area(request):
    if request.method == "POST":
        form = AreaForm(request.POST)
        if form.is_valid():
            area = form.save(commit=False)
            area.creado_por = request.user.coordinador
            area.save()
            messages.success(request, "Área creada correctamente.")
            return redirect('gestion_usuarios')
    else:
        form = AreaForm()
    return render(request, 'core/crear_area.html', {'form': form})

@login_required
@user_passes_test(es_coordinador)
def editar_area(request, area_id):
    # Obtener el área correspondiente al ID
    area = get_object_or_404(m.Area, id=area_id)

    # Crear el formulario y pasarle los datos del área
    if request.method == 'POST':
        form = AreaForm(request.POST, instance=area)
        if form.is_valid():
            form.save()
            messages.success(request, "Área actualizada correctamente.")
            return redirect('gestion_usuarios')
    else:
        form = AreaForm(instance=area)

    return render(request, 'core/editar_area.html', {'form': form, 'area': area, 'area_id': area.id, 'nombre_area': area.nombre})

@login_required
@user_passes_test(es_coordinador)
def eliminar_area(request, area_id):
    area = get_object_or_404(m.Area, id=area_id)

    if request.method == "POST":
        area.delete()
        messages.success(request, "Área eliminada correctamente.")
        return redirect('gestion_usuarios')

    return render(request, 'core/eliminar_area.html', {'nombre_area': area.nombre})

@login_required
@user_passes_test(lambda u: hasattr(u, 'coordinador'))
def configuracion(request):
    user = request.user

    if request.method == "POST":
        form_type = request.POST.get('form_type')

        # 🔹 Si es formulario de datos personales
        if form_type == "datos_personales":
            form = ConfiguracionForm(request.POST, instance=user)

            if form.is_valid():
                form.save()
                messages.success(request, "Datos personales actualizados correctamente.")
                return redirect('configuracion')

        # 🔹 Si es formulario de cambio de contraseña
        elif form_type == "cambiar_contraseña":
            form = ConfiguracionForm(instance=user)  # No se sobrescribe el resto de los datos

            password_actual = request.POST.get('password_actual')
            nueva_password = request.POST.get('nueva_password')
            confirmar_password = request.POST.get('confirmar_password')

            # Validar campos vacíos
            if not password_actual or not nueva_password or not confirmar_password:
                messages.error(request, "Por favor, completa todos los campos de contraseña.")
                return redirect('configuracion')

            # Validar contraseña actual
            if not user.check_password(password_actual):
                messages.error(request, "La contraseña actual no es correcta.")
                return redirect('configuracion')

            # Validar coincidencia
            if nueva_password != confirmar_password:
                messages.error(request, "Las nuevas contraseñas no coinciden.")
                return redirect('configuracion')

            # Validar complejidad
            if not re.match(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&]).{8,}$', nueva_password):
                messages.error(request, "La nueva contraseña no cumple con los requisitos de seguridad.")
                return redirect('configuracion')

            # Guardar nueva contraseña (cifrada automáticamente)
            user.set_password(nueva_password)
            user.save()

            # Mantener sesión activa
            update_session_auth_hash(request, user)

            messages.success(request, "Contraseña actualizada correctamente.")
            return redirect('configuracion')

    else:
        form = ConfiguracionForm(instance=user)

    return render(request, 'core/configuracion.html', {'form': form})

#----------PRACTICANTES-----------------------
@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def configuracion_practicante(request):
    user = request.user

    if request.method == "POST":
        form_type = request.POST.get('form_type')

        # 🔹 Actualizar datos personales
        if form_type == "datos_personales":
            form = ConfiguracionForm(request.POST, instance=user)
            if form.is_valid():
                form.save()
                messages.success(request, "Datos personales actualizados correctamente.")
                return redirect('configuracion_practicante')

        # 🔹 Cambiar contraseña
        elif form_type == "cambiar_contraseña":
            password_actual = request.POST.get('password_actual')
            nueva_password = request.POST.get('nueva_password')
            confirmar_password = request.POST.get('confirmar_password')

            if not password_actual or not nueva_password or not confirmar_password:
                messages.error(request, "Por favor completa todos los campos.")
                return redirect('configuracion_practicante')

            if not user.check_password(password_actual):
                messages.error(request, "La contraseña actual no es correcta.")
                return redirect('configuracion_practicante')

            if nueva_password != confirmar_password:
                messages.error(request, "Las nuevas contraseñas no coinciden.")
                return redirect('configuracion_practicante')

            if not re.match(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&]).{8,}$', nueva_password):
                messages.error(request, "La nueva contraseña no cumple los requisitos de seguridad.")
                return redirect('configuracion_practicante')

            user.set_password(nueva_password)
            user.save()
            update_session_auth_hash(request, user)
            messages.success(request, "Contraseña actualizada correctamente.")
            return redirect('configuracion_practicante')

    else:
        form = ConfiguracionForm(instance=user)

    return render(request, 'core/configuracion_practicante.html', {'form': form})

#----------HORARIOS-----------------------
@login_required
@user_passes_test(es_coordinador)
def gestion_horarios(request):

    user = request.user
    coord = user.coordinador

    # === FILTRO BASE SEGÚN NIVEL ===
    if coord.nivel_acceso == "ADMIN":
        filtro_practicantes = m.Practicante.objects.all()
    else:
        filtro_practicantes = m.Practicante.objects.filter(
            area__isnull=False,
            area__creado_por=coord
        )

    # ---------------------------------------------------------------------
    # PENDIENTES
    horarios_pendientes = m.Horario.objects.filter(
        estado='PENDIENTE',
        practicante__horario_enviado=True,
        practicante__in=filtro_practicantes
    ).select_related(
        'practicante', 
        'practicante__usuario'
    )

    horarios_pendientes_por_practicante = {}
    for h in horarios_pendientes:
        horarios_pendientes_por_practicante.setdefault(h.practicante, []).append(h)

    # ---------------------------------------------------------------------
    # APROBADOS
    horarios_aprobados = m.Horario.objects.filter(
        estado='APROBADO',
        practicante__in=filtro_practicantes
    ).select_related(
        'practicante',
        'practicante__usuario'
    )

    horarios_aprobados_por_practicante = {}
    for h in horarios_aprobados:
        horarios_aprobados_por_practicante.setdefault(h.practicante, []).append(h)

    # ---------------------------------------------------------------------
    # RECHAZADOS
    horarios_desaprobados = m.Horario.objects.filter(
        estado='RECHAZADO',
        practicante__in=filtro_practicantes
    ).select_related(
        'practicante',
        'practicante__usuario'
    )

    horarios_desaprobados_por_practicante = {}
    for h in horarios_desaprobados:
        horarios_desaprobados_por_practicante.setdefault(h.practicante, []).append(h)

    # ---------------------------------------------------------------------
    # PRACTICANTES SIN ENVIAR (solo los del coordinador)
    practicantes_sin_enviar = filtro_practicantes.filter(
        horarios__isnull=False,
        horario_enviado=False
    ).distinct()

    # ---------------------------------------------------------------------
    # PRACTICANTES SIN NINGÚN BLOQUE
    practicantes_sin_horario = filtro_practicantes.filter(
        horarios__isnull=True
    )

    # ---------------------------------------------------------------------

    context = {
        'horarios_pendientes_por_practicante': horarios_pendientes_por_practicante,
        'horarios_aprobados_por_practicante': horarios_aprobados_por_practicante,
        'horarios_desaprobados_por_practicante': horarios_desaprobados_por_practicante,
        'practicantes_sin_enviar': practicantes_sin_enviar,
        'practicantes_sin_horario': practicantes_sin_horario,
    }

    return render(request, 'core/gestion_horarios.html', context)

@login_required
@user_passes_test(es_coordinador)
def detalle_horario(request, usuario_id):
    usuario = get_object_or_404(m.Usuario, id=usuario_id)
    practicante = usuario.practicante
    eventos = []

    horarios = m.Horario.objects.filter(practicante=practicante)
    total_horas_ja = 0.0

    DIA_MAP = {'LUNES': 0, 'MARTES': 1, 'MIÉRCOLES': 2, 'JUEVES': 3,
               'VIERNES': 4, 'SÁBADO': 5, 'DOMINGO': 6}
    dias_presenciales = [d.upper() for d in practicante.dias_presenciales] if practicante.dias_presenciales else []

    # Semana actual
    today = date.today()
    start_week = today - timedelta(days=today.weekday())

    for h in horarios:
        nombre_tipo = h.tipo_horario.nombre_tipo.strip().upper()
        presencial = False
        color = '#9E9E9E'

        dia_offset = DIA_MAP.get(h.dia.upper(), 0)
        event_date = start_week + timedelta(days=dia_offset)

        start_iso = datetime.combine(event_date, h.hora_entrada).isoformat()
        end_iso = datetime.combine(event_date, h.hora_salida).isoformat()

        if nombre_tipo == 'JA':
            if h.dia.upper() in dias_presenciales:
                color = '#1E3A8A'
                presencial = True
            else:
                color = '#4F8DF5'
            total_horas_ja += (h.hora_salida.hour + h.hora_salida.minute/60) - (h.hora_entrada.hour + h.hora_entrada.minute/60)
        elif nombre_tipo == 'LABORALES':
            color = '#43A047'
        elif nombre_tipo == 'CLASE':
            color = '#FB8C00'

        eventos.append({
            'id': h.id,
            'title': h.tipo_horario.get_nombre_tipo_display(),
            'start': start_iso,
            'end': end_iso,
            'backgroundColor': color,
            'borderColor': color,
            'textColor': 'white',
            'presencial': presencial,
            'tipo': nombre_tipo,
        })

    return render(request, 'core/detalle_horario.html', {
        'usuario': usuario,
        'eventos': eventos,
        'eventos_json': json.dumps(eventos),
        'total_horas_ja': round(total_horas_ja, 2),
        'horario_enviado': practicante.horario_enviado,
        'tipos_horario': m.TipoHorario.objects.all(),
    })

@require_POST
@login_required
@user_passes_test(es_coordinador)
def aprobar_desaprobador_horario(request):
    usuario_id = request.POST.get('usuario')
    nuevo_estado = request.POST.get('nuevo_estado')
    motivo = request.POST.get('motivo', '')
    modo_masivo = request.POST.get('modo_masivo', '0') == '1'

    # ✅ Validar estado antes de actualizar
    if nuevo_estado.upper() not in ['APROBADO', 'RECHAZADO']:
        return redirect('gestion_horarios')

    usuario = get_object_or_404(m.Usuario, id=usuario_id)
    practicante = usuario.practicante

    # ✅ Obtener los horarios del practicante
    horarios = m.Horario.objects.filter(practicante=practicante)

    for h in horarios:
        h.estado = nuevo_estado.upper()
        if nuevo_estado.upper() == 'RECHAZADO':
            h.motivo = motivo
        else:
            h.motivo = ""  # Limpiar motivo si fue aprobado
        h.save()

    # ✅ Actualizar estado de envío del practicante
    if nuevo_estado.upper() == 'RECHAZADO':
        practicante.horario_enviado = False  # permite reenviar
    else:
        practicante.horario_enviado = True   # aprobado = no editable
    practicante.save()

    return redirect('gestion_horarios')

def hora_to_time(hora_str):
    """Convierte '08:00' a objeto time"""
    h, m = map(int, hora_str.split(":"))
    return time(h, m)

@login_required
@user_passes_test(es_coordinador)
def horario_general(request):

    user = request.user
    coord = user.coordinador

    dias_semana = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    horas = [
        "07:00 a 08:00","08:00 a 09:00","09:00 a 10:00","10:00 a 11:00",
        "11:00 a 12:00","12:00 a 13:00","13:00 a 14:00","14:00 a 15:00",
        "15:00 a 16:00","16:00 a 17:00","17:00 a 18:00","18:00 a 19:00",
        "19:00 a 20:00","20:00 a 21:00","21:00 a 22:00"
    ]

    # ==========================================================
    #   🔥 FILTRO BASE SEGÚN NIVEL DE ACCESO DEL COORDINADOR
    # ==========================================================
    if coord.nivel_acceso == "ADMIN":
        filtro_practicantes = m.Practicante.objects.all()
    else:
        filtro_practicantes = m.Practicante.objects.filter(
            area__isnull=False,
            area__creado_por=coord
        )
        
    # ==========================================================
    #   🔥 SOLO HORARIOS APROBADOS + SOLO DE PRACTICANTES AUTORIZADOS
    # ==========================================================
    horarios = (
        m.Horario.objects
        .filter(
            tipo_horario__nombre_tipo="JA",
            estado="APROBADO",
            practicante__in=filtro_practicantes
        )
        .select_related("practicante__usuario", "practicante__area")
    )

    tabla = defaultdict(lambda: defaultdict(list))

    # ==========================================================
    #   COLORES PARA ÁREAS (SOLO ÁREAS DEL COORDINADOR)
    # ==========================================================
    colores = ["#007bff", "#dc3545", "#28a745", "#ffc107", "#6f42c1"]
    areas_dict = {}
    areas_list = []

    if coord.nivel_acceso == "ADMIN":
        areas_iter = m.Area.objects.all()
    else:
        areas_iter = m.Area.objects.filter(creado_por=coord)

    for idx, area in enumerate(areas_iter):
        color = colores[idx % len(colores)]
        areas_dict[area.nombre] = {"color": color}
        areas_list.append({"nombre": area.nombre, "color": color})

    # ==========================================================
    #   MAPEO DE HORARIOS A LA TABLA
    # ==========================================================
    for h in horarios:
        p = h.practicante
        u = p.usuario  
        nombre_completo = f"{u.nombre} {u.apellido}"
        dia = h.dia.capitalize()

        for hora_rango in horas:
            inicio_str, fin_str = hora_rango.split(" a ")
            inicio = hora_to_time(inicio_str)
            fin = hora_to_time(fin_str)

            if (h.hora_entrada < fin and h.hora_salida > inicio):
                tabla[dia][hora_rango].append(nombre_completo)

        # Color basado en su área
        if p.area and p.area.nombre in areas_dict:
            areas_dict[nombre_completo] = {"color": areas_dict[p.area.nombre]["color"]}
        else:
            areas_dict[nombre_completo] = {"color": "#6c757d"}

    context = {
        "dias_semana": dias_semana,
        "horas": horas,
        "tabla": tabla,
        "areas": areas_dict,
        "areas_list": areas_list,
    }

    return render(request, "core/horario_general.html", context)

@login_required
@user_passes_test(es_coordinador)
def horario_general_pdf(request):

    user = request.user
    coord = user.coordinador

    # Días y celdas de hora de la tabla
    dias_semana = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    horas = [
        "07:00 a 08:00","08:00 a 09:00","09:00 a 10:00","10:00 a 11:00",
        "11:00 a 12:00","12:00 a 13:00","13:00 a 14:00","14:00 a 15:00",
        "15:00 a 16:00","16:00 a 17:00","17:00 a 18:00","18:00 a 19:00",
        "19:00 a 20:00","20:00 a 21:00","21:00 a 22:00"
    ]

    # ==========================================================
    #   FILTRAR PRACTICANTES SEGÚN NIVEL DE ACCESO
    # ==========================================================
    if coord.nivel_acceso == "ADMIN":
        filtro_practicantes = m.Practicante.objects.all()
    else:
        filtro_practicantes = m.Practicante.objects.filter(
            area__isnull=False,
            area__creado_por=coord
        )

    # ==========================================================
    #   HORARIOS APROBADOS, SOLO DE PRACTICANTES PERMITIDOS
    # ==========================================================
    horarios = (
        m.Horario.objects
        .filter(
            tipo_horario__nombre_tipo="JA",
            estado="APROBADO",
            practicante__in=filtro_practicantes
        )
        .select_related("practicante__usuario", "practicante__area")
    )

    tabla = defaultdict(lambda: defaultdict(list))

    # ==========================================================
    #   COLORES PARA ÁREAS (solo áreas del coordinador)
    # ==========================================================
    colores = ["#007bff", "#dc3545", "#28a745", "#ffc107", "#6f42c1"]
    areas_dict = {}
    areas_list = []

    if coord.nivel_acceso == "ADMIN":
        areas_iter = m.Area.objects.all()
    else:
        areas_iter = m.Area.objects.filter(creado_por=coord)

    for idx, area in enumerate(areas_iter):
        color = colores[idx % len(colores)]
        areas_dict[area.nombre] = {"color": color}
        areas_list.append({"nombre": area.nombre, "color": color})

    # ==========================================================
    #   MAPEO DE HORARIOS A LA TABLA
    # ==========================================================
    for h in horarios:
        p = h.practicante
        u = p.usuario  
        nombre_completo = f"{u.nombre} {u.apellido}"
        dia = h.dia.capitalize()

        for hora_rango in horas:
            inicio_str, fin_str = hora_rango.split(" a ")
            inicio = hora_to_time(inicio_str)
            fin = hora_to_time(fin_str)

            if (h.hora_entrada < fin and h.hora_salida > inicio):
                tabla[dia][hora_rango].append(nombre_completo)

        # Color por área
        if p.area and p.area.nombre in areas_dict:
            areas_dict[nombre_completo] = {"color": areas_dict[p.area.nombre]["color"]}
        else:
            areas_dict[nombre_completo] = {"color": "#6c757d"}

    # Render Template HTML
    html_string = render_to_string(
        "core/horario_general.html",
        {
            "dias_semana": dias_semana,
            "horas": horas,
            "tabla": tabla,
            "areas": areas_dict,
            "areas_list": areas_list,
            "pdf": True  
        }
    )

    # Generar PDF
    pdf_file = HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf()

    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="horario_general.pdf"'
    return response
    
@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def horario_practicante(request):
    usuario = request.user
    practicante = usuario.practicante
    eventos = []

    DIA_MAP = {
        'LUNES': 1, 'MARTES': 2, 'MIÉRCOLES': 3, 'JUEVES': 4,
        'VIERNES': 5, 'SÁBADO': 6, 'DOMINGO': 0,
    }

    dias_presenciales = [d.upper() for d in practicante.dias_presenciales] if practicante.dias_presenciales else []

    horarios = m.Horario.objects.filter(practicante=practicante)
    total_horas_ja = 0

    # 🔹 Revisar si hay bloques rechazados
    hay_rechazados = horarios.filter(estado="RECHAZADO").exists()
    ultimo_rechazado = horarios.filter(estado="RECHAZADO").exclude(motivo__exact='').last()
    motivos_rechazo = [ultimo_rechazado.motivo] if ultimo_rechazado else []

    # 🔹 Crear eventos
    for h in horarios:
        entrada_dt = datetime.combine(date.today(), h.hora_entrada)
        salida_dt = datetime.combine(date.today(), h.hora_salida)
        duracion_horas = (salida_dt - entrada_dt).total_seconds() / 3600

        nombre_tipo = h.tipo_horario.nombre_tipo.strip().upper()
        presencial = False
        color = '#9E9E9E'

        if nombre_tipo == 'JA':
            total_horas_ja += duracion_horas
            if h.dia.upper() in dias_presenciales:
                color = '#1E3A8A'
                presencial = True
            else:
                color = '#4F8DF5'
        elif nombre_tipo == 'LABORALES':
            color = '#43A047'
        elif nombre_tipo == 'CLASE':
            color = '#FB8C00'

        eventos.append({
            'id': h.id,
            'title': f"{h.tipo_horario.get_nombre_tipo_display()}",
            'daysOfWeek': [DIA_MAP.get(h.dia.upper(), 1)],
            'startTime': h.hora_entrada.strftime('%H:%M:%S'),
            'endTime': h.hora_salida.strftime('%H:%M:%S'),
            'backgroundColor': color,
            'borderColor': color,
            'textColor': 'white',
            'presencial': presencial,
            'tipo': nombre_tipo,
        })

    # ⚠️ Primero definimos el estado general del horario
    if not horarios.exists():
        estado_horario = "pendiente"  # No tiene horarios creados
    elif horarios.filter(estado="APROBADO").exists():
        estado_horario = "aprobado"
    elif hay_rechazados:
        estado_horario = "rechazado"
    elif practicante.horario_enviado:
        estado_horario = "enviado"
    else:
        estado_horario = "pendiente"
    # 🔹 Editable si no ha sido enviado o fue rechazado
    editable = (not practicante.horario_enviado) or hay_rechazados

    # 🔹 Puede enviar si cumple horas JA mínimas y no está aprobado
    puede_enviar = (
        total_horas_ja >= 23.5 and
        (not practicante.horario_enviado or hay_rechazados or estado_horario == "rechazado") and
        estado_horario != "aprobado"
    )

    return render(request, 'core/horario-practicante.html', {
        'eventos': eventos,
        'eventos_json': json.dumps(eventos),
        'total_horas_ja': round(total_horas_ja, 2),
        'tipos_horario': m.TipoHorario.objects.all(),
        'puede_enviar': puede_enviar,
        'editable': editable,
        'estado_horario': estado_horario,
        'horario_enviado': practicante.horario_enviado,
        'hay_rechazados': hay_rechazados,
        'motivos_rechazo': motivos_rechazo,
    })

@login_required 
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def registrar_horario(request):
    usuario = request.user
    practicante = usuario.practicante

    # ⚡ Forzar horario_enviado a False al registrar nuevos bloques
    practicante.horario_enviado = False
    practicante.save()

    # Obtener o crear tipos de horario
    tipo_clase, _ = m.TipoHorario.objects.get_or_create(nombre_tipo='CLASE')
    tipo_laboral, _ = m.TipoHorario.objects.get_or_create(nombre_tipo='LABORALES')
    tipo_ja, _ = m.TipoHorario.objects.get_or_create(nombre_tipo='JA')

    dias_semana = ['LUNES','MARTES','MIÉRCOLES','JUEVES','VIERNES','SÁBADO','DOMINGO']

    if request.method == "POST":
        errores = []
        total_ja_minutos = 0
        bloques_clase, bloques_laboral, bloques_ja = [], [], []

        # Solo se pueden editar bloques PENDIENTE si aún no se envió el horario
        if not practicante.horario_enviado:
            m.Horario.objects.filter(practicante=practicante, estado='PENDIENTE').delete()

        # Procesar bloques enviados en el formulario
        for tipo, prefix in [(tipo_clase, 'clase'), (tipo_laboral, 'laboral'), (tipo_ja, 'ja')]:
            for key in request.POST:
                if key.startswith(f'{prefix}_dia_'):
                    index = key.split('_')[-1]
                    dia = request.POST.get(f'{prefix}_dia_{index}')
                    entrada_str = request.POST.get(f'{prefix}_entrada_{index}')
                    salida_str = request.POST.get(f'{prefix}_salida_{index}')

                    if not (dia and entrada_str and salida_str):
                        continue

                    entrada = datetime.strptime(entrada_str, "%H:%M").time()
                    salida = datetime.strptime(salida_str, "%H:%M").time()

                    # Validación general
                    if salida <= entrada:
                        errores.append(f"Bloque {prefix} #{index}: la hora de entrada debe ser menor que la de salida.")
                        continue

                    # Validaciones exclusivas JA
                    if tipo == tipo_ja:
                        if (time(13,0) <= entrada <= time(13,59)) or (time(13,1) <= salida <= time(14,0)):
                            errores.append(f"Bloque JA #{index}: horario no permitido entre 13:00 y 14:00.")
                            continue

                        duracion = datetime.combine(datetime.today(), salida) - datetime.combine(datetime.today(), entrada)
                        if duracion < timedelta(hours=1, minutes=30):
                            errores.append(f"Bloque JA #{index}: duración mínima 1h30.")
                            continue

                        total_ja_minutos += duracion.total_seconds() / 60

                    # Guardar bloque como PENDIENTE
                    m.Horario.objects.create(
                        practicante=practicante,
                        tipo_horario=tipo,
                        dia=dia,
                        hora_entrada=entrada,
                        hora_salida=salida,
                        bloque=index,
                        estado='PENDIENTE'
                    )

                    bloque_data = {'dia': dia, 'entrada': entrada_str, 'salida': salida_str}
                    if prefix == 'clase': bloques_clase.append(bloque_data)
                    elif prefix == 'laboral': bloques_laboral.append(bloque_data)
                    elif prefix == 'ja': bloques_ja.append(bloque_data)

        if errores:
            for e in errores:
                messages.error(request, e)
            return render(request, 'core/registrar-horario.html', {
                'dias_semana': dias_semana,
                'bloques_clase': bloques_clase,
                'bloques_laboral': bloques_laboral,
                'bloques_ja': bloques_ja,
            })

        messages.success(request, "Horario registrado correctamente.")
        return redirect('horario_practicante')

    # GET → mostrar formulario vacío
    return render(request, 'core/registrar-horario.html', {
        'dias_semana': dias_semana,
        'bloques_clase': [],
        'bloques_laboral': [],
        'bloques_ja': [],
    })

@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def enviar_horario_coordinador(request):
    usuario = request.user
    practicante = usuario.practicante

    if practicante.horario_enviado:
        messages.warning(request, "⚠️ Ya enviaste tu horario. No puedes enviarlo nuevamente.")
        return redirect('horario_practicante')

    horarios = m.Horario.objects.filter(practicante=practicante)

    # Calcular total de horas JA
    total_horas_ja = sum(
        (datetime.combine(date.today(), h.hora_salida) - datetime.combine(date.today(), h.hora_entrada)).total_seconds() / 3600
        for h in horarios.filter(tipo_horario__nombre_tipo='JA')
    )

    if total_horas_ja < 23.5:
        messages.error(
            request,
            f"Debes completar al menos 23.5 horas JA antes de enviar tu horario. Total actual: {round(total_horas_ja, 2)} h"
        )
        return redirect('horario_practicante')

    # Cambiar estado de todos los bloques a PENDIENTE
    horarios.update(estado='PENDIENTE')

    # Marcar que el practicante envió su horario
    practicante.horario_enviado = True
    practicante.save()

    messages.success(request, "✅ Tu horario fue enviado al coordinador correctamente.")
    return redirect('horario_practicante')

@login_required
@user_passes_test(es_practicante)
def crear_horario(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)

            # Obtener el último bloque del mismo día para este practicante
            ultimo_bloque = m.Horario.objects.filter(
                practicante=request.user.practicante,
                dia=data['dia']
            ).aggregate(Max('bloque'))['bloque__max'] or 0

            horario = m.Horario.objects.create(
                practicante=request.user.practicante,
                tipo_horario_id=data['tipo_horario_id'],
                dia=data['dia'],
                hora_entrada=data['hora_entrada'],
                hora_salida=data['hora_salida'],
                estado='PENDIENTE',
                bloque=ultimo_bloque + 1  # asigna el siguiente bloque
            )
            return JsonResponse({'ok': True, 'id': horario.id})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)

@login_required
@user_passes_test(es_practicante)
def editar_horario(request, id):
    try:
        horario = m.Horario.objects.get(id=id, practicante=request.user.practicante)
    except m.Horario.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Bloque no encontrado'}, status=404)

    if request.method == 'GET':
        # Devuelve datos del bloque en JSON
        return JsonResponse({
            'ok': True,
            'id': horario.id,
            'tipo_horario': horario.tipo_horario.id,
            'dia': horario.dia,
            'hora_entrada': horario.hora_entrada.strftime("%H:%M"),
            'hora_salida': horario.hora_salida.strftime("%H:%M"),
        })

    elif request.method == 'PUT':
        try:
            data = json.loads(request.body)
            horario.tipo_horario_id = data['tipo_horario_id']
            horario.dia = data['dia']
            horario.hora_entrada = data['hora_entrada']
            horario.hora_salida = data['hora_salida']
            horario.save()
            return JsonResponse({'ok': True})
        except Exception as e:
            return JsonResponse({'ok': False, 'error': str(e)}, status=400)

    return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)


@csrf_exempt
@login_required
@user_passes_test(es_practicante)
def eliminar_horario(request, id):
    horario = get_object_or_404(m.Horario, id=id, practicante=request.user.practicante)
    
    if request.method == 'DELETE':
        horario.delete()
        return JsonResponse({'ok': True})
    return JsonResponse({'ok': False})

#----------ASISTENCIA-----------------------
DIA_SEMANA_MAP = {
    'MONDAY': 'LUNES',
    'TUESDAY': 'MARTES',
    'WEDNESDAY': 'MIÉRCOLES',
    'THURSDAY': 'JUEVES',
    'FRIDAY': 'VIERNES',
    'SATURDAY': 'SÁBADO',
    'SUNDAY': 'DOMINGO',
}

def obtener_hora_peru():
    """Devuelve la fecha y hora actual en Perú (timezone America/Lima)."""
    lima = pytz.timezone('America/Lima')
    return datetime.now(lima)

def generate_token(length=16):
    """Genera un token aleatorio seguro en hexadecimal."""
    return secrets.token_hex(length)

def agregar_asistencia(practicante, horario, fecha_hora, ubicacion):
    """
    Guarda la asistencia en la base de datos.
    Detecta si ya se marcó una entrada hoy: la primera es ENTRADA, la siguiente SALIDA.
    """
    # Buscar si ya existe una asistencia registrada hoy
    asistencias_hoy = m.Asistencia.objects.filter(
        practicante=practicante,
        fecha_hora__date=fecha_hora.date()
    ).order_by('fecha_hora')

    # Determinar tipo (sin campo en modelo, solo para lógica interna)
    if asistencias_hoy.exists():
        tipo = 'SALIDA'
    else:
        tipo = 'ENTRADA'

    # Crear el registro
    m.Asistencia.objects.create(
        practicante=practicante,
        horario=horario,
        fecha_hora=fecha_hora,
        ubicacion=ubicacion
    )

    return tipo

def obtener_direccion_nominatim(lat, lon):
    """Convierte lat/lon en dirección legible usando Nominatim (OpenStreetMap)."""
    url = f"https://nominatim.openstreetmap.org/reverse?format=json&lat={lat}&lon={lon}"
    headers = {'User-Agent': 'GestionTalentoHumano/1.0 (proyectos77general@gmail.com)'}
    response = requests.get(url, headers=headers)
    if response.status_code == 200:
        data = response.json()
        return data.get('display_name', 'Dirección no encontrada')
    return "Error en la consulta"

@login_required
@user_passes_test(es_coordinador)
def detalle_asistencias(request):

    user = request.user

    # === FILTRAR ASISTENCIAS SEGÚN EL NIVEL DEL COORDINADOR ===
    if user.coordinador.nivel_acceso == "ADMIN":
        asistencias_qs = m.Asistencia.objects.select_related(
            'practicante__usuario',
            'horario'
        )
    else:
        asistencias_qs = m.Asistencia.objects.select_related(
            'practicante__usuario',
            'horario'
        ).filter(
            practicante__area__isnull=False,
            practicante__area__creado_por=user.coordinador
        )

    # === FILTROS ===
    filtro_fecha = request.GET.get('fecha', '')
    filtro_mes = request.GET.get('mes', '')
    filtro_nombre = request.GET.get('nombre', '')

    if filtro_fecha:
        asistencias_qs = asistencias_qs.filter(fecha_hora__date=filtro_fecha)

    elif filtro_mes:
        año, mes = filtro_mes.split('-')
        asistencias_qs = asistencias_qs.filter(
            fecha_hora__year=año,
            fecha_hora__month=mes
        )

    if filtro_nombre:
        asistencias_qs = asistencias_qs.filter(
            Q(practicante__usuario__nombre__icontains=filtro_nombre)
            | Q(practicante__usuario__apellido__icontains=filtro_nombre)
            | Q(practicante__usuario__username__icontains=filtro_nombre)
        )

    # === MAPA DE ESTADOS ===
    estado_map = {
        "PRESENTE": "Puntual",
        "TARDANZA": "Tardanza",
        "SALIDA_ANTICIPADA": "Salida anticipada",
        "AUSENTE": "Ausente",
    }

    asistencias_entrada = []
    asistencias_salida = []

    for a in asistencias_qs:
        estado = estado_map.get(a.estado_asistencia, "No registrada")
        color_ubicacion = (
            'success' if estado in ['Puntual', 'Correcto'] else
            'warning' if estado == 'Tardanza' else
            'danger'
        )

        item = {
            'practicante': a.practicante,
            'fecha_hora': a.fecha_hora,
            'horario': a.horario,
            'ubicacion': a.ubicacion,
            'estado_asistencia': a.estado_asistencia,
            'estado': estado,
            'color_ubicacion': color_ubicacion,
        }

        asistencias_dia = m.Asistencia.objects.filter(
            practicante=a.practicante,
            fecha_hora__date=a.fecha_hora.date()
        ).order_by('fecha_hora')

        primera = asistencias_dia.first()

        if primera is None or primera.id == a.id:
            asistencias_entrada.append(item)
        else:
            asistencias_salida.append(item)

    context = {
        'asistencias_entrada': asistencias_entrada,
        'asistencias_salida': asistencias_salida,
        'filtro_fecha': filtro_fecha,
        'filtro_mes': filtro_mes,
        'filtro_nombre': filtro_nombre,
    }

    return render(request, 'core/gestion_asistencias.html', context)

def get_public_url(request):
    host = request.get_host()
    scheme = 'https' if request.is_secure() else 'http'

    # Si está en Cloud Shell (host contiene 127.0.0.1 o localhost)
    if '127.0.0.1' in host or 'localhost' in host:
        # ✅ Usa tu dominio real de Cloud Shell
        return "https://8080-cs-837855331998-default.cs-us-east1-vpcf.cloudshell.dev"

    # Caso normal (entorno local o despliegue)
    return f"{scheme}://{host}"

@login_required
@user_passes_test(es_practicante)
def asistencia(request):
    usuario = request.user
    practicante = usuario.practicante
    fecha_hora = obtener_hora_peru()
    mensaje = None

    # Día actual según el modelo
    dia_hoy = DIA_SEMANA_MAP[fecha_hora.strftime('%A').upper()]

    # Horario aprobado del día
    horario_ja = practicante.horarios.filter(
        estado='APROBADO',
        tipo_horario__nombre_tipo='JA',
        dia=dia_hoy
    ).first()

    tiene_horario = horario_ja is not None
    qr_img = None
    url_registro = None

    # Registro de asistencia manual (POST)
    if request.method == 'POST':
        if not tiene_horario:
            mensaje = "No puedes registrar asistencia porque no tienes un horario registrado."
        else:
            ubicacion = request.POST.get('ubicacion', 'No proporcionada')
            agregar_asistencia(practicante, horario_ja, fecha_hora, ubicacion)
            mensaje = "Asistencia registrada con éxito."

    # Si tiene horario, generar QR dinámico
    if tiene_horario:
        nuevo_token = generate_token()
        cache.set(f"qr_token:{nuevo_token}", True, timeout=300)  # 5 minutos

        base_url = get_public_url(request)
        url_registro = f"{base_url}/asistencia/registrar_asistencia/?token={nuevo_token}"

        qr = qrcode.make(url_registro)
        buffer = BytesIO()
        qr.save(buffer, format='PNG')
        qr_img = base64.b64encode(buffer.getvalue()).decode()

    context = {
        'usuario': usuario,
        'fecha_hora': fecha_hora,
        'mensaje': mensaje,
        'tiene_horario': tiene_horario,
        'qr_img': qr_img,
        'url_registro': url_registro,
    }

    return render(request, 'core/asistencia.html', context)
    
@login_required
@user_passes_test(es_practicante)
def registrar_asistencia(request):
    token = request.GET.get('token') or request.POST.get('token')
    if not token or not cache.get(f"qr_token:{token}"):
        messages.error(request, "Token inválido o expirado.")
        return redirect('asistencia')

    usuario = request.user
    practicante = usuario.practicante
    fecha_hora = obtener_hora_peru()
    dia_hoy = DIA_SEMANA_MAP[fecha_hora.strftime('%A').upper()]

    horario_ja = practicante.horarios.filter(
        estado='APROBADO',
        tipo_horario__nombre_tipo='JA',
        dia=dia_hoy
    ).first()

    if not horario_ja:
        messages.error(request, "No hay horario JA aprobado para hoy.")
        return redirect('asistencia')

    if request.method == 'POST':
        lat_lon = request.POST.get('ubicacion', '')
        if lat_lon and ',' in lat_lon:
            lat, lon = lat_lon.split(',')
            direccion = obtener_direccion_nominatim(lat.strip(), lon.strip())
        else:
            direccion = "Ubicación no proporcionada"

        agregar_asistencia(practicante, horario_ja, fecha_hora, direccion)
        cache.delete(f"qr_token:{token}")

        return render(request, 'core/registro_exitoso.html', {
            'mensaje': "Asistencia registrada con éxito.",
            'usuario': usuario.username,
            'nombre': f"{usuario.nombre} {usuario.apellido}",
            'correo': usuario.correo,
            'fecha_hora': fecha_hora,
            'direccion': direccion,
        })

    return render(request, 'core/registrar_asistencia.html', {
        'usuario': usuario.username,
        'nombre': f"{usuario.nombre} {usuario.apellido}",
        'correo': usuario.correo,
        'fecha_hora': fecha_hora,
        'token': token,
        'ubicacion': '',
    })

@login_required
@user_passes_test(es_practicante)
def asistencias_por_dia(request):
    """
    Vista del practicante: historial de asistencias (entradas y salidas)
    con filtros por día o mes.
    """
    usuario = request.user
    practicante = usuario.practicante

    filtro_fecha = request.GET.get('fecha', '')
    filtro_mes = request.GET.get('mes', '')

    # Consulta base
    asistencias_qs = (
        m.Asistencia.objects.filter(practicante=practicante)
        .select_related('horario')
        .order_by('fecha_hora')  # orden ascendente para evaluar correctamente
    )

    # --- FILTRO POR DÍA ---
    if filtro_fecha:
        try:
            asistencias_qs = asistencias_qs.filter(fecha_hora__date=filtro_fecha)
        except ValueError:
            pass

    # --- FILTRO POR MES ---
    elif filtro_mes:
        try:
            año, mes = filtro_mes.split('-')
            asistencias_qs = asistencias_qs.filter(fecha_hora__year=año, fecha_hora__month=mes)
        except ValueError:
            pass

    # --- MAPEO DE ESTADOS ---
    estado_map = {
        "PRESENTE": "Puntual",
        "TARDANZA": "Tardanza",
        "SALIDA_ANTICIPADA": "Salida anticipada",
        "AUSENTE": "Ausente",
        "CORRECTO": "Correcto"
    }

    asistencias_entrada = []
    asistencias_salida = []

    # --- CLASIFICAR POR DÍA ---
    from collections import defaultdict
    asistencias_por_dia = defaultdict(list)

    for a in asistencias_qs:
        fecha_str = a.fecha_hora.strftime('%Y-%m-%d')
        asistencias_por_dia[fecha_str].append(a)

    for fecha, registros in asistencias_por_dia.items():
        registros = sorted(registros, key=lambda x: x.fecha_hora)

        for idx, a in enumerate(registros):
            estado = estado_map.get(a.estado_asistencia, "No registrada")

            item = {
                'fecha': a.fecha_hora.strftime('%Y-%m-%d'),
                'esperado': (
                    a.horario.hora_entrada.strftime('%H:%M')
                    if a.horario and a.horario.hora_entrada else "-"
                ),
                'registrado': a.fecha_hora.strftime('%H:%M'),
                'estado': estado,
            }

            # Si es el primer registro del día → ENTRADA; el siguiente → SALIDA
            if idx == 0:
                asistencias_entrada.append(item)
            else:
                asistencias_salida.append(item)

    context = {
        'asistencias_entrada': asistencias_entrada,
        'asistencias_salida': asistencias_salida,
        'filtro_fecha': filtro_fecha,
        'filtro_mes': filtro_mes,
    }

    return render(request, 'core/asistencias_por_dia.html', context)