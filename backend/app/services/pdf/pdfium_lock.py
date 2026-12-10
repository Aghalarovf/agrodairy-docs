import math
import threading

# PDFium's C++ library maintains global font/glyph cache state that is not thread-safe.
# Every pypdfium2 call in the same process must be serialized through this lock to prevent
# corrupted glyph metrics (overlapping text), blank renders, and random 500/PdfiumError crashes.
PDFIUM_LOCK = threading.RLock()

# F-11: Cap rendered bitmap area (~16 MP = ~64 MB RGBA) so giant PDF pages (e.g. 14400x14400 pt)
# can never exhaust server RAM or stall the PDFIUM_LOCK.
MAX_RENDER_PIXELS = 16_000_000
MAX_RENDER_DIM = 6000


def safe_render_scale(page_width_pt: float, page_height_pt: float, requested_scale: float) -> float:
    w = max(1.0, float(page_width_pt))
    h = max(1.0, float(page_height_pt))
    scale = max(0.1, float(requested_scale))
    max_by_dim = min(MAX_RENDER_DIM / w, MAX_RENDER_DIM / h)
    max_by_area = math.sqrt(MAX_RENDER_PIXELS / (w * h))
    return max(0.05, min(scale, max_by_dim, max_by_area))
