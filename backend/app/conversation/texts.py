"""Everything the patient hears, in English and in Spanish.

TBD: a Spanish speaker at Refuah must read the Spanish before go-live.
To change a sentence, change it here: the rest of the code doesn't need to change.
"""
from datetime import datetime

VOICE = {"en": "en-US", "es": "es-US"}  # the "language" we send to the PBX
OTHER = {"en": "es", "es": "en"}  # "Para español, diga español" switches to the other one


def lang_from(language: str) -> str:
    """The call's language from eCW: "es-US" -> "es". Anything else -> "en"."""
    return "es" if language.lower().startswith("es") else "en"


TEXT = {
    "en": {
        "greeting": "Hello, this is Refuah Health calling to confirm an appointment.",
        "has_appointment": "{name} has an appointment with {provider} at {facility} on {when}.",
        "question": "Can you make it? Please say confirm, cancel, or reschedule.",
        "switch": "Para español, diga español.",
        "cancel_choice": ("You'd like to cancel your appointment on {when}. "
                          "Should we cancel it now, or only once you have a new appointment? "
                          "Please say cancel now, or new appointment."),
        "cancel_confirm": ("Just to make sure: you want to cancel your appointment on {when}. "
                           "Is that right? Please say yes or no."),
        "cancelled": ("Your appointment on {when} has been cancelled. "
                      "Thank you for letting us know. Goodbye."),
        "confirmed": "Thank you, your appointment is confirmed. We look forward to seeing you. Goodbye.",
        "kept": "Okay, we won't cancel it.",
        "didnt_hear": "Sorry, I didn't hear you.",
        "hold": "Please hold while I transfer you to a staff member.",
        # No names or visit details on voicemail: someone else may hear it.
        "voicemail": ("Hello, this is Refuah Health calling about an upcoming appointment. "
                      "Please call us back. Thank you."),
    },
    "es": {
        "greeting": "Hola, le llamamos de Refuah Health para confirmar una cita.",
        "has_appointment": "{name} tiene una cita con {provider} en {facility} el {when}.",
        "question": "¿Puede venir? Por favor diga confirmar, cancelar o cambiar.",
        "switch": "For English, say English.",
        "cancel_choice": ("Quiere cancelar su cita del {when}. "
                          "¿La cancelamos ahora, o solo cuando tenga una nueva cita? "
                          "Por favor diga cancelar ahora, o nueva cita."),
        "cancel_confirm": ("Para estar seguros: quiere cancelar su cita del {when}. "
                           "¿Es correcto? Por favor diga sí o no."),
        "cancelled": "Su cita del {when} ha sido cancelada. Gracias por avisarnos. Adiós.",
        "confirmed": "Gracias, su cita está confirmada. Esperamos verle. Adiós.",
        "kept": "Muy bien, no la vamos a cancelar.",
        "didnt_hear": "Perdón, no le escuché.",
        "hold": "Por favor espere mientras le transfiero a un miembro del personal.",
        "voicemail": ("Hola, le llamamos de Refuah Health sobre una cita próxima. "
                      "Por favor devuélvanos la llamada. Gracias."),
    },
}

# Words that help the PBX's speech-to-text expect the right answers.
HINTS = {
    "en": {"main": ["confirm", "cancel", "reschedule", "yes", "no", "español"],
           "cancel": ["cancel now", "new appointment", "keep it"],
           "yes_no": ["yes", "no"]},
    "es": {"main": ["confirmar", "cancelar", "cambiar", "sí", "no", "English"],
           "cancel": ["cancelar ahora", "nueva cita", "no la cancele"],
           "yes_no": ["sí", "no"]},
}

DAYS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTHS_ES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def spoken_time(dt: datetime, lang: str = "en") -> str:
    """en: 'Wednesday, November 18 at 9:30 AM'
    es: 'miércoles 18 de noviembre a las 9:30 de la mañana'"""
    hour = dt.hour % 12 or 12
    if lang == "es":
        if dt.hour < 12:
            part = "de la mañana"
        elif dt.hour == 12:
            part = "del mediodía"
        elif dt.hour < 19:
            part = "de la tarde"
        else:
            part = "de la noche"
        at = "a la" if hour == 1 else "a las"  # "a la 1:00", "a las 2:00"
        return f"{DAYS_ES[dt.weekday()]} {dt.day} de {MONTHS_ES[dt.month - 1]} {at} {hour}:{dt:%M} {part}"
    am_pm = "AM" if dt.hour < 12 else "PM"
    return f"{dt:%A}, {dt:%B} {dt.day} at {hour}:{dt:%M} {am_pm}"
