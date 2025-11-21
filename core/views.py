import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth import update_session_auth_hash
from django.contrib import messages
import core.models as m
from django.db.models import Count, Q
from .forms import CoordinadorEdicionForm, PracticanteEdicionForm, AreaForm, CoordinadorForm, PracticanteForm, ConfiguracionForm, HorarioForm, CapacitacionForm
from datetime import datetime, date, time, timedelta
from django.views.decorators.http import require_POST
from django.core.paginator import Paginator
from django.core.serializers.json import DjangoJSONEncoder
import json
from core.asistencia_utils import marcar_ausentes_automaticamente
from django.http import JsonResponse, HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.db.models import Max, F, ExpressionWrapper, DurationField
from collections import defaultdict
from django.template.loader import render_to_string
import weasyprint
from weasyprint import HTML
import qrcode
import base64
import requests
from io import BytesIO
from datetime import datetime
from django.core.cache import cache
import pytz
import secrets
from django.core.mail import send_mail
from calendar import monthrange
from math import ceil
import locale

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

@login_required
@user_passes_test(lambda u: u.rol == "COORDINADOR" and hasattr(u, "coordinador"))
def home_admin(request):
    coordinador = request.user.coordinador

    # Filtros desde GET
    filtro_fecha = request.GET.get("fecha", "").strip()      # formato YYYY-MM-DD
    filtro_mes = request.GET.get("mes", "").strip()          # formato YYYY-MM
    filtro_nombre = request.GET.get("nombre", "").strip()
    area_id = request.GET.get("area")
    estado = request.GET.get("estado")

    # Áreas según nivel de acceso
    if coordinador.nivel_acceso == "ADMIN":
        areas = m.Area.objects.all()
        practicantes = m.Practicante.objects.all()
        capacitaciones = m.Capacitacion.objects.all()
    else:
        areas = m.Area.objects.filter(creado_por=coordinador)
        practicantes = m.Practicante.objects.filter(area__creado_por=coordinador)
        capacitaciones = m.Capacitacion.objects.filter(creado_por=coordinador)

    # Filtrar practicantes por área
    if area_id:
        practicantes = practicantes.filter(area__id=area_id)

    # Filtrar practicantes por nombre
    if filtro_nombre:
        practicantes = practicantes.filter(
            Q(usuario__nombre__icontains=filtro_nombre) |
            Q(usuario__apellido__icontains=filtro_nombre)
        )

    # Asistencias de horarios JA filtradas
    asistencias_horarios = m.Asistencia.objects.filter(practicante__in=practicantes)
    fecha_obj = None
    if filtro_fecha:
        try:
            fecha_obj = datetime.strptime(filtro_fecha, "%Y-%m-%d").date()
            asistencias_horarios = asistencias_horarios.filter(fecha_hora__date=fecha_obj)
        except ValueError:
            pass

    year, month = None, None
    if filtro_mes:
        try:
            year, month = map(int, filtro_mes.split("-"))
            asistencias_horarios = asistencias_horarios.filter(
                fecha_hora__year=year,
                fecha_hora__month=month
            )
        except ValueError:
            pass

    if estado:
        asistencias_horarios = asistencias_horarios.filter(estado_asistencia=estado)

    tiene_datos = asistencias_horarios.exists()
    total_usuarios = practicantes.count()
    total_asistencias = asistencias_horarios.filter(estado_asistencia="PRESENTE").count()
    total_tardanzas = asistencias_horarios.filter(estado_asistencia="TARDANZA").count()
    total_ausencias = asistencias_horarios.filter(estado_asistencia="AUSENTE").count()
    total_salida_anticipada = asistencias_horarios.filter(estado_asistencia="SALIDA_ANTICIPADA").count()
    porcentaje_asistencia = (total_asistencias / max(total_usuarios, 1)) * 100

    # Practicantes con alertas fuertes filtradas
    alertas = practicantes.annotate(
        faltas_count=Count(
            "asistencias",
            filter=Q(asistencias__in=asistencias_horarios, asistencias__estado_asistencia="AUSENTE")
        ),
        tardanzas_count=Count(
            "asistencias",
            filter=Q(asistencias__in=asistencias_horarios, asistencias__estado_asistencia="TARDANZA")
        )
    ).filter(Q(faltas_count__gt=5) | Q(tardanzas_count__gt=5))

    # Capacitaciones y sus asistencias filtradas
    asistencia_por_capacitacion = []
    for c in capacitaciones:
        if filtro_fecha and c.fecha != fecha_obj:
            continue
        if filtro_mes and (c.fecha.year != year or c.fecha.month != month):
            continue

        asistencias_cap = c.asistencias.filter(practicante__in=practicantes)
        if estado:
            # Filtrar según estado: PRESENTE -> presente=True, otros -> presente=False
            if estado == "PRESENTE":
                asistencias_cap = asistencias_cap.filter(presente=True)
            else:
                asistencias_cap = asistencias_cap.filter(presente=False)

        total = c.practicantes.count() or 0
        asistieron = asistencias_cap.filter(presente=True).count() if asistencias_cap.exists() else 0
        faltaron = asistencias_cap.filter(presente=False).count() if asistencias_cap.exists() else 0

        asistencia_por_capacitacion.append({
            "capacitacion": c,
            "total": total,
            "asistieron": asistieron,
            "faltaron": faltaron,
            "tiene_datos": True
        })

    # Practicantes con problemas en capacitaciones filtradas
    practicantes_problema = []
    for p in practicantes:
        total_cap = p.capacitaciones_recibidas.count()
        faltas_caps_qs = p.asistencias_capacitacion.filter(capacitacion__in=capacitaciones)
        if filtro_fecha:
            faltas_caps_qs = faltas_caps_qs.filter(capacitacion__fecha=fecha_obj)
        if filtro_mes:
            faltas_caps_qs = faltas_caps_qs.filter(
                capacitacion__fecha__year=year,
                capacitacion__fecha__month=month
            )
        if estado:
            if estado == "PRESENTE":
                faltas_caps_qs = faltas_caps_qs.filter(presente=True)
            else:
                faltas_caps_qs = faltas_caps_qs.filter(presente=False)

        faltas_caps = faltas_caps_qs.filter(presente=False).count()
        if total_cap == 0 or faltas_caps > 0:
            practicantes_problema.append({
                "obj": p,
                "total_cap": total_cap,
                "faltas_caps": faltas_caps,
            })

    # HORAS JA acumuladas
    def calcular_horas_ja_requeridas(practicante):
        inicio = practicante.fecha_ingreso
        fin = practicante.fecha_egreso or date.today()
        dias_totales = (fin - inicio).days + 1
        semanas = dias_totales / 7
        horarios_ja = practicante.horarios.filter(tipo_horario__nombre_tipo="JA")
        horas_semanales = sum(
            (datetime.combine(date.today(), h.hora_salida) - datetime.combine(date.today(), h.hora_entrada)).total_seconds() / 3600
            for h in horarios_ja
        )
        return round(ceil(semanas * horas_semanales), 2)

    practicantes_horas_ja = []
    for p in practicantes:
        asistencias_ja = asistencias_horarios.filter(
            practicante=p,
            horario__tipo_horario__nombre_tipo="JA",
            estado_asistencia="PRESENTE"
        )
        horas_acumuladas = sum(
            (datetime.combine(date.today(), a.horario.hora_salida) - datetime.combine(date.today(), a.horario.hora_entrada)).total_seconds() / 3600
            for a in asistencias_ja
        )
        horas_requeridas = calcular_horas_ja_requeridas(p)
        porcentaje_cumplimiento = round((horas_acumuladas / horas_requeridas) * 100, 2) if horas_requeridas else 0

        practicantes_horas_ja.append({
            "practicante": p,
            "horas_acumuladas": round(horas_acumuladas, 2),
            "horas_requeridas": horas_requeridas,
            "porcentaje_cumplimiento": porcentaje_cumplimiento,
        })

    context = {
        "usuario": request.user,
        "nivel_acceso": coordinador.nivel_acceso,
        "tiene_datos": tiene_datos,
        "total_usuarios": total_usuarios,
        "total_asistencias": total_asistencias,
        "total_tardanzas": total_tardanzas,
        "total_ausencias": total_ausencias,
        "total_salida_anticipada": total_salida_anticipada,
        "porcentaje_asistencia": round(porcentaje_asistencia, 2),
        "alertas": alertas,
        "practicantes": practicantes,
        "practicantes_problema": practicantes_problema,
        "asistencia_por_capacitacion": asistencia_por_capacitacion,
        "capacitaciones": capacitaciones,
        "meses": [
            "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
            "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
        ],
        "dias": [],
        "areas": areas,
        "mes_seleccionado": filtro_mes,
        "dia_seleccionado": filtro_fecha,
        "area_seleccionada": int(area_id) if area_id else None,
        "estado_seleccionado": estado or "",
        "usuario_buscar": filtro_nombre,
        "estados_asistencia": ["PRESENTE", "TARDANZA", "AUSENTE", "SALIDA_ANTICIPADA"],
        "practicantes_horas_ja": practicantes_horas_ja,
    }

    return render(request, "core/admin_dashboard.html", context)

@login_required
@user_passes_test(es_practicante)
def home_practicante(request):
    usuario = request.user
    practicante = usuario.practicante

    # ------------------------------
    # FILTRO DE FECHA
    # ------------------------------
    mes = request.GET.get("mes")
    hoy = date.today()
    year = hoy.year

    asistencias_qs = m.Asistencia.objects.filter(practicante=practicante)

    if mes:
        y, m_num = mes.split("-")
        asistencias_qs = asistencias_qs.filter(
            fecha_hora__year=int(y),
            fecha_hora__month=int(m_num)
        )
    else:
        asistencias_qs = asistencias_qs.filter(
            fecha_hora__year=year,
            fecha_hora__month=hoy.month
        )
        mes = hoy.strftime("%Y-%m")

    # ------------------------------
    # ESTADÍSTICAS DE ASISTENCIA
    # ------------------------------
    total_asistencias = asistencias_qs.filter(estado_asistencia="PRESENTE").count()
    tardanzas = asistencias_qs.filter(estado_asistencia="TARDANZA").count()
    faltas = asistencias_qs.filter(estado_asistencia="AUSENTE").count()
    salidas_anticipadas = asistencias_qs.filter(estado_asistencia="SALIDA_ANTICIPADA").count()

    total_registros = total_asistencias + tardanzas + faltas + salidas_anticipadas
    puntualidad = round((total_asistencias / total_registros) * 100, 2) if total_registros else 0

    # ------------------------------
    # DATOS PARA GRAFICO ASISTENCIA DIARIA
    # ------------------------------
    asistencia_por_dia = defaultdict(lambda: {"PRESENTE":0, "TARDANZA":0, "AUSENTE":0, "SALIDA_ANTICIPADA":0})
    for a in asistencias_qs:
        dia_str = a.fecha_hora.strftime("%d/%m")
        asistencia_por_dia[dia_str][a.estado_asistencia] += 1

    labels_asistencia = sorted(asistencia_por_dia.keys(), key=lambda d: datetime.strptime(d, "%d/%m"))
    data_asistencia = [asistencia_por_dia[d]["PRESENTE"] for d in labels_asistencia]
    data_tardanzas = [asistencia_por_dia[d]["TARDANZA"] for d in labels_asistencia]
    data_faltas = [asistencia_por_dia[d]["AUSENTE"] for d in labels_asistencia]
    data_salida = [asistencia_por_dia[d]["SALIDA_ANTICIPADA"] for d in labels_asistencia]

    # ------------------------------
    # CAPACITACIONES
    # ------------------------------
    directas = practicante.capacitaciones_recibidas.all()
    por_area = m.Capacitacion.objects.filter(area=practicante.area)
    generales = m.Capacitacion.objects.filter(publico__in=["TODOS", "TODOS_COORDINADOR"])
    from itertools import chain
    capacitaciones_visibles = list({c.id: c for c in chain(directas, por_area, generales)}.values())

    # Diccionario de asistencias por capacitación usando 'presente'
    asistencias_cap_dict = {a.capacitacion_id: a for a in practicante.asistencias_capacitacion.all()}

    total_capacitaciones = len(capacitaciones_visibles)
    capacitaciones_asistidas = sum(1 for a in asistencias_cap_dict.values() if a.presente)
    faltas_capacitaciones = total_capacitaciones - capacitaciones_asistidas
    tiene_problemas_cap = (total_capacitaciones == 0 or faltas_capacitaciones > 0)

    # ------------------------------
    # HORAS JA ACUMULADAS
    # ------------------------------
    horas_semanales = 0
    for a in asistencias_qs.filter(horario__tipo_horario__nombre_tipo="JA", estado_asistencia="PRESENTE"):
        hora_entrada = a.horario.hora_entrada
        hora_salida = a.horario.hora_salida
        delta = datetime.combine(date.today(), hora_salida) - datetime.combine(date.today(), hora_entrada)
        horas_semanales += delta.total_seconds() / 3600  # convertir a horas

    min_horas_semanales = 20  # mínimo semanal que debe cumplir
    cumplimiento_horas = round((horas_semanales / min_horas_semanales) * 100, 2) if min_horas_semanales else 0

    # ------------------------------
    # CONTEXTO FINAL
    # ------------------------------
    context = {
        "usuario": usuario,
        "mes_actual": mes,

        # estadísticas
        "total_asistencias": total_asistencias,
        "tardanzas": tardanzas,
        "faltas": faltas,
        "salidas_anticipadas": salidas_anticipadas,
        "puntualidad": puntualidad,

        # gráficos asistencia
        "labels_asistencia": labels_asistencia,
        "data_asistencia": data_asistencia,
        "data_tardanzas": data_tardanzas,
        "data_faltas": data_faltas,
        "data_salida": data_salida,

        # capacitaciones
        "total_capacitaciones": total_capacitaciones,
        "capacitaciones_asistidas": capacitaciones_asistidas,
        "faltas_capacitaciones": faltas_capacitaciones,
        "tiene_problemas_cap": tiene_problemas_cap,
        "capacitaciones_visibles": capacitaciones_visibles,
        "asistencias_cap_dict": asistencias_cap_dict,

        # horas acumuladas
        "horas_semanales": round(horas_semanales, 2),
        "cumplimiento_horas": cumplimiento_horas,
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

# ----------ASISTENCIA-----------------------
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
    lima = pytz.timezone('America/Lima')
    return datetime.now(lima)

def generate_token(length=16):
    """Genera un token aleatorio seguro en hexadecimal."""
    return secrets.token_hex(length)

def agregar_asistencia(practicante, horario, fecha_hora, ubicacion):
    """
    Guarda la asistencia considerando bloques:
    - Máximo 2 registros por bloque: entrada y salida.
    - No reemplaza registros existentes.
    - Respeta registros AUSENTE ya creados por marcar_ausentes_automaticamente.
    """

    # Obtener registros existentes para este bloque/día
    registros_hoy = m.Asistencia.objects.filter(
        practicante=practicante,
        horario=horario,
        fecha_hora__date=fecha_hora.date()
    ).order_by('fecha_hora')

    num_registros_reales = registros_hoy.filter(
        estado_asistencia__in=['PRESENTE', 'TARDANZA', 'SALIDA_ANTICIPADA']
    ).count()

    # Si ya hay 2 registros reales, no se puede agregar más
    if num_registros_reales >= 2:
        raise ValidationError(
            f"Ya existen 2 registros de asistencia para {practicante} "
            f"en el bloque {horario.bloque} del día {fecha_hora.date()}. Solo se permiten 2."
        )

    # Determinar tipo de registro: ENTRADA si no hay ninguna real, SALIDA si ya existe entrada real
    tipo = 'SALIDA' if registros_hoy.filter(
        estado_asistencia__in=['PRESENTE', 'TARDANZA']
    ).exists() else 'ENTRADA'

    # Calcular estado según hora y tipo
    hora_marca = fecha_hora.time()
    if tipo == 'ENTRADA':
        estado = 'PRESENTE' if hora_marca <= horario.hora_entrada else 'TARDANZA'
    else:
        estado = 'PRESENTE' if hora_marca >= horario.hora_salida else 'SALIDA_ANTICIPADA'

    # Evitar sobrescribir AUSENTE existente de este bloque/tipo
    if tipo == 'ENTRADA' and registros_hoy.filter(estado_asistencia='AUSENTE', fecha_hora__time=horario.hora_entrada).exists():
        return tipo
    if tipo == 'SALIDA' and registros_hoy.filter(estado_asistencia='AUSENTE', fecha_hora__time=horario.hora_salida).exists():
        return tipo

    # Crear registro de asistencia
    m.Asistencia.objects.create(
        practicante=practicante,
        horario=horario,
        fecha_hora=fecha_hora,
        ubicacion=ubicacion,
        estado_asistencia=estado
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

def get_public_url(request):
    host = request.get_host()
    scheme = 'https' if request.is_secure() else 'http'
    if '127.0.0.1' in host or 'localhost' in host:
        return "https://8080-cs-837855331998-default.cs-us-east1-vpcf.cloudshell.dev"
    return f"{scheme}://{host}"

DIA_SEMANA_MAP = {
    'MONDAY': 'LUNES',
    'TUESDAY': 'MARTES',
    'WEDNESDAY': 'MIÉRCOLES',
    'THURSDAY': 'JUEVES',
    'FRIDAY': 'VIERNES',
    'SATURDAY': 'SÁBADO',
    'SUNDAY': 'DOMINGO'
}

@login_required
@user_passes_test(es_practicante)
def asistencia(request):
    usuario = request.user
    practicante = usuario.practicante
    fecha_hora = obtener_hora_peru()
    mensaje = None

    # Día actual según el modelo
    dia_hoy = DIA_SEMANA_MAP[fecha_hora.strftime('%A').upper()]

    # Todos los bloques JA aprobados del día
    bloques_ja_hoy = practicante.horarios.filter(
        estado='APROBADO',
        tipo_horario__nombre_tipo='JA',
        dia=dia_hoy
    ).order_by('bloque', 'hora_entrada')

    tiene_horario = bloques_ja_hoy.exists()
    qr_img = None
    url_registro = None

    # Registro de asistencia manual (POST)
    if request.method == 'POST':
        if not tiene_horario:
            mensaje = f"No hay bloques JA aprobados para hoy ({dia_hoy}). Solo puedes registrar asistencia en días con horario JA."
        else:
            ubicacion = request.POST.get('ubicacion', 'No proporcionada')
            for h in bloques_ja_hoy:
                agregar_asistencia(practicante, h, fecha_hora, ubicacion)
            mensaje = "Asistencia registrada con éxito."

    # Si tiene bloques, generar QR dinámico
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

    bloques_ja_hoy = practicante.horarios.filter(
        estado='APROBADO',
        tipo_horario__nombre_tipo='JA',
        dia=dia_hoy
    ).order_by('bloque', 'hora_entrada')

    if not bloques_ja_hoy.exists():
        messages.error(request, f"No hay bloques JA aprobados para hoy ({dia_hoy}).")
        return redirect('asistencia')

    if request.method == 'POST':
        lat_lon = request.POST.get('ubicacion', '')
        if lat_lon and ',' in lat_lon:
            lat, lon = lat_lon.split(',')
            direccion = obtener_direccion_nominatim(lat.strip(), lon.strip())
        else:
            direccion = "Ubicación no proporcionada"

        for h in bloques_ja_hoy:
            # Eliminar AUSENTE automático previo del mismo bloque y día
            Asistencia.objects.filter(
                practicante=practicante,
                horario=h,
                fecha_hora__date=fecha_hora.date(),
                estado_asistencia='AUSENTE'
            ).delete()

            # Guardar registro real con hora actual y ubicación
            agregar_asistencia(practicante, h, fecha_hora, direccion)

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
@user_passes_test(es_coordinador)
def detalle_asistencias(request):
    user = request.user
    coordinador = user.coordinador

    # Filtrar practicantes según nivel
    if coordinador.nivel_acceso == "ADMIN":
        practicantes_qs = m.Practicante.objects.all()
    else:
        practicantes_qs = m.Practicante.objects.filter(area__creado_por=coordinador)

    # Filtros GET
    filtro_nombre = request.GET.get('nombre', '').strip()
    filtro_fecha = request.GET.get('fecha', '').strip()
    filtro_mes = request.GET.get('mes', '').strip()
    page_entrada = request.GET.get('page_entrada', 1)
    page_salida = request.GET.get('page_salida', 1)

    if filtro_nombre:
        practicantes_qs = practicantes_qs.filter(
            Q(usuario__nombre__icontains=filtro_nombre) |
            Q(usuario__apellido__icontains=filtro_nombre) |
            Q(usuario__username__icontains=filtro_nombre)
        )

    estado_map = {
        "PRESENTE": "Puntual",
        "TARDANZA": "Tardanza",
        "SALIDA_ANTICIPADA": "Salida anticipada",
        "AUSENTE": "Ausente",
    }

    lima = pytz.timezone('America/Lima')
    asistencias_entrada = []
    asistencias_salida = []

    for p in practicantes_qs:
        horarios = p.horarios.filter(
            tipo_horario__nombre_tipo="JA",
            estado="APROBADO"
        ).order_by('dia', 'bloque', 'hora_entrada')

        fecha_inicio = p.fecha_ingreso
        fecha_fin = datetime.now().date()
        delta_dias = (fecha_fin - fecha_inicio).days + 1

        for i in range(delta_dias):
            dia_actual = fecha_inicio + timedelta(days=i)

            # Aplicar filtros
            if filtro_fecha and str(dia_actual) != filtro_fecha:
                continue
            if filtro_mes and dia_actual.strftime('%Y-%m') != filtro_mes:
                continue

            dia_semana_actual = DIA_SEMANA_MAP[dia_actual.strftime('%A').upper()]

            for h in horarios.filter(dia=dia_semana_actual):
                registros_dia = list(m.Asistencia.objects.filter(
                    practicante=p,
                    horario=h,
                    fecha_hora__date=dia_actual
                ).order_by('fecha_hora')[:2])

                # Entrada
                if registros_dia:
                    entrada = registros_dia[0]
                    hora_registro = entrada.fecha_hora.astimezone(lima).strftime("%H:%M")
                    asistencias_entrada.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': entrada.ubicacion or "No registrado",
                        'estado_asistencia': entrada.estado_asistencia,
                        'estado': estado_map.get(entrada.estado_asistencia, "No registrada"),
                        'color_ubicacion': 'success' if entrada.estado_asistencia=='PRESENTE' else
                                           'warning' if entrada.estado_asistencia=='TARDANZA' else 'danger',
                        'esperado': h.hora_entrada,
                        'registrado': hora_registro
                    })
                else:
                    # No hay registro, se marca ausente automáticamente
                    asistencias_entrada.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': "No registrado",
                        'estado_asistencia': 'AUSENTE',
                        'estado': 'Ausente',
                        'color_ubicacion': 'danger',
                        'esperado': h.hora_entrada,
                        'registrado': "00:00"
                    })

                # Salida
                if len(registros_dia) == 2:
                    salida = registros_dia[1]
                    hora_registro = salida.fecha_hora.astimezone(lima).strftime("%H:%M")
                    asistencias_salida.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': salida.ubicacion or "No registrado",
                        'estado_asistencia': salida.estado_asistencia,
                        'estado': estado_map.get(salida.estado_asistencia, "No registrada"),
                        'color_ubicacion': 'success' if salida.estado_asistencia=='PRESENTE' else
                                           'warning' if salida.estado_asistencia=='TARDANZA' else 'danger',
                        'esperado': h.hora_salida,
                        'registrado': hora_registro
                    })
                else:
                    # No hay registro de salida
                    asistencias_salida.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': "No registrado",
                        'estado_asistencia': 'AUSENTE',
                        'estado': 'Ausente',
                        'color_ubicacion': 'danger',
                        'esperado': h.hora_salida,
                        'registrado': "00:00"
                    })

    # Ordenar
    asistencias_entrada.sort(key=lambda x: (x['fecha_hora'], x['esperado']))
    asistencias_salida.sort(key=lambda x: (x['fecha_hora'], x['esperado']))

    # Paginación
    paginator_entrada = Paginator(asistencias_entrada, 10)
    paginator_salida = Paginator(asistencias_salida, 10)
    page_obj_entrada = paginator_entrada.get_page(page_entrada)
    page_obj_salida = paginator_salida.get_page(page_salida)

    # Contexto final
    context = {
        'page_obj_entrada': page_obj_entrada,
        'page_obj_salida': page_obj_salida,
        'lista_entrada': asistencias_entrada,
        'lista_salida': asistencias_salida,
        'filtro_nombre': filtro_nombre,
        'filtro_fecha': filtro_fecha,
        'filtro_mes': filtro_mes,
    }

    return render(request, 'core/gestion_asistencias.html', context)

@login_required
@user_passes_test(es_coordinador)
def detalle_asistencias_pdf(request):
    user = request.user
    coordinador = user.coordinador

    # Filtrar practicantes según nivel
    if coordinador.nivel_acceso == "ADMIN":
        practicantes_qs = m.Practicante.objects.all()
    else:
        practicantes_qs = m.Practicante.objects.filter(area__creado_por=coordinador)

    # Filtros GET
    filtro_nombre = request.GET.get('nombre', '').strip()
    filtro_fecha = request.GET.get('fecha', '').strip()
    filtro_mes = request.GET.get('mes', '').strip()

    if filtro_nombre:
        practicantes_qs = practicantes_qs.filter(
            Q(usuario__nombre__icontains=filtro_nombre) |
            Q(usuario__apellido__icontains=filtro_nombre) |
            Q(usuario__username__icontains=filtro_nombre)
        )

    estado_map = {
        "PRESENTE": "Puntual",
        "TARDANZA": "Tardanza",
        "SALIDA_ANTICIPADA": "Salida anticipada",
        "AUSENTE": "Ausente",
    }

    lima = pytz.timezone('America/Lima')
    asistencias_entrada = []
    asistencias_salida = []

    for p in practicantes_qs:
        horarios = p.horarios.filter(
            tipo_horario__nombre_tipo="JA",
            estado="APROBADO"
        ).order_by('dia', 'bloque', 'hora_entrada')

        fecha_inicio = p.fecha_ingreso
        fecha_fin = datetime.now().date()
        delta_dias = (fecha_fin - fecha_inicio).days + 1

        for i in range(delta_dias):
            dia_actual = fecha_inicio + timedelta(days=i)

            # Aplicar filtros
            if filtro_fecha and str(dia_actual) != filtro_fecha:
                continue
            if filtro_mes and dia_actual.strftime('%Y-%m') != filtro_mes:
                continue

            dia_semana_actual = DIA_SEMANA_MAP[dia_actual.strftime('%A').upper()]

            for h in horarios.filter(dia=dia_semana_actual):
                registros_dia = list(m.Asistencia.objects.filter(
                    practicante=p,
                    horario=h,
                    fecha_hora__date=dia_actual
                ).order_by('fecha_hora')[:2])

                # Entrada
                if registros_dia:
                    entrada = registros_dia[0]
                    hora_registro = entrada.fecha_hora.astimezone(lima).strftime("%H:%M")
                    asistencias_entrada.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': entrada.ubicacion or "No registrado",
                        'estado_asistencia': entrada.estado_asistencia,
                        'estado': estado_map.get(entrada.estado_asistencia, "No registrada"),
                        'color_ubicacion': 'success' if entrada.estado_asistencia=='PRESENTE' else
                                           'warning' if entrada.estado_asistencia=='TARDANZA' else 'danger',
                        'esperado': h.hora_entrada,
                        'registrado': hora_registro
                    })
                else:
                    # No hay registro de entrada
                    asistencias_entrada.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': "No registrado",
                        'estado_asistencia': 'AUSENTE',
                        'estado': 'Ausente',
                        'color_ubicacion': 'danger',
                        'esperado': h.hora_entrada,
                        'registrado': "00:00"
                    })

                # Salida
                if len(registros_dia) == 2:
                    salida = registros_dia[1]
                    hora_registro = salida.fecha_hora.astimezone(lima).strftime("%H:%M")
                    asistencias_salida.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': salida.ubicacion or "No registrado",
                        'estado_asistencia': salida.estado_asistencia,
                        'estado': estado_map.get(salida.estado_asistencia, "No registrada"),
                        'color_ubicacion': 'success' if salida.estado_asistencia=='PRESENTE' else
                                           'warning' if salida.estado_asistencia=='TARDANZA' else 'danger',
                        'esperado': h.hora_salida,
                        'registrado': hora_registro
                    })
                else:
                    # No hay registro de salida
                    asistencias_salida.append({
                        'practicante': p,
                        'fecha_hora': dia_actual,
                        'horario': h,
                        'ubicacion': "No registrado",
                        'estado_asistencia': 'AUSENTE',
                        'estado': 'Ausente',
                        'color_ubicacion': 'danger',
                        'esperado': h.hora_salida,
                        'registrado': "00:00"
                    })

    # Ordenar
    asistencias_entrada.sort(key=lambda x: (x['fecha_hora'], x['esperado']))
    asistencias_salida.sort(key=lambda x: (x['fecha_hora'], x['esperado']))

    # Renderizar plantilla para PDF
    html_string = render_to_string('core/gestion_asistencias.html', {
        'asistencias_entrada': asistencias_entrada,
        'asistencias_salida': asistencias_salida,
        'pdf': True,
        'filtro_nombre': filtro_nombre,
        'filtro_fecha': filtro_fecha,
        'filtro_mes': filtro_mes,
    })

    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename=asistencias_{datetime.now().strftime("%Y%m%d")}.pdf'
    weasyprint.HTML(string=html_string).write_pdf(response)

    return response

@login_required
@user_passes_test(es_practicante)
def asistencias_por_dia(request):
    usuario = request.user
    practicante = usuario.practicante

    filtro_fecha = request.GET.get('fecha')
    filtro_mes = request.GET.get('mes')

    estado_map = {
        "PRESENTE": "Puntual",
        "TARDANZA": "Tardanza",
        "SALIDA_ANTICIPADA": "Salida anticipada",
        "AUSENTE": "Ausente",
        "CORRECTO": "Correcto",
    }

    asistencias_entrada = []
    asistencias_salida = []

    horarios = practicante.horarios.filter(
        tipo_horario__nombre_tipo="JA",
        estado="APROBADO"
    ).order_by('dia', 'hora_entrada')

    lima = pytz.timezone('America/Lima')

    # Determinar rango de fechas
    if filtro_fecha:
        try:
            fecha_inicio = fecha_fin = datetime.strptime(filtro_fecha, "%Y-%m-%d").date()
        except ValueError:
            fecha_inicio = fecha_fin = None
    elif filtro_mes:
        try:
            fecha_inicio = datetime.strptime(filtro_mes, "%Y-%m").date().replace(day=1)
            if fecha_inicio.month == 12:
                fecha_fin = fecha_inicio.replace(day=31)
            else:
                fecha_fin = (fecha_inicio.replace(month=fecha_inicio.month + 1, day=1) - timedelta(days=1))
        except ValueError:
            fecha_inicio = fecha_fin = None
    else:
        fecha_inicio = practicante.fecha_ingreso
        fecha_fin = datetime.now().date()

    if fecha_inicio and fecha_fin:
        delta_dias = (fecha_fin - fecha_inicio).days + 1
        for i in range(delta_dias):
            dia_actual = fecha_inicio + timedelta(days=i)
            dia_semana_actual = DIA_SEMANA_MAP[dia_actual.strftime('%A').upper()]

            for h in horarios.filter(dia=dia_semana_actual):
                inicio_dia_local = lima.localize(datetime.combine(dia_actual, time(0, 0)))
                fin_dia_local = lima.localize(datetime.combine(dia_actual, time(23, 59, 59, 999999)))

                registros = list(
                    m.Asistencia.objects.filter(
                        practicante=practicante,
                        horario=h,
                        fecha_hora__gte=inicio_dia_local,
                        fecha_hora__lte=fin_dia_local
                    ).order_by('fecha_hora')
                )

                for idx, registro in enumerate(registros[:2]):
                    if registro.fecha_hora:
                        hora_local = registro.fecha_hora.astimezone(lima)
                        hora_mostrar = "-" if hora_local.time() == time(0, 0) else hora_local.strftime("%H:%M")
                    else:
                        hora_mostrar = "-"

                    data = {
                        'fecha': dia_actual,
                        'esperado': h.hora_entrada if idx == 0 else h.hora_salida,
                        'registrado': hora_mostrar,
                        'estado': estado_map.get(registro.estado_asistencia, "No registrada"),
                        'ubicacion': registro.ubicacion or "No registrado",
                    }

                    if idx == 0:
                        asistencias_entrada.append(data)
                    else:
                        asistencias_salida.append(data)

    context = {
        'asistencias_entrada': asistencias_entrada,
        'asistencias_salida': asistencias_salida,
        'filtro_fecha': filtro_fecha,
        'filtro_mes': filtro_mes,
    }

    return render(request, 'core/asistencias_por_dia.html', context)

# ---------- GESTIÓN DE CAPACITACIONES ----------
@login_required 
@user_passes_test(es_coordinador)
def gestion_capacitaciones(request):
    user = request.user
    coord = user.coordinador

    # ADMIN ve todas
    if coord.nivel_acceso == "ADMIN":
        capacitaciones = m.Capacitacion.objects.all().order_by('-fecha', '-hora')
    else:
        # SOLO capacitaciones creadas por este coordinador
        capacitaciones = m.Capacitacion.objects.filter(
            creado_por=coord
        ).order_by('-fecha', '-hora')

    return render(request, "core/gestion_capacitaciones.html", {
        "capacitaciones": capacitaciones,
        "usuario": user
    })

def enviar_aviso_capacitacion(capacitacion, destinatarios):
    """
    Envía un correo HTML de aviso sobre una capacitación.
    """
    asunto = f"Aviso: Nueva capacitación disponible"
    
    mensaje_html = f"""
    <html>
    <body style="font-family: Arial, sans-serif; background-color: #f4f4f4; padding: 20px;">
        <div style="max-width: 600px; margin: auto; background: #ffffff; padding: 20px; border-radius: 10px; box-shadow: 0 0 10px rgba(0,0,0,0.1);">
            <h2 style="color: #2c3e50;">{asunto}</h2>
            <p>Estimado/a,</p>
            <p>Se ha creado una nueva capacitación disponible:</p>
            <table style="width: 100%; border-collapse: collapse; margin-top: 10px;">
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;"><strong>Título</strong></td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.titulo}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;"><strong>Modalidad</strong></td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.modalidad}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;"><strong>Fecha</strong></td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.fecha}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;"><strong>Hora</strong></td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.hora}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; border: 1px solid #ddd;"><strong>Lugar</strong></td>
                    <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.lugar or 'No especificado'}</td>
                </tr>
            </table>
            <p style="margin-top: 20px;">Por favor, revisa la capacitación y realiza la inscripción si corresponde.</p>
            <p style="color: #888; font-size: 12px;">Este es un correo automático, por favor no respondas.</p>
        </div>
    </body>
    </html>
    """

    mensaje_texto = (
        f"Nueva capacitación disponible:\n\n"
        f"Título: {capacitacion.titulo}\n"
        f"Modalidad: {capacitacion.modalidad}\n"
        f"Fecha: {capacitacion.fecha}\n"
        f"Hora: {capacitacion.hora}\n"
        f"Lugar: {capacitacion.lugar or 'No especificado'}\n\n"
        "Por favor, revisa la capacitación y realiza la inscripción si corresponde."
    )

    send_mail(
        asunto,
        mensaje_texto,
        'proyectos77general@gmail.com',
        destinatarios,
        fail_silently=False,
        html_message=mensaje_html
    )

@login_required
@user_passes_test(es_coordinador)
def crear_capacitacion(request):
    user = request.user
    coord = user.coordinador  # Coordinador actual

    if request.method == "POST":
        form = CapacitacionForm(request.POST, coordinador=coord)
        if form.is_valid():
            cap = form.save(commit=False)
            cap.creado_por = coord
            cap.save()
            form.save_m2m()

            # Determinar destinatarios según público
            destinatarios = []

            if cap.publico == "TODOS":
                # Todos los practicantes
                practicantes = m.Practicante.objects.all()
                # Coordinadores que son SUPERVISOR
                supervisores = m.Coordinador.objects.filter(nivel_acceso="SUPERVISOR")
                destinatarios = [p.usuario.correo for p in practicantes] + \
                                [s.usuario.correo for s in supervisores]

            elif cap.publico == "ESPECIFICOS":
                destinatarios = [p.usuario.correo for p in cap.practicantes.all()]

            elif cap.publico == "AREA" and cap.area:
                destinatarios = [p.usuario.correo for p in m.Practicante.objects.filter(area=cap.area)]

            elif cap.publico == "TODOS_COORDINADOR":
                destinatarios = [p.usuario.correo for p in m.Practicante.objects.filter(area__creado_por=coord)]

            destinatarios = list(set(destinatarios))  # eliminar duplicados

            enviar_aviso_capacitacion(cap, destinatarios)

            messages.success(request, "Capacitación creada correctamente.")
            return redirect("gestion_capacitaciones")

    else:
        form = CapacitacionForm(coordinador=coord)

    return render(request, "core/crear_capacitacion.html", {"form": form})

@login_required
@user_passes_test(es_coordinador)
def editar_capacitacion(request, id):
    user = request.user
    coord = user.coordinador
    cap = get_object_or_404(m.Capacitacion, id=id)

    # Solo quien creó la capacitación puede editar
    if cap.creado_por != coord:
        messages.error(request, "No tienes permiso para editar esta capacitación.")
        return redirect("gestion_capacitaciones")

    if request.method == "POST":
        form = CapacitacionForm(request.POST, instance=cap, coordinador=coord)
        if form.is_valid():
            cap_mod = form.save(commit=False)
            cap_mod.save()
            form.save_m2m()

            # Determinar destinatarios según público
            destinatarios = []

            if cap_mod.publico == "TODOS":
                practicantes = m.Practicante.objects.all()
                supervisores = m.Coordinador.objects.filter(nivel_acceso="SUPERVISOR")
                destinatarios = [p.usuario.correo for p in practicantes] + \
                                [s.usuario.correo for s in supervisores]

            elif cap_mod.publico == "ESPECIFICOS":
                destinatarios = [p.usuario.correo for p in cap_mod.practicantes.all()]

            elif cap_mod.publico == "AREA" and cap_mod.area:
                destinatarios = [p.usuario.correo for p in m.Practicante.objects.filter(area=cap_mod.area)]

            elif cap_mod.publico == "TODOS_COORDINADOR":
                destinatarios = [p.usuario.correo for p in m.Practicante.objects.filter(area__creado_por=coord)]

            destinatarios = list(set(destinatarios))  # eliminar duplicados

            # Enviar aviso actualizado
            enviar_aviso_capacitacion(cap_mod, destinatarios)

            messages.success(request, "Capacitación actualizada correctamente.")
            return redirect("gestion_capacitaciones")

    else:
        form = CapacitacionForm(instance=cap, coordinador=coord)

    return render(request, "core/editar_capacitacion.html", {
        "form": form,
        "capacitacion": cap,
        "usuario": user
    })

@login_required
@user_passes_test(es_coordinador)
def eliminar_capacitacion(request, id):
    user = request.user
    coord = user.coordinador
    cap = get_object_or_404(m.Capacitacion, id=id)

    # Solo el creador puede eliminar
    if cap.creado_por != coord:
        messages.error(request, "No tienes permiso para eliminar esta capacitación.")
        return redirect("gestion_capacitaciones")

    if request.method == "POST":
        cap.delete()
        messages.success(request, "Capacitación eliminada correctamente.")
        return redirect("gestion_capacitaciones")

    return render(request, "core/eliminar_capacitacion.html", {
        "capacitacion": cap,
        "usuario": user
    })

@login_required
@user_passes_test(es_coordinador)
def lista_inscritos_capacitacion(request, id):
    user = request.user
    coord = user.coordinador
    capacitacion = get_object_or_404(m.Capacitacion, id=id)

    # Validar permisos
    if coord.nivel_acceso != "ADMIN" and capacitacion.creado_por != coord:
        messages.error(request, "No tienes permiso para ver los inscritos de esta capacitación.")
        return redirect("gestion_capacitaciones")

    practicantes_inscritos = capacitacion.practicantes.all().order_by('usuario__nombre', 'usuario__apellido')

    # Diccionario de asistencia con valor por defecto
    asistencia_dict = {}
    for p in practicantes_inscritos:
        asistencia = m.AsistenciaCapacitacion.objects.filter(capacitacion=capacitacion, practicante=p).first()
        if asistencia is None:
            asistencia = m.AsistenciaCapacitacion(presente=True)
        asistencia_dict[p.id] = asistencia

    # Calcular totales
    total_inscritos = practicantes_inscritos.count()
    total_asistio = sum(1 for a in asistencia_dict.values() if a.presente)
    total_falto = total_inscritos - total_asistio

    if request.method == "POST":
        for p in practicantes_inscritos:
            presente = request.POST.get(f"asistencia_{p.id}") == "True"
            asistencia, created = m.AsistenciaCapacitacion.objects.get_or_create(
                capacitacion=capacitacion, practicante=p,
                defaults={'presente': presente}
            )
            if not created:
                asistencia.presente = presente
                asistencia.save()
        messages.success(request, "Asistencias guardadas correctamente.")
        return redirect('lista_inscritos_capacitacion', id=capacitacion.id)

    return render(request, "core/lista_inscritos_capacitacion.html", {
        "capacitacion": capacitacion,
        "practicantes": practicantes_inscritos,
        "asistencia_dict": asistencia_dict,
        "usuario": user,
        "total_inscritos": total_inscritos,
        "total_asistio": total_asistio,
        "total_falto": total_falto,
    })


@login_required
@user_passes_test(es_coordinador)
def lista_inscritos_capacitacion_pdf(request, id):
    capacitacion = get_object_or_404(m.Capacitacion, id=id)
    practicantes_inscritos = capacitacion.practicantes.all().order_by('usuario__nombre', 'usuario__apellido')

    # Diccionario de asistencia con valor por defecto
    asistencia_dict = {}
    for p in practicantes_inscritos:
        asistencia = m.AsistenciaCapacitacion.objects.filter(capacitacion=capacitacion, practicante=p).first()
        if asistencia is None:
            asistencia = m.AsistenciaCapacitacion(presente=True)
        asistencia_dict[p.id] = asistencia

    # Calcular totales
    total_inscritos = practicantes_inscritos.count()
    total_asistio = sum(1 for a in asistencia_dict.values() if a.presente)
    total_falto = total_inscritos - total_asistio

    html_string = render_to_string(
        "core/lista_inscritos_capacitacion.html",
        {
            "capacitacion": capacitacion,
            "practicantes": practicantes_inscritos,
            "asistencia_dict": asistencia_dict,
            "pdf": True,
            "total_inscritos": total_inscritos,
            "total_asistio": total_asistio,
            "total_falto": total_falto,
        }
    )
    pdf_file = HTML(string=html_string, base_url=request.build_absolute_uri()).write_pdf()
    response = HttpResponse(pdf_file, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="inscritos_{capacitacion.id}.pdf"'
    return response

@login_required
@user_passes_test(es_practicante)
def capacitaciones_practicante(request):
    usuario = request.user
    practicante = usuario.practicante
    capacitacion_inscrita = None

    if request.method == "POST":
        capacitacion_id = request.POST.get("capacitacion_id")
        capacitacion = get_object_or_404(m.Capacitacion, id=capacitacion_id)

        if practicante not in capacitacion.practicantes.all():
            capacitacion.practicantes.add(practicante)

            # Enviar correo HTML
            asunto = f"Inscripción confirmada: {capacitacion.titulo}"
            mensaje_texto = (
                f"Hola {practicante.usuario.nombre} {practicante.usuario.apellido},\n\n"
                f"Te has inscrito correctamente a la capacitación: {capacitacion.titulo}\n"
                f"Fecha: {capacitacion.fecha}\n"
                f"Hora: {capacitacion.hora}\n"
                f"Lugar: {capacitacion.lugar}\n\n"
                "¡Te esperamos!"
            )

            mensaje_html = f"""
            <html>
            <body style="font-family: Arial, sans-serif; background-color: #f4f4f4; padding: 20px;">
                <div style="max-width: 600px; margin: auto; background: #ffffff; padding: 20px; border-radius: 10px; box-shadow: 0 0 10px rgba(0,0,0,0.1);">
                    <h2 style="color: #2c3e50;">Inscripción Confirmada</h2>
                    <p>Hola <strong>{practicante.usuario.nombre} {practicante.usuario.apellido}</strong>,</p>
                    <p>Te has inscrito correctamente a la capacitación:</p>
                    <table style="width: 100%; border-collapse: collapse;">
                        <tr>
                            <td style="padding: 8px; border: 1px solid #ddd;"><strong>Título</strong></td>
                            <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.titulo}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px; border: 1px solid #ddd;"><strong>Fecha</strong></td>
                            <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.fecha}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px; border: 1px solid #ddd;"><strong>Hora</strong></td>
                            <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.hora}</td>
                        </tr>
                        <tr>
                            <td style="padding: 8px; border: 1px solid #ddd;"><strong>Lugar</strong></td>
                            <td style="padding: 8px; border: 1px solid #ddd;">{capacitacion.lugar}</td>
                        </tr>
                    </table>
                    <p style="margin-top: 20px;">¡Te esperamos!</p>
                    <p style="color: #888; font-size: 12px;">Este es un correo automático, por favor no respondas.</p>
                </div>
            </body>
            </html>
            """

            send_mail(
                asunto,
                mensaje_texto,
                'proyectos77general@gmail.com',
                [practicante.usuario.correo],
                fail_silently=False,
                html_message=mensaje_html
            )


        capacitacion_inscrita = capacitacion
        return render(request, 'core/inscripcion_capacitacion.html', {
            'capacitacion': capacitacion_inscrita
        })

    areas_practicante = [practicante.area] if practicante.area else []

    capacitaciones = m.Capacitacion.objects.filter(
        Q(publico="TODOS") |  # <-- Agregado para todos
        Q(publico="TODOS_COORDINADOR") |
        Q(publico="ESPECIFICOS") |
        (Q(publico="AREA") & Q(area__in=areas_practicante))
    ).distinct().order_by('-fecha', '-hora')

    return render(request, 'core/inscripcion_capacitacion.html', {
        'capacitaciones': capacitaciones,
        'practicante': practicante
    })