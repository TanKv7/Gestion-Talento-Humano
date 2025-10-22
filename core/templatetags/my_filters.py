from django import template
register = template.Library()

@register.filter
def get_item(dictionary, key):
    """Obtiene un valor de un diccionario por su clave. Devuelve [] si no existe."""
    if dictionary is None:
        return []
    return dictionary.get(key, [])