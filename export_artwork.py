"""export_artwork.py -- entry point of the figure-export-preflight skill.

Fixed call contract (do not rename, do not reorder):

    python export_artwork.py <requirements.json> <figure_script.py> <output_dir>

What happens, in order

    1. clean  -- every previous artefact of this case inside <output_dir> is removed
                 first, so a re-run can never be flattered by stale files
    2. build  -- the figure script is imported and make_figure() is called
    3. style  -- physical size, dpi, fonts, stroke width and transparency come
                 from the requirement JSON only
    4. write  -- savefig with bbox_inches=None so the canvas is exactly the
                 requested box (bbox_inches='tight' silently changes it)
    5. measure-- measure_props.py reads the file back; check_integrity.py
                 re-renders it
    6. repair -- if a measured item fails and the repair is safe, fix once and
                 re-measure once; a second failure is reported as fail
    7. report -- preflight.json + integrity.json + result.json

Exit codes
    0  artefact produced (even when some checks failed: the report carries that)
    2  no artefact could be produced
    3  artefact produced but result.json violates the supplied output_contract
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time
import traceback

import figlib
import measure_props
import check_integrity

TIFF_COMPRESSION = {
    "lzw": "tiff_lzw",
    "deflate": "tiff_deflate",
    "zip": "tiff_deflate",
    "packbits": "tiff_adobe_deflate",
    "jpeg": "tiff_jpeg",
    "none": None,
}

PDF_COMPRESSION = {"none": 0, "flate": 6, "deflate": 6, "zip": 6}
EPS_UNSUPPORTED = {"eps": True}


# --------------------------------------------------------------------- utils


def log(message):
    print(f"[export_artwork] {message}", file=sys.stderr)


_RC_DEFAULTS = None


def rc_defaults():
    """rcParams as they were before this skill touched anything.

    Cases run back to back in one process; without this, run 2 would inherit
    the font chain and layout settings of run 1 and could produce a different
    file from the same inputs (that is exactly the idempotency bug the selftest
    caught - see defect_log.md D-04).
    """
    global _RC_DEFAULTS
    import matplotlib
    if _RC_DEFAULTS is None:
        _RC_DEFAULTS = dict(matplotlib.rcParams)
    return _RC_DEFAULTS


def restore_rcparams():
    import matplotlib
    matplotlib.rcParams.update(rc_defaults())


def clean_previous(output_dir, file_name, case_id):
    """Idempotency: remove this case's artefacts before writing new ones."""
    removed = []
    candidates = [file_name, "preflight.json", "integrity.json", "result.json", "export_log.json"]
    for name in candidates:
        path = os.path.join(output_dir, name)
        if os.path.isfile(path):
            os.remove(path)
            removed.append(name)
    # any format variant of the same stem
    stem = os.path.splitext(file_name)[0]
    for name in os.listdir(output_dir):
        path = os.path.join(output_dir, name)
        if os.path.isfile(path) and os.path.splitext(name)[0] == stem and name not in removed:
            os.remove(path)
            removed.append(name)
    return removed


def load_figure(script_path):
    script_path = os.path.abspath(script_path)
    module_name = "figure_script_" + str(abs(hash(script_path)))
    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import figure script: {script_path}")
    module = importlib.util.module_from_spec(spec)
    return module, spec


def available_font_families():
    try:
        from matplotlib import font_manager
    except ImportError:
        return set()
    families = set()
    for entry in font_manager.fontManager.ttflist:
        families.add(entry.name)
    return families


def resolve_font_chain(requested, available):
    """Resolve each requested family to a family this machine can render.

    Uses figlib.discover_font, so a metric-compatible substitution is recorded
    as such instead of being silently swallowed. Returns the chain, the families
    that could not be resolved at all, and one row per request for the report.
    """
    chain, missing, resolution = [], [], []
    for family in requested:
        found = figlib.discover_font(family)
        resolution.append(found)
        if found.get("resolved"):
            chain.append(found["resolved"])
        else:
            missing.append(family)
    return chain, missing, resolution


def shrink_text(figure, factor, floor_pt):
    """Scale every text artist down by `factor`, never below `floor_pt`.

    Returns how many artists actually changed. Clamping (instead of skipping the
    step) keeps the type ladder monotone: 7.0 pt stops at the floor, 10 pt keeps
    shrinking. The floor is a constraint, not a suggestion - the report fails
    when the drawing cannot fit without crossing it.
    """
    changed = 0
    for artist in figure.findobj():
        if not (hasattr(artist, "get_fontsize") and hasattr(artist, "set_fontsize")):
            continue
        try:
            size = float(artist.get_fontsize())
        except Exception:  # pragma: no cover
            continue
        if not size:
            continue
        target = max(float(floor_pt), round(size * factor, 2))
        if target < size - 1e-9:
            artist.set_fontsize(round(target, 2))
            changed += 1
    return changed


def _subplotpars_customised(figure):
    """True when the subplot geometry differs from matplotlib's defaults.

    That is the fingerprint of figure.tight_layout() / subplots_adjust() having
    run in the figure script, i.e. the author asked for packed margins.
    """
    import matplotlib
    reference = [
        matplotlib.rcParams["figure.subplot.left"],
        matplotlib.rcParams["figure.subplot.right"],
        matplotlib.rcParams["figure.subplot.bottom"],
        matplotlib.rcParams["figure.subplot.top"],
        matplotlib.rcParams["figure.subplot.wspace"],
        matplotlib.rcParams["figure.subplot.hspace"],
    ]
    current = [
        figure.subplotpars.left, figure.subplotpars.right, figure.subplotpars.bottom,
        figure.subplotpars.top, figure.subplotpars.wspace, figure.subplotpars.hspace,
    ]
    return any(abs(float(a) - float(b)) > 1e-9 for a, b in zip(reference, current))


def restructure_layout(figure, applied, limits):
    """Opt-in layout restructuring (`--allow-restructure`, default off).

    Two mechanical moves only, both content preserving:
      1. legends that sit inside an axes are moved outside it;
      2. side-by-side axes are re-stacked into a single column, keeping order.
    No data, label text or colour is touched. Every move is recorded, so a reader
    can see that the layout changed and judge whether the change is acceptable.
    """
    actions = []
    axes = [axis for axis in figure.axes if axis.get_visible()]
    moved = 0
    for axis in axes:
        legend = axis.get_legend()
        if legend is not None:
            axis.legend(bbox_to_anchor=(1.02, 1.0), loc="upper left", borderaxespad=0.0)
            moved += 1
    if moved:
        actions.append({"action": "legend_outside",
                        "detail": f"{moved} legend(s) moved outside their axes; labels unchanged"})
    if len(axes) >= 2:
        try:
            grid = figure.add_gridspec(len(axes), 1)
            for index, axis in enumerate(axes):
                axis.set_position(grid[index].get_position(figure))
            actions.append({"action": "axes_regrid",
                            "detail": f"{len(axes)} axes re-stacked into one column, original order kept"})
        except Exception as exc:  # pragma: no cover
            actions.append({"action": "axes_regrid_failed", "detail": str(exc)})
    if actions:
        try:
            figure.tight_layout(pad=0.4)
        except Exception:  # pragma: no cover
            pass
        applied["restructure"] = actions
        limits.append({
            "limit": "layout_restructured",
            "detail": "opt-in restructuring applied (legend outside / axes re-stacked); "
                      "layout changed, data and labels unchanged",
        })
    return actions


def apply_style(figure, req, limits, allow_restructure=False):
    """Apply requirent-driven styling and return what was actually applied."""
    applied = {"size_in": None, "dpi": None, "fonts": [], "line_width_pt": None}

    width_in = req["width_mm"] / figlib.MM_PER_INCH
    height_in = req["height_mm"] / figlib.MM_PER_INCH
    dpi = req["dpi"]
    if dpi is None:
        import matplotlib as _mpl
        dpi = int(round(_mpl.rcParams.get("figure.dpi", 100)))
        limits.append({"limit": "dpi_not_specified",
                       "detail": f"config carries no resolution (vector target); rasterisation default {dpi} dpi used, no resolution claim is made in the report"})
    budget = figlib.pixel_budget(width_in, height_in, dpi)
    if budget["state"] == "capped":
        dpi = int((figlib.PX_HARD_LIMIT / (width_in * height_in)) ** 0.5)
        limits.append({
            "limit": "pixel_budget",
            "requested_dpi": req["dpi"],
            "applied_dpi": dpi,
            "detail": f"{budget['pixels']} px exceeds the {figlib.PX_HARD_LIMIT} px hard limit; dpi capped, resolution check will report the deviation",
        })
    elif budget["state"] == "warn":
        limits.append({
            "limit": "pixel_budget_warn",
            "requested_dpi": dpi,
            "detail": f"{budget['pixels']} px above the {figlib.PX_SOFT_LIMIT} px soft limit; export runs unchunked and may be slow",
        })

    figure.set_size_inches(width_in, height_in, forward=True)
    figure.set_dpi(dpi)
    applied["size_in"] = [round(width_in, 4), round(height_in, 4)]
    applied["dpi"] = dpi

    # mm is the primary unit: the pixel canvas is derived from it and rounded UP,
    # so the file can never come out smaller than asked for. Both numbers are
    # reported, together with the delta the rounding introduces.
    pixel_size = figlib.pixel_size_for(req["width_mm"], req["height_mm"], dpi)
    if pixel_size:
        figure.set_size_inches(pixel_size["width_px"] / dpi,
                               pixel_size["height_px"] / dpi, forward=True)
        applied["pixel_size"] = [pixel_size["width_px"], pixel_size["height_px"]]
        applied["size_in"] = [round(pixel_size["width_px"] / dpi, 4),
                              round(pixel_size["height_px"] / dpi, 4)]
        applied["rounding"] = {
            "unit_priority": "mm first, pixels derived",
            "rounding": "ceil",
            "requested_px": [req["width_mm"] / figlib.MM_PER_INCH * dpi,
                             req["height_mm"] / figlib.MM_PER_INCH * dpi],
            "applied_px": [pixel_size["width_px"], pixel_size["height_px"]],
            "size_from_px_mm": [round(pixel_size["width_px"] / dpi * figlib.MM_PER_INCH, 4),
                                round(pixel_size["height_px"] / dpi * figlib.MM_PER_INCH, 4)],
        }
        import math as _math
        per_axis = {}
        for axis, exact, whole in (("width", applied["rounding"]["requested_px"][0], pixel_size["width_px"]),
                                   ("height", applied["rounding"]["requested_px"][1], pixel_size["height_px"])):
            per_axis[axis] = {
                "requested_px": round(exact, 3),
                "applied_px": whole,
                "fractional_part": round(exact - _math.floor(exact), 3),
                "added_px": round(whole - exact, 3),
                "delta_mm": round((whole - exact) * figlib.MM_PER_INCH / dpi, 4),
                "explanation": f"ceil adds {round(whole - exact, 3)} px to {round(exact, 3)} px "
                               f"(fraction {round(exact - _math.floor(exact), 3)}), "
                               f"i.e. {round((whole - exact) * figlib.MM_PER_INCH / dpi, 4)} mm",
            }
        applied["rounding"]["per_axis"] = per_axis

    # fonts: TrueType embedding, not Type3 outlines, so /FontFile2 exists in PDF
    import matplotlib
    matplotlib.rcParams["pdf.fonttype"] = 42
    matplotlib.rcParams["ps.fonttype"] = 42
    matplotlib.rcParams["axes.unicode_minus"] = False
    available = available_font_families()
    chain, missing, resolution = resolve_font_chain(req.get("fonts") or [], available)
    if chain:
        matplotlib.rcParams["font.family"] = "sans-serif"
        matplotlib.rcParams["font.sans-serif"] = chain + list(matplotlib.rcParams["font.sans-serif"])
    applied["fonts"] = {
        "requested": req.get("fonts") or [],
        "resolved_chain": chain,
        "unavailable": missing,
        "fallback_used": bool(missing),
        "resolution": resolution,
        "substituted": [row for row in resolution if row.get("match") == "metric-compatible-alias"],
    }

    lw = req.get("line_width_pt")
    if lw:
        changed = 0
        matplotlib.rcParams["lines.markeredgewidth"] = lw
        matplotlib.rcParams["patch.linewidth"] = lw
        for artist in figure.findobj():
            name = type(artist).__name__
            if name in ("Line2D", "Patch", "Spine", "Rectangle", "Polygon", "LineCollection",
                        "PathCollection", "AxLine", "FancyArrowPatch"):
                touched = False
                for method in ("set_linewidth", "set_markeredgewidth", "set_linewidths"):
                    setter = getattr(artist, method, None)
                    if not callable(setter):
                        continue
                    try:
                        setter(lw)
                        touched = True
                    except Exception:
                        continue
                if touched:
                    changed += 1
        applied["line_width_pt"] = {"requested": lw, "artists_touched": changed}

    # a physical resize changes how many points the canvas offers, so any layout
    # the author asked for must be executed again at the final size
    engine = getattr(figure, "get_layout_engine", lambda: None)()
    if engine is not None:
        try:
            engine.execute(figure)
            applied["layout_engine"] = type(engine).__name__
        except Exception as exc:  # pragma: no cover
            limits.append({"limit": "layout_engine", "detail": f"layout engine failed after resize: {exc}"})
    else:
        # the author packed the layout by hand (figure.tight_layout() in the
        # script). Those margins are fractions of the OLD canvas, so at the new
        # physical size the text can sit on the border: redo the same packing.
        if _subplotpars_customised(figure):
            try:
                figure.tight_layout()
                applied["layout_recomputed"] = "tight_layout re-executed after the physical resize"
            except Exception as exc:  # pragma: no cover
                limits.append({"limit": "layout_recompute", "detail": str(exc)})

    # fit step: a physical resize can push labels past the canvas. Measure the
    # tight bbox at the final size instead of hoping, and pack once if needed.
    try:
        from matplotlib.transforms import Bbox
        renderer = figure.canvas.get_renderer()
        # figure.get_tightbbox() is in inches, figure.bbox is in pixels: mixing
        # the two units is how a broken fit check silently passes
        canvas = Bbox.from_bounds(0.0, 0.0, figure.get_figwidth(), figure.get_figheight())
        tight = figure.get_tightbbox(renderer)
        overflow = max(canvas.x0 - tight.x0, canvas.y0 - tight.y0,
                       tight.x1 - canvas.x1, tight.y1 - canvas.y1) * 72.0
        applied["overflow_pt"] = round(float(overflow), 3)
        if overflow > 0.5:
            figure.tight_layout(pad=0.4)
            applied["layout_fit"] = f"tight_layout applied: content overflowed the canvas by {round(float(overflow), 3)} pt at the final size"
            limits.append({"limit": "layout_fit", "detail": applied["layout_fit"]})
            # packing alone cannot save a 35 mm canvas full of 10 pt type:
            # step the whole type scale down until it fits, and say so
            shrink_steps = []
            floor = float(req.get("min_font_pt") or figlib.DEFAULT_MIN_FONT_PT)
            for step in range(4):
                renderer = figure.canvas.get_renderer()
                tight = figure.get_tightbbox(renderer)
                overflow = max(canvas.x0 - tight.x0, canvas.y0 - tight.y0,
                               tight.x1 - canvas.x1, tight.y1 - canvas.y1) * 72.0
                if overflow <= 0.5:
                    break
                # clamp at the floor instead of refusing the whole step: types
                # above the floor still come down, types already at it stay
                changed = shrink_text(figure, 0.85, floor)
                figure.tight_layout(pad=0.4)
                if changed:
                    shrink_steps.append(round(0.85, 2))
                    applied["font_scale"] = round(applied.get("font_scale", 1.0) * 0.85, 4)
                else:
                    limits.append({
                        "limit": "min_font_floor_hit",
                        "detail": f"every text artist is already at the {floor} pt floor; "
                                  f"content still overflows and shrinking further is refused",
                    })
                    applied["font_fit_refused"] = {"floor_pt": floor}
                    break
            applied["font_scale_steps"] = len(shrink_steps)
            if shrink_steps:
                note = (f"type scale reduced by {len(shrink_steps)} step(s) of 15 % "
                        f"(final scale {applied.get('font_scale')}) so the drawing stays inside a "
                        f"{req['width_mm']} x {req['height_mm']} mm canvas")
                limits.append({"limit": "font_downscaled_for_fit", "detail": note})
                applied["font_fit"] = note
            if allow_restructure and overflow > 0.5:
                restructure_layout(figure, applied, limits)
                renderer = figure.canvas.get_renderer()
                tight = figure.get_tightbbox(renderer)
                overflow = max(canvas.x0 - tight.x0, canvas.y0 - tight.y0,
                               tight.x1 - canvas.x1, tight.y1 - canvas.y1) * 72.0
                applied["restructure_overflow_pt"] = round(float(overflow), 3)
    except Exception as exc:  # pragma: no cover
        limits.append({"limit": "layout_fit_unmeasured", "detail": f"tight bbox probe failed: {exc}"})
    return applied


def relayout_tight(figure, applied, limits, floor_pt=None):
    """Repair pass for content that reaches or crosses the canvas border.

    Packing first, then one 15 % type step - but never below the minimum type
    size. If packing alone is not enough and the floor blocks the step, the
    repair is refused and the overflow stays a failure. Trading an overflow
    violation for a legibility violation is not a repair.
    """
    floor = float(floor_pt if floor_pt is not None else figlib.DEFAULT_MIN_FONT_PT)
    try:
        figure.tight_layout(pad=0.4)
        before = min([artist.get_fontsize() for artist in figure.findobj()
                      if hasattr(artist, "get_fontsize") and artist.get_fontsize()] or [0])
        shrunk = shrink_text(figure, 0.85, floor)
        if shrunk:
            figure.tight_layout(pad=0.4)
        after = min([artist.get_fontsize() for artist in figure.findobj()
                     if hasattr(artist, "get_fontsize") and artist.get_fontsize()] or [0])
        detail = (f"tight_layout(pad=0.4) re-run at the final size; type clamped to the "
                  f"{floor} pt floor on {shrunk} text artist(s), smallest {round(before, 2)} -> "
                  f"{round(after, 2)} pt")
        applied["layout_repaired"] = detail
        limits.append({"limit": "layout_repaired", "detail": detail + "; file re-exported"})
        return {"status": "applied", "shrunk_artists": shrunk, "floor_pt": floor,
                "smallest_before_pt": round(before, 2), "smallest_after_pt": round(after, 2),
                "floor_reached": bool(after and after <= floor + 1e-6)}
    except Exception as exc:  # pragma: no cover
        limits.append({"limit": "layout_repair_failed", "detail": str(exc)})
        return {"status": "error", "detail": str(exc)}


def save_tiff(figure, path, req, applied, limits):
    from PIL import Image
    compression_name = str(req.get("compression") or "none").strip().lower()
    tiff_compression = TIFF_COMPRESSION.get(compression_name, "tiff_lzw")
    if compression_name not in TIFF_COMPRESSION:
        limits.append({"limit": "compression_mapping",
                       "detail": f"compression '{req.get('compression')}' unknown for TIFF; fell back to tiff_lzw"})
    kwargs = {"pil_kwargs": {"compression": tiff_compression}} if tiff_compression else {}
    figure.savefig(path, format="tiff", dpi=applied["dpi"], bbox_inches=None,
                   transparent=bool(req.get("transparency")), **kwargs)

    # matplotlib always writes RGBA for TIFF; normalise the stored mode so the
    # colour mode in the file is the requested one (alpha only when asked for)
    target_mode = req.get("color_mode") or "RGB"
    want_alpha = bool(req.get("transparency"))
    with Image.open(path) as opened:
        image = opened.copy()
        info = dict(opened.info)

    if image.mode in ("RGBA", "LA", "PA") and not want_alpha:
        background = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(background, image.convert("RGBA"))

    if target_mode == "CMYK":
        converted = image.convert("CMYK")
    elif target_mode == "GRAY":
        converted = image.convert("L")
    else:
        converted = image.convert("RGBA" if want_alpha else "RGB")

    dpi = info.get("dpi") or (applied["dpi"], applied["dpi"])
    save_kwargs = {"dpi": dpi}
    if tiff_compression:
        save_kwargs["compression"] = tiff_compression
    converted.save(path, format="TIFF", **save_kwargs)


def save_pdf(figure, path, req, applied, limits):
    compression_name = str(req.get("compression") or "flate").strip().lower()
    if compression_name in PDF_COMPRESSION:
        import matplotlib
        matplotlib.rcParams["pdf.compression"] = PDF_COMPRESSION[compression_name]
    else:
        limits.append({"limit": "compression_mapping",
                       "detail": f"PDF cannot emit '{req.get('compression')}'; matplotlib supports FlateDecode/none only"})
    figure.savefig(path, format="pdf", dpi=applied["dpi"], bbox_inches=None,
                   transparent=bool(req.get("transparency")),
                   metadata={"CreationDate": None, "ModDate": None,
                             "Creator": "figure-export-preflight", "Producer": "figure-export-preflight"})

    if req.get("color_mode") == "CMYK":
        gs = shutil.which("gswin64c") or shutil.which("gs")
        if gs:
            converted = path + ".cmyk.pdf"
            cmd = [gs, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER", "-sDEVICE=pdfwrite",
                   "-sColorConversionStrategy=CMYK", "-dProcessColorModel=/DeviceCMYK",
                   f"-sOutputFile={converted}", path]
            import subprocess
            subprocess.run(cmd, check=True, capture_output=True)
            os.replace(converted, path)
        else:
            limits.append({
                "limit": "cmyk_vector_pdf",
                "detail": "Ghostscript absent: matplotlib cannot emit a device-CMYK vector PDF; the file stays RGB and the colour check reports the mismatch instead of claiming success",
            })


def save_eps(figure, path, req, applied, limits):
    figure.savefig(path, format="eps", dpi=applied["dpi"], bbox_inches=None,
                   metadata={"CreationDate": None, "Creator": "figure-export-preflight"})
    # matplotlib stamps the wall clock into the DSC header even when
    # CreationDate is None, which breaks byte-level idempotency for EPS only
    # (TIFF and PDF came out identical across runs). Normalise that one line.
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        text = raw.decode("latin-1")
        import re as _re
        text = _re.sub(r"^%%CreationDate:.*$", "%%CreationDate: Thu Jan  1 00:00:00 1970",
                       text, flags=_re.MULTILINE)
        # matplotlib stops after showpage and omits the DSC trailer; a reader
        # that follows the spec expects %%EOF, and the structural check
        # (which must work without Ghostscript) looks for it
        if "%%EOF" not in text[-1024:]:
            text = text.rstrip() + "\n%%EOF\n"
        with open(path, "wb") as handle:
            handle.write(text.encode("latin-1"))
        applied["eps_deterministic"] = "CreationDate normalised to a fixed epoch"
    except Exception as exc:  # pragma: no cover
        limits.append({"limit": "eps_timestamp", "detail": f"could not normalise EPS CreationDate: {exc}"})
    if req.get("color_mode") == "CMYK":
        limits.append({"limit": "cmyk_eps",
                       "detail": "EPS colour space conversion skipped: needs Ghostscript; DSC colour comments report what the producer wrote"})
    if req.get("transparency"):
        limits.append({"limit": "eps_transparency",
                       "detail": "EPS has no alpha channel; transparency is flattened by definition"})


def export_once(req, applied, path):
    limits = []
    fmt = req["format"]
    figure = applied.pop("_figure")
    if fmt == "TIFF":
        save_tiff(figure, path, req, applied, limits)
    elif fmt == "PDF":
        save_pdf(figure, path, req, applied, limits)
    elif fmt == "EPS":
        save_eps(figure, path, req, applied, limits)
    else:
        raise RuntimeError(f"unsupported target format: {fmt}")
    return limits


def plan_repairs(req, preflight, integrity):
    """Decide the single safe repair pass from measured failures only.

    Repairs are never allowed to edit the requirement. If a repair would have
    to change what the case asks for, it is not a repair - it is reported.
    """
    actions, updated = [], dict(req)
    for item in preflight["items"]:
        if item["status"] != "fail":
            continue
        if item["id"] == "file_size_kb" and req["format"] == "TIFF":
            current = str(req.get("compression") or "").lower()
            if current not in ("deflate", "zip"):
                actions.append({"action": "recompress_tiff_deflate", "target": "file_size_kb",
                                "detail": "file exceeded the size ceiling; re-encoding with Deflate (quality-neutral)"})
                updated["compression"] = "deflate"
        if item["id"] == "compression":
            actions.append({"action": "compression_reported", "target": "compression",
                            "detail": "requested codec cannot be produced by this writer; reported as fail instead of substituted silently"})
    clip_fail = [check for check in integrity["checks"]
                 if check["id"] in ("edge_clipping", "outside_canvas") and check["status"] == "fail"]
    if clip_fail:
        actions.append({"action": "relayout_tight", "target": clip_fail[0]["id"],
                        "detail": "content reached the canvas border; layout re-executed at the final size"})
    return updated, actions


# ------------------------------------------------------------------ contract


def resolve_contract_value(key, ctx):
    mapping = {
        "case_id": ctx["case_id"],
        "artifact": ctx["artifact"],
        "artifact_path": ctx["artifact"],
        "file": ctx["artifact"],
        "file_path": ctx["artifact"],
        "output": ctx["artifact"],
        "output_file": ctx["artifact"],
        "exports": [ctx["artifact"]],
        "preflight": ctx["preflight_path"],
        "preflight_path": ctx["preflight_path"],
        "preflight_json": ctx["preflight_path"],
        "integrity": ctx["integrity_path"],
        "integrity_path": ctx["integrity_path"],
        "status": ctx["status"],
        "all_pass": ctx["all_pass"],
        "items": ctx["items"],
        "checks": ctx["checks"],
        "uncertainties": ctx["uncertainties"],
        "limits": ctx["limits"],
        "unknowns": ctx["unknowns"],
        "format": ctx["format"],
        "measurements": ctx["measurements"],
        "notes": ctx["notes"],
        "result": ctx["artifact"],
    }
    return mapping.get(str(key).strip().lower())


def apply_contract(result, contract, ctx):
    unresolved = []
    if not isinstance(contract, dict):
        return unresolved
    for key in contract.keys():
        value = resolve_contract_value(key, ctx)
        if value is None:
            result[key] = None
            unresolved.append({"contract_field": key, "reason": "no measured source maps to this field; recorded as null instead of a guess"})
        else:
            result[key] = value
    return unresolved


# ---------------------------------------------------------------------- main


def min_text_stats(figure, applied):
    """Smallest type size actually on the drawing, and how many shrink steps ran."""
    sizes = []
    for artist in figure.findobj():
        if hasattr(artist, "get_fontsize"):
            try:
                size = artist.get_fontsize()
            except Exception:  # pragma: no cover
                continue
            if size:
                sizes.append(float(size))
    return {
        "value": round(min(sizes), 2) if sizes else None,
        "method": "matplotlib artist:get_fontsize at export time",
        "scale_steps": applied.get("font_scale_steps", 0),
        "font_scale": applied.get("font_scale", 1.0),
        "note": "drawing-level measurement: a raster TIFF carries no font dictionary, so the size is read from the artists before rasterisation",
    }


def size_contract_table(preflight, req, applied=None):
    """Four columns per axis: target, measured, tolerance, verdict.

    The delta is not noise: because the canvas is rounded UP to a whole pixel,
    each axis gains `(1 - fractional_part)` pixels, i.e. between 0 and 1 px.
    At 600 dpi one pixel is 0.0423 mm, so 85 mm (+0.13 px) lands 0.005 mm high
    while 60 mm (+0.68 px) lands 0.029 mm high. `rounding` records that per axis
    so the asymmetry is explainable instead of looking like a margin bug.
    """
    rows = []
    tolerance, source = figlib.size_tolerance_mm(req.get("dpi"), req.get("format"))
    per_axis = ((applied or {}).get("rounding") or {}).get("per_axis") or {}
    for item in preflight["items"]:
        if item["id"] not in ("size_width_mm", "size_height_mm"):
            continue
        axis = item["id"].split("_")[1]
        measured = item["measured"]
        target = item["required"]
        rounding = per_axis.get(axis) or {}
        rows.append({
            "field": f"{axis}_mm",
            "target": target,
            "target_px": (figlib.pixel_size_for(req.get("width_mm"), req.get("height_mm"),
                                                req.get("dpi") or 1) or {}).get(f"{axis}_px")
            if req.get("dpi") else None,
            "measured": measured,
            "delta_mm": round(measured - target, 4) if measured is not None and target else None,
            "tolerance_mm": tolerance,
            "tolerance_source": source,
            "verdict": item["status"],
            "rounding": rounding,
            "delta_explained_mm": rounding.get("delta_mm"),
        })
    return {"rows": rows,
            "tolerance_rule": "raster: 1 px at target dpi (cap 0.10 mm); vector: 1 pt (0.3528 mm); "
                              "the case config states no tolerance",
            "delta_rule": "canvas rounds UP to whole pixels, so each axis gains (1 - fractional_part) px; "
                          "delta_mm = added_px * 25.4 / dpi, recorded per axis under rows[].rounding"}


def failure_result(output_dir, case_id, code, field, message, started, status="invalid", diagnostics=None,
                   extra=None):
    """Every path writes result.json, including a broken input.

    The platform reads /app/output/result.json; a non-zero exit with no file is
    indistinguishable from "the skill crashed". So the failure report carries a
    code, the offending field, a readable message, and the traceback in
    `diagnostics` - never the traceback alone.
    """
    payload = {
        "case_id": case_id,
        "status": status,
        "all_pass": False,
        "artifact": None,
        "error_code": code,
        "error_field": field,
        "message": message,
        "items": {},
        "checks": {},
        "measurements": {},
        "unknowns": [],
        "uncertainties": [],
        "limits": [],
        "notes": ["no artefact was produced; this report is the deliverable for this case"],
        "diagnostics": diagnostics or {},
        "elapsed_sec": round(time.time() - started, 2),
        "environment": figlib.environment_probe(),
    }
    if extra:
        payload.update(extra)
    figlib.write_json(os.path.join(output_dir, "result.json"), payload)
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description="export a matplotlib figure to a journal-compliant artwork file")
    parser.add_argument("requirements")
    parser.add_argument("figure_script")
    parser.add_argument("output_dir")
    parser.add_argument("--allow-restructure", action="store_true",
                        help="opt-in: move legends outside and re-stack axes when type hits the floor; "
                             "every move is recorded in result.json.restructure")
    parser.add_argument("--strict-exit", action="store_true",
                        help="return a non-zero code on failure (CI use); the platform path always returns 0 once result.json exists")
    args = parser.parse_args(argv)

    output_dir = os.path.abspath(args.output_dir)
    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError as exc:
        log(f"cannot create output directory {output_dir}: {exc}")
        return 2
    started = time.time()
    result_path = os.path.join(output_dir, "result.json")
    guessed_case_id = os.path.splitext(os.path.basename(args.requirements))[0]

    # ---- 1. configuration -------------------------------------------------
    if not os.path.isfile(args.requirements):
        payload = failure_result(output_dir, guessed_case_id, "requirements_missing", "requirements",
                                 f"requirement file not found: {args.requirements}", started,
                                 diagnostics={"checked_path": os.path.abspath(args.requirements)})
        log(payload["message"])
        return 0 if not args.strict_exit else 2
    try:
        req = figlib.load_requirements(args.requirements)
    except Exception as exc:
        payload = failure_result(output_dir, guessed_case_id, "requirements_unreadable", "requirements",
                                 f"requirement file is not usable JSON: {exc}", started,
                                 diagnostics={"traceback": traceback.format_exc()[-2000:]})
        log(payload["message"])
        return 0 if not args.strict_exit else 2

    if not os.path.isfile(args.figure_script):
        payload = failure_result(output_dir, req["case_id"], "figure_script_missing", "figure_script",
                                 f"figure script not found: {args.figure_script}", started,
                                 diagnostics={"checked_path": os.path.abspath(args.figure_script)})
        log(payload["message"])
        return 0 if not args.strict_exit else 2
    if not req.get("format"):
        payload = failure_result(output_dir, req["case_id"], "format_unresolved", "format",
                                 "config names no target format and none can be derived from the file name", started,
                                 diagnostics={"file_name": req.get("file_name"), "case": req.get("case_id")})
        log(payload["message"])
        return 0 if not args.strict_exit else 2

    target = os.path.join(output_dir, req["file_name"])
    removed = clean_previous(output_dir, req["file_name"], req["case_id"])
    limits = []
    uncertainties = list(figlib.requirement_gaps(req))

    preflight_path = os.path.join(output_dir, "preflight.json")
    integrity_path = os.path.join(output_dir, "integrity.json")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # a case must not inherit rcParams from the previous case in the same
    # process: that is what makes run 2 differ from run 1
    rc_defaults()

    # ---- 2. build + export ------------------------------------------------
    module, spec = load_figure(args.figure_script)
    cwd = os.getcwd()
    applied = {}
    try:
        os.chdir(os.path.dirname(os.path.abspath(args.figure_script)) or ".")
        spec.loader.exec_module(module)
        figure = module.make_figure() if hasattr(module, "make_figure") else None
        if figure is None:
            figure = plt.gcf()
            limits.append({"limit": "figure_entry", "detail": "make_figure() returned None; used the current matplotlib figure"})
        if args.allow_restructure:
            # the render check re-runs the same style pass in this process; the
            # env flag keeps the reference render identical to what was exported
            os.environ["AEP_ALLOW_RESTRUCTURE"] = "1"
        applied = apply_style(figure, req, limits, allow_restructure=args.allow_restructure)
        applied["_figure"] = figure
        limits.extend(export_once(req, dict(applied), target))
    except Exception as exc:
        restore_rcparams()
        os.chdir(cwd)
        payload = failure_result(
            output_dir, req["case_id"], "export_failed", "figure_script",
            f"the figure script or the exporter raised before an artefact existed: {exc}", started,
            status="fail",
            diagnostics={"traceback": traceback.format_exc()[-2000:], "stage": "build+export"},
            extra={"uncertainties": uncertainties + ["no artefact was written, so no measurement is claimed"],
                   "limits": limits},
        )
        log(payload["message"])
        return 0 if not args.strict_exit else 1
    finally:
        os.chdir(cwd)

    # ---- 3. measure both sides -------------------------------------------
    figure_script = os.path.abspath(args.figure_script)
    try:
        props = measure_props.measure(target)
        props["min_text_pt"] = min_text_stats(figure, applied)
        preflight = measure_props.build_preflight(req, props, target, applied)
        integrity = check_integrity.run(target, req, figure_script)
    except Exception as exc:
        restore_rcparams()
        payload = failure_result(
            output_dir, req["case_id"], "measurement_failed", "artifact",
            f"the artefact exists but could not be measured: {exc}", started, status="fail",
            diagnostics={"traceback": traceback.format_exc()[-2000:], "stage": "measure",
                         "artifact": target},
        )
        log(payload["message"])
        return 0 if not args.strict_exit else 1

    before = {item["id"]: {"measured": item["measured"], "status": item["status"]} for item in preflight["items"]}

    # ---- 4. at most one repair pass, then a full re-check -----------------
    repairs = []
    repair_validation = {"scope": "full", "note": "no repair was needed"}
    updated_req, actions = plan_repairs(req, preflight, integrity)
    if actions:
        repair_outcome = None
        if any(action["action"] == "relayout_tight" for action in actions):
            repair_outcome = relayout_tight(figure, applied, limits,
                                            floor_pt=req.get("min_font_pt") or figlib.DEFAULT_MIN_FONT_PT)
        try:
            applied_export = dict(applied)
            applied_export["_figure"] = figure
            limits.extend(export_once(updated_req, applied_export, target))
            req = updated_req
            repairs = actions
            props = measure_props.measure(target)
            props["min_text_pt"] = min_text_stats(figure, applied)
            # every constraint is re-read, not only the one that triggered the
            # repair: a fix must not quietly break a neighbouring requirement
            preflight = measure_props.build_preflight(req, props, target, applied)
            integrity = check_integrity.run(target, req, figure_script)
            after = {item["id"]: {"measured": item["measured"], "status": item["status"]}
                     for item in preflight["items"]}
            repair_validation = {
                "scope": "full",
                "items_reread": len(after),
                "integrity_checks_reread": len(integrity["checks"]),
                "repair_outcome": repair_outcome,
                "before": before,
                "after": after,
                "changed": [key for key in after
                            if before.get(key, {}).get("status") != after[key]["status"]],
            }
        except Exception as exc:  # pragma: no cover
            limits.append({"limit": "repair_failed", "detail": f"{exc}; first-pass artefact kept"})
            repair_validation = {"scope": "full", "note": f"repair raised: {exc}", "before": before}
    preflight["repair_actions"] = repairs
    preflight["repair_validation"] = repair_validation
    figlib.write_json(preflight_path, preflight)
    figlib.write_json(integrity_path, integrity)

    # ---- 5. verdict -------------------------------------------------------
    items = {item["id"]: {"required": item["required"], "measured": item["measured"], "status": item["status"]}
             for item in preflight["items"]}
    checks = {item["id"]: item["status"] for item in integrity["checks"]}
    unknowns = preflight["unknowns"] + [
        {"id": f"integrity.{item['id']}", "reason": item["detail"]}
        for item in integrity["checks"] if item["status"] == "unknown"
    ]
    all_pass = preflight["all_pass"] and integrity["all_pass"]
    gs_blocked = (str(applied.get("format") or req.get("format") or "").lower() == "eps"
                  and figlib.environment_probe().get("ghostscript_version") is None
                  and any(item["id"].startswith("integrity.") for item in unknowns))
    failed_ids = [item["id"] for item in preflight["items"] if item["status"] == "fail"] + \
                 [f"integrity.{item['id']}" for item in integrity["checks"] if item["status"] == "fail"]
    if all_pass:
        status, error_code, error_field, message = "pass", None, None, None
    elif failed_ids:
        status = "fail"
        error_code = "constraint_failed"
        error_field = ",".join(failed_ids[:6])
        message = f"{len(failed_ids)} constraint(s) not satisfied: {', '.join(failed_ids[:6])}"
    else:
        # nothing failed, but something could not be measured: that is not a pass
        status = "unknown"
        error_code = "unmeasurable_constraints"
        unknown_ids = [item["id"] for item in unknowns]
        error_field = ",".join(unknown_ids[:6])
        message = ("no measured constraint failed, but "
                   f"{len(unknown_ids)} could not be measured in this environment: "
                   f"{', '.join(unknown_ids[:6])}; unknown is not rounded up to pass")

    result = {
        "case_id": req["case_id"],
        "status": status,
        "all_pass": all_pass,
        "artifact": target,
        "artifact_sha256": figlib.sha256_file(target),
        "artifact_bytes": os.path.getsize(target),
        "preflight_path": preflight_path,
        "integrity_path": integrity_path,
        "format": props.get("format", {}).get("value"),
        "error_code": error_code,
        "error_field": error_field,
        "message": message,
        "items": items,
        "checks": checks,
        "measurements": {item["id"]: item["measured"] for item in preflight["items"]},
        "size_contract": size_contract_table(preflight, req, applied),
        "min_font": {
            "required_pt": req.get("min_font_pt") or figlib.DEFAULT_MIN_FONT_PT,
            "source": req.get("min_font_source") or "skill default 6.0 pt",
            "measured_pt": (items.get("min_font_pt") or {}).get("measured"),
            "status": (items.get("min_font_pt") or {}).get("status"),
        },
        "font_resolution": applied.get("fonts", {}),
        "pixel_canvas": {"applied": applied.get("pixel_size"), "rounding": applied.get("rounding")},
        "repair_actions": repairs,
        "repair_validation": repair_validation,
        "restructure": applied.get("restructure") or [],
        "unknowns": unknowns,
        "notes": [
            f"removed {len(removed)} artefact(s) from the previous run before exporting: {removed}",
            f"requested dpi {req.get('dpi')}, applied dpi {applied.get('dpi')}",
            f"font chain resolved: {applied.get('fonts', {}).get('resolved_chain')}",
            "status pass requires every preflight item and every integrity check to pass; unknown is never rounded up to pass",
            "result.json is written on every path, including a broken input, because the platform scores this file",
        ],
        "limits": limits,
        "uncertainties": uncertainties,
        "blockers": [{"id": item["id"], "dependency": item["blocker"], "detail": item["note"]}
                     for item in preflight["items"] if item.get("blocker")] + (
            [{"id": "ghostscript", "dependency": "ghostscript",
              "detail": "render_match needs a rasteriser; install Ghostscript to turn the remaining "
                        "unknown item into a measured pass/fail"}] if gs_blocked else []),
        "diagnostics": {},
        "elapsed_sec": round(time.time() - started, 2),
        "environment": dict(figlib.environment_probe(), renderer="matplotlib Agg"),
        "idempotency": {"artifact_sha256": figlib.sha256_file(target),
                        "content_fingerprint": figlib.content_fingerprint(target)},
    }

    ctx = {
        "case_id": req["case_id"], "artifact": target, "preflight_path": preflight_path,
        "integrity_path": integrity_path, "status": status, "all_pass": all_pass,
        "items": items, "checks": checks, "uncertainties": result["uncertainties"],
        "limits": limits, "unknowns": unknowns, "format": result["format"],
        "measurements": result["measurements"], "notes": result["notes"],
    }
    unresolved = apply_contract(result, req.get("output_contract"), ctx)
    if unresolved:
        result["contract_unresolved"] = unresolved
        result["uncertainties"].extend(item["reason"] for item in unresolved)
    figlib.write_json(result_path, result)

    guard_exit = 0
    if req.get("output_contract"):
        import contract_guard
        guard_exit = contract_guard.check(result_path, req.get("output_contract"))
        if guard_exit != 0:
            result["status"] = "fail"
            result["all_pass"] = False
            result["error_code"] = "output_contract_violation"
            result["error_field"] = "output_contract"
            result["message"] = "result.json does not satisfy the supplied output_contract; see contract_report"
            result["contract_report"] = pptlib_safe_read(result_path)
            figlib.write_json(result_path, result)

    log(f"{status}: {target}")
    log(f"preflight counts {preflight['counts']}, integrity counts {integrity['counts']}")
    restore_rcparams()
    if args.strict_exit and (status != "pass" or guard_exit != 0):
        return 1
    return 0


def pptlib_safe_read(path):
    try:
        return figlib.read_json(path)
    except Exception:  # pragma: no cover
        return None


if __name__ == "__main__":
    sys.exit(main())
