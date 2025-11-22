import string, random
from datetime import datetime
from django import forms
from django.core.mail import send_mail
from .models import Usuario, Coordinador, Practicante, Area, Horario, TipoHorario, Capacitacion

# Función para generar contraseña segura
def generar_contrasena_segura(longitud=12):
    import re
    mayusculas = string.ascii_uppercase
    minusculas = string.ascii_lowercase
    numeros = string.digits
    simbolos = "@$!%*?&"

    while True:
        contraseña = [
            random.SystemRandom().choice(mayusculas),
            random.SystemRandom().choice(minusculas),
            random.SystemRandom().choice(numeros),
            random.SystemRandom().choice(simbolos)
        ]
        todos = mayusculas + minusculas + numeros + simbolos
        for _ in range(longitud - 4):
            contraseña.append(random.SystemRandom().choice(todos))
        random.SystemRandom().shuffle(contraseña)
        password = ''.join(contraseña)
        # Validación con regex
        if (re.search(r'[A-Z]', password) and
            re.search(r'[a-z]', password) and
            re.search(r'[0-9]', password) and
            re.search(r'[@$!%*?&]', password)):
            return password

class UsuarioForm(forms.ModelForm):
    ROL_CHOICES = (
        ("COORDINADOR", "Coordinador"),
        ("PRACTICANTE", "Practicante"),
    )

    rol = forms.ChoiceField(choices=ROL_CHOICES, label="Rol")

    class Meta:
        model = Usuario
        fields = ['nombre', 'apellido', 'correo', 'rol']

# Formulario para Coordinador
class CoordinadorForm(UsuarioForm):
    NIVELES = (
        ("ADMIN", "Administrador General"),
        ("SUPERVISOR", "Supervisor"),
    )
    nivel_acceso = forms.ChoiceField(choices=NIVELES, label="Nivel de Acceso")

    class Meta(UsuarioForm.Meta):
        fields = UsuarioForm.Meta.fields + ['nivel_acceso']

    def save(self, commit=True):
        user = super().save(commit=False)
        
        # Generar un username único
        user.username = f"{user.nombre[0]}{user.apellido}".lower().replace(" ", "")
        while Usuario.objects.filter(username=user.username).exists():
            user.username += str(random.randint(0,9))

        # Generar contraseña segura
        contrasena = generar_contrasena_segura()
        user.set_password(contrasena)

        if commit:
            user.save()
            Coordinador.objects.create(usuario=user, nivel_acceso=self.cleaned_data['nivel_acceso'])
            self.enviar_correo(user, contrasena)

        return user

    def enviar_correo(self, user, contrasena):
        mensaje = f"""
        <html>
        <head>
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    background-color: #f7f7f7;
                    margin: 0;
                    padding: 20px;
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    background-color: #ffffff;
                    padding: 20px;
                    border-radius: 10px;
                    box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
                }}
                .header {{
                    background-color: #007bff;
                    color: white;
                    padding: 10px;
                    border-radius: 10px 10px 0 0;
                    text-align: center;
                }}
                .content {{
                    margin-top: 20px;
                }}
                .content p {{
                    font-size: 16px;
                    line-height: 1.6;
                }}
                .content table {{
                    width: 100%;
                    margin-top: 20px;
                    border-collapse: collapse;
                }}
                .content td {{
                    padding: 8px;
                    font-size: 16px;
                }}
                .footer {{
                    margin-top: 20px;
                    font-size: 14px;
                    text-align: center;
                    color: #777777;
                }}
                .footer a {{
                    color: #007bff;
                    text-decoration: none;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>Bienvenido/a a nuestro Sistema de Gestión de talento humano</h2>
                </div>
                <div class="content">
                    <p>Estimado/a <strong>{user.nombre}</strong>,</p>
                    <p>Tu cuenta ha sido creada con éxito. A continuación, te proporcionamos tus credenciales para que puedas acceder a tu cuenta:</p>
                    <table>
                        <tr>
                            <td><strong>Usuario:</strong></td>
                            <td>{user.username}</td>
                        </tr>
                        <tr>
                            <td><strong>Contraseña:</strong></td>
                            <td>{contrasena}</td>
                        </tr>
                    </table>
                    <p>Por razones de seguridad, te recomendamos cambiar tu contraseña tan pronto como ingreses al sistema.</p>
                </div>
                <div class="footer">
                    <p>Si tienes algún problema con tu cuenta, no dudes en <a href="mailto:proyectos77general@gmail.com">contactar con nuestro soporte</a>.</p>
                    <p>¡Gracias por ser parte de nuestro sistema!</p>
                </div>
            </div>
        </body>
        </html>
        """

        send_mail(
            'Credenciales de acceso - Sistema de Asistencia',
            'Texto alternativo',
            'proyectos77general@gmail.com',
            [user.correo],
            fail_silently=False,
            html_message=mensaje
        )

# Formulario para Practicante
class PracticanteForm(UsuarioForm):
    DIAS = [
        ('Lunes', 'Lunes'),
        ('Martes', 'Martes'),
        ('Miércoles', 'Miércoles'),
        ('Jueves', 'Jueves'),
        ('Viernes', 'Viernes'),
        ('Sábado', 'Sábado'),
        ('Domingo', 'Domingo'),
    ]

    area = forms.ModelChoiceField(
        queryset=Area.objects.all(),
        label="Área",
        required=True,
        error_messages={'required': 'El área es obligatoria.'}
    )
    fecha_ingreso = forms.DateField(
        label="Fecha de Ingreso",
        required=True,
        widget=forms.DateInput(attrs={'type': 'date'}),
        error_messages={'required': 'La fecha de ingreso es obligatoria.'}
    )
    fecha_egreso = forms.DateField(
        label="Fecha de Egreso",
        required=True,
        widget=forms.DateInput(attrs={'type': 'date'}),
        error_messages={'required': 'La fecha de egreso es obligatoria.'}
    )
    dias_presenciales = forms.MultipleChoiceField(
        choices=DIAS,
        widget=forms.CheckboxSelectMultiple,
        label="Días Presenciales",
        required=True,
        error_messages={'required': 'Debe seleccionar al menos un día presencial.'}
    )

    class Meta(UsuarioForm.Meta):
        fields = UsuarioForm.Meta.fields + ['area', 'fecha_ingreso', 'fecha_egreso', 'dias_presenciales']

    def save(self, commit=True):
        user = super().save(commit=False)
        
        # Generar un username único
        user.username = f"{user.nombre[0]}{user.apellido}".lower().replace(" ", "")
        while Usuario.objects.filter(username=user.username).exists():
            user.username += str(random.randint(0,9))

        # Generar contraseña segura
        contrasena = generar_contrasena_segura()
        user.set_password(contrasena)

        if commit:
            user.save()
            Practicante.objects.create(
                usuario=user,
                area=self.cleaned_data['area'],
                fecha_ingreso=self.cleaned_data['fecha_ingreso'],
                fecha_egreso=self.cleaned_data['fecha_egreso'],
                dias_presenciales=self.cleaned_data['dias_presenciales']
            )
            self.enviar_correo(user, contrasena)

        return user

    def enviar_correo(self, user, contrasena):
        # El contenido del correo
        mensaje = f"""
        <html>
        <head>
            <style>
                body {{
                    font-family: Arial, sans-serif;
                    background-color: #f7f7f7;
                    margin: 0;
                    padding: 20px;
                }}
                .container {{
                    max-width: 600px;
                    margin: 0 auto;
                    background-color: #ffffff;
                    padding: 20px;
                    border-radius: 10px;
                    box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
                }}
                .header {{
                    background-color: #007bff;
                    color: white;
                    padding: 10px;
                    border-radius: 10px 10px 0 0;
                    text-align: center;
                }}
                .content {{
                    margin-top: 20px;
                }}
                .content p {{
                    font-size: 16px;
                    line-height: 1.6;
                }}
                .content table {{
                    width: 100%;
                    margin-top: 20px;
                    border-collapse: collapse;
                }}
                .content td {{
                    padding: 8px;
                    font-size: 16px;
                }}
                .footer {{
                    margin-top: 20px;
                    font-size: 14px;
                    text-align: center;
                    color: #777777;
                }}
                .footer a {{
                    color: #007bff;
                    text-decoration: none;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>Bienvenido/a a nuestro Sistema de Gestión de talento humano</h2>
                </div>
                <div class="content">
                    <p>Estimado/a <strong>{user.nombre}</strong>,</p>
                    <p>Tu cuenta ha sido creada con éxito. A continuación, te proporcionamos tus credenciales para que puedas acceder a tu cuenta:</p>
                    <table>
                        <tr>
                            <td><strong>Usuario:</strong></td>
                            <td>{user.username}</td>
                        </tr>
                        <tr>
                            <td><strong>Contraseña:</strong></td>
                            <td>{contrasena}</td>
                        </tr>
                    </table>
                    <p>Por razones de seguridad, te recomendamos cambiar tu contraseña tan pronto como ingreses al sistema.</p>
                </div>
                <div class="footer">
                    <p>Si tienes algún problema con tu cuenta, no dudes en <a href="mailto:proyectos77general@gmail.com">contactar con nuestro soporte</a>.</p>
                    <p>¡Gracias por ser parte de nuestro sistema!</p>
                </div>
            </div>
        </body>
        </html>
        """

        # Enviar el correo
        send_mail(
            'Credenciales de acceso - Sistema de Asistencia',
            'Texto alternativo',  # Texto alternativo para clientes de correo que no soportan HTML
            'proyectos77general@gmail.com',  # Correo del remitente
            [user.correo],  # Correo del destinatario
            fail_silently=False,
            html_message=mensaje  # Cuerpo del correo en HTML
        )

# Formulario para Área
class AreaForm(forms.ModelForm):
    class Meta:
        model = Area
        fields = ['nombre']


# EDICION

class UsuarioEdicionForm(forms.ModelForm):
    class Meta:
        model = Usuario
        fields = ['nombre', 'apellido', 'correo']  # NO incluir 'rol'

class CoordinadorEdicionForm(UsuarioEdicionForm):
    nivel_acceso = forms.ChoiceField(choices=Coordinador.NIVELES, label="Nivel de Acceso")

    class Meta(UsuarioEdicionForm.Meta):
        fields = UsuarioEdicionForm.Meta.fields  # Solo los del usuario; nivel_acceso es externo

    def __init__(self, *args, **kwargs):
        # Para editar nivel_acceso que está en Coordinador
        instance = kwargs.get('instance')
        super().__init__(*args, **kwargs)
        if instance and hasattr(instance, 'coordinador'):
            self.fields['nivel_acceso'].initial = instance.coordinador.nivel_acceso

    def save(self, commit=True):
        user = super().save(commit=commit)
        nivel_acceso = self.cleaned_data.get('nivel_acceso')
        if hasattr(user, 'coordinador') and nivel_acceso:
            user.coordinador.nivel_acceso = nivel_acceso
            user.coordinador.save()
        return user

class PracticanteEdicionForm(UsuarioEdicionForm):
    area = forms.ModelChoiceField(queryset=Area.objects.all(), label="Área", required=False)
    fecha_ingreso = forms.DateField(
        widget=forms.DateInput(attrs={'type': 'date'}),
        required=False,
        input_formats=['%Y-%m-%d', '%d/%m/%Y']  # Para leer correctamente la base
    )
    fecha_egreso = forms.DateField(
        widget=forms.DateInput(attrs={'type': 'date'}),
        required=False,
        input_formats=['%Y-%m-%d', '%d/%m/%Y']
    )
    dias_presenciales = forms.MultipleChoiceField(
        choices=Practicante.DIAS_SEMANA,
        widget=forms.CheckboxSelectMultiple,
        label="Días Presenciales",
        required=False
    )

    class Meta(UsuarioEdicionForm.Meta):
        fields = UsuarioEdicionForm.Meta.fields  # Solo campos del usuario, los del practicante se manejan aparte

    def __init__(self, *args, **kwargs):
        instance = kwargs.get('instance')
        super().__init__(*args, **kwargs)
        if instance and hasattr(instance, 'practicante'):
            pract = instance.practicante
            self.fields['area'].initial = pract.area
            if pract.fecha_ingreso:
                self.fields['fecha_ingreso'].initial = pract.fecha_ingreso.strftime('%Y-%m-%d')
            if pract.fecha_egreso:
                self.fields['fecha_egreso'].initial = pract.fecha_egreso.strftime('%Y-%m-%d')
            # 🔹 Convertir todos los días a string para que coincidan con los choice_value
            dias = pract.dias_presenciales or []
            self.fields['dias_presenciales'].initial = [str(d) for d in dias]

    def save(self, commit=True):
        user = super().save(commit=commit)
        if hasattr(user, 'practicante'):
            pract = user.practicante
            pract.area = self.cleaned_data.get('area')
            pract.fecha_ingreso = self.cleaned_data.get('fecha_ingreso')
            pract.fecha_egreso = self.cleaned_data.get('fecha_egreso')
            pract.dias_presenciales = self.cleaned_data.get('dias_presenciales') or []
            if commit:
                pract.save()
        return user

# Formulario de Configuración Personal
class ConfiguracionForm(forms.ModelForm):
    """
    Permite al usuario (coordinador o administrador) actualizar su información personal:
    nombre, apellido y correo.
    """
    password_actual = forms.CharField(
        label="Contraseña Actual",
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': '••••••••'}),
        required=False
    )
    nueva_password = forms.CharField(
        label="Nueva Contraseña",
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': '••••••••'}),
        required=False
    )
    confirmar_password = forms.CharField(
        label="Confirmar Nueva Contraseña",
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': '••••••••'}),
        required=False
    )

    class Meta:
        model = Usuario
        fields = ['nombre', 'apellido', 'correo']
        widgets = {
            'nombre': forms.TextInput(attrs={'class': 'form-control'}),
            'apellido': forms.TextInput(attrs={'class': 'form-control'}),
            'correo': forms.EmailInput(attrs={'class': 'form-control'}),
        }

class HorarioForm(forms.ModelForm):
    class Meta:
        model = Horario
        fields = ['dia', 'hora_entrada', 'hora_salida', 'bloque', 'tipo_horario']
        widgets = {
            'dia': forms.Select(attrs={'class': 'form-control'}),
            'hora_entrada': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'hora_salida': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'bloque': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'tipo_horario': forms.Select(attrs={'class': 'form-control'}),
        }
        labels = {
            'dia': 'Día',
            'hora_entrada': 'Hora de Entrada',
            'hora_salida': 'Hora de Salida',
            'bloque': 'Bloque',
            'tipo_horario': 'Tipo de Horario',
        }

    def clean(self):
        cleaned_data = super().clean()
        hora_entrada = cleaned_data.get('hora_entrada')
        hora_salida = cleaned_data.get('hora_salida')

        if hora_entrada and hora_salida and hora_salida <= hora_entrada:
            raise forms.ValidationError("La hora de salida debe ser posterior a la hora de entrada.")

        return cleaned_data

class CapacitacionForm(forms.ModelForm):
    publico = forms.ChoiceField(
        choices=Capacitacion.TIPOS_PUBLICO,
        widget=forms.RadioSelect,
        label="Público"
    )

    area = forms.ModelChoiceField(
        queryset=Area.objects.none(),  # Se filtrará en la vista
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
        label="Área"
    )

    practicantes = forms.ModelMultipleChoiceField(
        queryset=Practicante.objects.none(),  # Se filtrará en la vista
        required=False,
        widget=forms.SelectMultiple(attrs={'class': 'form-control'}),
        label="Practicantes"
    )

    class Meta:
        model = Capacitacion
        fields = [
            'titulo',
            'ponente',
            'modalidad',
            'lugar',
            'fecha',
            'hora',
            'publico',
            'area',
            'practicantes',
            'descripcion',
        ]
        widgets = {
            'titulo': forms.TextInput(attrs={'class': 'form-control'}),
            'ponente': forms.TextInput(attrs={'class': 'form-control'}),
            'modalidad': forms.Select(attrs={'class': 'form-control'}),
            'lugar': forms.TextInput(attrs={'class': 'form-control'}),
            'fecha': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'dd/mm/yyyy'}),
            'hora': forms.TimeInput(attrs={'type': 'time', 'class': 'form-control'}),
            'descripcion': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
    def clean_fecha(self):
        fecha_str = self.cleaned_data.get('fecha')
        try:
            # Convertimos de dd/mm/yyyy a date
            fecha = datetime.strptime(fecha_str, '%d/%m/%Y').date()
        except ValueError:
            raise forms.ValidationError("La fecha debe estar en formato dd/mm/yyyy.")
        return fecha

    def __init__(self, *args, **kwargs):
        coordinador = kwargs.pop('coordinador', None)  # extraer de kwargs
        super().__init__(*args, **kwargs)  # pasar lo demás a ModelForm

        if coordinador:
            self.fields['area'].queryset = Area.objects.filter(creado_por=coordinador)
            self.fields['practicantes'].queryset = Practicante.objects.filter(area__creado_por=coordinador)
        # Deshabilitar área y practicantes si se elige "TODOS"
        if self.instance and self.instance.publico == "TODOS":
            self.fields['area'].widget.attrs['disabled'] = True
            self.fields['practicantes'].widget.attrs['disabled'] = True