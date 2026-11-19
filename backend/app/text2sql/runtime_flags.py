"""Boolean runtime settings only; credentials never enter status or traces."""
import os


def effective_flags(settings):
    values = settings.model_dump() if hasattr(settings, "model_dump") else vars(settings)
    flags = {name.upper(): value for name, value in values.items() if type(value) is bool}
    flags["GEMINI_KEY_FROM_ENV"] = os.environ.get("GEMINI_KEY_FROM_ENV", "").lower() == "true"
    return flags
