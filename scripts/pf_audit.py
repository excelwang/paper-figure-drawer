"""Measure exported files independently of the plotting canvas."""

import io
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pf_data import digest, require

MM_PER_PT = 25.4 / 72
UNIT = {"pt": MM_PER_PT, "px": 25.4 / 96, "": 25.4 / 96, "mm": 1, "cm": 10, "in": 25.4}


def xml(raw):
    require(b"<!ENTITY" not in raw.upper(), "XML entity declarations are not supported")
    return ET.fromstring(raw)


def length(text):
    m = re.fullmatch(r"\s*(\d*\.?\d+)\s*(mm|cm|in|pt|px)?\s*", text)
    return float(m[1]) * UNIT[m[2] or ""] if m else None


def pdf_info(raw, info):
    try:
        import pymupdf
    except ImportError:
        info["warnings"].append("Install pymupdf for PDF page, text and font checks.")
        return
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        require(len(doc) and not doc.needs_pass, "Empty or encrypted PDF")
        info.update(pages=len(doc))
        if len(doc) != 1:
            info["warnings"].append("Multiple pages. Measurements refer to the first page.")
        page = doc[0]
        info.update(width_mm=page.rect.width * MM_PER_PT, height_mm=page.rect.height * MM_PER_PT)
        spans = [
            s
            for b in page.get_text("dict", flags=0)["blocks"]
            for line in b.get("lines", [])
            for s in line.get("spans", [])
            if s["text"].strip()
        ]
        info["text_runs"] = len(spans)
        if spans:
            info["smallest_pt"] = round(min(s["size"] for s in spans), 3)
            if any("\ufffd" in s["text"] for s in spans):
                info["warnings"].append("Replacement characters in extracted text. Check glyphs.")
        else:
            info["warnings"].append("No extractable text. Inspect outlines and raster content.")
        fonts = []
        for ref, extension, kind, family, *_ in page.get_fonts():
            try:
                program = doc.extract_font(ref)[-1] if ref else b""
                embedded = bool(program)
                if extension == "ttf" and program and program.startswith(b"OTTO"):
                    info["warnings"].append(
                        f"{family}: OpenType/CFF font declared as TrueType. "
                        "Check with pdffonts. Use a TrueType font or try pdf_backend=cairo."
                    )
            except (ValueError, RuntimeError):
                embedded = None
            fonts.append({"name": family, "type": kind, "embedded": embedded})
        info["fonts"] = fonts
        if any(f["type"] == "Type3" or not f["embedded"] for f in fonts):
            info["warnings"].append("Type 3 or unverified font embedding. Check the final PDF.")
        info["raster_images"] = len(page.get_images())


def ppt_info(raw, info):
    with ZipFile(io.BytesIO(raw)) as z:
        slides = sorted(s for s in z.namelist() if re.fullmatch(r"ppt/slides/slide[0-9]+\.xml", s))
        require(slides, "No PPTX slides")
        size = xml(z.read("ppt/presentation.xml")).find("{*}sldSz")
        if size is not None:
            info.update(width_mm=int(size.get("cx")) / 36000, height_mm=int(size.get("cy")) / 36000)
        info.update(slides=len(slides), shapes=0, connectors=0, connected_ends=0, text_runs=0, pictures=0)
        for s in slides:
            slide = xml(z.read(s))
            ids = {q.get("id") for q in slide.findall(".//{*}sp/{*}nvSpPr/{*}cNvPr")}
            edges = slide.findall(".//{*}cxnSp")
            info["shapes"] += len(ids)
            info["connectors"] += len(edges)
            info["text_runs"] += len(slide.findall(".//{*}t"))
            info["pictures"] += len(slide.findall(".//{*}pic"))
            for edge in edges:
                for part in ("stCxn", "endCxn"):
                    attr = edge.find(".//{*}" + part)
                    if attr is not None and attr.get("id") in ids:
                        info["connected_ends"] += 1
    if not info["shapes"]:
        info["warnings"].append("No native PowerPoint shapes found.")


def inspect(path, width=None, height=None, min_pt=None, min_dpi=None):
    path = Path(path)
    raw = path.read_bytes()
    kind = path.suffix[1:].lower()
    warnings, errors = [], []
    info = {"file": path.name, "sha256": digest(raw), "warnings": warnings, "errors": errors}
    if kind == "pdf":
        pdf_info(raw, info)
    elif kind == "svg":
        root = xml(raw)
        require(root.tag.split("}")[-1] == "svg", "Invalid SVG")
        info.update(
            width_mm=length(root.get("width", "")),
            height_mm=length(root.get("height", "")),
            text_nodes=len(root.findall(".//{*}text")),
            images=len(root.findall(".//{*}image")),
        )
        if not info["text_nodes"]:
            warnings.append("No SVG text elements. Text may be outlined or rasterized.")
        if info["images"]:
            warnings.append("Contains embedded or linked image content.")
    elif kind in ("png", "tiff", "tif", "jpg", "jpeg"):
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            info.update(pixels=list(im.size), mode=im.mode)
            dpi = im.info.get("dpi")
            if dpi and min(dpi) > 0:
                info.update(
                    dpi=list(map(float, dpi)),
                    width_mm=im.width * 25.4 / dpi[0],
                    height_mm=im.height * 25.4 / dpi[1],
                )
            else:
                warnings.append("No physical resolution metadata.")
            if width:
                info["effective_dpi_at_width"] = round(im.width * 25.4 / width, 3)
            if min_dpi:
                observed = info.get("effective_dpi_at_width", min(info.get("dpi", [0])))
                if observed + 0.5 < min_dpi:
                    errors.append("Insufficient or unknown raster resolution at the requested size.")
    elif kind == "pptx":
        ppt_info(raw, info)
    elif kind == "drawio":
        root = xml(raw)
        cells = root.findall(".//mxCell")
        require(cells, "Need uncompressed draw.io XML with mxCell elements")
        ids = {c.get("id") for c in cells if c.get("vertex") == "1"}
        edges = [c for c in cells if c.get("edge") == "1"]
        info.update(
            shapes=len(ids),
            connectors=len(edges),
            connected_ends=sum(c.get(k) in ids for c in edges for k in ("source", "target")),
        )
    else:
        raise ValueError(f"Unsupported file type: {kind}")
    if "connectors" in info and info["connected_ends"] != 2 * info["connectors"]:
        warnings.append("Some connector endpoints are not bound to recognised shapes.")
    for field, requested in (("width_mm", width), ("height_mm", height)):
        if info.get(field) is not None:
            measured = info[field]
            info[field] = round(measured, 3)
            if requested and abs(measured - requested) > 0.15:
                errors.append(f"{field}: {measured:.3f} vs requested {requested:g}")
        elif requested:
            warnings.append(f"Could not verify {field}.")
    if min_pt:
        if "smallest_pt" not in info:
            warnings.append("No measured PDF text size available.")
        elif info["smallest_pt"] + 0.01 < min_pt:
            errors.append(f"Minimum measured text is below {min_pt:g} pt.")
    if min_dpi and "pixels" not in info:
        warnings.append("DPI threshold applies to standalone raster images only.")
    return info
