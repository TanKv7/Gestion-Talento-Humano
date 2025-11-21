from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver
from core.models import Practicante
from core.asistencia_utils import marcar_ausentes_automaticamente

@receiver(user_logged_in)
def marcar_ausentes_al_login(sender, request, user, **kwargs):
    # Solo para practicantes
    if hasattr(user, 'practicante'):
        practicante = user.practicante
        marcar_ausentes_automaticamente(practicante)