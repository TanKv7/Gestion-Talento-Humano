import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth import update_session_auth_hash
from django.contrib import messages
from .models import Usuario, Coordinador, Practicante, Area
from .forms import CoordinadorEdicionForm, PracticanteEdicionForm, AreaForm, CoordinadorForm, PracticanteForm, ConfiguracionForm
from datetime import date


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

