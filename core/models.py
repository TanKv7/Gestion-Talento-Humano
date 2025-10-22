from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.conf import settings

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
        settings.AUTH_USER_MODEL,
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
        return f"{self.practicante.username} - {self.dia} ({self.hora_entrada} - {self.hora_salida})"

    # Validación adicional (opcional)
    def clean(self):
        """
        Asegura que si el estado es 'RECHAZADO', el motivo no esté vacío.
        """
        from django.core.exceptions import ValidationError

        if self.estado == 'RECHAZADO' and not self.motivo:
            raise ValidationError("Debe especificar un motivo cuando el horario es rechazado.")