import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import textwrap
import threading
import zipfile

try:
    from defusedxml import ElementTree as ET
except ImportError:
    import xml.etree.ElementTree as ET

from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.core.config import get_settings
from app.services.pdf.fonts import get_unicode_fonts
from app.utils.files import validate_pdf_file

OFFICE_MARKERS: dict[str, str] = {
    ".docx": "word/document.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}
_MAX_UNCOMPRESSED_OFFICE_BYTES = 250 * 1024 * 1024
_MAX_OFFICE_ZIP_ENTRIES = 2000
_MAX_RELS_XML_BYTES = 2 * 1024 * 1024
_AUTO_FETCH_REL_SUFFIXES = (
    "/image",
    "/attachedtemplate",
    "/externallinkpath",
    "/oleobject",
    "/subdocument",
    "/frame",
    "/audio",
    "/video",
    "/control",
)
_UNSAFE_EXTERNAL_PREFIXES = ("file:", "smb:", "ftp:", "javascript:", "data:", "\\\\")
_WIN_COM_LOCK = threading.Lock()


def _ps_single_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _convert_with_windows_office(input_path: Path, output_path: Path, ext: str) -> bool:
    if os.name != "nt" or get_settings().environment == "test":
        return False

    src = _ps_single_quote(str(input_path.resolve()))
    dst = _ps_single_quote(str(output_path.resolve()))

    if ext == ".docx":
        script = f"""
$ErrorActionPreference = 'Stop'
$word = $null
$doc = $null
try {{
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open({src})
    $doc.ExportAsFixedFormat({dst}, 17)
}} finally {{
    try {{ if ($doc -ne $null) {{ $doc.Close([ref]0) | Out-Null }} }} catch {{}}
    try {{ if ($word -ne $null) {{ $word.Quit() | Out-Null }} }} catch {{}}
}}
"""
    elif ext == ".xlsx":
        script = f"""
$ErrorActionPreference = 'Stop'
$excel = $null
$wb = $null
try {{
    $excel = New-Object -ComObject Excel.Application
    $excel.Visible = $false
    $excel.DisplayAlerts = $false
    $wb = $excel.Workbooks.Open({src}, 0, $true)
    $wb.ExportAsFixedFormat(0, {dst})
}} finally {{
    try {{ if ($wb -ne $null) {{ $wb.Close($false) | Out-Null }} }} catch {{}}
    try {{ if ($excel -ne $null) {{ $excel.Quit() | Out-Null }} }} catch {{}}
}}
"""
    elif ext == ".pptx":
        script = f"""
$ErrorActionPreference = 'Stop'
$ppt = $null
$pres = $null
try {{
    $ppt = New-Object -ComObject PowerPoint.Application
    $pres = $ppt.Presentations.Open({src}, -1, 0, 0)
    $pres.SaveAs({dst}, 32)
}} finally {{
    try {{ if ($pres -ne $null) {{ $pres.Close() | Out-Null }} }} catch {{}}
    try {{ if ($ppt -ne $null) {{ $ppt.Quit() | Out-Null }} }} catch {{}}
}}
"""
    else:
        return False

    with _WIN_COM_LOCK:
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False
    return output_path.exists() and output_path.stat().st_size > 0


def _validate_ooxml_relationships(zf: zipfile.ZipFile, names: set[str]) -> None:
    """Reject external auto-fetched resources, local file/UNC links, and DTD/XXE payloads in .rels files."""
    for name in names:
        lower = name.lower()
        if not lower.endswith(".rels"):
            continue
        info = zf.getinfo(name)
        if info.file_size > _MAX_RELS_XML_BYTES:
            raise ValueError("Office relationship metadata exceeds safe size limit")
        raw = zf.read(name)
        if b"<!ENTITY" in raw.upper() or b"<!DOCTYPE" in raw.upper():
            raise ValueError("Unsafe XML DTD declaration inside Office archive")
        try:
            root = ET.fromstring(raw)
        except Exception as exc:
            raise ValueError("Malformed Office relationship XML") from exc
        for elem in root.iter():
            if not elem.tag.endswith("Relationship"):
                continue
            target_mode = (elem.attrib.get("TargetMode") or "").strip().lower()
            target = (elem.attrib.get("Target") or "").strip()
            rel_type = (elem.attrib.get("Type") or "").strip().lower()
            if not target:
                continue
            target_lower = target.lower()
            if any(target_lower.startswith(pref) for pref in _UNSAFE_EXTERNAL_PREFIXES):
                raise ValueError("Office file contains unsafe external resource link")
            if target_mode == "external" and any(rel_type.endswith(suf) for suf in _AUTO_FETCH_REL_SUFFIXES):
                raise ValueError("Office file contains disallowed external auto-fetched resource")


def validate_office_file(path: Path) -> str:
    ext = path.suffix.lower()
    marker = OFFICE_MARKERS.get(ext)
    if not marker:
        raise ValueError("Unsupported Office format; only .docx, .xlsx, and .pptx are allowed")

    with path.open("rb") as fh:
        if not fh.read(4).startswith(b"PK\x03\x04"):
            raise ValueError("Invalid Office archive signature")

    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_OFFICE_ZIP_ENTRIES:
                raise ValueError("Office archive exceeds maximum entry count")
            names = {info.filename for info in infos}
            if marker not in names:
                raise ValueError(f"File does not match expected {ext} structure")
            # F-24: Reject macro-enabled OOXML payloads, ActiveX controls, and external link tables.
            for n in names:
                nl = n.lower()
                if nl.endswith("vbaproject.bin"):
                    raise ValueError("Macro-enabled Office files are not allowed")
                if nl.startswith("xl/externallinks/") or "/activex/" in nl or nl.startswith("word/activex/"):
                    raise ValueError("Office files with external links or ActiveX controls are not allowed")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > _MAX_UNCOMPRESSED_OFFICE_BYTES:
                raise ValueError("Office archive exceeds safe decompression limit")
            _validate_ooxml_relationships(zf, names)
    except zipfile.BadZipFile as exc:
        raise ValueError("Corrupted Office file") from exc

    return ext


def _find_soffice() -> str | None:
    for candidate in ("soffice", "libreoffice"):
        found = shutil.which(candidate)
        if found:
            return found
    for win_path in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ):
        if win_path.exists():
            return str(win_path)
    return None


def _extract_ooxml_lines(input_path: Path, ext: str) -> list[str]:
    lines: list[str] = []
    with zipfile.ZipFile(input_path, "r") as zf:
        if ext == ".docx":
            root = ET.fromstring(zf.read("word/document.xml"))
            for p in root.iter():
                if p.tag.endswith("}p"):
                    texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                    if texts:
                        lines.append("".join(texts))
        elif ext == ".xlsx":
            shared: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                sroot = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for si in sroot.iter():
                    if si.tag.endswith("}si"):
                        shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
            sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            for idx, sheet in enumerate(sheets, start=1):
                lines.append(f"--- Sheet {idx} ---")
                root = ET.fromstring(zf.read(sheet))
                for row in root.iter():
                    if row.tag.endswith("}row"):
                        vals: list[str] = []
                        for c_elem in row:
                            if not c_elem.tag.endswith("}c"):
                                continue
                            ctype = c_elem.attrib.get("t", "")
                            v_elem = next((ch for ch in c_elem if ch.tag.endswith("}v")), None)
                            if v_elem is None or v_elem.text is None:
                                vals.append("")
                            elif ctype == "s" and v_elem.text.isdigit() and int(v_elem.text) < len(shared):
                                vals.append(shared[int(v_elem.text)])
                            else:
                                vals.append(v_elem.text)
                        if any(vals):
                            lines.append("  |  ".join(vals))
        elif ext == ".pptx":
            slides = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            for idx, slide in enumerate(slides, start=1):
                lines.append(f"--- Slide {idx} ---")
                root = ET.fromstring(zf.read(slide))
                for p in root.iter():
                    if p.tag.endswith("}p"):
                        texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
                        if texts:
                            lines.append("".join(texts))
    return lines or ["(Empty document)"]


def _render_lines_to_pdf(lines: list[str], output_path: Path) -> int:
    regular_font, _ = get_unicode_fonts()
    page_w, page_h = A4
    margin = 50.0
    line_height = 15.0
    c = canvas.Canvas(str(output_path), pagesize=A4)
    c.setFont(regular_font, 10.5)
    y = page_h - margin
    pages = 1

    for raw_line in lines:
        wrapped = textwrap.wrap(raw_line, width=88) or [""]
        for seg in wrapped:
            if y < margin:
                c.showPage()
                c.setFont(regular_font, 10.5)
                y = page_h - margin
                pages += 1
            c.drawString(margin, y, seg)
            y -= line_height
    c.save()
    return pages


def _convert_with_libreoffice(soffice: str, input_path: Path, output_path: Path) -> None:
    # Isolate LibreOffice user profile per job so up to 50 parallel conversions never lock-collide.
    with tempfile.TemporaryDirectory(prefix="lo_prof_") as profile_dir:
        out_dir = output_path.parent
        profile_uri = Path(profile_dir).resolve().as_uri()
        cmd = [
            soffice,
            f"-env:UserInstallation={profile_uri}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nodefault",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(input_path),
        ]
        # M5 / F-24: Run LibreOffice in its own process group on POSIX so timeouts kill child soffice.bin too.
        popen_kwargs: dict = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
        try:
            _, stderr_bytes = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired as exc:
            if os.name != "nt":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    proc.kill()
            else:
                proc.kill()
            proc.communicate()
            raise RuntimeError("LibreOffice conversion timed out") from exc
        if proc.returncode != 0:
            err = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"LibreOffice conversion failed: {err[:200] or 'exit ' + str(proc.returncode)}")

        produced = out_dir / f"{input_path.stem}.pdf"
        if not produced.exists():
            raise RuntimeError("Converted PDF output was not produced")
        if produced.resolve() != output_path.resolve():
            shutil.move(str(produced), str(output_path))


def convert_office_to_visual_pdf(input_path: Path, output_path: Path) -> bool:
    """Convert an Office file to PDF preserving full visual design/fonts via LibreOffice or MS Office COM."""
    ext = validate_office_file(input_path)
    soffice = _find_soffice()
    if soffice:
        try:
            _convert_with_libreoffice(soffice, input_path, output_path)
            validate_pdf_file(output_path)
            return True
        except Exception:
            return False
    if _convert_with_windows_office(input_path, output_path, ext):
        try:
            validate_pdf_file(output_path)
            return True
        except Exception:
            return False
    return False


def office_to_pdf(input_path: Path, output_path: Path) -> int:
    ext = validate_office_file(input_path)
    soffice = _find_soffice()

    if not soffice:
        # On Windows without LibreOffice, use installed Microsoft Office COM for 100% design/font fidelity.
        if _convert_with_windows_office(input_path, output_path, ext):
            page_count = validate_pdf_file(output_path)
            return len(PdfReader(str(output_path), strict=False).pages) or page_count
        lines = _extract_ooxml_lines(input_path, ext)
        return _render_lines_to_pdf(lines, output_path)

    _convert_with_libreoffice(soffice, input_path, output_path)
    page_count = validate_pdf_file(output_path)
    return len(PdfReader(str(output_path), strict=False).pages) or page_count
