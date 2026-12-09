from functools import lru_cache
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_REGULAR_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    Path(r"C:\Windows\Fonts\arial.ttf"),
    Path(r"C:\Windows\Fonts\segoeui.ttf"),
)

_BOLD_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
)


@lru_cache(maxsize=1)
def get_unicode_fonts() -> tuple[str, str]:
    regular = "Helvetica"
    bold = "Helvetica-Bold"

    for path in _REGULAR_CANDIDATES:
        if path.exists():
            try:
                pdfmetrics.registerFont(TTFont("AgroUnicode", str(path)))
                regular = "AgroUnicode"
                break
            except Exception:
                continue

    for path in _BOLD_CANDIDATES:
        if path.exists():
            try:
                pdfmetrics.registerFont(TTFont("AgroUnicodeBold", str(path)))
                bold = "AgroUnicodeBold"
                break
            except Exception:
                continue

    if bold == "Helvetica-Bold" and regular == "AgroUnicode":
        bold = regular
    return regular, bold
