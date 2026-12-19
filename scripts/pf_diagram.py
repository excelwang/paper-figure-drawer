"""Render one logical graph as vector artwork and native, connected editor objects."""

import html
import math
from xml.etree import ElementTree as ET

from pf_data import fields, number, require

# Fill, outline, title and supporting text. Roles do not determine edge direction.
ROLES = {
    "input": ("#EDF4FB", "#44769F", "#164368", "#315B79"),
    "process": ("#FFFFFF", "#607A8A", "#18374E", "#3F5969"),
    "focus": ("#0A655F", "#0A655F", "#FFFFFF", "#DEFAF3"),
    "output": ("#FFF3DD", "#AB712A", "#763F11", "#75491E"),
    "aux": ("#F2F1F9", "#8172A2", "#493A69", "#5E5275"),
}
INK = "#425D6A"
PORTS = ((0.5, 0), (0, 0.5), (0.5, 1), (1, 0.5))


def point(box, port):
    u, v = PORTS[port]
    return box["x"] + u * box["w"], box["y"] + v * box["h"]


def intersects(a, b, box):
    # Clip a straight segment to an unrelated node's bounds.
    lo, hi = 0.0, 1.0
    for start, end, axis, size in zip(a, b, "xy", "wh", strict=True):
        delta = end - start
        x = box[axis]
        if abs(delta) < 1e-9:
            if start < x or start > x + box[size]:
                return False
            continue
        p, q = sorted(((x - start) / delta, (x + box[size] - start) / delta))
        lo, hi = max(lo, p), min(hi, q)
    return hi >= lo


def layout(spec):
    width, height, pt = (spec[k] for k in ("width_mm", "height_mm", "font_pt"))
    nodes, links = {}, []
    require(isinstance(spec.get("edges"), list), "Supply the intended edges, or [] for independent nodes")
    for i, n in enumerate(spec["nodes"]):
        fields(n, {"id", "col", "row", "title", "note", "role"}, "node")
        uid = n.get("id")
        require(
            isinstance(uid, str) and uid.strip() and uid not in nodes, "Need distinct, nonempty node IDs"
        )
        role = n.get("role", "process")
        require(role in ROLES, f"{uid}: choose role from {list(ROLES)}")
        title, note = n.get("title"), n.get("note", "")
        require(
            isinstance(title, str) and title.strip() and isinstance(note, str) and "\n" not in title + note,
            f"{uid}: use a one-line title and optional one-line note",
        )
        nodes[uid] = dict(
            title=title,
            note=note,
            colors=ROLES[role],
            key=f"n{i}",
            col=number(n.get("col", i), "col"),
            row=number(n.get("row", 0), "row"),
        )
    cols = [n["col"] for n in nodes.values()]
    rows = [n["row"] for n in nodes.values()]
    dx, dy = max(cols) - min(cols), max(rows) - min(rows)
    margin = 2.5
    gap = number(spec.get("gap_mm", 10), "gap_mm")
    w = (width - 2 * margin - dx * gap) / (dx + 1)
    h = number(
        spec.get("node_height_mm", min(16, (height - 2 * margin) / (dy + 1) * 0.8)), "node_height_mm"
    )
    require(
        w > 0 and 0 < h <= height - 2 * margin and gap > 0, "Increase canvas size or reduce diagram gaps"
    )
    for uid, node in nodes.items():
        t = (node["row"] - min(rows)) / dy if dy else 0.5
        x = margin + (node["col"] - min(cols)) * (w + gap)
        y = margin + t * (height - 2 * margin - h)
        for prev in nodes.values():
            if "x" in prev:
                require(
                    abs(prev["x"] - x) >= w + 1 or abs(prev["y"] - y) >= h + 1,
                    f"Nodes overlap near {uid}. Change row or col.",
                )
        node.update(x=x, y=y, w=w, h=h)
    seen = set()
    for e in spec["edges"]:
        if isinstance(e, list) and len(e) == 2:
            e = {"from": e[0], "to": e[1]}
        fields(e, {"from", "to", "dashed", "label"}, "edge")
        u, v = e.get("from"), e.get("to")
        require(u in nodes and v in nodes and u != v, f"Invalid edge {u} -> {v}")
        require((u, v) not in seen and (v, u) not in seen, "Overlapping edges require a custom route")
        seen.add((u, v))
        start, end = nodes[u], nodes[v]
        if abs(start["x"] - end["x"]) >= w + 1:
            p = 3 if end["x"] > start["x"] else 1
        else:
            p = 2 if end["y"] > start["y"] else 0
        q = (p + 2) % 4
        a, b = point(start, p), point(end, q)
        require(math.dist(a, b) >= 3, f"Edge {u} -> {v} needs at least 3 mm of space")
        for other, node in nodes.items():
            if other not in (u, v):
                require(not intersects(a, b, node), f"{u} -> {v} crosses node {other}. Reroute the layout.")
        label, dashed = e.get("label", ""), e.get("dashed", False)
        require(
            isinstance(label, str) and "\n" not in label and type(dashed) is bool,
            "Use a single-line label and a boolean dashed flag",
        )
        links.append(
            dict(
                u=u,
                v=v,
                p=p,
                q=q,
                a=a,
                b=b,
                label=label,
                dashed=dashed,
                lx=(a[0] + b[0]) / 2,
                ly=(a[1] + b[1]) / 2,
            )
        )
    return dict(w=width, h=height, pt=pt, nodes=nodes, links=links, font=spec.get("font"))


def build(spec, plt):
    from matplotlib.patches import FancyArrowPatch, Rectangle

    scene = layout(spec)
    w, h, pt = scene["w"], scene["h"], scene["pt"]
    fig = plt.figure(figsize=(w / 25.4, h / 25.4), dpi=144)
    ax = fig.add_axes([0, 0, 1, 1], xlim=(0, w), ylim=(h, 0))
    ax.set_axis_off()
    boxes, texts, labels = {}, [], []
    for e in scene["links"]:
        ax.add_patch(
            FancyArrowPatch(
                e["a"],
                e["b"],
                arrowstyle="-|>",
                color=INK,
                lw=1,
                mutation_scale=9,
                linestyle="--" if e["dashed"] else "-",
                shrinkA=0.3,
                shrinkB=0.5,
                zorder=2,
            )
        )
        if e["label"]:
            labels.append(
                ax.text(
                    e["lx"],
                    e["ly"],
                    e["label"],
                    ha="center",
                    va="center",
                    fontsize=pt - 0.6,
                    color=INK,
                    zorder=5,
                    bbox={"fc": "white", "ec": "none", "pad": 0.65},
                )
            )
    for uid, n in scene["nodes"].items():
        x, y = n["x"], n["y"]
        bg, stroke, fg, muted = n["colors"]
        boxes[uid] = ax.add_patch(Rectangle((x, y), n["w"], n["h"], fc=bg, ec=stroke, lw=0.9))
        cx, cy = x + n["w"] / 2, y + n["h"] / 2
        off = pt * 0.235 if n["note"] else 0
        texts.append(
            (
                uid,
                ax.text(
                    cx, cy - off, n["title"], color=fg, ha="center", va="center", weight="bold", fontsize=pt
                ),
            )
        )
        if n["note"]:
            texts.append(
                (
                    uid,
                    ax.text(
                        cx, cy + off, n["note"], ha="center", va="center", color=muted, fontsize=pt - 0.6
                    ),
                )
            )
    fig.canvas.draw()
    rd = fig.canvas.get_renderer()
    for uid, t in texts:
        rect = boxes[uid].get_window_extent(rd).padded(-fig.dpi / 25.4)
        bbox = t.get_window_extent(rd)
        require(
            rect.contains(bbox.x0, bbox.y0) and rect.contains(bbox.x1, bbox.y1),
            f"Text in {uid} does not fit. Shorten it or enlarge the node.",
        )
    occupied = [v.get_window_extent(rd) for v in boxes.values()]
    for e, t in zip([e for e in scene["links"] if e["label"]], labels, strict=True):
        bbox = t.get_window_extent(rd).padded(1.5)
        require(
            not any(bbox.overlaps(box) for box in occupied),
            f"Edge label {e['label']!r} overlaps another object. Increase gap_mm or height_mm.",
        )
        along = bbox.width if e["p"] % 2 else bbox.height
        room = math.dist(e["a"], e["b"]) * fig.dpi / 25.4
        require(along + 8 <= room, f"Too little room for edge label {e['label']!r}")
        occupied.append(bbox)
        e["label_w"] = (bbox.width + 6) * 25.4 / fig.dpi
        e["label_h"] = (bbox.height + 4) * 25.4 / fig.dpi
    audit = {"nodes": len(boxes), "edges": len(scene["links"]), "warnings": []}
    return fig, audit, scene


def drawio(scene, dest):
    factor = 96 / 25.4

    def px(x):
        return f"{x * factor:.3f}"

    def size(pt):
        return f"{pt * 96 / 72:.3f}"

    doc = ET.Element("mxfile", host="paper-figure-drawer")
    diagram = ET.SubElement(doc, "diagram", name="Method")
    model = ET.SubElement(
        diagram, "mxGraphModel", page="1", grid="0", pageWidth=px(scene["w"]), pageHeight=px(scene["h"])
    )
    root = ET.SubElement(model, "root")
    ET.SubElement(root, "mxCell", id="0")
    ET.SubElement(root, "mxCell", id="1", parent="0")
    for node in scene["nodes"].values():
        bg, border, fg, muted = node["colors"]
        label = "<b>" + html.escape(node["title"]) + "</b>"
        if node["note"]:
            label += (
                f'<br><span style="font-size:{size(scene["pt"] - 0.6)}px;color:{muted}">'
                + html.escape(node["note"])
                + "</span>"
            )
        style = (
            f"rounded=0;html=1;align=center;verticalAlign=middle;fontSize={size(scene['pt'])};"
            f"strokeColor={border};fontColor={fg};fillColor={bg};"
        )
        cell = ET.SubElement(
            root, "mxCell", id=node["key"], value=label, style=style, vertex="1", parent="1"
        )
        ET.SubElement(
            cell,
            "mxGeometry",
            x=px(node["x"]),
            y=px(node["y"]),
            width=px(node["w"]),
            height=px(node["h"]),
            **{"as": "geometry"},
        )
    for i, e in enumerate(scene["links"]):
        x1, y1 = PORTS[e["p"]]
        x2, y2 = PORTS[e["q"]]
        style = (
            f"endArrow=block;endFill=1;edgeStyle=none;strokeColor={INK};fontColor={INK};"
            f"fontSize={size(scene['pt'] - 0.6)};labelBackgroundColor=#FFFFFF;"
            f"exitX={x1};exitY={y1};entryX={x2};entryY={y2};dashed={int(e['dashed'])};"
        )
        link = ET.SubElement(
            root,
            "mxCell",
            id=f"e{i}",
            parent="1",
            edge="1",
            value=e["label"],
            source=scene["nodes"][e["u"]]["key"],
            target=scene["nodes"][e["v"]]["key"],
            style=style,
        )
        ET.SubElement(link, "mxGeometry", relative="1", **{"as": "geometry"})
    ET.ElementTree(doc).write(dest, encoding="utf-8", xml_declaration=True)


def pptx(scene, dest):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.dml import MSO_LINE_DASH_STYLE
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Mm, Pt

    pres = Presentation()
    pres.slide_width, pres.slide_height = Mm(scene["w"]), Mm(scene["h"])
    slide = pres.slides.add_slide(pres.slide_layouts[6])
    pt = scene["pt"]
    shapes = {}

    def rgb(color):
        return RGBColor.from_string(color.lstrip("#"))

    def fill(obj, color):
        obj.fill.solid()
        obj.fill.fore_color.rgb = rgb(color)
        obj.shadow.inherit = False

    def write(obj, lines):
        frame = obj.text_frame
        frame.clear()
        frame.margin_top = frame.margin_bottom = frame.margin_left = frame.margin_right = 0
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        frame.auto_size = MSO_AUTO_SIZE.NONE
        frame.word_wrap = False
        for i, (label, color, bold) in enumerate(lines):
            p = frame.add_paragraph() if i else frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            p.space_before = p.space_after = Pt(0)
            p.line_spacing = Pt(pt * 1.3)
            r = p.add_run()
            r.text = label
            r.font.size = Pt(pt if bold else pt - 0.6)
            r.font.bold = bold
            r.font.name = scene["font"] or "Arial"
            r.font.color.rgb = rgb(color)
            ea = OxmlElement("a:ea")
            ea.set("typeface", scene["font"] or "Microsoft YaHei")
            r._r.get_or_add_rPr().append(ea)

    for uid, n in scene["nodes"].items():
        obj = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Mm(n["x"]), Mm(n["y"]), Mm(n["w"]), Mm(n["h"]))
        shapes[uid] = obj
        obj.name = uid
        bg, border, fg, muted = n["colors"]
        fill(obj, bg)
        obj.line.color.rgb = rgb(border)
        obj.line.width = Pt(0.9)
        lines = [(n["title"], fg, True)]
        if n["note"]:
            lines.append((n["note"], muted, False))
        write(obj, lines)
    for edge in scene["links"]:
        a, b = edge["a"], edge["b"]
        link = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Mm(a[0]), Mm(a[1]), Mm(b[0]), Mm(b[1]))
        link.begin_connect(shapes[edge["u"]], edge["p"])
        link.end_connect(shapes[edge["v"]], edge["q"])
        link.line.color.rgb = rgb(INK)
        link.line.width = Pt(1)
        if edge["dashed"]:
            link.line.dash_style = MSO_LINE_DASH_STYLE.DASH
        arrow = OxmlElement("a:tailEnd")
        arrow.set("type", "triangle")
        link._element.spPr.get_or_add_ln().append(arrow)
    for e in scene["links"]:
        if e["label"]:
            w, h = e["label_w"], e["label_h"]
            obj = slide.shapes.add_textbox(Mm(e["lx"] - w / 2), Mm(e["ly"] - h / 2), Mm(w), Mm(h))
            fill(obj, "#FFFFFF")
            obj.line.fill.background()
            write(obj, [(e["label"], INK, False)])
    # Some viewers still apply theme shadows despite an empty effect list.
    for effect in slide._element.xpath(".//a:effectRef"):
        effect.set("idx", "0")
    pres.save(dest)


def editable(scene, path, ext):
    (pptx if ext == "pptx" else drawio)(scene, path)
