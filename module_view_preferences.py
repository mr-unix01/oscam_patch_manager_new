"""Font preferences of the IT edition's Control Center modules."""

MIN_FONT_PT = 12
DEFAULT_FONT_PT = 16
MAX_FONT_PT = 24


def font_size(value):
    """Read a saved integer safely, including values stored as strings."""
    if isinstance(value, bool):
        return DEFAULT_FONT_PT
    try:
        size = int(str(value).strip())
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_FONT_PT
    return max(MIN_FONT_PT, min(MAX_FONT_PT, size))


def preference_key(module):
    return "module_view/font_pt/" + module
