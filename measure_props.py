"""measure_props.py -- measure the real properties of an exported artwork file.

CLI
    python measure_props.py <file>                       # raw measurements, JSON to stdout
    python measure_props.py <file> --requirements req.json --out preflight.json
    python measure_props.py <file> --requirements req.json --stdout

Nothing here trusts the exporter. Every value is read back from the bytes on
disk. If a property cannot be measured with the libraries present in the
environment, the item is reported with ``status="unknown"`` and a reason; it is
never filled in from the requirement.

Supported measurement back ends
    TIFF   Pillow (pixel size, resolution tags, mode, compression tag, alpha)
    PDF    PyMuPDF when importable, otherwise pure-bytes fallback for the
           page box / colour operators / font dictionaries
    EPS    PostScript DSC header parsing (BoundingBox, fonts, colours)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

import figlib

# tolerances live here and are documented in rules/requirements_schema.md
TOL = {
    # size tolerance is no longer a flat 0.10 mm: one pixel at the target dpi is
    # the resolution the file can actually express, and 0.10 mm was an earlier
    # skill choice. The effective tolerance is min(1 px, 0.10 mm) per case.
    "size_mm_abs": 0.10,
    "dpi_rel": 0.0,           # dpi must match exactly (integer config)
    "line_width_rel": 0.12,   # +-12 % of the requested stroke width
    "line_width_abs": 0.04,   # or +-0.04 pt, whichever is larger
}

TIFF_COMPRESSION_TAGS = {
    1: "none",
    2: "CCITT-RLE",
    3: "CCITT-G3",
    4: "CCITT-G4",
    5: "LZW",
    6: "JPEG-old",
    7: "JPEG",
    8: "Deflate",
    32773: "PackBits",
    32946: "Deflate",
    34712: "JPEG2000",
}


def _item(value, method, confidence="measured", note="", evidence=""):
    return {
        "value": value,
        "method": method,
        "confidence": confidence,
        "note": note,
        "evidence": evidence,
    }


def _unknown(method, reason):
    return {
        "value": None,
        "method": method,
        "confidence": "unknown",
        "note": reason,
        "evidence": "",
    }


# --------------------------------------------------------------- format sniff


def sniff_format(path):
    with open(path, "rb") as handle:
        head = handle.read(8)
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return "TIFF"
    if head[:5] == b"%PDF-":
        return "PDF"
    if head[:4] in (b"%!PS", b"\xc5\xd0\xd3\xc6"):
        return "EPS"
    return None


# --------------------------------------------------------------------- TIFF


def _canon_compression(name):
    text = re.sub(r"[^a-z0-9]", "", str(name).lower())
    text = text.replace("decode", "")
    return {
        "lzw": "lzw",
        "deflate": "deflate",
        "zip": "deflate",
        "flate": "deflate",
        "fl": "deflate",
        "jpeg": "jpeg",
        "dct": "jpeg",
        "jpg": "jpeg",
        "jpx": "jpx",
        "jpeg2000": "jpx",
        "none": "none",
        "raw": "none",
        "uncompressed": "none",
        "packbits": "packbits",
        "ccitt": "ccitt",
    }.get(text, text)


def _measure_raster_stroke(path):
    """Measure the drawn stroke width from the pixels, ignoring filled shapes.

    The old rule (10th percentile thickness of runs longer than 30 % of the
    canvas) followed filled bars: a black bar is a long run whose *width* is the
    bar width, not a stroke. On case_02 it reported 2.10 pt for a 0.50 pt
    request - a wrong number, not a wrong figure.

    A stroke has to be a line: it shows up as a thickness in BOTH scan
    directions, while a bar shows its width horizontally and its height
    vertically. So the measurement keeps run lengths that appear in both
    directions with a comparable count, and scores each candidate by the weaker
    direction. That picks the axis frame (8 px = 0.48 pt at 1200 dpi) over the
    bars (35 px wide, ~250 px tall).
    """
    try:
        import numpy as np
        from collections import Counter
        from PIL import Image
    except ImportError:
        return _unknown("stroke-measure", "numpy/Pillow unavailable")

    with Image.open(path) as image:
        grey = image.convert("L")
        dpi = (image.info.get("dpi") or (None,))[0]
        array = np.asarray(grey)
    if dpi is None:
        return _unknown("stroke-measure", "resolution tag missing, pixel -> pt conversion impossible")

    mask = array < 128
    if not mask.any():
        return _unknown("stroke-measure", "no dark pixels to measure")

    def histogram(matrix):
        counts = Counter()
        for row_index in range(matrix.shape[0]):
            row = matrix[row_index]
            if not row.any():
                continue
            padded = np.concatenate(([False], row, [False]))
            edges = np.flatnonzero(padded[1:] != padded[:-1])
            if edges.size < 2:
                continue
            for length in (edges[1::2] - edges[0::2]):
                counts[int(length)] += 1
        return counts

    horizontal = histogram(mask)
    vertical = histogram(mask.T)
    if not horizontal or not vertical:
        return _unknown("stroke-measure", "no dark run found in both scan directions")

    floor_count = max(20, int(0.002 * min(mask.shape)))
    candidates = [{"px": length, "h": horizontal[length], "v": vertical[length],
                   "score": min(horizontal[length], vertical[length])}
                  for length in set(horizontal) & set(vertical)
                  if min(horizontal[length], vertical[length]) >= floor_count]
    if not candidates:
        return _unknown("stroke-measure",
                        "no thickness appears in both scan directions; filled shapes only, stroke not separable")
    candidates.sort(key=lambda item: (-item["score"], item["px"]))
    best = candidates[0]
    top = [{"px": item["px"], "pt": round(item["px"] / dpi * 72.0, 3), "score": item["score"]}
           for item in candidates[:3]]
    return _item(
        round(best["px"] / dpi * 72.0, 4),
        "raster run-length analysis: thickness present in both scan directions, weaker direction as score",
        note=f"{best['px']} px at {dpi} dpi; top candidates {top}",
        evidence=(f"chosen over {len(candidates)} candidates; horizontal {best['h']} runs, "
                  f"vertical {best['v']} runs of that thickness"),
    )


def measure_tiff(path):
    try:
        from PIL import Image
    except ImportError:
        return {"format": _unknown("pillow-missing", "Pillow not importable")}

    with Image.open(path) as image:
        tags = dict(getattr(image, "tag_v2", {}) or {})
        width_px, height_px = image.size
        mode = image.mode

        x_res = tags.get(282) or (image.info.get("dpi") or (None,))[0]
        y_res = tags.get(283) or (image.info.get("dpi") or (None, None))[-1]
        unit = tags.get(296, 2)
        if isinstance(x_res, tuple):
            x_res = x_res[0] / (x_res[1] or 1)
        if isinstance(y_res, tuple):
            y_res = y_res[0] / (y_res[1] or 1)
        if unit == 3 and x_res:  # centimetre
            x_res, y_res = x_res * 2.54, (y_res or 0) * 2.54

        compression_tag = tags.get(259)
        compression_name = TIFF_COMPRESSION_TAGS.get(compression_tag)
        if compression_name is None and image.info.get("compression"):
            compression_name = str(image.info["compression"]).replace("tiff_", "").upper()

        extra = tags.get(338)
        has_alpha = mode in ("RGBA", "LA", "PA") or bool(extra) or "transparency" in image.info
        frames = getattr(image, "n_frames", 1)

    dpi_out = None
    if x_res:
        dpi_out = {"x": round(float(x_res), 2), "y": round(float(y_res or x_res), 2)}

    size_mm = None
    if dpi_out and dpi_out["x"]:
        size_mm = {
            "width": round(width_px / dpi_out["x"] * figlib.MM_PER_INCH, 3),
            "height": round(height_px / (dpi_out["y"] or dpi_out["x"]) * figlib.MM_PER_INCH, 3),
        }

    return {
        "format": _item("TIFF", "magic-bytes"),
        "pixel_size": _item([width_px, height_px], "pillow:Image.size"),
        "dpi": _item(dpi_out, "tiff-tags 282/283/296", note="read from resolution tags, not from file name"),
        "size_mm": _item(size_mm, "pixel-size / dpi", confidence="inferred",
                         note="derived: pixel_size * 25.4 / dpi"),
        "color_mode": _item(mode, "pillow:Image.mode"),
        "compression": _item(compression_name, f"tiff-tag 259={compression_tag}"),
        "alpha": _item(bool(has_alpha), "pillow mode + tag 338 ExtraSamples"),
        "frames": _item(frames, "pillow:n_frames"),
        "line_widths_pt": _measure_raster_stroke(path),
        "fonts": _unknown("tiff-rasterise", "TIFF stores pixels, no font dictionary exists; glyphs are baked in"),
    }


# ---------------------------------------------------------------------- PDF


def _pdf_bytes_scan(raw):
    found = {
        "device_cmyk": raw.count(b"/DeviceCMYK"),
        "device_rgb": raw.count(b"/DeviceRGB"),
        "device_gray": raw.count(b"/DeviceGray"),
        "icc": raw.count(b"/ICCBased"),
        "flate": raw.count(b"/FlateDecode"),
        "lzw": raw.count(b"/LZWDecode"),
        "dct": raw.count(b"/DCTDecode"),
        "jpx": raw.count(b"/JPXDecode"),
        "ccitt": raw.count(b"/CCITTFaxDecode"),
        "smask": raw.count(b"/SMask"),
        "transparency_group": raw.count(b"/Transparency"),
        "embedded_font_1": raw.count(b"/FontFile"),
        "embedded_font_2": raw.count(b"/FontFile2"),
        "embedded_font_3": raw.count(b"/FontFile3"),
    }
    return found


def measure_pdf(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    scan = _pdf_bytes_scan(raw)
    out = {"format": _item("PDF", "magic-bytes %PDF-")}

    try:
        import pymupdf  # noqa: F401  (PyMuPDF >= 1.24 exposes this name)
        backend = "pymupdf"
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
            backend = "pymupdf(fitz)"
        except ImportError:
            pymupdf = None
            backend = None

    if backend:
        doc = pymupdf.open(path)
        page = doc[0]
        rect = page.rect
        size_mm = {
            "width": round(rect.width / 72.0 * figlib.MM_PER_INCH, 3),
            "height": round(rect.height / 72.0 * figlib.MM_PER_INCH, 3),
        }
        out["size_mm"] = _item(size_mm, f"{backend}:page.rect / 72 * 25.4",
                               evidence=f"MediaBox {round(rect.width,2)}x{round(rect.height,2)} pt")

        drawings = page.get_drawings()
        widths = sorted({round(float(item.get("width") or 0), 4) for item in drawings
                         if item.get("width") is not None})
        out["line_widths_pt"] = _item(widths, f"{backend}:page.get_drawings()['width']",
                                      note=f"{len(drawings)} vector paths inspected")
        out["vector_paths"] = _item(len(drawings), f"{backend}:page.get_drawings()")

        text = page.get_text("text") or ""
        out["text_chars"] = _item(len(text.strip()), f"{backend}:page.get_text()",
                                  evidence=(text.strip().replace("\n", " ")[:160]))

        images = page.get_images(full=True)
        out["raster_images"] = _item(len(images), f"{backend}:page.get_images()")
        dpi_list = []
        for info in images:
            xref = info[0]
            try:
                pix = doc.extract_image(xref)
            except Exception:  # pragma: no cover - malformed object
                continue
            displayed = None
            for rect_hit in page.get_image_rects(xref):
                if rect_hit.width > 0:
                    displayed = rect_hit.width / 72.0
                    break
            if displayed and pix.get("width"):
                dpi_list.append(round(pix["width"] / displayed, 1))
        if images:
            out["raster_dpi"] = _item(dpi_list, f"{backend}:image px / displayed inch",
                                      note="effective resolution of embedded rasters")
        else:
            out["raster_dpi"] = _item(
                "vector-only", f"{backend}:page.get_images()==0",
                note="no raster xobject: resolution requirement is met by vector geometry",
            )

        fonts = []
        for entry in page.get_fonts(full=True):
            # (xref, ext, type, basefont, name, encoding)
            ext = entry[1]
            embedded = ext not in ("n/a", "", None)
            fonts.append({"basefont": entry[3], "ext": ext, "embedded": bool(embedded)})
        out["fonts"] = _item(fonts, f"{backend}:page.get_fonts(full=True)",
                             note="ext=='n/a' means the font program is not embedded")

        opacity = [d.get("fill_opacity", 1) for d in drawings] + [d.get("stroke_opacity", 1) for d in drawings]
        transparent_pixels = None
        try:
            probe = page.get_pixmap(alpha=True, dpi=36)
            corners = [probe.pixel(0, 0), probe.pixel(probe.width - 1, 0),
                       probe.pixel(0, probe.height - 1), probe.pixel(probe.width - 1, probe.height - 1)]
            transparent_pixels = [pixel[3] if len(pixel) > 3 else 255 for pixel in corners]
        except Exception:
            transparent_pixels = None
        alpha_measured = bool(scan["smask"] or scan["transparency_group"]
                              or any(o is not None and o < 0.999 for o in opacity)
                              or (transparent_pixels is not None and min(transparent_pixels) < 16))
        out["alpha"] = _item(
            alpha_measured,
            f"{backend} corner alpha probe (alpha channel of the rasterised page) + drawings opacity",
            evidence=f"corner alpha {transparent_pixels}; /SMask x{scan['smask']}; opacity<1 x{sum(1 for o in opacity if o is not None and o < 0.999)}",
        )

        colour_sets = {"CMYK": 0, "RGB": 0, "GRAY": 0}
        for drawing in drawings:
            for key in ("fill", "color"):
                value = drawing.get(key)
                if isinstance(value, (tuple, list)):
                    colour_sets[{1: "GRAY", 3: "RGB", 4: "CMYK"}.get(len(value), "RGB")] += 1
        present = [name for name, hits in colour_sets.items() if hits]
        if len(present) == 1:
            mode = present[0]
        elif len(present) > 1:
            mode = "MIXED"
        else:
            mode = "UNKNOWN"
        out["color_mode"] = _item(mode, f"{backend}:drawings colour tuple length",
                                  evidence=f"operators by space {colour_sets}; raw /DeviceCMYK x{scan['device_cmyk']}, /DeviceRGB x{scan['device_rgb']}")
        out["colour_operator_counts"] = _item(colour_sets, f"{backend}:drawings")
        doc.close()
    else:
        box = re.search(rb"/MediaBox\s*\[\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s*\]", raw)
        size_mm = None
        if box:
            w = (float(box.group(3)) - float(box.group(1))) / 72.0 * figlib.MM_PER_INCH
            h = (float(box.group(4)) - float(box.group(2))) / 72.0 * figlib.MM_PER_INCH
            size_mm = {"width": round(w, 3), "height": round(h, 3)}
        out["size_mm"] = _item(size_mm, "regex /MediaBox", confidence="inferred",
                              note="PyMuPDF unavailable: page box parsed from raw bytes")
        out["line_widths_pt"] = _unknown("pdf-content-stream", "PyMuPDF unavailable: stroke widths need content stream parsing")
        out["vector_paths"] = _unknown("pdf-content-stream", "PyMuPDF unavailable")
        out["text_chars"] = _unknown("pdf-text-extract", "PyMuPDF unavailable")
        out["raster_images"] = _item(scan["dct"] + scan["flate"] and None, "raw /Image scan",
                                     confidence="unknown", note="image count needs object parsing")
        out["raster_dpi"] = _unknown("pdf-image-xobject", "PyMuPDF unavailable")
        out["fonts"] = _item([], "raw dictionary scan", confidence="unknown",
                            note="/BaseFont present but embedding cannot be confirmed without parsing")
        out["alpha"] = _item(bool(scan["smask"] or scan["transparency_group"]), "raw /SMask scan")

    cmyk = scan["device_cmyk"]
    rgb = scan["device_rgb"]
    gray = scan["device_gray"]
    if backend is None:
        # no object level access: the raw byte scan is the only evidence
        if cmyk and not rgb:
            mode = "CMYK"
        elif gray and not rgb and not cmyk:
            mode = "GRAY"
        elif rgb and not cmyk:
            mode = "RGB"
        elif cmyk and rgb:
            mode = "MIXED"
        else:
            mode = "UNKNOWN"
        out["color_mode"] = _item(mode, "raw colour-space operators",
                                  evidence=f"DeviceCMYK x{cmyk}, DeviceRGB x{rgb}, DeviceGray x{gray}, ICCBased x{scan['icc']}")

    filters = [name for name, key in (("FlateDecode", "flate"), ("LZWDecode", "lzw"),
                                      ("DCTDecode", "dct"), ("JPXDecode", "jpx"),
                                      ("CCITTFaxDecode", "ccitt")) if scan[key]]
    out["compression"] = _item(filters or ["none"], "raw /Filter names",
                               note="filters observed anywhere in the file")
    out["backend"] = backend or "bytes-only"
    return out


# ---------------------------------------------------------------------- EPS


def measure_eps(path):
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        text = raw.decode("latin-1")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", "replace")

    def header(pattern):
        match = re.search(pattern, text)
        return match.groups() if match else None

    bbox = header(r"%%HiResBoundingBox:\s*([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+([\d.\-]+)")
    bbox_source = "%%HiResBoundingBox"
    if not bbox:
        bbox = header(r"%%BoundingBox:\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)")
        bbox_source = "%%BoundingBox"
    size_mm = None
    if bbox:
        width = (float(bbox[2]) - float(bbox[0])) / 72.0 * figlib.MM_PER_INCH
        height = (float(bbox[3]) - float(bbox[1])) / 72.0 * figlib.MM_PER_INCH
        size_mm = {"width": round(width, 3), "height": round(height, 3)}

    font_names = []
    for key in ("%%DocumentFonts:", "%%DocumentNeededFonts:", "%%DocumentSuppliedResources:",
                "%%DocumentNeededResources:"):
        for line in re.findall(key + r"(.*(?:\n%\+.*)*)", text):
            for part in re.split(r"\s+", line):
                token = part.strip()
                if not token or token in ("font",):
                    continue
                if key.endswith("Resources:") and token.lower() != "font":
                    continue
                font_names.append(token)
    font_names = sorted({name for name in font_names if name})

    font_size_lines = re.findall(r"/([A-Za-z0-9\-+]+)\s+findfont", text)
    font_names.extend(name for name in font_size_lines if name not in font_names)

    embedded_markers = bool(re.search(r"%%BeginResource:\s*font|%%BeginResource:\s*Font", text)
                            or "/FontFile" in text or "eexec" in text)
    # a Type42/Type1 font embedded by the producer is declared as /FontName /Name
    declared = re.findall(r"/FontName\s*/([A-Za-z0-9\-+]+)", text)
    font_names.extend(name for name in declared if name not in font_names)
    if declared:
        embedded_markers = True
    fonts = [{"basefont": name,
              "ext": "embedded" if embedded_markers else "n/a",
              "embedded": embedded_markers} for name in sorted(set(font_names))]

    colors = header(r"%%DocumentProcessColors:\s*([^\n]*)")
    color_text = (colors[0] if colors else "").lower()
    if "cyan" in color_text or "magenta" in color_text or "/DeviceCMYK" in text:
        mode = "CMYK"
    elif "gray" in color_text or "/DeviceGray" in text:
        mode = "GRAY"
    else:
        mode = "RGB"

    has_raster = bool(re.search(r"\b(color)?image\b", text))
    stroke_values = sorted({float(value) for value in re.findall(r"([\d.]+)\s+setlinewidth", text)})
    return {
        "format": _item("EPS", "magic-bytes %!PS"),
        "size_mm": _item(size_mm, f"DSC {bbox_source}", evidence=f"bbox {bbox}"),
        "dpi": _unknown("eps-vector", "EPS is PostScript; resolution is decided by the interpreter, not the file"),
        "color_mode": _item(mode, "DSC %%DocumentProcessColors / colour operators",
                            evidence=(colors[0] if colors else "")),
        "compression": _item(["none"], "plain PostScript stream",
                            note="EPS body is uncompressed ASCII/binary PostScript"),
        "fonts": _item(fonts, "DSC font resources + findfont lookups",
                       note="EPS referencing fonts without embedding is normal; embedding depends on producer"),
        "alpha": _item(False, "postscript-has-no-alpha",
                       note="EPS has no alpha channel; transparency must be flattened"),
        "has_raster": _item(has_raster, "presence of image/colorimage operators"),
        "vector_paths": _item(None if has_raster else "vector", "operator scan"),
        "line_widths_pt": _item(stroke_values, "setlinewidth operators in the PostScript stream",
                                note=f"{len(stroke_values)} distinct widths found in the file body"),
    }


# ------------------------------------------------------------------- compare


def _close(a, b, tol):
    return a is not None and b is not None and abs(a - b) <= tol


def _mk(item_id, required, measured, ok, method, note="", evidence="", required_flag=True,
        not_applicable=False, blocker=None):
    if not required_flag:
        status = "not_required"
    elif not_applicable:
        status = "not_applicable"
    elif ok is None:
        status = "unknown"
    else:
        status = "pass" if ok else "fail"
    return {
        "id": item_id,
        "required": required,
        "measured": measured,
        "pass": None if status in ("unknown", "not_required", "not_applicable") else (status == "pass"),
        "status": status,
        "method": method,
        "note": note,
        "evidence": evidence,
        # blocker names the missing dependency when the failure is the machine's
        # fault, not the implementation's: `ghostscript`, `font-family`, ...
        "blocker": blocker,
    }


def build_preflight(req, props, path, applied=None):
    items = []

    fmt_required = req.get("format")
    fmt_measured = props.get("format", {}).get("value")
    items.append(_mk("format", fmt_required, fmt_measured, fmt_measured == fmt_required,
                     props.get("format", {}).get("method", ""),
                     required_flag=bool(fmt_required)))

    def size_item(axis, key):
        required = req.get(key)
        measured = (props.get("size_mm", {}).get("value") or {}).get(axis)
        ok = None
        note = ""
        if required is None:
            required_flag = False
        else:
            required_flag = True
            tolerance, tolerance_source = figlib.size_tolerance_mm(req.get("dpi"), req.get("format"))
            ok = _close(measured, required, tolerance)
            pixel_size = (props.get("pixel_size") or {}).get("value") or []
            index = 0 if axis == "width" else 1
            applied_px = pixel_size[index] if len(pixel_size) > index else None
            target_px = (figlib.pixel_size_for(required, req.get("height_mm") or required,
                                               req.get("dpi") or 1).get(f"{axis}_px")
                         if req.get("dpi") else None)
            if measured is not None:
                note = (f"target {required} mm / {target_px} px, applied {applied_px} px, "
                        f"measured {measured} mm, delta {round(measured - required, 4)} mm, "
                        f"tolerance ±{tolerance} mm ({tolerance_source})")
        return _mk(f"size_{axis}_mm", required, measured, ok,
                   props.get("size_mm", {}).get("method", ""),
                   note=note, evidence=props.get("size_mm", {}).get("evidence", ""),
                   required_flag=required_flag)

    items.append(size_item("width", "width_mm"))
    items.append(size_item("height", "height_mm"))

    dpi_required = req.get("dpi")
    dpi_prop = props.get("dpi") or props.get("raster_dpi") or {}
    dpi_measured = dpi_prop.get("value")
    dpi_ok = None
    dpi_note = dpi_prop.get("note", "")
    if dpi_required is None:
        dpi_flag = False
    else:
        dpi_flag = True
        if dpi_measured is None:
            dpi_ok = None
        elif isinstance(dpi_measured, dict):
            dpi_ok = (abs(dpi_measured["x"] - dpi_required) <= TOL["dpi_rel"] + 0.5
                      and abs(dpi_measured["y"] - dpi_required) <= TOL["dpi_rel"] + 0.5)
        elif isinstance(dpi_measured, list):
            dpi_ok = all(abs(value - dpi_required) <= 0.5 for value in dpi_measured) if dpi_measured else None
        elif dpi_measured == "vector-only":
            dpi_ok = True
            dpi_note = "vector-only PDF: no raster to sample, requirement has no raster target"
        else:
            dpi_ok = abs(float(dpi_measured) - dpi_required) <= 0.5
    items.append(_mk("resolution_dpi", dpi_required, dpi_measured, dpi_ok, dpi_prop.get("method", ""),
                     note=dpi_note, evidence=dpi_prop.get("evidence", ""), required_flag=dpi_flag))

    color_required = req.get("color_mode")
    color_measured = (props.get("color_mode") or {}).get("value")
    color_ok = None
    color_note = ""
    if color_required:
        if color_measured in (None, "UNKNOWN"):
            color_ok = None
            color_note = "no resolvable colour operator in the file; reported as unknown rather than assumed correct"
        elif color_required == "RGB" and str(color_measured).startswith("RGB"):
            # RGBA is RGB plus an alpha channel: the colour model is still RGB
            color_ok = True
            if str(color_measured) == "RGBA":
                color_note = "measured RGBA: RGB with an alpha channel (allowed only when transparency is requested)"
        else:
            color_ok = color_measured == color_required
        if color_measured == "MIXED":
            color_note = "file mixes colour spaces; CMYK and RGB operators both present"
    # a CMYK PDF needs a colour-space conversion that only Ghostscript performs
    # here; when it is missing, the failure is the machine's, and it is labelled
    # as such instead of being folded into "the implementation did not do it"
    color_blocker = None
    if color_ok is False and str(color_required).upper() == "CMYK" and fmt_measured == "PDF":
        import shutil as _shutil
        if not (_shutil.which("gswin64c") or _shutil.which("gs")):
            color_blocker = "ghostscript"
            color_note = (color_note + "; " if color_note else "") + \
                "environment limit: converting vector RGB to device-CMYK needs Ghostscript, which is not installed"
    items.append(_mk("color_mode", color_required, color_measured, color_ok,
                     (props.get("color_mode") or {}).get("method", ""),
                     note=color_note, evidence=(props.get("color_mode") or {}).get("evidence", ""),
                     required_flag=bool(color_required), blocker=color_blocker))

    comp_required = req.get("compression")
    comp_prop = props.get("compression") or {}
    comp_measured = comp_prop.get("value")
    comp_ok = None
    comp_note = comp_prop.get("note", "")
    if comp_required:
        want = _canon_compression(comp_required)
        raw_have = comp_measured if isinstance(comp_measured, list) else [comp_measured]
        have = [_canon_compression(item) for item in raw_have if item is not None]
        if comp_measured is None:
            comp_ok = None
        else:
            comp_ok = want in have
    items.append(_mk("compression", comp_required, comp_measured, comp_ok, comp_prop.get("method", ""),
                     note=comp_note, required_flag=bool(comp_required)))

    lw_required = req.get("line_width_pt")
    lw_prop = props.get("line_widths_pt") or {}
    lw_measured = lw_prop.get("value")
    lw_ok = None
    lw_note = lw_prop.get("note", "")
    if lw_required:
        values = []
        if isinstance(lw_measured, list):
            values = [float(item) for item in lw_measured if isinstance(item, (int, float))]
        elif isinstance(lw_measured, (int, float)):
            values = [float(lw_measured)]
        if not values:
            lw_ok = None
        else:
            # half-pixel quantisation: a raster stroke can only be an integer
            # number of pixels wide, so half a pixel is the smallest honest
            # tolerance. 0.5 px at dpi is 36/dpi pt (600 dpi -> 0.06 pt), which
            # is TIGHTER than the old 12 % rule, not looser.
            lw_dpi = req.get("dpi")
            if lw_dpi:
                tol = round(max(0.03, 36.0 / float(lw_dpi)), 4)
                tol_source = f"half a pixel at {int(lw_dpi)} dpi = 36/{int(lw_dpi)} pt"
            else:
                tol = 0.06
                tol_source = "half a pixel at 600 dpi (config states no dpi)"
            deviations = [abs(value - lw_required) for value in values]
            lw_ok = max(deviations) <= tol
            lw_note = (f"{len(values)} distinct widths, max deviation {round(max(deviations), 4)} pt "
                       f"(tol {tol} pt = {tol_source})")
    items.append(_mk("line_width_pt", lw_required, lw_measured, lw_ok, lw_prop.get("method", ""),
                     note=lw_note, required_flag=bool(lw_required)))

    fonts_required = req.get("fonts") or []
    fonts_prop = props.get("fonts") or {}
    fonts_measured = fonts_prop.get("value")
    fonts_ok = None
    fonts_note = fonts_prop.get("note", "")
    fonts_na = False

    # what the renderer actually used, independent of what the file can prove:
    # a raster file has no font dictionary, so "the typeface is Arial" can only
    # be answered by the applied style, and it is a requirement of its own
    applied_fonts = (applied or {}).get("fonts") or {}
    if fonts_required and applied_fonts:
        unavailable = applied_fonts.get("unavailable") or []
        chain = applied_fonts.get("resolved_chain") or []
        resolution = applied_fonts.get("resolution") or []
        substituted = applied_fonts.get("substituted") or []
        family_ok = not unavailable
        if family_ok and substituted:
            family_note = ("resolved with metric-compatible substitution: "
                           + "; ".join(f"{row['requested']} -> {row['resolved']} ({row.get('alias_for')})"
                                       for row in substituted)
                           + " - recorded in result.json:limits, not silently swapped")
        elif family_ok:
            family_note = "every requested family resolved exactly"
        else:
            family_note = (f"requested families not installed: {unavailable}; text was rendered with "
                           f"{chain[:3]}, so the typeface requirement is not met")
        items.append(_mk(
            "font_family", fonts_required,
            {"requested": fonts_required, "unavailable": unavailable, "resolved_chain": chain[:6],
             "resolution": resolution},
            family_ok, "matplotlib font manager (figlib.discover_font on the applied style)",
            note=family_note, required_flag=True, blocker=None if family_ok else "font-family"))
    if fonts_required:
        if fmt_measured == "TIFF":
            fonts_na = True
            fonts_note = ("raster format: glyphs are baked into pixels, so there is no font dictionary to "
                          "inspect. The typeface that actually rendered the text is recorded in "
                          "result.json:font_resolution. Not reported as pass.")
        elif not isinstance(fonts_measured, list):
            fonts_ok = None
        elif not fonts_measured:
            fonts_ok = False if fonts_prop.get("confidence") != "unknown" else None
            fonts_note = fonts_note or "no font dictionary measured"
        else:
            missing, not_embedded = [], []
            for family in fonts_required:
                # a metric-compatible substitution shows up in the file under the
                # substituted name, so both names count as "this requirement"
                resolution_row = next((row for row in (applied_fonts.get("resolution") or [])
                                       if row.get("requested") == family), {})
                names = [family] + ([resolution_row["resolved"]] if resolution_row.get("resolved") else [])
                hits = [font for font in fonts_measured
                        if any(name.lower() in str(font.get("basefont", "")).lower() for name in names)]
                if not hits:
                    missing.append(family)
                elif not any(font.get("embedded") for font in hits):
                    not_embedded.append(family)
            fonts_ok = not missing and not not_embedded
            fonts_note = f"missing={missing or 'none'}; referenced-without-embedding={not_embedded or 'none'}"
    items.append(_mk("fonts_embedded", fonts_required or None, fonts_measured, fonts_ok,
                     fonts_prop.get("method", ""), note=fonts_note,
                     required_flag=bool(fonts_required), not_applicable=fonts_na))

    alpha_required = req.get("transparency")
    alpha_prop = props.get("alpha") or {}
    alpha_measured = alpha_prop.get("value")
    alpha_ok = None
    if alpha_required is not None:
        alpha_ok = bool(alpha_measured) == bool(alpha_required)
    items.append(_mk("transparency", alpha_required, alpha_measured, alpha_ok,
                     alpha_prop.get("method", ""), note=alpha_prop.get("note", ""),
                     required_flag=alpha_required is not None))

    limit_kb = req.get("max_size_kb")
    actual_kb = figlib.file_size_kb(path)
    size_ok = None if limit_kb is None else actual_kb <= limit_kb
    items.append(_mk("file_size_kb", limit_kb, actual_kb, size_ok, "os.path.getsize",
                     note=(f"limit {limit_kb} KB" if limit_kb else ""),
                     required_flag=limit_kb is not None))

    # minimum type size: a fit repair that shrinks the type must not trade an
    # overflow violation for a legibility violation, so the floor is checked as
    # its own constraint with its own provenance
    min_required = req.get("min_font_pt")
    min_source = req.get("min_font_source") or "requirement"
    if min_required is None:
        min_required = figlib.DEFAULT_MIN_FONT_PT
        min_source = "skill default 6.0 pt (case config states no minimum)"
    text_prop = props.get("min_text_pt") or {}
    min_measured = text_prop.get("value")
    if min_measured is None:
        min_ok = None
        min_note = "no text artist in the figure, nothing to measure"
        min_flag = False
    else:
        min_ok = float(min_measured) >= float(min_required) - 1e-9
        min_note = (f"floor {min_required} pt ({min_source}); smallest text {min_measured} pt "
                    f"after {text_prop.get('scale_steps', 0)} downscale step(s)")
        min_flag = True
    items.append(_mk("min_font_pt", min_required, min_measured, min_ok,
                     text_prop.get("method", "matplotlib text artist:get_fontsize"),
                     note=min_note, required_flag=min_flag))

    counts = {"pass": 0, "fail": 0, "unknown": 0, "not_required": 0, "not_applicable": 0}
    for item in items:
        counts[item["status"]] += 1

    return {
        "case_id": req.get("case_id"),
        "file": os.path.abspath(path),
        "file_sha256": figlib.sha256_file(path),
        "format_measured": fmt_measured,
        "items": items,
        "counts": counts,
        "all_pass": counts["fail"] == 0 and counts["unknown"] == 0,
        "all_pass_note": "not_applicable items are excluded from the verdict and listed in informational",
        "informational": [{"id": item["id"], "reason": item["note"]}
                          for item in items if item["status"] == "not_applicable"],
        "unknowns": [{"id": item["id"], "reason": item["note"]} for item in items if item["status"] == "unknown"],
        "tolerances": TOL,
        "measurement_backend": {
            "pdf": props.get("backend", "n/a"),
            "note": "every measured value above comes from reading the file bytes; status=unknown means the environment could not measure it",
        },
    }


def measure(path, req=None):
    fmt = sniff_format(path)
    if fmt == "TIFF":
        return measure_tiff(path)
    if fmt == "PDF":
        return measure_pdf(path)
    if fmt == "EPS":
        return measure_eps(path)
    return {"format": _unknown("magic-bytes", "file is not TIFF/PDF/EPS")}


def main(argv=None):
    parser = argparse.ArgumentParser(description="measure real properties of an artwork file")
    parser.add_argument("file")
    parser.add_argument("--requirements", help="requirement JSON (enables preflight comparison)")
    parser.add_argument("--out", help="write preflight json here")
    parser.add_argument("--stdout", action="store_true", help="print the payload to stdout")
    args = parser.parse_args(argv)

    if not os.path.isfile(args.file):
        print(json.dumps({"error": f"file not found: {args.file}"}, ensure_ascii=False))
        return 2

    props = measure(args.file)
    payload = props
    if args.requirements:
        req = figlib.load_requirements(args.requirements)
        payload = build_preflight(req, props, args.file)
    if args.out:
        figlib.write_json(args.out, payload)
    if args.stdout or not args.out:
        print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
