from datetime import datetime, time, timedelta
from django.utils import timezone
from core.models import Asistencia

DIA_SEMANA_MAP = {
    "MONDAY": "LUNES",
    "TUESDAY": "MARTES",
    "WEDNESDAY": "MIÉRCOLES",
    "THURSDAY": "JUEVES",
    "FRIDAY": "VIERNES",
    "SATURDAY": "SÁBADO",
    "SUNDAY": "DOMINGO"
}

def marcar_ausentes_automaticamente(practicante):
    fecha_hoy = timezone.localtime(timezone.now()).date()
    ahora = timezone.localtime(timezone.now())
    fecha_inicio = practicante.fecha_ingreso

    horarios = practicante.horarios.filter(
        tipo_horario__nombre_tipo='JA',
        estado='APROBADO'
    )

    for i in range((fecha_hoy - fecha_inicio).days + 1):
        dia_actual = fecha_inicio + timedelta(days=i)
        dia_semana_actual = DIA_SEMANA_MAP[dia_actual.strftime('%A').upper()]

        horarios_dia = horarios.filter(dia=dia_semana_actual)

        for h in horarios_dia:
            # Filtra registros existentes para ese bloque y día
            registros_existentes = Asistencia.objects.filter(
                practicante=practicante,
                horario=h,
                fecha_hora__date=dia_actual
            )

            if registros_existentes.exists():
                continue  # Ya hay registros, no crear ausentes

            # Solo marcar ausente si ya pasó la hora de salida del bloque (para el día actual)
            if dia_actual == fecha_hoy and ahora.time() < h.hora_salida:
                continue  # Todavía no terminó el bloque, no marcar ausente

            # Crear 2 registros de AUSENTE con hora 00:00
            fecha_00_local = timezone.make_aware(datetime.combine(dia_actual, time(0, 0)))
            for _ in range(2):
                Asistencia.objects.create(
                    practicante=practicante,
                    horario=h,
                    fecha_hora=fecha_00_local,
                    ubicacion="No registrado",
                    estado_asistencia="AUSENTE"
                )


