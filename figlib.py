"""figlib.py -- shared helpers for figure-export-preflight.

Three rules enforced here:

1. Config driven. No dpi / size / colour mode / compression constant is a
   default of the tool: every value comes from the requirement JSON. Values
   the tool falls back to are recorded with ``source="fallback"`` so the
   preflight report can never pretend a requirement was met.
2. Measure, do not assume. Every measurement returns
   ``{value, method, confidence}`` with ``confidence`` in
   ``measured | inferred | unknown``. ``unknown`` always carries a reason.
3. Deterministic IO. All JSON is written UTF-8, sorted keys, fixed indent,
   so re-runs are byte comparable and idempotency can be proven by hash.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess

MM_PER_INCH = 25.4

# ---------------------------------------------------------------- json helpers


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, payload):
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def file_size_kb(path):
    return round(os.path.getsize(path) / 1024.0, 2)


# --------------------------------------------------------- requirement parsing

# canonical key -> accepted aliases (lower case, non alnum stripped)
_ALIASES = {
    "case_id": ["caseid", "id", "casename"],
    "file_name": ["filename", "outputname", "artifactname", "targetfile", "name"],
    "format": ["fileformat", "format", "outputformat", "ext", "extension"],
    "width_mm": [
        "widthmm", "mmwidth", "physicalwidthmm", "physicalwidth", "width",
        "figurewidth", "figwidth",
    ],
    "height_mm": [
        "heightmm", "mmheight", "physicalheightmm", "physicalheight", "height",
        "figureheight", "figheight",
    ],
    "width_in": ["widthin", "inchwidth", "widthinch", "widthinches"],
    "height_in": ["heightin", "inchheight", "heightinch", "heightinches"],
    "dpi": ["dpi", "resolution", "res", "dpimin", "mindpi", "targetdpi"],
    "color_mode": [
        "colormode", "colourmode", "colorspace", "colourspace", "cmode",
        "mode", "colorprofile",
    ],
    "compression": ["compression", "compress", "comp", "tiffcompression"],
    "fonts": [
        "fonts", "font", "fontfamily", "fontfamilies", "requiredfonts",
        "fontnames", "fontname",
    ],
    "transparency": ["transparency", "transparent", "alpha", "backgroundtransparent"],
    "line_width_pt": ["linewidthpt", "linewidth", "linewidths", "strokewidthpt", "strokewidth"],
    "min_font_pt": ["minfontpt", "minfontsiz", "minfontsizept", "fontminsize", "smallestfontpt"],
    "max_size_kb": ["maxsizekb", "maxfilesizekb", "maxsizek", "sizekbmax"],
    "max_size_mb": ["maxsizemb", "maxfilesizemb"],
    "max_bytes": ["maxbytes", "maxfilesizebytes", "filesizelimit"],
    "output_contract": ["outputcontract", "contract", "resultcontract"],
}

_SCAN_SKIP = {"raw", "requirements_source"}


def _norm_key(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _walk(node, out, path=""):
    """Collect leaf values per canonical key by alias match, depth first."""
    if isinstance(node, dict):
        for key, value in node.items():
            key_norm = _norm_key(key)
            for canonical, aliases in _ALIASES.items():
                if key_norm not in aliases:
                    continue
                if isinstance(value, list):
                    # a list of scalars (e.g. fonts) is a value, a list of dicts is structure
                    if all(not isinstance(item, (dict, list)) for item in value):
                        out.append((canonical, value, f"{path}/{key}"))
                elif not isinstance(value, dict):
                    out.append((canonical, value, f"{path}/{key}"))
            if key_norm in ("outputcontract", "contract") and isinstance(value, dict):
                out.append(("output_contract", value, f"{path}/{key}"))
            if isinstance(value, (dict, list)):
                _walk(value, out, f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, (dict, list)):
                _walk(value, out, f"{path}[{index}]")


def norm_color_mode(value):
    if value is None:
        return None
    text = re.sub(r"[^a-z0-9]", "", str(value).lower())
    if text in ("cmyk", "process", "devicecmyk"):
        return "CMYK"
    if text in ("gray", "grey", "grayscale", "greyscale", "devicegray", "l", "8bitgray"):
        return "GRAY"
    if text in ("rgb", "srgb", "devicergb", "truecolor", "rgba"):
        return "RGB"
    if text in ("1", "binary", "bitmap", "bilevel", "bw"):
        return "1"
    return str(value).upper()


def norm_format(value, file_name=None):
    text = str(value or "").strip().upper().lstrip(".")
    if not text and file_name:
        text = os.path.splitext(str(file_name))[1].strip(".").upper()
    mapping = {"TIF": "TIFF", "TIFF": "TIFF", "PDF": "PDF", "EPS": "EPS", "PS": "EPS"}
    return mapping.get(text, text or None)


def as_float(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def load_requirements(path):
    """Normalise an arbitrary requirement JSON into the canonical dict.

    Unknown-but-needed fields stay ``None`` plus a note; they are never filled
    with a silent default.
    """
    payload = read_json(path)
    found = []
    _walk(payload, found)

    picked = {}
    provenance = {}
    for canonical, value, where in found:
        # first occurrence wins, later duplicates are recorded as conflicts
        if canonical in picked:
            provenance.setdefault("conflicts", []).append(
                {"key": canonical, "kept": picked[canonical], "ignored": value, "where": where}
            )
            continue
        picked[canonical] = value
        provenance[canonical] = where

    req = {
        "case_id": picked.get("case_id") or os.path.splitext(os.path.basename(path))[0],
        "file_name": picked.get("file_name"),
        "format": None,
        "width_mm": None,
        "height_mm": None,
        "dpi": None,
        "color_mode": None,
        "compression": None,
        "fonts": [],
        "transparency": None,
        "line_width_pt": None,
        "max_size_kb": None,
        "output_contract": picked.get("output_contract"),
    }

    raw_format = picked.get("format")
    req["format"] = norm_format(raw_format, picked.get("file_name"))

    width_mm = as_float(picked.get("width_mm"))
    height_mm = as_float(picked.get("height_mm"))
    if width_mm is None and picked.get("width_in") is not None:
        width_mm = round(as_float(picked["width_in"]) * MM_PER_INCH, 4)
    if height_mm is None and picked.get("height_in") is not None:
        height_mm = round(as_float(picked["height_in"]) * MM_PER_INCH, 4)
    req["width_mm"] = width_mm
    req["height_mm"] = height_mm

    dpi = as_float(picked.get("dpi"))
    req["dpi"] = int(round(dpi)) if dpi else None
    req["color_mode"] = norm_color_mode(picked.get("color_mode"))

    compression = picked.get("compression")
    req["compression"] = str(compression).strip() if compression is not None else None

    fonts = picked.get("fonts")
    if isinstance(fonts, str):
        fonts = [part.strip() for part in re.split(r"[,;]", fonts) if part.strip()]
    elif isinstance(fonts, list):
        fonts = [str(item).strip() for item in fonts if str(item).strip()]
    else:
        fonts = []
    req["fonts"] = fonts

    transparency = picked.get("transparency")
    if isinstance(transparency, str):
        transparency = transparency.strip().lower() in ("1", "true", "yes", "y", "on")
    req["transparency"] = None if transparency is None else bool(transparency)
    req["line_width_pt"] = as_float(picked.get("line_width_pt"))
    # minimum type size: not every case states one, and the skill must not invent
    # a comfortable floor. When the case is silent the documented fallback is
    # 6 pt (common journal lower bound) and the provenance says it is ours.
    min_font = as_float(picked.get("min_font_pt"))
    req["min_font_pt"] = round(min_font, 2) if min_font else None
    req["min_font_source"] = ("requirement" if min_font
                              else "skill default 6.0 pt (case config states no minimum)")

    max_kb = as_float(picked.get("max_size_kb"))
    if max_kb is None and picked.get("max_size_mb") is not None:
        max_kb = as_float(picked["max_size_mb"]) * 1024.0
    if max_kb is None and picked.get("max_bytes") is not None:
        max_kb = as_float(picked["max_bytes"]) / 1024.0
    req["max_size_kb"] = round(max_kb, 2) if max_kb else None

    if not req["file_name"]:
        ext = (req["format"] or "tiff").lower()
        req["file_name"] = f"figure.{ext}"
        provenance["file_name"] = "derived:format"
    if not req["format"]:
        req["format"] = norm_format(None, req["file_name"])

    missing = [key for key in ("width_mm", "height_mm", "dpi", "color_mode") if req[key] is None]
    req["unresolved"] = missing
    req["provenance"] = provenance
    req["requirements_source"] = os.path.abspath(path)
    req["raw"] = payload
    return req


def requirement_gaps(req):
    """Human readable gaps, used by result.json ``uncertainties``."""
    notes = []
    labels = {
        "width_mm": "physical width",
        "height_mm": "physical height",
        "dpi": "resolution",
        "color_mode": "colour mode",
        "compression": "compression",
        "line_width_pt": "stroke width",
        "min_font_pt": "minimum type size",
        "max_size_kb": "file size ceiling",
        "transparency": "transparency policy",
        "fonts": "font requirement",
    }
    for key in ("width_mm", "height_mm", "dpi", "color_mode", "compression",
                "line_width_pt", "max_size_kb", "transparency", "fonts"):
        value = req.get(key)
        if value is None or value == []:
            notes.append(f"requirement '{labels[key]}' not present in config -> check reported as not_required")
    if req.get("unresolved"):
        notes.append("unresolved requirement keys: " + ", ".join(req["unresolved"]))
    return notes


# ------------------------------------------------------------- pixel budget

PX_SOFT_LIMIT = 60_000_000     # above: warn, keep requested dpi
PX_HARD_LIMIT = 250_000_000    # above: cap dpi and report the deviation


def pixel_budget(width_in, height_in, dpi):
    pixels = max(width_in, 0) * max(height_in, 0) * max(dpi, 0) ** 2
    state = "ok"
    if pixels > PX_HARD_LIMIT:
        state = "capped"
    elif pixels > PX_SOFT_LIMIT:
        state = "warn"
    return {
        "pixels": int(round(pixels)),
        "state": state,
        "soft_limit": PX_SOFT_LIMIT,
        "hard_limit": PX_HARD_LIMIT,
    }


# ------------------------------------------------------- content fingerprint


def content_fingerprint(path):
    """Hash what the file shows, ignoring producer metadata such as dates.

    Byte equality is not required for idempotency - a PDF writer stamps a
    creation date even when the drawing is identical. This fingerprint hashes
    the pixels (TIFF) or the page content (PDF) or the PostScript body without
    its date comments (EPS), so "same result twice" can be proven honestly.
    """
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as handle:
        head = handle.read(8)

    if head[:4] in (b"II*\x00", b"MM\x00*"):
        try:
            from PIL import Image
        except ImportError:
            return "unavailable:pillow"
        with Image.open(path) as image:
            payload = b"|".join([
                image.mode.encode(),
                str(image.size).encode(),
                str(image.info.get("dpi")).encode(),
                image.convert("RGB").tobytes() if image.mode == "CMYK" else image.tobytes(),
            ])
        return hashlib.sha256(payload).hexdigest()

    if head[:5] == b"%PDF-":
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf  # type: ignore
            except ImportError:
                return "unavailable:pymupdf"
        doc = pymupdf.open(path)
        parts = []
        for page in doc:
            parts.append(f"{page.rect.width:.3f}x{page.rect.height:.3f}")
            parts.append(page.get_text("text"))
            parts.append(str(len(page.get_drawings())))
            parts.append(str(len(page.get_images())))
        doc.close()
        return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()

    if head[:4] == b"%!PS":
        raw = path and open(path, "rb").read()
        cleaned = b"\n".join(line for line in raw.split(b"\n")
                             if b"CreationDate" not in line and b"ModDate" not in line)
        return hashlib.sha256(cleaned).hexdigest()

    return sha256_file(path)
DEFAULT_MIN_FONT_PT = 6.0

# metric-compatible substitutions that journals accept in practice when the
# named family is not installed. Anything not listed here stays unresolved and
# must be reported as a missing family, not silently swapped.
FONT_ALIASES = {
    "arial": ["Arial", "ArialMT", "Liberation Sans", "Helvetica", "Nimbus Sans", "DejaVu Sans"],
    "helvetica": ["Helvetica", "Arial", "Liberation Sans", "Nimbus Sans", "DejaVu Sans"],
    "helvetica neue": ["Helvetica Neue", "Helvetica", "Arial", "Liberation Sans", "DejaVu Sans"],
    "times new roman": ["Times New Roman", "TimesNewRomanPSMT", "Liberation Serif", "Nimbus Roman",
                        "DejaVu Serif"],
    "times": ["Times", "Times New Roman", "Liberation Serif", "Nimbus Roman", "DejaVu Serif"],
    "courier new": ["Courier New", "CourierNewPSMT", "Liberation Mono", "Nimbus Mono PS", "DejaVu Sans Mono"],
    "courier": ["Courier", "Courier New", "Liberation Mono", "DejaVu Sans Mono"],
    "symbol": ["Symbol", "Standard Symbols PS", "DejaVu Sans"],
    "serif": ["DejaVu Serif", "Liberation Serif", "Times New Roman"],
    "sans-serif": ["DejaVu Sans", "Liberation Sans", "Arial"],
}


def discover_font(family):
    """Resolve a requested family to something this machine can actually render.

    Order: exact name, then case-insensitive, then substring, then a
    metric-compatible alias from FONT_ALIASES, then give up. The result says
    which of those happened, so a report can distinguish "used Arial" from
    "used Liberation Sans because Arial is not installed".
    """
    if not family:
        return {"requested": family, "resolved": None, "match": "empty", "available": False}
    try:
        from matplotlib import font_manager
        names = sorted({entry.name for entry in font_manager.fontManager.ttflist})
    except Exception:
        return {"requested": family, "resolved": None, "match": "font-manager-unavailable", "available": False}

    lowered = {name.lower(): name for name in names}
    if family in names:
        return {"requested": family, "resolved": family, "match": "exact", "available": True}
    if family.lower() in lowered:
        return {"requested": family, "resolved": lowered[family.lower()], "match": "case-insensitive",
                "available": True}

    substring = [name for name in names if family.lower() in name.lower()]
    if substring:
        best = sorted(substring, key=len)[0]
        return {"requested": family, "resolved": best, "match": "substring", "available": True}

    for alias in FONT_ALIASES.get(family.lower(), []):
        if alias.lower() in lowered:
            return {"requested": family, "resolved": lowered[alias.lower()],
                    "match": "metric-compatible-alias", "available": True, "alias_for": alias}
    return {"requested": family, "resolved": None, "match": "unresolved", "available": False}


def size_tolerance_mm(dpi=None, fmt=None):
    """Effective size tolerance, derived from the smallest unit the format stores.

    * raster: one pixel at the target dpi, capped at 0.10 mm
    * vector: one point (EPS bounding boxes are integer points; 1 pt = 0.3528 mm)
    * nothing known: the legacy 0.10 mm

    The case configs carry no tolerance, so this rule is the skill's own and is
    reported next to every measurement.
    """
    if fmt and str(fmt).upper() in ("EPS", "PDF"):
        return 0.3528, "skill rule: 1 pt = 0.3528 mm (vector page box is stored in whole points)"
    if not dpi:
        return 0.10, "skill rule: 0.10 mm (config states no dpi)"
    pixel_mm = MM_PER_INCH / float(dpi)
    return round(min(0.10, pixel_mm), 4), f"skill rule: 1 px at {int(dpi)} dpi = {round(pixel_mm, 4)} mm"


def pixel_size_for(width_mm, height_mm, dpi):
    """Pixel size for a physical box, rounded UP so the canvas never falls short.

    85 mm at 600 dpi is 2007.87 px; rounding down yields 84.96 mm, rounding up
    yields 85.01 mm. The skill asks for the larger canvas and reports both.
    """
    import math
    if not dpi or not width_mm or not height_mm:
        return {}
    return {"width_px": int(math.ceil(float(width_mm) / MM_PER_INCH * float(dpi))),
            "height_px": int(math.ceil(float(height_mm) / MM_PER_INCH * float(dpi)))}


def environment_probe():
    """What this machine can actually do, recorded before any path is chosen."""
    import platform
    import shutil
    import sys as _sys

    def version(module_name):
        try:
            module = __import__(module_name)
            return getattr(module, "__version__", "unknown")
        except Exception:
            return None

    fonts = []
    try:
        from matplotlib import font_manager
        families = sorted({entry.name for entry in font_manager.fontManager.ttflist})
        fonts = [name for name in families if name in
                 ("Arial", "Helvetica", "Liberation Sans", "DejaVu Sans", "Times New Roman")]
    except Exception:
        families = []

    gs_path = shutil.which("gswin64c") or shutil.which("gs")
    gs_version = None
    if gs_path:
        try:
            completed = subprocess.run([gs_path, "--version"], capture_output=True, timeout=30)
            text = (completed.stdout or completed.stderr).decode("utf-8", "replace").strip()
            gs_version = text.splitlines()[0] if text else None
        except Exception as exc:  # pragma: no cover - depends on the host
            gs_version = f"probe failed: {exc}"

    return {
        "platform": platform.platform(),
        "python": _sys.version.split()[0],
        "matplotlib": version("matplotlib"),
        "pillow": version("PIL"),
        "numpy": version("numpy"),
        "pymupdf": version("pymupdf") or version("fitz"),
        "ghostscript": gs_path,
        "ghostscript_version": gs_version,
        "libreoffice": shutil.which("soffice") or shutil.which("libreoffice"),
        "pdftotext": shutil.which("pdftotext"),
        "fonts_available_for_this_case": fonts,
        "font_family_count": len(families),
        "pdf_backend": "pymupdf" if (version("pymupdf") or version("fitz")) else "unavailable",
    }

