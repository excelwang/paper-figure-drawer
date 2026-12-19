#!/usr/bin/env python3
"""Local, noninteractive scientific figures. See --help and references/."""

import argparse
import csv
import json
import os
import sys
import tempfile
import warnings
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

sys.dont_write_bytecode = True
from pf_audit import inspect
from pf_data import digest, fields, number, profile, require

GENERAL = {"width_mm", "height_mm", "font_pt", "font", "formats", "dpi", "pdf_backend"}
CHART = {"panels", "data", "sheet", "columns", "colors", "series_labels"}
DIAGRAM = {"nodes", "edges", "node_height_mm", "gap_mm"}
FORMATS = {"pdf", "svg", "png", "tiff"}


def positive(arg):
    n = number(arg, "dimension")
    require(n > 0, "Expected a positive number")
    return n


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    p = commands.add_parser("profile", help="Inspect columns and optional key uniqueness")
    p.add_argument("file", type=Path)
    p.add_argument("--sheet", help="XLSX worksheet name")
    p.add_argument("--key", nargs="+", help="One or more column names")
    p = commands.add_parser("draw", help="Render an explicit chart or diagram JSON spec")
    p.add_argument("spec", type=Path)
    p.add_argument(
        "--out", type=Path, help="Output prefix without extension, relative to current directory"
    )
    p.add_argument("--formats", nargs="+", help="Override formats, e.g. pdf svg png")
    p.add_argument("--force", action="store_true", help="Replace the selected outputs and QA record")
    p = commands.add_parser("check", help="Measure existing exports without changing them")
    p.add_argument("files", nargs="+", type=Path)
    for name in ("width-mm", "height-mm", "min-pt", "min-dpi"):
        p.add_argument("--" + name, type=positive)
    p.add_argument("--strict", action="store_true", help="Also fail on warnings")
    return parser.parse_args()


def unique_keys(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, f"Repeated JSON key: {k}")
        obj[k] = v
    return obj


def style(spec):
    from matplotlib import font_manager

    installed = {f.name for f in font_manager.fontManager.ttflist}
    chosen = spec.get("font")
    if chosen:
        require(chosen in installed, f"Font not installed: {chosen}")
    families = [chosen] if chosen else []
    for group in (
        ("Liberation Sans", "Arial", "DejaVu Sans"),
        (
            "Noto Sans SC",
            "Microsoft YaHei",
            "PingFang SC",
            "WenQuanYi Zen Hei",
            "Noto Sans CJK SC",
            "Source Han Sans SC",
            "Droid Sans Fallback",
        ),
    ):
        match = next((s for s in group if s in installed), None)
        if match and match not in families:
            families.append(match)
    if spec.get("pdf_backend") == "cairo" or (
        "nodes" in spec and json.dumps(spec, ensure_ascii=False).isascii() and not chosen
    ):
        families = families[:1]
    pt = spec["font_pt"]
    return {
        "font.family": families or ["sans-serif"],
        "font.size": pt,
        "axes.labelsize": pt,
        "axes.titlesize": pt + 0.7,
        "xtick.labelsize": pt - 0.5,
        "ytick.labelsize": pt - 0.5,
        "legend.fontsize": pt - 0.3,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.6,
        "ytick.major.size": 2.6,
        "axes.linewidth": 0.65,
        "axes.edgecolor": "#364B5A",
        "text.color": "#192F43",
        "axes.labelcolor": "#223F52",
        "xtick.color": "#344A58",
        "ytick.color": "#344A58",
        "savefig.bbox": None,
        "savefig.facecolor": "white",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "svg.hashsalt": "paper-figure-drawer",
        "text.parse_math": False,
        "hatch.linewidth": 0.5,
        "text.usetex": False,
    }


def layout_check(fig):
    from matplotlib import rcParams
    from matplotlib.text import Text

    candidates = list(rcParams["font.family"])
    if len(candidates) > 1:
        for text in fig.findobj(Text):
            if text.get_text().isascii() and text.get_fontfamily() == candidates:
                text.set_fontfamily(candidates[0])
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    bounds = fig.bbox.padded(1.0)
    notes = []
    # Matplotlib creates ticks just beyond the current view and skips them while drawing.
    unused = set()
    for ax in fig.axes:
        for axis in (ax.xaxis, ax.yaxis):
            lo, hi = sorted(axis.get_view_interval())
            eps = (hi - lo) * 1e-9
            for tick in axis.get_major_ticks() + axis.get_minor_ticks():
                if not lo - eps <= tick.get_loc() <= hi + eps:
                    unused.update([tick.label1, tick.label2])
    for text in fig.findobj(Text):
        if text in unused or not text.get_visible() or not text.get_text().strip():
            continue
        box = text.get_window_extent(renderer)
        if (
            box.width
            and box.height
            and not (bounds.contains(box.x0, box.y0) and bounds.contains(box.x1, box.y1))
        ):
            notes.append("Text beyond canvas: " + text.get_text()[:70])
    for i, ax in enumerate(fig.axes, 1):
        if not ax.axison:
            continue
        for axis in (ax.xaxis, ax.yaxis):
            labels = [t for t in axis.get_ticklabels() if t not in unused and t.get_text()]
            boxes = [t.get_window_extent(renderer) for t in labels]
            if any(a.overlaps(b) for a, b in zip(boxes, boxes[1:], strict=False)):
                notes.append(f"Possible {axis.axis_name} tick overlap on axes {i}.")
    return list(dict.fromkeys(notes))


def publish(src, destinations, force):
    # Do not replace a prior figure until the complete new bundle is validated.
    moved, saved = [], {}
    try:
        for i, dest in enumerate(destinations):
            if dest.exists():
                require(force and dest.is_file() and not dest.is_symlink(), f"Refusing to overwrite {dest}")
                backup = src / f"backup-{i}"
                os.replace(dest, backup)
                saved[dest] = backup
            os.replace(src / dest.name, dest)
            moved.append(dest)
    except BaseException:
        for dest in moved:
            dest.unlink(missing_ok=True)
        for dest, backup in saved.items():
            os.replace(backup, dest)
        raise


def draw(args):
    import matplotlib as mpl

    mpl.use("Agg")
    import matplotlib.pyplot as plt

    raw = args.spec.read_bytes()
    spec = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    require(isinstance(spec, dict), "Expected a JSON object")
    require(("nodes" in spec) != ("panels" in spec), "Choose exactly one of nodes or panels")
    diagram = "nodes" in spec
    fields(spec, GENERAL | (DIAGRAM if diagram else CHART), "spec")
    keys = spec["nodes" if diagram else "panels"]
    require(
        isinstance(keys, list) and keys and all(isinstance(d, dict) for d in keys),
        "Expected a nonempty list of objects",
    )
    formats = args.formats or spec.get("formats", ["pdf", "svg", "png"] + (["drawio"] if diagram else []))
    allowed = FORMATS | ({"pptx", "drawio"} if diagram else set())
    require(
        isinstance(formats, list)
        and formats
        and set(formats) <= allowed
        and len(formats) == len(set(formats)),
        f"Choose distinct formats from {sorted(allowed)}",
    )
    spec["width_mm"] = positive(spec.get("width_mm", 178 if diagram or len(keys) > 1 else 89))
    pdf_backend = spec.get("pdf_backend", "pdf")
    require(pdf_backend in ("pdf", "cairo"), "pdf_backend must be pdf or cairo")
    if pdf_backend == "cairo" and "pdf" in formats:
        require(spec.get("font"), "For Cairo choose a single installed font covering all labels")
        if not diagram and any(p.get("kind") == "bar" and p.get("series") for p in keys):
            raise ValueError(
                "Cairo PDF may drop bar hatching. Choose a TrueType font with pdf_backend=pdf."
            )
    if diagram:
        levels = [number(n.get("row", 0), "row") for n in keys]
        default_height = 26 + 25 * (max(levels) - min(levels))
    else:
        cols = spec.get("columns", min(len(keys), 2))
        require(type(cols) is int and cols > 0, "columns must be a positive integer")
        default_height = 64 * ((len(keys) + cols - 1) // cols) + 6
    spec["height_mm"] = positive(spec.get("height_mm", default_height))
    if "pptx" in formats:
        require(
            all(25.4 <= spec[k] <= 1422.4 for k in ("width_mm", "height_mm")),
            "PowerPoint slide dimensions must be between 25.4 and 1422.4 mm",
        )
    spec["font_pt"] = positive(spec.get("font_pt", 8))
    require(spec["font_pt"] > 1, "font_pt is too small for labels")
    dpi = spec.get("dpi", 300)
    require(type(dpi) is int and dpi > 0, "dpi must be a positive integer")
    prefix = args.out or args.spec.with_suffix("")
    require(prefix.name, "--out needs a filename prefix")
    dests = [prefix.parent / (prefix.name + "." + ext) for ext in formats + ["qa.json"]]
    for target in dests:
        require(target.resolve() != args.spec.resolve(), "Output would overwrite the spec")
        require(not target.is_symlink(), f"Refusing to replace a symlink: {target}")
        require(args.force or not target.exists(), f"{target} exists. Use another prefix or --force.")
    prefix.parent.mkdir(exist_ok=True, parents=True)
    qa = {
        "spec": args.spec.name,
        "spec_sha256": digest(raw),
        "matplotlib": mpl.__version__,
        "width_mm": spec["width_mm"],
        "height_mm": spec["height_mm"],
        "font_pt": spec["font_pt"],
    }
    if "pdf" in formats:
        qa["pdf_backend"] = pdf_backend
    with (
        tempfile.TemporaryDirectory(dir=prefix.parent, prefix=".pfd-") as temp,
        warnings.catch_warnings(record=True) as caught,
        mpl.rc_context(style(spec)),
    ):
        warnings.simplefilter("always", UserWarning)
        stage = Path(temp)
        qa["font_candidates"] = list(mpl.rcParams["font.family"])
        if diagram:
            from pf_diagram import build, editable

            fig, details, scene = build(spec, plt)
        else:
            from pf_charts import render

            fig, details, files = render(spec, args.spec.parent, plt)
            require(
                not {p.resolve() for p in dests}.intersection(p for p, _ in files),
                "Output would overwrite an input table",
            )
        qa.update(details)
        try:
            qa["warnings"].extend(layout_check(fig))
            if fig.get_layout_engine() is not None:
                fig.set_layout_engine("none")  # Keep one measured layout for every backend.
            outputs = []
            for ext, target in zip(formats, dests[:-1], strict=True):
                path = stage / target.name
                if ext in ("pptx", "drawio"):
                    editable(scene, path, ext)
                else:
                    with mpl.rc_context({"savefig.bbox": None}):
                        backend = pdf_backend if ext == "pdf" else None
                        fig.savefig(
                            str(path),
                            format=ext,
                            dpi=dpi,
                            bbox_inches=None,
                            facecolor="white",
                            backend=backend,
                        )
                vector = ext in ("svg", "pdf", "pptx")
                report = inspect(
                    path, spec["width_mm"] if vector else None, spec["height_mm"] if vector else None
                )
                require(not report["errors"], f"{target.name}: {report['errors']}")
                if ext in ("drawio", "pptx"):
                    require(
                        report["connectors"] == details["edges"]
                        and report["connected_ends"] == 2 * details["edges"]
                        and report["shapes"] >= details["nodes"],
                        "Editable structure was lost",
                    )
                qa["warnings"].extend(target.name + ": " + w for w in report["warnings"])
                outputs.append(report)
            qa["outputs"] = outputs
            notes = {str(w.message) for w in caught if issubclass(w.category, UserWarning)}
            missing = [w for w in notes if "Glyph" in w and "missing" in w]
            require(not missing, f"Missing glyphs. Set font to an installed family: {missing[:2]}")
            qa["warnings"] = list(dict.fromkeys(qa["warnings"] + sorted(notes)))
        finally:
            plt.close(fig)
        (stage / dests[-1].name).write_text(
            json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        publish(stage, dests, args.force)
    return {"files": [str(p) for p in dests], "warnings": qa["warnings"]}


def main():
    args = options()
    code = 0
    if args.cmd == "profile":
        result = profile(args.file, args.sheet, args.key)
    elif args.cmd == "check":
        result = [inspect(f, args.width_mm, args.height_mm, args.min_pt, args.min_dpi) for f in args.files]
        if any(v["errors"] or (args.strict and v["warnings"]) for v in result):
            code = 2
    else:
        result = draw(args)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ModuleNotFoundError as exc:
        print(f"Missing Python module: {exc.name}. See references/quality.md.", file=sys.stderr)
        sys.exit(2)
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        RuntimeError,
        ImportError,
        csv.Error,
        BadZipFile,
        ParseError,
    ) as exc:
        print(f"Figure error: {exc}", file=sys.stderr)
        sys.exit(2)
