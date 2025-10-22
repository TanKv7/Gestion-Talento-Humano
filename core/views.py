import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth import update_session_auth_hash
from django.contrib import messages
from .models import Usuario, Coordinador, Practicante, Area, Horario, TipoHorario
from .forms import CoordinadorEdicionForm, PracticanteEdicionForm, AreaForm, CoordinadorForm, PracticanteForm, ConfiguracionForm, HorarioForm
from datetime import datetime, date, time, timedelta
from django.views.decorators.http import require_POST
from django.core.serializers.json import DjangoJSONEncoder
import json
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Max
from collections import defaultdict
from django.template.loader import render_to_string
from weasyprint import HTML

def es_coordinador(user):
    return user.rol == "COORDINADOR" and hasattr(user, "coordinador")

def es_practicante(user):
    return user.rol == "PRACTICANTE" and hasattr(user, "practicante")

# LOGIN
def login_view(request):
    error = None

    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            if user.is_active:
                login(request, user)

                # Redirigir según el rol
                if user.rol == "COORDINADOR":
                    if hasattr(user, "coordinador"):
                        if user.coordinador.nivel_acceso == "ADMIN":
                            return redirect('home_admin')
                        elif user.coordinador.nivel_acceso == "SUPERVISOR":
                            return redirect('home_admin')
                elif user.rol == "PRACTICANTE":
                    return redirect('home_practicante')

                return redirect('home_admin')
            else:
                error = "Tu cuenta está desactivada."
        else:
            error = "Usuario o contraseña incorrectos."

    return render(request, 'core/login.html', {'error': error})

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
        "todos_los_usuarios": Usuario.objects.all(),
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
        areas = Area.objects.all().order_by('id')
    else:
        areas = Area.objects.filter(creado_por=user.coordinador).order_by('id')

    if user.coordinador.nivel_acceso == "ADMIN":
        usuarios = Usuario.objects.exclude(id=user.id).order_by('id')
    else:
        usuarios = Usuario.objects.filter(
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
            form.fields['area'].queryset = Area.objects.filter(creado_por=request.user.coordinador)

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
            form.fields['area'].queryset = Area.objects.filter(creado_por=request.user.coordinador)

        form.instance.rol = tipo.upper()  # Asignamos el valor 'COORDINADOR' o 'PRACTICANTE' en mayúsculas

    return render(request, 'core/crear_usuario.html', {'form': form, 'tipo': tipo})

@login_required
@user_passes_test(es_coordinador)
def editar_usuario(request, usuario_id):
    user_obj = get_object_or_404(Usuario, id=usuario_id)

    if user_obj.rol == "COORDINADOR":
        form_class = CoordinadorEdicionForm
        tipo = "coordinador"
    else:
        tipo = "practicante"
        # 🔹 Asegurar que exista el objeto Practicante
        if not hasattr(user_obj, 'practicante'):
            Practicante.objects.create(usuario=user_obj)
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
    user_obj = get_object_or_404(Usuario, id=usuario_id)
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


from django.shortcuts import render, get_object_or_404
from .models import Area

@login_required
@user_passes_test(es_coordinador)
def editar_area(request, area_id):
    # Obtener el área correspondiente al ID
    area = get_object_or_404(Area, id=area_id)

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
    area = get_object_or_404(Area, id=area_id)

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

@login_required
@user_passes_test(es_coordinador)
def gestion_horarios(request):
    # 🔹 Practicantes que ya enviaron su horario al coordinador
    practicantes_con_envio = Usuario.objects.filter(
        rol='PRACTICANTE',
        practicante__horario_enviado=True
    )

    # 🔹 Horarios PENDIENTES (solo si el practicante ya envió)
    horarios_pendientes = (
        Horario.objects.filter(estado='PENDIENTE', practicante__in=practicantes_con_envio)
        .select_related('practicante')
    )
    horarios_pendientes_por_usuario = {}
    for h in horarios_pendientes:
        horarios_pendientes_por_usuario.setdefault(h.practicante, []).append(h)

    # 🔹 Horarios APROBADOS
    horarios_aprobados = (
        Horario.objects.filter(estado='APROBADO')
        .select_related('practicante')
    )
    horarios_aprobados_por_usuario = {}
    for h in horarios_aprobados:
        horarios_aprobados_por_usuario.setdefault(h.practicante, []).append(h)

    # 🔹 Horarios DESAPROBADOS
    horarios_desaprobados = (
        Horario.objects.filter(estado='DESAPROBADO')
        .select_related('practicante')
    )
    horarios_desaprobados_por_usuario = {}
    for h in horarios_desaprobados:
        horarios_desaprobados_por_usuario.setdefault(h.practicante, []).append(h)

    # 🔹 Practicantes sin horario o sin enviar horario aún
    practicantes_con_horario = Usuario.objects.filter(
        rol='PRACTICANTE',
        id__in=Horario.objects.values_list('practicante_id', flat=True).distinct()
    )
    practicantes_sin_enviar = practicantes_con_horario.filter(practicante__horario_enviado=False)
    practicantes_sin_horario = Usuario.objects.filter(
        rol='PRACTICANTE'
    ).exclude(id__in=practicantes_con_envio.values_list('id', flat=True))

    # Combinar los que no tienen horario y los que no lo enviaron
    usuarios_sin_horario = practicantes_sin_horario.union(practicantes_sin_enviar)

    context = {
        'horarios_pendientes_por_usuario': horarios_pendientes_por_usuario,
        'horarios_aprobados_por_usuario': horarios_aprobados_por_usuario,
        'horarios_desaprobados_por_usuario': horarios_desaprobados_por_usuario,
        'usuarios_sin_horario': usuarios_sin_horario,
    }

    return render(request, 'core/gestion_horarios.html', context)

@login_required
@user_passes_test(es_coordinador)
def detalle_horario(request, usuario_id):
    usuario = get_object_or_404(Usuario, id=usuario_id)
    practicante = usuario.practicante
    eventos = []

    horarios = Horario.objects.filter(practicante=usuario)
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
        'tipos_horario': TipoHorario.objects.all(),
    })

@require_POST
@login_required
@user_passes_test(es_coordinador)
def aprobar_desaprobador_horario(request):
    usuario_id = request.POST.get('usuario')
    nuevo_estado = request.POST.get('nuevo_estado')
    motivo = request.POST.get('motivo', '')
    modo_masivo = request.POST.get('modo_masivo', '0') == '1'

    usuario = get_object_or_404(Usuario, id=usuario_id)

    # Selección de horarios
    horarios = Horario.objects.filter(practicante=usuario)

    for h in horarios:
        h.estado = nuevo_estado.upper()
        if nuevo_estado.lower() == 'desaprobado':
            h.motivo = motivo
        h.save()

    return redirect('gestion_horarios')

def hora_to_time(hora_str):
    """Convierte '08:00' a objeto time"""
    h, m = map(int, hora_str.split(":"))
    return time(h, m)

@login_required
@user_passes_test(es_coordinador)
def horario_general(request):
    # Días y celdas de hora de la tabla
    dias_semana = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    horas = [
        "07:00 a 08:00","08:00 a 09:00","09:00 a 10:00","10:00 a 11:00",
        "11:00 a 12:00","12:00 a 13:00","13:00 a 14:00","14:00 a 15:00",
        "15:00 a 16:00","16:00 a 17:00","17:00 a 18:00","18:00 a 19:00",
        "19:00 a 20:00","20:00 a 21:00","21:00 a 22:00"
    ]

    # Traer horarios tipo JA
    horarios = Horario.objects.filter(tipo_horario__nombre_tipo="JA").select_related('practicante').all()
    tabla = defaultdict(lambda: defaultdict(list))

    # Colores dinámicos para áreas
    colores = ["#007bff", "#dc3545", "#28a745", "#ffc107", "#6f42c1"]
    areas_dict = {}
    areas_list = []
    for idx, area in enumerate(Area.objects.all()):
        color = colores[idx % len(colores)]
        areas_dict[area.nombre] = {"color": color}
        areas_list.append({"nombre": area.nombre, "color": color})

    # Llenar la tabla mapeando los horarios a las celdas que se superponen
    for h in horarios:
        usuario_obj = h.practicante
        practicante_obj = getattr(usuario_obj, 'practicante', None)
        nombre_completo = f"{usuario_obj.nombre} {usuario_obj.apellido}"
        dia = h.dia.capitalize()

        for hora_rango in horas:
            inicio_str, fin_str = hora_rango.split(" a ")
            inicio = hora_to_time(inicio_str)
            fin = hora_to_time(fin_str)

            # Si hay intersección entre el horario real y la celda de la tabla
            if (h.hora_entrada < fin and h.hora_salida > inicio):
                tabla[dia][hora_rango].append(nombre_completo)

        # Asignar color según área
        if practicante_obj and practicante_obj.area:
            areas_dict[nombre_completo] = {"color": areas_dict[practicante_obj.area.nombre]["color"]}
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
    # Días y celdas de hora de la tabla
    dias_semana = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    horas = [
        "07:00 a 08:00","08:00 a 09:00","09:00 a 10:00","10:00 a 11:00",
        "11:00 a 12:00","12:00 a 13:00","13:00 a 14:00","14:00 a 15:00",
        "15:00 a 16:00","16:00 a 17:00","17:00 a 18:00","18:00 a 19:00",
        "19:00 a 20:00","20:00 a 21:00","21:00 a 22:00"
    ]

    # Traer horarios tipo JA
    horarios = Horario.objects.filter(tipo_horario__nombre_tipo="JA").select_related('practicante').all()
    tabla = defaultdict(lambda: defaultdict(list))

    # Colores dinámicos para áreas
    colores = ["#007bff", "#dc3545", "#28a745", "#ffc107", "#6f42c1"]
    areas_dict = {}
    areas_list = []
    for idx, area in enumerate(Area.objects.all()):
        color = colores[idx % len(colores)]
        areas_dict[area.nombre] = {"color": color}
        areas_list.append({"nombre": area.nombre, "color": color})

    # Llenar la tabla mapeando los horarios a las celdas que se superponen
    for h in horarios:
        usuario_obj = h.practicante
        practicante_obj = getattr(usuario_obj, 'practicante', None)
        nombre_completo = f"{usuario_obj.nombre} {usuario_obj.apellido}"
        dia = h.dia.capitalize()

        for hora_rango in horas:
            inicio_str, fin_str = hora_rango.split(" a ")
            inicio = hora_to_time(inicio_str)
            fin = hora_to_time(fin_str)

            # Si hay intersección entre el horario real y la celda de la tabla
            if (h.hora_entrada < fin and h.hora_salida > inicio):
                tabla[dia][hora_rango].append(nombre_completo)

        # Asignar color según área
        if practicante_obj and practicante_obj.area:
            areas_dict[nombre_completo] = {"color": areas_dict[practicante_obj.area.nombre]["color"]}
        else:
            areas_dict[nombre_completo] = {"color": "#6c757d"}

    # Renderizar el template a HTML
    html_string = render_to_string(
        "core/horario_general.html",
        {
            "dias_semana": dias_semana,
            "horas": horas,
            "tabla": tabla,
            "areas": areas_dict,
            "areas_list": areas_list,
            "pdf": True  # Puedes usar esta variable en el template para estilos especiales PDF
        }
    )

    # Generar PDF con WeasyPrint
    pdf_file = HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf()

    # Responder con PDF
    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = 'inline; filename="horario_general.pdf"'
    return response
    
@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def horario_practicante(request):
    usuario = request.user
    practicante = usuario.practicante
    eventos = []

    # 📨 Enviar horario al coordinador
    if request.method == "POST" and "enviar_coordinador" in request.POST:
        if not practicante.horario_enviado:
            practicante.horario_enviado = True
            practicante.save()
            messages.success(request, "✅ Tu horario fue enviado al coordinador correctamente.")
        else:
            messages.info(request, "Ya enviaste tu horario previamente.")
        return redirect("horario_practicante")

    # 📅 Cargar horarios del usuario (NO del modelo Practicante)
    horarios = Horario.objects.filter(practicante=usuario)
    total_horas_ja = 0.0

    DIA_MAP = {
        'LUNES': 1, 'MARTES': 2, 'MIÉRCOLES': 3, 'JUEVES': 4,
        'VIERNES': 5, 'SÁBADO': 6, 'DOMINGO': 0,
    }

    dias_presenciales = (
        [d.upper() for d in practicante.dias_presenciales]
        if practicante.dias_presenciales else []
    )

    fmt = "%H:%M:%S"

    # 🧠 Construir eventos para el calendario
    for h in horarios:
        entrada_dt = datetime.strptime(h.hora_entrada.strftime(fmt), fmt)
        salida_dt = datetime.strptime(h.hora_salida.strftime(fmt), fmt)
        duracion_horas = (salida_dt - entrada_dt).seconds / 3600

        nombre_tipo = h.tipo_horario.nombre_tipo.strip().upper()
        presencial = False
        color = '#9E9E9E'

        if nombre_tipo == 'JA':
            if h.dia.upper() in dias_presenciales:
                color = '#1E3A8A'  # 🏢 JA presencial
                presencial = True
            else:
                color = '#4F8DF5'  # JA virtual
            total_horas_ja += duracion_horas
        elif nombre_tipo == 'LABORALES':
            color = '#43A047'
        elif nombre_tipo == 'CLASE':
            color = '#FB8C00'

        eventos.append({
            'id': h.id,
            'title': h.tipo_horario.get_nombre_tipo_display(),
            'daysOfWeek': [DIA_MAP.get(h.dia.upper(), 1)],
            'startTime': h.hora_entrada.strftime('%H:%M:%S'),
            'endTime': h.hora_salida.strftime('%H:%M:%S'),
            'backgroundColor': color,
            'borderColor': color,
            'textColor': 'white',
            'presencial': presencial,
            'tipo': nombre_tipo,
        })

    puede_enviar = total_horas_ja >= 23.5

    # ✅ Enviar lista y JSON al template
    return render(request, 'core/horario-practicante.html', {
        'eventos': eventos,
        'eventos_json': json.dumps(eventos),
        'total_horas_ja': round(total_horas_ja, 2),
        'tipos_horario': TipoHorario.objects.all(),
        'puede_enviar': puede_enviar,
        'horario_enviado': practicante.horario_enviado,
    })


@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def registrar_horario(request):
    usuario = request.user

    # Obtener o crear tipos de horario
    tipo_clase, _ = TipoHorario.objects.get_or_create(nombre_tipo='CLASE')
    tipo_laboral, _ = TipoHorario.objects.get_or_create(nombre_tipo='LABORALES')
    tipo_ja, _ = TipoHorario.objects.get_or_create(nombre_tipo='JA')

    dias_semana = ['LUNES','MARTES','MIÉRCOLES','JUEVES','VIERNES','SÁBADO','DOMINGO']

    if request.method == "POST":
        errores = []
        total_ja_minutos = 0

        # Limpiar horarios existentes
        Horario.objects.filter(practicante=usuario).delete()

        bloques_clase, bloques_laboral, bloques_ja = [], [], []

        # Procesar bloques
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

                    # Validación general: salida > entrada
                    if salida <= entrada:
                        errores.append(f"Bloque {prefix} #{index}: la hora de entrada debe ser menor que la de salida.")
                        continue

                    # Validaciones exclusivas JA
                    if tipo == tipo_ja:
                        # Prohibido 13:00–13:59 entrada y 13:01–14:00 salida
                        if (time(13,0) <= entrada <= time(13,59)) or (time(13,1) <= salida <= time(14,0)):
                            errores.append(f"Bloque JA #{index}: horario no permitido entre 13:00 y 14:00.")
                            continue

                        # Duración mínima 1h30
                        duracion = datetime.combine(datetime.today(), salida) - datetime.combine(datetime.today(), entrada)
                        if duracion < timedelta(hours=1, minutes=30):
                            errores.append(f"Bloque JA #{index}: duración mínima 1h30.")
                            continue

                        total_ja_minutos += duracion.total_seconds() / 60

                    # Guardar bloque
                    Horario.objects.create(
                        practicante=usuario,
                        tipo_horario=tipo,
                        dia=dia,
                        hora_entrada=entrada,
                        hora_salida=salida,
                        bloque=index,
                        estado='PENDIENTE'
                    )

                    # Guardar datos para mantenerlos en el template
                    bloque_data = {'dia': dia, 'entrada': entrada_str, 'salida': salida_str}
                    if prefix == 'clase': bloques_clase.append(bloque_data)
                    elif prefix == 'laboral': bloques_laboral.append(bloque_data)
                    elif prefix == 'ja': bloques_ja.append(bloque_data)

        # Validar total JA semanal
        if total_ja_minutos < (23 * 60 + 50) and bloques_ja:
            errores.append("Total semanal de horas JA mínimo 23 horas con 50 minutos.")

        if errores:
            for e in errores:
                messages.error(request, e)

        # Variables para flujo de preguntas
        universidad = 'si' if bloques_clase else 'no'
        trabajo = 'si' if bloques_laboral else 'no'

        # Decidir a qué vista renderizar según si hay errores o flujo de preguntas
        if errores or not (bloques_clase or bloques_laboral or bloques_ja):
            return render(request, 'core/registrar-horario.html', {
                'dias_semana': dias_semana,
                'bloques_clase': bloques_clase,
                'bloques_laboral': bloques_laboral,
                'bloques_ja': bloques_ja,
                'universidad': universidad,
                'trabajo': trabajo,
            })

        # Redirección si se registraron bloques de Clase o Laboral
        if bloques_clase or bloques_laboral:
            messages.success(request, "Horario registrado correctamente.")
            return redirect('horario_practicante')

        # Si solo hay JA y pasaron validaciones, quedarse en la página
        messages.success(request, "Bloques JA guardados correctamente.")
        return render(request, 'core/registrar-horario.html', {
            'dias_semana': dias_semana,
            'bloques_ja': bloques_ja,
            'universidad': 'no',
            'trabajo': 'no',
        })

    # GET → mostrar formulario vacío
    return render(request, 'core/registrar-horario.html', {
        'dias_semana': dias_semana,
        'bloques_clase': [],
        'bloques_laboral': [],
        'bloques_ja': [],
        'universidad': None,
        'trabajo': None,
    })

@login_required
@user_passes_test(lambda u: hasattr(u, 'practicante'))
def enviar_horario_coordinador(request):
    usuario = request.user
    horarios = Horario.objects.filter(practicante=usuario)

    total_horas_ja = 0.0
    for h in horarios.filter(tipo_horario__nombre_tipo='JA'):
        # Convertir time a datetime usando un mismo día
        entrada_dt = datetime.combine(date.today(), h.hora_entrada)
        salida_dt = datetime.combine(date.today(), h.hora_salida)
        total_horas_ja += (salida_dt - entrada_dt).total_seconds() / 3600

    if total_horas_ja < 23.5:
        messages.error(request, "Debes completar al menos 23.5 horas JA antes de enviar tu horario.")
        return redirect('horario_practicante')

    # Cambiar estado de todos los bloques a 'PENDIENTE'
    horarios.update(estado='PENDIENTE')

    # Marcar que el practicante ya envió su horario
    usuario.practicante.horario_enviado = True
    usuario.practicante.save()

    messages.success(request, "Tu horario fue enviado al coordinador correctamente.")
    return redirect('horario_practicante')

@login_required
@user_passes_test(es_practicante)
def crear_horario(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)

            # Obtener el último bloque del mismo día para este practicante
            ultimo_bloque = Horario.objects.filter(
                practicante=request.user,
                dia=data['dia']
            ).aggregate(Max('bloque'))['bloque__max'] or 0

            horario = Horario.objects.create(
                practicante=request.user,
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
        horario = Horario.objects.get(id=id, practicante=request.user)
    except Horario.DoesNotExist:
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
    horario = get_object_or_404(Horario, id=id, practicante=request.user)
    
    if request.method == 'DELETE':
        horario.delete()
        return JsonResponse({'ok': True})
    return JsonResponse({'ok': False})