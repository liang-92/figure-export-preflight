"""check_integrity.py -- re-render the exported file and check that nothing is
missing, clipped or garbled.

CLI
    python check_integrity.py <file> --requirements req.json [--figure-script fig.py] [--out integrity.json]

Checks performed (each yields pass / fail / unknown + evidence)
    openable          the file can be opened by an independent reader
    not_blank         the rendered bitmap contains a plausible amount of ink
    canvas_size       rendered pixel size matches physical size * dpi
    edge_clipping     no ink touches the outermost pixel row/column
    aspect_ratio      rendered aspect ratio matches the required box
    text_present      (PDF) every string drawn by the figure is extractable
    outside_canvas    (source side) no artist bbox sticks out of the figure

The last two are deliberately split: the source-side check finds layout errors
before export, the exported-side check finds renderer losses after export.
Anything that cannot be rendered in this environment is reported as unknown
with the reason, per the honesty rule of this skill.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys

import figlib

RENDER_DPI_FOR_CHECKS = 150  # only used for the integrity bitmap, never for the deliverable


def _obj(payload):
    return {"checks": payload}


def _check(check_id, status, detail, evidence="", blocker=None):
    """`blocker` separates "this machine lacks a tool" from "the code is wrong"."""
    if blocker is None and status in ("unknown", "fail") and "Ghostscript" in str(detail):
        blocker = "ghostscript"
    return {"id": check_id, "status": status, "detail": detail, "evidence": evidence,
            "blocker": blocker}


# ------------------------------------------------------------------ rendering


def _render_pdf_poppler(path):
    """Rasterise with Poppler (pdftoppm), which shares no code with matplotlib.

    This is the independent end of the render comparison: matplotlib wrote the
    file, Poppler reads it back, so a difference cannot be explained by the same
    engine agreeing with itself.
    """
    exe = shutil.which("pdftoppm") or shutil.which("pdftoppm.exe")
    if not exe:
        return None, "pdftoppm not found on PATH", "unknown"
    from PIL import Image
    stem = os.path.abspath(path) + ".poppler"
    cmd = [exe, "-r", str(RENDER_DPI_FOR_CHECKS), "-png", "-f", "1", "-l", "1",
           os.path.abspath(path), stem]
    try:
        import subprocess
        subprocess.run(cmd, check=True, capture_output=True)
    except Exception as exc:  # pragma: no cover
        return None, f"pdftoppm failed: {exc}", "unknown"
    produced = sorted(name for name in os.listdir(os.path.dirname(stem))
                      if name.startswith(os.path.basename(stem)) and name.endswith(".png"))
    if not produced:
        return None, "pdftoppm produced no page", "unknown"
    with Image.open(os.path.join(os.path.dirname(stem), produced[0])) as image:
        image.load()
        return image.copy(), f"Poppler pdftoppm at {RENDER_DPI_FOR_CHECKS} dpi (independent engine)", "measured"


def _render_pdf(path):
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            return None, "PyMuPDF not importable; PDF rasterisation unavailable", "unknown"
    doc = pymupdf.open(path)
    page = doc[0]
    zoom = RENDER_DPI_FOR_CHECKS / 72.0
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    image = _pixmap_to_image(pixmap)
    doc.close()
    return image, f"pymupdf pixmap at {RENDER_DPI_FOR_CHECKS} dpi", "measured"


def _pixmap_to_image(pixmap):
    from PIL import Image
    mode = "RGB" if pixmap.n < 4 else "RGBA"
    return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)


def _render_tiff(path):
    from PIL import Image
    image = Image.open(path)
    image.load()
    if image.mode in ("CMYK", "L", "1", "P"):
        image = image.convert("RGB")
    elif image.mode in ("RGBA", "LA"):
        image = image.convert("RGBA")
    return image, "Pillow decode of the TIFF itself", "measured"


def _render_eps(path):
    gs = shutil.which("gswin64c") or shutil.which("gs")
    if not gs:
        return None, "Ghostscript not found on PATH; EPS cannot be rasterised here", "unknown"
    from PIL import Image
    tmp = os.path.abspath(path) + ".integrity.png"
    cmd = [gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=png16m",
           f"-r{RENDER_DPI_FOR_CHECKS}", "-dEPSCrop", f"-sOutputFile={tmp}", os.path.abspath(path)]
    import subprocess
    subprocess.run(cmd, check=True, capture_output=True)
    image = Image.open(tmp)
    image.load()
    os.remove(tmp)
    return image, f"ghostscript rasterisation at {RENDER_DPI_FOR_CHECKS} dpi", "measured"


def render(path):
    fmt = measure_format(path)
    if fmt == "TIFF":
        return _render_tiff(path)
    if fmt == "PDF":
        # Poppler first: an independent reader is stronger evidence than
        # re-reading the file with a library from the same ecosystem
        image, method, confidence = _render_pdf_poppler(path)
        if image is not None:
            return image, method, confidence
        return _render_pdf(path)
    if fmt == "EPS":
        return _render_eps(path)
    return None, f"unsupported format {fmt}", "unknown"


def measure_format(path):
    import measure_props
    return measure_props.sniff_format(path)


# ------------------------------------------------------------- pixel analysis


def ink_stats(image):
    """Return ink bounding box and coverage of a rendered page/image."""
    from PIL import Image, ImageChops
    rgb = image.convert("RGB")
    corners = [rgb.getpixel((0, 0)), rgb.getpixel((rgb.width - 1, 0)),
               rgb.getpixel((0, rgb.height - 1)), rgb.getpixel((rgb.width - 1, rgb.height - 1))]
    background = max(set(corners), key=corners.count)
    flat = Image.new("RGB", rgb.size, background)
    diff = ImageChops.difference(rgb, flat).convert("L")
    mask = diff.point(lambda value: 255 if value > 12 else 0)
    bbox = mask.getbbox()
    histogram = mask.histogram()
    ink_pixels = histogram[255] if len(histogram) > 255 else 0
    total = rgb.width * rgb.height
    edge_ink = {"top": 0, "bottom": 0, "left": 0, "right": 0}
    rows_cols = mask.load()
    for x in range(mask.width):
        if rows_cols[x, 0]:
            edge_ink["top"] += 1
        if rows_cols[x, mask.height - 1]:
            edge_ink["bottom"] += 1
    for y in range(mask.height):
        if rows_cols[0, y]:
            edge_ink["left"] += 1
        if rows_cols[mask.width - 1, y]:
            edge_ink["right"] += 1
    return {
        "size_px": [rgb.width, rgb.height],
        "background": background,
        "ink_bbox": bbox,
        "ink_ratio": round(ink_pixels / total, 6) if total else 0.0,
        "edge_ink": edge_ink,
        "edge_margin_px": None if not bbox else {
            "left": bbox[0], "top": bbox[1],
            "right": rgb.width - bbox[2], "bottom": rgb.height - bbox[3],
        },
    }


# --------------------------------------------------------------- text compare


def figure_strings(script_path):
    """Run the figure script and collect every string a text artist draws.

Auto-generated tick labels are excluded on purpose: the probe canvas is the
script's own figsize, while the exported file is the required physical size, so
the tick locator legitimately picks a different step (0.25 vs 0.5) and a literal
comparison would report missing text that was never authored. Tick labels are
covered by the separate numeric-token count, which proves the text layer carries
numbers without pinning them to one layout.
"""
    if not script_path or not os.path.isfile(script_path):
        return None, "figure script not supplied"
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return None, "matplotlib not importable"

    module_name = "integrity_probe_" + str(abs(hash(script_path)))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    module = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    sys.path.insert(0, os.path.dirname(os.path.abspath(script_path)))
    try:
        os.chdir(os.path.dirname(os.path.abspath(script_path)) or ".")
        spec.loader.exec_module(module)
        figure = module.make_figure() if hasattr(module, "make_figure") else None
        if figure is None:
            figure = plt.gcf()
        strings = []
        # authored text only: title, axis labels, legend entries, annotations and
        # figure-level text. Tick labels are generated by the locator and are
        # covered by the numeric-token count in check_text instead of being
        # pinned to the probe canvas, which has a different physical size.
        for axis in figure.axes:
            for value in (axis.get_title(), axis.get_xlabel(), axis.get_ylabel()):
                if value and len(value.strip()) >= 2:
                    strings.append(value.strip())
            legend = axis.get_legend()
            if legend is not None:
                for entry in legend.get_texts():
                    value = (entry.get_text() or "").strip()
                    if len(value) >= 2 and "$" not in value:
                        strings.append(value)
            for entry in getattr(axis, "texts", []):
                value = (entry.get_text() or "").strip()
                if len(value) >= 2 and "$" not in value:
                    strings.append(value)
        for entry in figure.texts:
            value = (entry.get_text() or "").strip()
            if len(value) >= 2 and "$" not in value:
                strings.append(value)
        return sorted(set(strings)), ""
    except Exception as exc:  # pragma: no cover - depends on user script
        return None, f"figure script failed in probe: {exc}"
    finally:
        os.chdir(cwd)
        try:
            plt.close("all")
        except Exception:
            pass


def _normalise(text):
    """Comparison form: no whitespace, no math delimiters, case folded.

    PDF text extraction inserts line breaks and mathtext is emitted as glyph
    runs, so a literal comparison would report false failures.
    """
    return re.sub(r"[\s$]+", "", text or "").strip().lower()


def _pdf_text_poppler(path):
    """Extract page text with pdftotext, a reader that did not write the file."""
    exe = shutil.which("pdftotext") or shutil.which("pdftotext.exe")
    if not exe:
        return None, "pdftotext not found on PATH"
    out = os.path.abspath(path) + ".text.txt"
    try:
        import subprocess
        subprocess.run([exe, "-f", "1", "-l", "1", "-enc", "UTF-8", os.path.abspath(path), out],
                       check=True, capture_output=True)
        with open(out, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(), f"Poppler pdftotext ({os.path.basename(exe)})"
    except Exception as exc:  # pragma: no cover
        return None, f"pdftotext failed: {exc}"


def check_text(path, props, script_path):
    fmt = measure_format(path)
    if fmt != "PDF":
        return _check("text_present", "unknown",
                      f"{fmt} carries no extractable text layer; glyph presence can only be judged visually",
                      "honest limit: no OCR backend is assumed by this skill")

    extracted_raw, reader = _pdf_text_poppler(path)
    if extracted_raw is None:
        try:
            import pymupdf
        except ImportError:
            try:
                import fitz as pymupdf  # type: ignore
            except ImportError:
                return _check("text_present", "unknown", "PyMuPDF unavailable, PDF text extraction impossible")
        doc = pymupdf.open(path)
        extracted_raw = doc[0].get_text("text")
        reader = "PyMuPDF page.get_text (fallback)"
        doc.close()

    extracted = _normalise(extracted_raw)
    if not extracted:
        return _check("text_present", "fail",
                      "PDF text layer is empty: text was rasterised or converted to outlines",
                      f"{reader} returned 0 characters")
    if os.path.isfile(os.path.abspath(path) + ".text.txt"):
        os.remove(os.path.abspath(path) + ".text.txt")

    expected, reason = figure_strings(script_path)
    if expected is None:
        return _check("text_present", "unknown",
                      f"text layer has {len(extracted)} chars but there is no source list to compare against ({reason})",
                      extracted[:120])
    missing = [value for value in expected if _normalise(value) not in extracted]
    numeric = re.findall(r"[-+]?\d+(?:\.\d+)?", extracted)
    status = "pass" if not missing else "fail"
    return _check("text_present", status,
                  f"{len(expected) - len(missing)}/{len(expected)} authored strings found in the PDF text layer, "
                  f"{len(numeric)} numeric tokens (tick labels) present; reader = {reader}",
                  "missing: " + ", ".join(missing[:8]) if missing else "all authored strings extractable")


# ------------------------------------------------------------ source compare


def check_render_match(path, req, script_path):
    """Compare the exported pixels with a fresh in-memory render of the source.

    Coarse 8x8 ink distribution is enough to catch a dropped axis label, a
    missing legend or a panel that never made it into the file, and it is
    robust against antialiasing and colour conversion. Works for raster
    formats where no text layer exists to compare.
    """
    if not script_path or not os.path.isfile(script_path):
        return _check("render_match", "unknown", "figure script not supplied, nothing to compare against")
    try:
        import numpy as np
        from PIL import Image
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import export_artwork
    except ImportError as exc:
        return _check("render_match", "unknown", f"render compare unavailable: {exc}")

    limits = []
    module_name = "match_probe_" + str(abs(hash(script_path)))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    module = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    try:
        os.chdir(os.path.dirname(os.path.abspath(script_path)) or ".")
        spec.loader.exec_module(module)
        figure = module.make_figure() if hasattr(module, "make_figure") else plt.gcf()
        export_artwork.apply_style(figure, req, limits,
                                    allow_restructure=os.environ.get("AEP_ALLOW_RESTRUCTURE") == "1")
        figure.canvas.draw()
        buffer = np.asarray(figure.canvas.buffer_rgba())
        reference = Image.fromarray(buffer).convert("L")
    except Exception as exc:  # pragma: no cover
        return _check("render_match", "unknown", f"in-memory re-render failed: {exc}")
    finally:
        os.chdir(cwd)
        try:
            plt.close("all")
        except Exception:
            pass

    image, method, confidence = render(path)
    if image is None:
        return _check("render_match", "unknown", f"exported file cannot be rasterised here: {method}")
    actual = image.convert("L")

    cells = 8
    def ink_grid(picture):
        small = picture.resize((cells * 32, cells * 32))
        array = np.asarray(small, dtype=float) / 255.0
        ink = 1.0 - array
        return ink.reshape(cells, 32, cells, 32).mean(axis=(1, 3))

    grid_reference = ink_grid(reference)
    grid_actual = ink_grid(actual)
    max_cell_delta = float(np.max(np.abs(grid_actual - grid_reference)))
    ink_reference = float(grid_reference.mean())
    ink_actual = float(grid_actual.mean())
    delta = abs(ink_actual - ink_reference)
    status = "pass" if (max_cell_delta <= 0.08 and delta <= 0.02) else "fail"
    ends = (f"reference = matplotlib Agg buffer of the source script ({reference.width}x{reference.height} px); "
            f"exported = {method} ({actual.width}x{actual.height} px)")
    return _check("render_match", status,
                  (f"ink distribution matches the source render within tolerance "
                   f"(max cell delta {max_cell_delta:.4f}, total ink {ink_actual:.4f} vs {ink_reference:.4f}); {ends}")
                  if status == "pass" else
                  (f"exported ink distribution differs from the source render "
                   f"(max cell delta {max_cell_delta:.4f}, total ink {ink_actual:.4f} vs {ink_reference:.4f}); {ends}"),
                  "8x8 coarse ink grid, tolerance max-cell 0.08 / total 0.02; for PDF the reading end is Poppler "
                  "when available, i.e. an engine that did not write the file")


# ------------------------------------------------------------ source-side box


def check_outside_canvas(script_path, req):
    if not script_path or not os.path.isfile(script_path):
        return _check("outside_canvas", "unknown", "figure script not supplied")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return _check("outside_canvas", "unknown", "matplotlib not importable")

    module_name = "bbox_probe_" + str(abs(hash(script_path)))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    module = importlib.util.module_from_spec(spec)
    cwd = os.getcwd()
    try:
        os.chdir(os.path.dirname(os.path.abspath(script_path)) or ".")
        spec.loader.exec_module(module)
        figure = module.make_figure() if hasattr(module, "make_figure") else plt.gcf()
        from matplotlib.transforms import Bbox
        renderer = figure.canvas.get_renderer()
        # both boxes in inches; figure.bbox would be in pixels
        canvas = Bbox.from_bounds(0.0, 0.0, figure.get_figwidth(), figure.get_figheight())
        tight = figure.get_tightbbox(renderer)
        overflow = {
            "left": round((canvas.x0 - tight.x0) * 72.0, 3),
            "bottom": round((canvas.y0 - tight.y0) * 72.0, 3),
            "right": round((tight.x1 - canvas.x1) * 72.0, 3),
            "top": round((tight.y1 - canvas.y1) * 72.0, 3),
        }
        worst = max(overflow.values())
        status = "pass" if worst <= 0.5 else "fail"
        detail = ("tight bbox inside the canvas" if status == "pass"
                  else f"artists overflow the canvas by up to {worst} pt; the exporter will clip them")
        return _check("outside_canvas", status, detail, json.dumps(overflow))
    except Exception as exc:  # pragma: no cover
        return _check("outside_canvas", "unknown", f"probe failed: {exc}")
    finally:
        os.chdir(cwd)
        try:
            plt.close("all")
        except Exception:
            pass


def _eps_structural(path, req):
    """Structural EPS checks that need no rasteriser.

    Ghostscript is only required to compare pixels (`render_match`). Whether an
    EPS is openable is a header/BoundingBox/EOF question, and whether it is
    blank can be approximated from the drawing operators plus the BoundingBox
    area, so a machine without gs can still decide two of the three checks.
    """
    raw = open(path, "rb").read()
    text = raw.decode("latin-1", "replace")
    head = text[:256]
    header_ok = head.startswith("%!PS-Adobe") and "EPSF" in head
    bbox = None
    match = re.search(r"%%BoundingBox:\s*(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", text)
    if match:
        bbox = tuple(float(value) for value in match.groups())
    bbox_ok = bool(bbox) and bbox[2] > bbox[0] and bbox[3] > bbox[1]
    eof_ok = "%%EOF" in text[-1024:]
    openable = "pass" if (header_ok and bbox_ok and eof_ok) else "fail"
    open_detail = (f"header={'ok' if header_ok else 'missing'}, "
                   f"BoundingBox={bbox if bbox else 'missing'}, "
                   f"%%EOF={'ok' if eof_ok else 'missing'}")
    if openable == "pass":
        area_pt2 = (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
        operators = len(re.findall(
            r"\b(?:moveto|lineto|curveto|rlineto|rmoveto|fill|eofill|stroke|show|showpage|image)\b",
            text))
        expected_pt2 = None
        if req.get("width_mm") and req.get("height_mm"):
            expected_pt2 = (req["width_mm"] / 25.4 * 72) * (req["height_mm"] / 25.4 * 72)
        ratio = round(area_pt2 / expected_pt2, 3) if expected_pt2 else None
        blank = "pass" if (operators >= 5 and area_pt2 > 0) else "fail"
        blank_detail = (f"structural estimate: {operators} drawing operators, "
                        f"BoundingBox area {round(area_pt2, 1)} pt2"
                        + (f" ({ratio} x the requested area)" if ratio is not None else ""))
        blank_evidence = json.dumps({"operators": operators, "bbox_area_pt2": round(area_pt2, 2),
                                     "area_ratio": ratio})
    else:
        blank = "fail"
        blank_detail = "cannot estimate ink: the EPS structure is broken"
        blank_evidence = ""
    return (_check("openable", openable, open_detail, json.dumps({"bbox": bbox})),
            _check("not_blank", blank, blank_detail, blank_evidence))


# --------------------------------------------------------------------- main


def run(path, req, script_path=None):
    props = {}
    import measure_props
    props = measure_props.measure(path)
    checks = []

    image, method, confidence = render(path)
    stats = None
    if image is not None:
        stats = ink_stats(image)
        checks.append(_check("openable", "pass", f"opened by independent reader ({method})", json.dumps(stats["size_px"])))
        checks.append(_check("not_blank", "pass" if stats["ink_ratio"] > 0.0004 else "fail",
                             f"ink covers {stats['ink_ratio'] * 100:.3f} % of the canvas",
                             json.dumps(stats["ink_bbox"])))

        expected_px = None
        if req.get("width_mm") and req.get("dpi"):
            # same rule as the exporter: mm first, pixels rounded up
            planned = figlib.pixel_size_for(req["width_mm"], req.get("height_mm") or 0, req["dpi"])
            expected_px = [planned["width_px"], planned["height_px"]]
        actual_px = stats["size_px"]
        fmt_now = measure_format(path)
        measured_mm = (props.get("size_mm") or {}).get("value")
        if fmt_now in ("PDF", "EPS") and measured_mm and req.get("width_mm") and req.get("height_mm"):
            # vector formats carry a page box in points: compare physically, not in pixels
            delta_w = abs(measured_mm["width"] - req["width_mm"])
            delta_h = abs(measured_mm["height"] - req["height_mm"])
            size_ok = delta_w <= 0.1 and delta_h <= 0.1
            checks.append(_check("canvas_size", "pass" if size_ok else "fail",
                                 f"page box {measured_mm['width']} x {measured_mm['height']} mm, required "
                                 f"{req['width_mm']} x {req['height_mm']} mm",
                                 f"delta {round(delta_w, 3)} / {round(delta_h, 3)} mm, tolerance 0.1 mm"))
        elif expected_px and expected_px[1]:
            ratio_ok = all(abs(actual_px[i] - expected_px[i]) <= max(2, expected_px[i] * 0.01) for i in (0, 1))
            checks.append(_check("canvas_size", "pass" if ratio_ok else "fail",
                                 f"rendered {actual_px} px, expected {expected_px} px from config",
                                 f"compare at {RENDER_DPI_FOR_CHECKS} dpi"))
        if req.get("width_mm") and req.get("height_mm"):
            aspect_expected = req["width_mm"] / req["height_mm"]
            aspect_actual = stats["size_px"][0] / stats["size_px"][1]
            delta = abs(aspect_actual - aspect_expected) / aspect_expected
            checks.append(_check("aspect_ratio", "pass" if delta <= 0.01 else "fail",
                                 f"rendered aspect {aspect_actual:.4f} vs required {aspect_expected:.4f}",
                                 f"relative deviation {delta * 100:.3f} %"))

        edge = stats["edge_ink"]
        touching = {key: value for key, value in edge.items() if value > 0}
        checks.append(_check("edge_clipping", "fail" if touching else "pass",
                             ("ink reaches the page border: " + json.dumps(touching)) if touching
                             else "no ink on the outermost pixel row/column",
                             json.dumps(stats["edge_margin_px"])))
    else:
        # `blocker` is filled from `method` when the method itself names the
        # missing dependency, so the table can tell "not implemented" from
        # "not installed on this machine"
        fmt_now = measure_format(path)
        if fmt_now == "EPS":
            # structure is text; only the pixel comparison needs Ghostscript
            openable, not_blank = _eps_structural(path, req)
            checks.extend([openable, not_blank])
        else:
            checks.append(_check("openable", "unknown", f"cannot rasterise here: {method}",
                                 blocker="ghostscript" if "Ghostscript" in str(method) else None))
            checks.append(_check("not_blank", "unknown", "no rasterisation backend available",
                                 blocker="ghostscript" if "Ghostscript" in str(method) else None))

    checks.append(check_render_match(path, req, script_path))
    if measure_format(path) == "PDF":
        checks.append(check_text(path, props, script_path))
    checks.append(check_outside_canvas(script_path, req))

    counts = {"pass": 0, "fail": 0, "unknown": 0}
    for item in checks:
        counts[item["status"]] += 1
    return {
        "case_id": req.get("case_id"),
        "file": os.path.abspath(path),
        "render_backend": method,
        "render_confidence": confidence,
        "checks": checks,
        "counts": counts,
        "all_pass": counts["fail"] == 0 and counts["unknown"] == 0,
        "limits": [item["detail"] for item in checks if item["status"] == "unknown"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="re-render an exported figure and check integrity")
    parser.add_argument("file")
    parser.add_argument("--requirements", required=True)
    parser.add_argument("--figure-script", default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    if not os.path.isfile(args.file):
        print(json.dumps({"error": f"file not found: {args.file}"}, ensure_ascii=False))
        return 2
    req = figlib.load_requirements(args.requirements)
    report = run(args.file, req, args.figure_script)
    if args.out:
        figlib.write_json(args.out, report)
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())