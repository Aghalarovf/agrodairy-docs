import threading

# PDFium's C++ library maintains global font/glyph cache state that is not thread-safe.
# Every pypdfium2 call in the same process must be serialized through this lock to prevent
# corrupted glyph metrics (overlapping text), blank renders, and random 500/PdfiumError crashes.
PDFIUM_LOCK = threading.RLock()
