from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.conf import settings
from django.core.exceptions import ValidationError
from datetime import datetime

# MANAGER PERSONALIZADO
class UsuarioManager(BaseUserManager):
    def create_user(self, nombre, apellido, correo, password=None, **extra_fields):
        if not correo:
            raise ValueError("El usuario debe tener un correo electrónico")

        correo = self.normalize_email(correo)
        nombre = nombre.strip().capitalize()
        apellido = apellido.strip().capitalize()

        # Generar username automático (primera letra del nombre + apellido)
        base_username = (nombre[0] + apellido).lower().replace(" ", "")
        username = base_username
        contador = 1
        while self.model.objects.filter(username=username).exists():
            username = f"{base_username}{contador}"
            contador += 1

        usuario = self.model(
            correo=correo,
            nombre=nombre,
            apellido=apellido,
            username=username,
            **extra_fields
        )

        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_superuser(self, nombre, apellido, correo, password=None, **extra_fields):
        extra_fields.setdefault("rol", "COORDINADOR")
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("El superusuario debe tener is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("El superusuario debe tener is_superuser=True.")

        return self.create_user(nombre, apellido, correo, password, **extra_fields)

# MODELO BASE USUARIO
class Usuario(AbstractBaseUser, PermissionsMixin):
    ROLES = (
        ("COORDINADOR", "Coordinador"),
        ("PRACTICANTE", "Practicante"),
    )

    id = models.AutoField(primary_key=True)
    nombre = models.CharField(max_length=100)
    apellido = models.CharField(max_length=100)
    correo = models.EmailField(unique=True)
    username = models.CharField(max_length=50, unique=True)
    rol = models.CharField(max_length=20, choices=ROLES)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UsuarioManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = ["correo", "nombre", "apellido"]

    def __str__(self):
        return f"{self.nombre} {self.apellido} ({self.username}) - {self.rol}"

# COORDINADOR
class Coordinador(models.Model):
    NIVELES = (
        ("ADMIN", "Administrador General"),
        ("SUPERVISOR", "Supervisor"),
    )

    usuario = models.OneToOneField(Usuario, on_delete=models.CASCADE, related_name="coordinador")
    nivel_acceso = models.CharField(max_length=20, choices=NIVELES)

    def __str__(self):
        return f"{self.usuario.username} ({self.nivel_acceso})"

# MODELO ÁREA
class Area(models.Model):
    nombre = models.CharField(max_length=100, unique=True)
    creado_por = models.ForeignKey(
        Coordinador,
        on_delete=models.CASCADE,
        related_name="areas_creadas"
    )

    def __str__(self):
        return f"{self.nombre} (creado por {self.creado_por.usuario.username})"

# PRACTICANTE
class Practicante(models.Model):
    DIAS_SEMANA = [
        ("Lunes", "Lunes"),
        ("Martes", "Martes"),
        ("Miércoles", "Miércoles"),
        ("Jueves", "Jueves"),
        ("Viernes", "Viernes"),
        ("Sábado", "Sábado"),
        ("Domingo", "Domingo"),
    ]

    usuario = models.OneToOneField(Usuario, on_delete=models.CASCADE, related_name="practicante")
    area = models.ForeignKey(Area, on_delete=models.SET_NULL, null=True, blank=True, related_name="practicantes")
    fecha_ingreso = models.DateField()
    fecha_egreso = models.DateField(null=True, blank=True)
    dias_presenciales = models.JSONField(default=list, blank=True)
    horario_enviado = models.BooleanField(default=False)

    def __str__(self):
        dias = ", ".join(self.dias_presenciales) if self.dias_presenciales else "Sin días asignados"
        return f"{self.usuario.username} ({dias})"


# TABLA TipoHorario
class TipoHorario(models.Model):
    """
    Define el tipo de horario:
    - Horas JA
    - Horas Laborales
    - Horas de Clase
    """
    TIPOS_HORARIO = [
        ('JA', 'Horas JA'),
        ('LABORALES', 'Horas Laborales'),
        ('CLASE', 'Horas de Clase'),
    ]

    nombre_tipo = models.CharField(
        max_length=50,
        choices=TIPOS_HORARIO,
        unique=True,
        verbose_name="Tipo de Horario"
    )

    def __str__(self):
        return dict(self.TIPOS_HORARIO).get(self.nombre_tipo, self.nombre_tipo)

# TABLA Horario
class Horario(models.Model):
    DIAS_SEMANA = [
        ('LUNES', 'Lunes'),
        ('MARTES', 'Martes'),
        ('MIÉRCOLES', 'Miércoles'),
        ('JUEVES', 'Jueves'),
        ('VIERNES', 'Viernes'),
        ('SÁBADO', 'Sábado'),
        ('DOMINGO', 'Domingo'),
    ]

    ESTADOS = [
        ('APROBADO', 'Aprobado'),
        ('RECHAZADO', 'Rechazado'),
        ('PENDIENTE', 'Pendiente'),
    ]

    dia = models.CharField(max_length=15, choices=DIAS_SEMANA)
    hora_entrada = models.TimeField()
    hora_salida = models.TimeField()
    bloque = models.PositiveIntegerField(help_text="Número de bloque")

    estado = models.CharField(
        max_length=15,
        choices=ESTADOS,
        default='PENDIENTE',
        verbose_name="Estado del Horario"
    )

    # Solo se llena si el horario fue rechazado
    motivo = models.TextField(
        blank=True,
        null=True,
        verbose_name="Motivo del Rechazo",
        help_text="Completar solo si el horario fue rechazado."
    )

    tipo_horario = models.ForeignKey(
        TipoHorario,
        on_delete=models.CASCADE,
        related_name='horarios',
        verbose_name="Tipo de Horario"
    )

    practicante = models.ForeignKey(
        'Practicante',
        on_delete=models.CASCADE,
        related_name='horarios',
        limit_choices_to={'rol': 'PRACTICANTE'},
        verbose_name="Practicante Asignado"
    )

    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Horario"
        verbose_name_plural = "Horarios"
        ordering = ['bloque', 'dia', 'hora_entrada']

    def __str__(self):
        return f"{self.practicante.usuario.username} - {self.dia} ({self.hora_entrada} - {self.hora_salida})"

    # Validación adicional (opcional)
    def clean(self):
        """
        Asegura que si el estado es 'RECHAZADO', el motivo no esté vacío.
        """
        from django.core.exceptions import ValidationError

        if self.estado == 'RECHAZADO' and not self.motivo:
            raise ValidationError("Debe especificar un motivo cuando el horario es rechazado.")

# TABLA Asistencia
class Asistencia(models.Model):
    """
    Registra la asistencia de los practicantes para horarios JA aprobados,
    calculando automáticamente el estado según entrada/salida.
    """
    ESTADOS_ASISTENCIA = [
        ('PRESENTE', 'Presente'),
        ('TARDANZA', 'Tardanza'),
        ('AUSENTE', 'Ausente'),
        ('SALIDA_ANTICIPADA', 'Salida Anticipada'),
    ]

    practicante = models.ForeignKey(
        'Practicante',
        on_delete=models.CASCADE,
        related_name='asistencias',
        verbose_name='Practicante'
    )

    horario = models.ForeignKey(
        'Horario',
        on_delete=models.CASCADE,
        related_name='asistencias',
        verbose_name='Horario Asociado',
        limit_choices_to={'estado': 'APROBADO', 'tipo_horario__nombre_tipo': 'JA'}
    )

    fecha_hora = models.DateTimeField(
        verbose_name='Fecha y Hora de la Marca'
    )

    ubicacion = models.CharField(
        max_length=255,
        verbose_name='Ubicación del Registro'
    )

    estado_asistencia = models.CharField(
        max_length=20,
        choices=ESTADOS_ASISTENCIA,
        blank=True,
        null=True,
        verbose_name='Estado de Asistencia'
    )

    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Asistencia'
        verbose_name_plural = 'Asistencias'
        ordering = ['practicante', 'fecha_hora']

    def __str__(self):
        return f"{self.practicante.usuario.username} - {self.fecha_hora} - {self.ubicacion} ({self.estado_asistencia})"

    def clean(self):
        """
        Calcula automáticamente el estado de asistencia según la marca y horario.
        """
        if self.horario:
            # Solo horarios APROBADOS y tipo JA
            if self.horario.estado != 'APROBADO' or self.horario.tipo_horario.nombre_tipo != 'JA':
                raise ValidationError("Solo se puede registrar asistencia para horarios JA aprobados.")

            # Comparar el día de la marca con el día del horario
            dia_marca = self.fecha_hora.strftime('%A').upper()
            dia_horario = self.horario.dia.upper()
            if dia_marca != dia_horario:
                self.estado_asistencia = 'AUSENTE'
                return

            # Hora de marca y hora de horario
            hora_marca = self.fecha_hora.time()
            hora_entrada = self.horario.hora_entrada
            hora_salida = self.horario.hora_salida

            # Determinar si la marca es entrada o salida
            diferencia_entrada = abs(datetime.combine(datetime.today(), hora_marca) -
                                     datetime.combine(datetime.today(), hora_entrada))
            diferencia_salida = abs(datetime.combine(datetime.today(), hora_marca) -
                                    datetime.combine(datetime.today(), hora_salida))

            if diferencia_entrada <= diferencia_salida:
                # Marca de entrada
                if hora_marca <= hora_entrada:
                    self.estado_asistencia = 'PRESENTE'
                else:
                    self.estado_asistencia = 'TARDANZA'
            else:
                # Marca de salida
                if hora_marca >= hora_salida:
                    self.estado_asistencia = 'PRESENTE'
                else:
                    self.estado_asistencia = 'SALIDA_ANTICIPADA'

    def save(self, *args, **kwargs):
        self.clean()  # Calcula estado antes de guardar
        super().save(*args, **kwargs)