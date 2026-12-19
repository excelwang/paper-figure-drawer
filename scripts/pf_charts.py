"""Render measured observations. Never estimate missing results or average repeated keys."""

from collections import Counter
from math import ceil
from string import ascii_lowercase

from pf_data import fields, load_table, number, require

COLORS = ("#176598", "#C05220", "#08796D", "#78569E", "#986502", "#AD3A70", "#4B5867")
MARKS = ("o", "s", "^", "D", "v", "P", "X")
COMMON = {"kind", "data", "sheet", "title", "xlabel", "ylabel", "y", "ylim", "log_y"}
INTERVAL = {"low", "high", "interval"}
SERIES = {"series", "series_order"}
SCHEMA = {
    "line": {"x", "log_x", "xticks"} | SERIES | INTERVAL,
    "scatter": {"x", "log_x", "xticks"} | SERIES,
    "bar": {"x", "order"} | SERIES | INTERVAL,
    "point": {"x", "order", "decimals"} | SERIES | INTERVAL,
    "paired": {"x", "order", "pair_id", "drop_incomplete"},
    "box": {"x", "order"},
    "ecdf": SERIES,
    "heatmap": {"x", "row", "order", "row_order", "cmap", "decimals", "color_label", "color_range"},
}


def categories(values, order=None):
    observed = list(dict.fromkeys(values))
    if order is None:
        return observed
    require(isinstance(order, list), "Category order must be a list")
    result = [str(s) for s in order]
    require(
        len(result) == len(observed) and set(result) == set(observed),
        f"Order must include every observed category exactly once: {observed}",
    )
    return result


def prepare(p, spec, base, cache):
    kind = p.get("kind")
    require(kind in SCHEMA, f"Choose a panel kind from {list(SCHEMA)}")
    fields(p, COMMON | SCHEMA[kind], kind)
    for key in ("drop_incomplete", "log_x", "log_y"):
        require(key not in p or type(p[key]) is bool, f"{key} must be true or false")
    for key in ("title", "xlabel", "ylabel", "color_label"):
        require(key not in p or isinstance(p[key], str), f"{key} must be a string")
    for key in ("ylim", "xticks", "color_range"):
        require(key not in p or isinstance(p[key], list), f"{key} must be an array")
    if "decimals" in p:
        require(
            type(p["decimals"]) is int and 0 <= p["decimals"] <= 10,
            "decimals must be an integer from 0 to 10",
        )
    src = p.get("data", spec.get("data"))
    require(isinstance(src, str) and src.strip(), "A panel needs a data file")
    key = ((base / src).resolve(), p.get("sheet", spec.get("sheet")))
    if key not in cache:
        cache[key] = load_table(*key)
    rows, meta = cache[key]
    required = {"y"}
    if kind != "ecdf":
        required.add("x")
    if kind == "paired":
        required.add("pair_id")
    if kind == "heatmap":
        required.add("row")
    if "series" in p:
        required.add("series")
    if "series_order" in p:
        require("series" in p, "series_order requires series")
    if INTERVAL.intersection(p):
        require(
            INTERVAL <= p.keys() and isinstance(p["interval"], str) and p["interval"].strip(),
            "Interval needs low, high and a nonempty interval definition",
        )
        required.update(("low", "high"))
    require(all(k in p for k in required), f"{kind} needs fields {sorted(required)}")
    mapping = {k: p[k] for k in sorted(required)}
    require(len(set(mapping.values())) == len(mapping), f"Use distinct column names: {mapping}")
    require(all(v in rows[0] for v in mapping.values()), f"Unknown column. Have {list(rows[0])}")
    values = []
    for idx, row in enumerate(rows, 1):
        r = {}
        for role, col in mapping.items():
            v = row[col]
            context = f"{meta['file']} record {idx}, {col}"
            require(v != "", f"{context}: blank value. Resolve or explicitly filter upstream.")
            if role in ("low", "high", "y") or (role == "x" and kind in ("line", "scatter")):
                v = number(v, context)
            r[role] = v
        if "low" in r:
            require(r["low"] <= r["y"] <= r["high"], f"Invalid interval at record {idx}")
        if p.get("log_x"):
            require(r["x"] > 0, "Log x requires positive values")
        if p.get("log_y"):
            require(
                kind not in ("bar", "heatmap", "ecdf") and r.get("low", r["y"]) > 0,
                "Log y needs positive values and bounds on a compatible chart",
            )
        values.append(r)
    record = dict(meta, kind=kind, mapping=mapping, rows_plotted=len(rows))
    if "low" in p:
        record["interval"] = p["interval"]
    return values, record


def grid(rows, first, second, context):
    cells = {}
    for r in rows:
        key = r.get(first), r.get(second)
        require(key not in cells, f"Duplicate {context} key {key}. Resolve repeats before drawing.")
        cells[key] = r
    return cells


def offsets(ys):
    # Separate coincident markers in the category direction only.
    counts, seen = Counter(ys), Counter()
    for y in ys:
        n = counts[y]
        yield (seen[y] - (n - 1) / 2) * min(0.06, 0.32 / n)
        seen[y] += 1


def paired(ax, p, vals, rec, style, labels):
    groups = categories((r["x"] for r in vals), p.get("order"))
    require(len(groups) == 2, "Paired plots require exactly two conditions")
    cells = grid(vals, "pair_id", "x", "pair/condition")
    ids = list(dict.fromkeys(r["pair_id"] for r in vals))
    matched = [k for k in ids if all((k, g) in cells for g in groups)]
    missing = len(ids) - len(matched)
    require(
        not missing or p.get("drop_incomplete"),
        f"{missing} incomplete pair(s). Check the source or explicitly set drop_incomplete.",
    )
    require(matched, "No complete pairs remain")
    rec.update(
        complete_pairs=len(matched),
        excluded_pairs=missing,
        rows_plotted=2 * len(matched),
        excluded_rows=len(vals) - 2 * len(matched),
        order=groups,
    )
    ys = [[cells[k, g]["y"] for k in matched] for g in groups]
    xs = [[j + d for d in offsets(col)] for j, col in enumerate(ys)]
    ax.plot(xs, ys, lw=0.78, color="#97AAB5", alpha=0.78, zorder=1)
    for group, x, y in zip(groups, xs, ys, strict=True):
        color, marker = style(group)
        ax.scatter(x, y, s=17, color=color, marker=marker, edgecolors="white", linewidths=0.42, zorder=3)
    ax.set(xticks=[0, 1], xticklabels=[labels.get(g, g) for g in groups], xlim=(-0.29, 1.29))


def boxes(ax, p, vals, rec, style, labels):
    groups = categories((r["x"] for r in vals), p.get("order"))
    data = [[r["y"] for r in vals if r["x"] == g] for g in groups]
    rec.update(order=groups, sample_sizes=list(map(len, data)), whiskers="1.5 IQR, all points overlaid")
    ax.boxplot(
        data,
        positions=list(range(len(data))),
        patch_artist=True,
        widths=0.53,
        showfliers=False,
        boxprops=dict(facecolor="#E5EFF6", edgecolor="#6087A1"),
        medianprops=dict(color="#173E5B", linewidth=1.3),
        capprops=dict(color="#6087A1"),
        whiskerprops=dict(color="#6087A1"),
    )
    for i, group in enumerate(data):
        x = [i + (((j + 1) * 0.618033989) % 1 - 0.5) * 0.34 for j in range(len(group))]
        color, marker = style(groups[i])
        ax.scatter(
            x,
            group,
            color=color,
            marker=marker,
            s=10,
            edgecolors="white",
            linewidths=0.32,
            alpha=0.8,
            zorder=4,
        )
    ax.set_xticks(range(len(groups)), [labels.get(g, g) for g in groups])


def heatmap(ax, p, vals, rec):
    import numpy as np

    xs = categories((r["x"] for r in vals), p.get("order"))
    ys = categories((r["row"] for r in vals), p.get("row_order"))
    cells = grid(vals, "row", "x", "matrix")
    require(len(cells) == len(xs) * len(ys), "Missing heatmap cell. Missing does not imply zero.")
    require("ylim" not in p, "Heatmaps use their observed color range, not ylim")
    data = np.array([[cells[y, x]["y"] for x in xs] for y in ys])
    rec.update(columns=xs, row_order=ys, value_range=[float(data.min()), float(data.max())])
    limits = {}
    if "color_range" in p:
        lo, hi = [number(x, "color_range") for x in p["color_range"]]
        require(lo < hi and lo <= data.min() and hi >= data.max(), "color_range must include all values")
        limits.update(vmin=lo, vmax=hi)
        rec.update(color_range=[lo, hi])
    mesh = ax.pcolormesh(data, cmap=p.get("cmap", "viridis"), edgecolors="white", linewidth=0.45, **limits)
    ax.set_xticks(np.arange(len(xs)) + 0.5, xs)
    ax.set_yticks(np.arange(len(ys)) + 0.5, ys)
    ax.invert_yaxis()
    scale = ax.figure.colorbar(mesh, ax=ax, fraction=0.07, pad=0.04)
    scale.set_label(p.get("color_label", p["y"]))
    scale.outline.set_visible(False)
    if scale.solids is not None:
        scale.solids.set_rasterized(False)
        scale.solids.set_edgecolor("face")
    dp = p.get("decimals")
    if dp is not None:
        for (i, j), value in np.ndenumerate(data):
            rgb = np.array(mesh.cmap(mesh.norm(value))[:3])
            lum = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4) @ [
                0.2126,
                0.7152,
                0.0722,
            ]
            ax.text(
                j + 0.5,
                i + 0.5,
                f"{value:.{dp}f}",
                color="#101923" if lum > 0.185 else "white",
                ha="center",
                va="center",
            )
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0)


def series_plot(ax, p, vals, rec, style, legend):
    import numpy as np

    kind = p["kind"]
    groups = categories((r.get("series") for r in vals), p.get("series_order"))
    if "series" in p:
        rec["series"] = groups
    if kind in ("bar", "point", "line"):
        cells = grid(vals, "series", "x", "series/x")
        xs = categories((r["x"] for r in vals), p.get("order"))
        if kind in ("bar", "point"):
            require(len(cells) == len(xs) * len(groups), f"Missing {kind}. Do not substitute zero.")
            rec["order"] = xs
        elif len(cells) != len(xs) * len(groups):
            rec["line_gaps"] = len(xs) * len(groups) - len(cells)
    for j, g in enumerate(groups):
        subset = [r for r in vals if r.get("series") == g]
        color, marker = style(g)
        if kind == "line":
            x = sorted(xs)
            entries = [cells.get((g, tick), {}) for tick in x]
            y = [r.get("y", np.nan) for r in entries]
            (artist,) = ax.plot(
                x,
                y,
                color=color,
                lw=1.25,
                marker=marker,
                markersize=4,
                markeredgewidth=0.42,
                markeredgecolor="white",
            )
            if "low" in p:
                ax.fill_between(
                    x,
                    [r.get("low", np.nan) for r in entries],
                    [r.get("high", np.nan) for r in entries],
                    color=color,
                    alpha=0.15,
                    lw=0,
                )
                # An isolated observation has no adjacent band. Draw its limits explicitly.
                for k, row in enumerate(entries):
                    if row and not (k and entries[k - 1]) and not (k + 1 < len(entries) and entries[k + 1]):
                        ax.errorbar(
                            x[k],
                            y[k],
                            yerr=[[y[k] - row["low"]], [row["high"] - y[k]]],
                            fmt="none",
                            color=color,
                            capsize=2,
                            elinewidth=0.8,
                            zorder=1,
                        )
        elif kind in ("bar", "point"):
            entries = [cells[g, tick] for tick in xs]
            y = [r["y"] for r in entries]
            err = (
                [[r["y"] - r["low"] for r in entries], [r["high"] - r["y"] for r in entries]]
                if "low" in p
                else None
            )
            slot = (0.79 if kind == "bar" else 0.55) / len(groups)
            pos = np.arange(len(xs)) + (j - (len(groups) - 1) / 2) * slot
            if kind == "point":
                container = ax.errorbar(
                    pos,
                    y,
                    yerr=err,
                    fmt=marker,
                    color=color,
                    markersize=3.2 if err else 4,
                    markerfacecolor="white" if j == 0 else color,
                    markeredgewidth=0.8,
                    elinewidth=0.9,
                    capsize=2.8,
                    linestyle="none",
                )
                artist = container.lines[0]
                if "decimals" in p:
                    ax.margins(y=0.15)
                    for x0, r in zip(pos, entries, strict=True):
                        ax.annotate(
                            f"{r['y']:.{p['decimals']}f}",
                            (x0, r.get("high", r["y"])),
                            xytext=(0, 3.5),
                            textcoords="offset points",
                            ha="center",
                            va="bottom",
                            fontsize="small",
                            color=color,
                            bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.1},
                        )
                ax.set_xlim(-0.5, len(xs) - 0.5)
            else:
                artist = ax.bar(
                    pos,
                    y,
                    width=slot * 0.92,
                    color=color,
                    edgecolor="white",
                    linewidth=0.32,
                    hatch=("", "///", "..", "\\\\", "xx", "++", "oo")[MARKS.index(marker)],
                    yerr=err,
                    error_kw={"elinewidth": 0.8, "ecolor": "#263A49", "capsize": 2},
                )
            ax.set_xticks(range(len(xs)), xs)
        elif kind == "scatter":
            artist = ax.scatter(
                [r["x"] for r in subset],
                [r["y"] for r in subset],
                s=16,
                marker=marker,
                color=color,
                edgecolors="white",
                linewidths=0.3,
                alpha=0.8,
            )
        else:
            x, counts = np.unique([r["y"] for r in subset], return_counts=True)
            y = np.cumsum(counts) / len(subset)
            lo, hi = min(r["y"] for r in vals), max(r["y"] for r in vals)
            (artist,) = ax.step(
                np.r_[lo, x, hi],
                np.r_[0, y, 1],
                where="post",
                lw=1.3,
                color=color,
                linestyle=("-", "--", "-.", ":")[MARKS.index(marker) % 4],
            )
            ax.set_ylim(0, 1.03)
        if g is not None:
            legend.setdefault(g, {}).setdefault(kind, artist)


def render(spec, base, plt):
    from matplotlib.legend_handler import HandlerTuple
    from matplotlib.ticker import LogFormatter, NullFormatter, NullLocator

    panels = spec["panels"]
    count = len(panels)
    cols = spec.get("columns", min(count, 2))
    require(type(cols) is int and 1 <= cols <= count, "columns must be between 1 and the number of panels")
    nrows = ceil(count / cols)
    width, height = spec["width_mm"], spec["height_mm"]
    cache, legend, styles = {}, {}, {}
    notes, records = [], []
    if width / cols < 54 or height / nrows < 40:
        notes.append("Small plotting area per panel. Check label density at final size.")
    colors = spec.get("colors", {})
    require(isinstance(colors, dict), "colors must map series names to colors")
    labels = spec.get("series_labels", {})
    require(
        isinstance(labels, dict) and all(isinstance(v, str) and v.strip() for v in labels.values()),
        "series_labels must map group names to non-empty display names",
    )

    def style(label):
        if label is None:
            return COLORS[0], MARKS[0]
        if label not in styles:
            i = len(styles)
            styles[label] = colors.get(label, COLORS[i % len(COLORS)]), MARKS[i % len(MARKS)]
        return styles[label]

    fig, axes = plt.subplots(
        nrows, cols, figsize=(width / 25.4, height / 25.4), layout="constrained", squeeze=False
    )
    fig.get_layout_engine().set(w_pad=0.055, h_pad=0.06, wspace=0.055, hspace=0.09)
    for i, (p, ax) in enumerate(zip(panels, axes.flat, strict=False)):
        try:
            vals, rec = prepare(p, spec, base, cache)
            kind = p["kind"]
            if kind == "heatmap":
                heatmap(ax, p, vals, rec)
            else:
                ax.grid(axis="y", color="#DCE4E9", linewidth=0.48)
                ax.set_axisbelow(True)
                ax.spines[["right", "top"]].set_visible(False)
                if p.get("log_x"):
                    ax.set_xscale("log")
                if p.get("log_y"):
                    ax.set_yscale("log")
                # Keep literal input labels and use plain text for generated log ticks too.
                for axis in (ax.xaxis, ax.yaxis):
                    if axis.get_scale() == "log":
                        axis.set_major_formatter(LogFormatter())
                        axis.set_minor_formatter(LogFormatter())
                if kind == "paired":
                    paired(ax, p, vals, rec, style, labels)
                    if rec["excluded_pairs"]:
                        notes.append(
                            f"Panel {i + 1}: excluded {rec['excluded_pairs']} incomplete pair(s). Disclose in caption."
                        )
                elif kind == "box":
                    boxes(ax, p, vals, rec, style, labels)
                else:
                    series_plot(ax, p, vals, rec, style, legend)
                    if rec.get("line_gaps"):
                        notes.append(
                            f"Panel {i + 1}: different x grids. Gaps are left at missing grid points."
                        )
                if "xticks" in p:
                    ticks = [number(x, "xtick") for x in p["xticks"]]
                    require(ticks and (not p.get("log_x") or min(ticks) > 0), "Invalid xticks")
                    ax.set_xticks(ticks, [str(t) for t in p["xticks"]])
                    ax.xaxis.set_minor_formatter(NullFormatter())
                    ax.xaxis.set_minor_locator(NullLocator())
                if "ylim" in p:
                    lo, hi = [number(v, "ylim") for v in p["ylim"]]
                    require(hi > lo and (not p.get("log_y") or lo > 0), "Invalid ylim")
                    floor, top = ax.dataLim.intervaly
                    if kind == "ecdf":
                        floor, top = 0, 1
                    require(
                        lo <= floor + 1e-10 and hi >= top - 1e-10,
                        "ylim would hide data, an interval endpoint or the bar baseline",
                    )
                    ax.set_ylim(lo, hi)
            ax.set_xlabel(p.get("xlabel", p["y"] if kind == "ecdf" else p.get("x", "")))
            default_y = "ECDF" if kind == "ecdf" else p.get("row", p["y"])
            ax.set_ylabel(p.get("ylabel", default_y))
            title = p.get("title", "")
            if count > 1:
                tag = ascii_lowercase[i] if i < 26 else str(i + 1)
                title = tag + ("   " + title if title else "")
            if title:
                ax.set_title(title, loc="left", pad=6, fontweight="bold")
            records.append(rec)
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f"Panel {i + 1}: {exc}") from exc
    for ax in list(axes.flat)[count:]:
        fig.delaxes(ax)
    visible = [labels.get(g, g) for g in styles]
    require(len(set(visible)) == len(visible), "Each series needs a distinct display name")
    unused = (set(labels) | set(colors)) - set(styles)
    if unused:
        notes.append(f"Unused group names in colors or series_labels: {sorted(unused)}")
    if legend:
        handles = [tuple(group.values()) for group in legend.values()]
        fig.legend(
            handles,
            [labels.get(g, g) for g in legend],
            loc="outside lower center",
            handler_map={tuple: HandlerTuple(ndivide=None, pad=0.4)},
            ncols=min(len(legend), max(1, int(width // 32))),
            frameon=False,
            columnspacing=1.45,
            handletextpad=0.55,
            handlelength=1.7 * max(map(len, handles)),
        )
    if len(styles) > len(COLORS):
        notes.append("Color/marker cycle reused. Split dense comparisons or use direct labels.")
    return fig, {"panels": records, "warnings": notes}, list(cache)
