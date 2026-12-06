"""Deterministic vector SVG & standalone HTML generator for 13 study and geographic map types."""

from __future__ import annotations

import html
import math
import re
from pathlib import Path
from typing import Any

MAP_TYPES: dict[str, dict[str, str]] = {
    "mind_map": {
        "label": "Mappa Mentale",
        "category": "studio",
        "description": "Concetto centrale con rami curvi radiali colorati e sotto-rami associativi.",
    },
    "concept_map": {
        "label": "Mappa Concettuale",
        "category": "studio",
        "description": "Grafo gerarchico a nodi collegati da frecce direzionali con parole-legame.",
    },
    "bullet_map": {
        "label": "Mappa a Punti / Outline",
        "category": "studio",
        "description": "Schema strutturato a punti gerarchici numerati per ripasso rapido.",
    },
    "thematic_map": {
        "label": "Mappa Tematica",
        "category": "geografia",
        "description": "Distribuzione spaziale di dati/fenomeni per aree o regioni con legenda graduata.",
    },
    "physical_map": {
        "label": "Mappa Fisica",
        "category": "geografia",
        "description": "Rilievi, catene montuose, fiumi, mari/laghi e fasce altimetriche con legenda.",
    },
    "political_map": {
        "label": "Mappa Politica",
        "category": "geografia",
        "description": "Stati o regioni con confini netti, colori distinti e capitali annotate.",
    },
    "timeline": {
        "label": "Linea del Tempo",
        "category": "studio",
        "description": "Asse cronologico orizzontale con date, epoche ed eventi alternati.",
    },
    "ishikawa": {
        "label": "Diagramma Causa-Effetto (Ishikawa)",
        "category": "studio",
        "description": "Lisca di pesce per analizzare cause principali e secondarie di un fenomeno.",
    },
    "comparison_matrix": {
        "label": "Matrice Comparativa",
        "category": "studio",
        "description": "Tabella strutturata per confrontare concetti o opzioni su criteri multipli.",
    },
    "flowchart": {
        "label": "Diagramma di Flusso",
        "category": "studio",
        "description": "Passaggi logici, blocchi processo e decisioni condizionali (Sì/No).",
    },
    "cornell_notes": {
        "label": "Schema Note Cornell",
        "category": "studio",
        "description": "Pagina divisa in parole chiave/domande, appunti strutturati e riassunto.",
    },
    "venn": {
        "label": "Diagramma di Venn",
        "category": "studio",
        "description": "Insiemi sovrapposti per evidenziare differenze e caratteristiche in comune.",
    },
    "tree_pyramid": {
        "label": "Mappa ad Albero / Piramide",
        "category": "studio",
        "description": "Gerarchia verticale a livelli o piramide di sintesi per livelli concettuali.",
    },
}

_BRANCH_COLORS = ["#00d4ff", "#ff6b00", "#00ff88", "#ffcc00", "#c084fc", "#fb7185"]


def default_maps_dir() -> Path:
    return Path.home() / "Documents" / "Jarvis" / "Maps"


def _esc(value: Any, limit: int = 240) -> str:
    return html.escape(str(value if value is not None else "").strip()[:limit], quote=True)


def _clip(value: Any, limit: int = 36) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _palette(theme: str) -> dict[str, str]:
    if str(theme).casefold() == "light":
        return {
            "bg": "#f8fafc",
            "card": "#ffffff",
            "border": "#0284c7",
            "text": "#0f172a",
            "muted": "#475569",
            "accent": "#0284c7",
            "accent2": "#ea580c",
        }
    return {
        "bg": "#020c14",
        "card": "#041824",
        "border": "#14607a",
        "text": "#e2fbff",
        "muted": "#8bb8c9",
        "accent": "#00d4ff",
        "accent2": "#ff6b00",
    }


def _svg_open(width: int, height: int, pal: dict[str, str], title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{_esc(title)}">'
        f'<defs>'
        f'<marker id="arrowHead" markerWidth="10" markerHeight="7" refX="9" refY="3.5" orient="auto">'
        f'<polygon points="0 0, 10 3.5, 0 7" fill="{pal["accent"]}"/>'
        f'</marker>'
        f'</defs>'
        f'<rect width="{width}" height="{height}" rx="12" fill="{pal["bg"]}" stroke="{pal["border"]}" stroke-width="2"/>'
        f'<text x="32" y="40" fill="{pal["accent"]}" font-family="Segoe UI, sans-serif" '
        f'font-size="22" font-weight="700">{_esc(title, 90)}</text>'
    )


def _node_box(
    x: float,
    y: float,
    w: float,
    h: float,
    label: str,
    pal: dict[str, str],
    stroke: str | None = None,
    fill: str | None = None,
    rx: int = 8,
    sublabel: str = "",
) -> str:
    st = stroke or pal["accent"]
    fl = fill or pal["card"]
    parts = [
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
        f'fill="{fl}" stroke="{st}" stroke-width="2"/>'
    ]
    if sublabel:
        parts.append(
            f'<text x="{x + w / 2:.1f}" y="{y + h / 2 - 4:.1f}" text-anchor="middle" '
            f'fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="14" font-weight="700">'
            f'{_esc(_clip(label, 28))}</text>'
            f'<text x="{x + w / 2:.1f}" y="{y + h / 2 + 15:.1f}" text-anchor="middle" '
            f'fill="{pal["muted"]}" font-family="Segoe UI, sans-serif" font-size="11">'
            f'{_esc(_clip(sublabel, 34))}</text>'
        )
    else:
        parts.append(
            f'<text x="{x + w / 2:.1f}" y="{y + h / 2 + 5:.1f}" text-anchor="middle" '
            f'fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="14" font-weight="600">'
            f'{_esc(_clip(label, 30))}</text>'
        )
    return "".join(parts)


def _build_mind_map(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1100, 720
    cx, cy = w / 2, h / 2 + 16
    center_label = data.get("center") or title
    branches = data.get("branches") or data.get("nodes") or [
        {"label": "Idea 1", "children": ["Dettaglio A", "Dettaglio B"]},
        {"label": "Idea 2", "children": ["Concetto C"]},
        {"label": "Idea 3", "children": ["Esempio D"]},
    ]
    out = [_svg_open(w, h, pal, f"Mappa Mentale · {title}")]
    total = max(1, len(branches))
    for idx, br in enumerate(branches[:10]):
        if isinstance(br, str):
            br_label, children = br, []
        else:
            br_label = (
                br.get("label")
                or br.get("title")
                or br.get("name")
                or br.get("topic")
                or br.get("text")
                or f"Ramo {idx + 1}"
            )
            children = br.get("children") or br.get("items") or br.get("subnodes") or br.get("details") or []
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        ang = (2 * math.pi * idx / total) - math.pi / 2
        bx = cx + math.cos(ang) * 215
        by = cy + math.sin(ang) * 185
        ctrl_x = (cx + bx) / 2
        ctrl_y = cy
        out.append(
            f'<path d="M {cx:.1f} {cy:.1f} Q {ctrl_x:.1f} {ctrl_y:.1f}, {bx:.1f} {by:.1f}" '
            f'fill="none" stroke="{col}" stroke-width="3"/>'
        )
        for c_idx, child in enumerate(children[:5]):
            c_text = (
                child.get("label")
                or child.get("title")
                or child.get("name")
                or child.get("text")
                or ""
            ) if isinstance(child, dict) else child
            spread = (c_idx - (min(len(children), 5) - 1) / 2) * 0.34
            c_ang = ang + spread
            lx = bx + math.cos(c_ang) * 140
            ly = by + math.sin(c_ang) * 100
            out.append(
                f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{lx:.1f}" y2="{ly:.1f}" '
                f'stroke="{col}" stroke-width="1.6" stroke-dasharray="4 3"/>'
            )
            out.append(_node_box(lx - 68, ly - 17, 136, 34, str(c_text), pal, stroke=col, rx=14))
        out.append(_node_box(bx - 82, by - 22, 164, 44, str(br_label), pal, stroke=col, rx=20))

    out.append(
        f'<ellipse cx="{cx:.1f}" cy="{cy:.1f}" rx="108" ry="44" fill="{pal["accent"]}" stroke="#ffffff" stroke-width="2"/>'
        f'<text x="{cx:.1f}" y="{cy + 6:.1f}" text-anchor="middle" fill="#001018" '
        f'font-family="Segoe UI, sans-serif" font-size="16" font-weight="800">{_esc(_clip(center_label, 24))}</text>'
    )
    out.append("</svg>")
    return "".join(out)


def _build_concept_map(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1100, 720
    raw_nodes = data.get("nodes") or data.get("concepts") or data.get("items") or data.get("branches") or []
    raw_edges = data.get("edges") or data.get("links") or data.get("relations") or []

    nodes: list[dict[str, Any]] = []
    expanded_edges: list[dict[str, str]] = []
    for i, item in enumerate(raw_nodes[:18]):
        if isinstance(item, str):
            nid = f"n{i + 1}"
            nodes.append({"id": nid, "label": item, "level": 0 if i == 0 else (1 if i <= 3 else 2)})
            continue
        if not isinstance(item, dict):
            continue
        nid = str(item.get("id") or f"n{i + 1}")
        lbl = (
            item.get("label")
            or item.get("title")
            or item.get("name")
            or item.get("concept")
            or item.get("text")
            or nid
        )
        lvl = int(item.get("level", 0 if i == 0 else (1 if i <= 3 else 2)))
        nodes.append({"id": nid, "label": str(lbl), "level": lvl})
        sub_items = item.get("children") or item.get("subnodes") or item.get("items") or []
        for c_idx, sub in enumerate(sub_items[:4]):
            cid = f"{nid}_c{c_idx}"
            clbl = (
                sub.get("label") or sub.get("title") or sub.get("name") or sub.get("text")
                if isinstance(sub, dict)
                else str(sub)
            )
            if clbl:
                nodes.append({"id": cid, "label": str(clbl), "level": lvl + 1})
                expanded_edges.append({"from": nid, "to": cid, "label": "include"})

    if len(nodes) < 2:
        root_lbl = str(nodes[0]["label"]) if nodes else title
        nodes = [
            {"id": "n1", "label": root_lbl, "level": 0},
            {"id": "n2", "label": "Contesto e Origini", "level": 1},
            {"id": "n3", "label": "Caratteristiche Chiave", "level": 1},
            {"id": "n4", "label": "Fasi / Protagonisti", "level": 2},
            {"id": "n5", "label": "Impatto ed Eredità", "level": 2},
        ]
        raw_edges = [
            {"from": "n1", "to": "n2", "label": "nasce da"},
            {"from": "n1", "to": "n3", "label": "si caratterizza"},
            {"from": "n2", "to": "n4", "label": "evolve in"},
            {"from": "n3", "to": "n5", "label": "genera"},
        ]

    levels: dict[int, list[dict[str, Any]]] = {}
    label_to_id: dict[str, str] = {}
    for nd in nodes[:18]:
        lvl = int(nd.get("level", 0))
        levels.setdefault(lvl, []).append(nd)
        label_to_id[str(nd["id"]).casefold()] = str(nd["id"])
        label_to_id[str(nd["label"]).strip().casefold()] = str(nd["id"])

    coords: dict[str, tuple[float, float]] = {}
    sorted_lvls = sorted(levels)
    y_step = (h - 140) / max(1, len(sorted_lvls))
    for r_idx, lvl in enumerate(sorted_lvls):
        row = levels[lvl]
        x_step = (w - 120) / (len(row) + 1)
        cy = 105 + r_idx * y_step
        for c_idx, nd in enumerate(row):
            cx = 60 + (c_idx + 1) * x_step
            coords[str(nd["id"])] = (cx, cy)

    normalized_edges: list[tuple[str, str, str]] = []
    for edge in [*raw_edges[:24], *expanded_edges]:
        if not isinstance(edge, dict):
            continue
        raw_src = str(edge.get("from") or edge.get("source") or edge.get("src") or edge.get("start") or "").strip()
        raw_dst = str(edge.get("to") or edge.get("target") or edge.get("dst") or edge.get("end") or "").strip()
        src = raw_src if raw_src in coords else label_to_id.get(raw_src.casefold(), "")
        dst = raw_dst if raw_dst in coords else label_to_id.get(raw_dst.casefold(), "")
        if src in coords and dst in coords and src != dst:
            lbl = str(edge.get("label") or edge.get("relation") or edge.get("text") or "").strip()
            normalized_edges.append((src, dst, lbl))

    if not normalized_edges and len(nodes) >= 2:
        root_id = str(nodes[0]["id"])
        for other in nodes[1:8]:
            normalized_edges.append((root_id, str(other["id"]), "collega"))

    out = [_svg_open(w, h, pal, f"Mappa Concettuale · {title}")]
    for src, dst, lbl in normalized_edges[:28]:
        x1, y1 = coords[src]
        x2, y2 = coords[dst]
        out.append(
            f'<line x1="{x1:.1f}" y1="{y1 + 24:.1f}" x2="{x2:.1f}" y2="{y2 - 26:.1f}" '
            f'stroke="{pal["accent"]}" stroke-width="2" marker-end="url(#arrowHead)"/>'
        )
        if lbl:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            out.append(
                f'<rect x="{mx - 52:.1f}" y="{my - 11:.1f}" width="104" height="22" rx="6" '
                f'fill="{pal["bg"]}" stroke="{pal["border"]}"/>'
                f'<text x="{mx:.1f}" y="{my + 4:.1f}" text-anchor="middle" fill="{pal["accent2"]}" '
                f'font-family="Segoe UI, sans-serif" font-size="11" font-weight="600">{_esc(_clip(lbl, 18))}</text>'
            )

    for r_idx, lvl in enumerate(sorted_lvls):
        col = _BRANCH_COLORS[r_idx % len(_BRANCH_COLORS)]
        for nd in levels[lvl]:
            nid = str(nd["id"])
            cx, cy = coords[nid]
            out.append(_node_box(cx - 90, cy - 24, 180, 48, str(nd.get("label", nid)), pal, stroke=col))
    out.append("</svg>")
    return "".join(out)


def _build_bullet_map(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    sections = data.get("sections") or data.get("items") or data.get("branches") or [
        {"title": "Punto chiave 1", "points": ["Definizione sintetica", "Esempio pratico"]},
        {"title": "Punto chiave 2", "points": ["Relazione causale", "Formula o regola"]},
    ]
    w = 1000
    card_h = 112
    h = max(460, 100 + len(sections[:10]) * (card_h + 14))
    out = [_svg_open(w, h, pal, f"Mappa a Punti · {title}")]
    y = 72
    for idx, sec in enumerate(sections[:10]):
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        if isinstance(sec, str):
            head, pts = sec, []
        else:
            head = sec.get("title") or sec.get("label") or f"Sezione {idx + 1}"
            pts = sec.get("points") or sec.get("children") or sec.get("items") or []
        out.append(
            f'<rect x="36" y="{y}" width="{w - 72}" height="{card_h}" rx="10" '
            f'fill="{pal["card"]}" stroke="{col}" stroke-width="1.8"/>'
            f'<circle cx="66" cy="{y + 28}" r="15" fill="{col}"/>'
            f'<text x="66" y="{y + 33}" text-anchor="middle" fill="#001018" '
            f'font-family="Segoe UI, sans-serif" font-size="13" font-weight="800">{idx + 1}</text>'
            f'<text x="94" y="{y + 33}" fill="{pal["text"]}" '
            f'font-family="Segoe UI, sans-serif" font-size="16" font-weight="700">{_esc(_clip(head, 62))}</text>'
        )
        for p_idx, pt in enumerate(pts[:3]):
            pt_text = pt.get("label") if isinstance(pt, dict) else pt
            out.append(
                f'<text x="94" y="{y + 58 + p_idx * 19}" fill="{pal["muted"]}" '
                f'font-family="Segoe UI, sans-serif" font-size="13">• {_esc(_clip(pt_text, 85))}</text>'
            )
        y += card_h + 14
    out.append("</svg>")
    return "".join(out)


def _build_geo_map(map_type: str, title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1120, 720
    regions = data.get("regions") or data.get("areas") or [
        {"name": "Nord / Settore A", "value": 85, "capital": "Centro Nord", "feature": "Catena Alpina"},
        {"name": "Centro / Settore B", "value": 62, "capital": "Capitale", "feature": "Altopiano & Fiume"},
        {"name": "Sud / Settore C", "value": 44, "capital": "Porto Sud", "feature": "Costa & Pianura"},
        {"name": "Est / Settore D", "value": 71, "capital": "Polo Est", "feature": "Bacino Lacustre"},
    ]
    subtitle = {
        "physical_map": "Carta Fisica · Rilievi, Idrografia & Fasce Altimetriche",
        "political_map": "Carta Politica · Stati/Regioni, Confini & Capitali",
        "thematic_map": f"Carta Tematica · {_clip(data.get('metric', 'Intensità fenomeno'), 40)}",
    }[map_type]
    out = [_svg_open(w, h, pal, f"{subtitle} — {title}")]

    # Stylized cartographic canvas frame + coordinate grid
    gx, gy, gw, gh = 36, 68, 760, 590
    sea_fill = "#072133" if pal["bg"].startswith("#0") else "#dbeafe"
    out.append(
        f'<rect x="{gx}" y="{gy}" width="{gw}" height="{gh}" rx="10" fill="{sea_fill}" stroke="{pal["border"]}" stroke-width="2"/>'
    )
    for step in range(1, 5):
        lx = gx + gw * step / 5
        ly = gy + gh * step / 5
        out.append(
            f'<line x1="{lx:.1f}" y1="{gy}" x2="{lx:.1f}" y2="{gy + gh}" stroke="{pal["border"]}" stroke-opacity="0.35" stroke-dasharray="4 4"/>'
            f'<line x1="{gx}" y1="{ly:.1f}" x2="{gx + gw}" y2="{ly:.1f}" stroke="{pal["border"]}" stroke-opacity="0.35" stroke-dasharray="4 4"/>'
        )

    # Render region tiles inside cartographic frame using organic polygons
    cols = 2 if len(regions) <= 4 else 3
    rows = max(1, (len(regions[:9]) + cols - 1) // cols)
    cell_w = (gw - 60) / cols
    cell_h = (gh - 60) / rows
    thematic_scale = ["#0ea5e9", "#22c55e", "#eab308", "#f97316", "#ef4444"]
    physical_scale = ["#166534", "#65a30d", "#ca8a04", "#9a3412", "#e2e8f0"]

    for idx, reg in enumerate(regions[:9]):
        item = reg if isinstance(reg, dict) else {"name": str(reg), "value": 50 + idx * 10}
        r_idx, c_idx = divmod(idx, cols)
        rx = gx + 30 + c_idx * cell_w + 10
        ry = gy + 30 + r_idx * cell_h + 10
        rw, rh = cell_w - 20, cell_h - 20
        val = item.get("value", 50)
        try:
            num = float(val)
        except (TypeError, ValueError):
            num = 50.0
        bucket = max(0, min(4, int(num // 21)))
        if map_type == "political_map":
            fill = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
            opacity = "0.32"
            stroke = fill
        elif map_type == "physical_map":
            fill = physical_scale[bucket]
            opacity = "0.42"
            stroke = "#a3e635"
        else:
            fill = thematic_scale[bucket]
            opacity = "0.45"
            stroke = fill

        pts = (
            f"{rx + 14:.1f},{ry:.1f} {rx + rw - 10:.1f},{ry + 12:.1f} "
            f"{rx + rw:.1f},{ry + rh * 0.6:.1f} {rx + rw - 18:.1f},{ry + rh:.1f} "
            f"{rx + 16:.1f},{ry + rh - 10:.1f} {rx:.1f},{ry + rh * 0.45:.1f}"
        )
        out.append(
            f'<polygon points="{pts}" fill="{fill}" fill-opacity="{opacity}" stroke="{stroke}" stroke-width="2.5"/>'
        )
        cx, cy = rx + rw / 2, ry + rh / 2
        if map_type == "physical_map":
            out.append(
                f'<polygon points="{cx - 20:.1f},{cy + 14:.1f} {cx:.1f},{cy - 18:.1f} {cx + 20:.1f},{cy + 14:.1f}" '
                f'fill="#94a3b8" fill-opacity="0.7" stroke="#f8fafc" stroke-width="1.2"/>'
            )
        elif map_type == "political_map":
            out.append(
                f'<circle cx="{cx:.1f}" cy="{cy - 14:.1f}" r="5" fill="#ffcc00" stroke="#000" stroke-width="1"/>'
            )
        out.append(
            f'<text x="{cx:.1f}" y="{cy + 4:.1f}" text-anchor="middle" fill="{pal["text"]}" '
            f'font-family="Segoe UI, sans-serif" font-size="14" font-weight="700">{_esc(_clip(item.get("name", f"Area {idx + 1}"), 24))}</text>'
        )
        detail = (
            item.get("capital") if map_type == "political_map"
            else item.get("feature") if map_type == "physical_map"
            else f"{val}"
        )
        if detail is not None:
            out.append(
                f'<text x="{cx:.1f}" y="{cy + 24:.1f}" text-anchor="middle" fill="{pal["muted"]}" '
                f'font-family="Segoe UI, sans-serif" font-size="12">{_esc(_clip(detail, 28))}</text>'
            )

    # Legend box on right
    lx, ly = 816, 68
    out.append(
        f'<rect x="{lx}" y="{ly}" width="268" height="320" rx="10" fill="{pal["card"]}" stroke="{pal["border"]}" stroke-width="1.8"/>'
        f'<text x="{lx + 18}" y="{ly + 32}" fill="{pal["accent"]}" font-family="Segoe UI, sans-serif" font-size="15" font-weight="700">LEGENDA</text>'
    )
    legend_rows = (
        [("0 - 200 m", physical_scale[0], "Pianura"), ("200 - 800 m", physical_scale[1], "Collina"),
         ("800 - 1500 m", physical_scale[2], "Bassa montagna"), ("1500+ m", physical_scale[3], "Alta montagna"),
         ("Mare / Fiumi", sea_fill, "Idrografia")]
        if map_type == "physical_map"
        else [("Confini", pal["accent"], "Confini amministrativi"), ("Capitale", "#ffcc00", "Centro principale")]
        if map_type == "political_map"
        else [(f"Livello {i + 1}", c, f"Fascia {(i + 1) * 20}%") for i, c in enumerate(thematic_scale)]
    )
    for idx, (label, swatch, desc) in enumerate(legend_rows):
        row_y = ly + 56 + idx * 42
        out.append(
            f'<rect x="{lx + 18}" y="{row_y}" width="22" height="18" rx="4" fill="{swatch}" stroke="{pal["border"]}"/>'
            f'<text x="{lx + 50}" y="{row_y + 13}" fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="12" font-weight="700">{_esc(label)}</text>'
            f'<text x="{lx + 50}" y="{row_y + 28}" fill="{pal["muted"]}" font-family="Segoe UI, sans-serif" font-size="11">{_esc(_clip(desc, 30))}</text>'
        )
    out.append(
        f'<text x="{lx + 18}" y="{ly + 292}" fill="{pal["muted"]}" font-family="Segoe UI, sans-serif" font-size="11">'
        f'Nota: scala schematica per studio · GEV 3D opzionale</text></svg>'
    )
    return "".join(out)


def _build_timeline(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1140, 560
    events = data.get("events") or data.get("items") or data.get("timeline") or data.get("phases") or [
        {"date": "Fase 1", "label": "Origine", "detail": "Contesto iniziale"},
        {"date": "Fase 2", "label": "Sviluppo", "detail": "Svolta principale"},
        {"date": "Fase 3", "label": "Risultato", "detail": "Impatto storico"},
    ]
    out = [_svg_open(w, h, pal, f"Linea del Tempo · {title}")]
    axis_y = h / 2 + 10
    out.append(
        f'<line x1="60" y1="{axis_y}" x2="{w - 60}" y2="{axis_y}" stroke="{pal["accent"]}" stroke-width="4"/>'
    )
    count = min(len(events), 8)
    step = (w - 180) / max(1, count - 1) if count > 1 else 0
    for idx, ev in enumerate(events[:8]):
        item = ev if isinstance(ev, dict) else {"date": f"T{idx + 1}", "label": str(ev), "detail": ""}
        ev_date = item.get("date") or item.get("period") or item.get("year") or ""
        ev_label = item.get("label") or item.get("title") or item.get("name") or item.get("event") or ""
        ev_detail = item.get("detail") or item.get("description") or item.get("summary") or ""
        cx = 90 + idx * step if count > 1 else w / 2
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        above = idx % 2 == 0
        box_y = axis_y - 135 if above else axis_y + 45
        line_y2 = box_y + 90 if above else box_y
        out.append(
            f'<line x1="{cx:.1f}" y1="{axis_y}" x2="{cx:.1f}" y2="{line_y2}" stroke="{col}" stroke-width="2"/>'
            f'<circle cx="{cx:.1f}" cy="{axis_y}" r="8" fill="{col}" stroke="#fff" stroke-width="1.5"/>'
        )
        out.append(
            _node_box(
                cx - 92,
                box_y,
                184,
                90,
                f"{ev_date}: {ev_label}" if ev_date else str(ev_label),
                pal,
                stroke=col,
                sublabel=str(ev_detail),
            )
        )
    out.append("</svg>")
    return "".join(out)


def _build_ishikawa(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1120, 640
    effect = data.get("effect") or title
    categories = data.get("categories") or data.get("causes") or [
        {"name": "Persone", "items": ["Formazione", "Comunicazione"]},
        {"name": "Metodi", "items": ["Processo", "Controllo"]},
        {"name": "Strumenti", "items": ["Software", "Hardware"]},
        {"name": "Ambiente", "items": ["Contesto", "Vincoli"]},
    ]
    out = [_svg_open(w, h, pal, f"Diagramma Causa-Effetto (Ishikawa) · {title}")]
    spine_y = h / 2 + 12
    out.append(
        f'<line x1="70" y1="{spine_y}" x2="870" y2="{spine_y}" stroke="{pal["accent"]}" stroke-width="4" marker-end="url(#arrowHead)"/>'
    )
    out.append(_node_box(880, spine_y - 40, 210, 80, str(effect), pal, stroke=pal["accent2"]))
    for idx, cat in enumerate(categories[:6]):
        c_dict = cat if isinstance(cat, dict) else {"name": str(cat), "items": []}
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        top = idx % 2 == 0
        anchor_x = 180 + (idx // 2) * 240
        end_x = anchor_x - 80
        end_y = spine_y - 190 if top else spine_y + 190
        out.append(f'<line x1="{end_x}" y1="{end_y}" x2="{anchor_x}" y2="{spine_y}" stroke="{col}" stroke-width="3"/>')
        out.append(_node_box(end_x - 75, end_y - (40 if top else 0), 150, 38, str(c_dict.get("name", "")), pal, stroke=col))
        for s_idx, sub in enumerate((c_dict.get("items") or [])[:3]):
            sy = (spine_y - 45 - s_idx * 42) if top else (spine_y + 45 + s_idx * 42)
            sx = anchor_x - abs(sy - spine_y) * (80 / 190)
            out.append(
                f'<line x1="{sx - 125:.1f}" y1="{sy:.1f}" x2="{sx:.1f}" y2="{sy:.1f}" stroke="{col}" stroke-width="1.5"/>'
                f'<text x="{sx - 122:.1f}" y="{sy - 5:.1f}" fill="{pal["muted"]}" font-family="Segoe UI, sans-serif" font-size="12">{_esc(_clip(sub, 20))}</text>'
            )
    out.append("</svg>")
    return "".join(out)


def _build_comparison_matrix(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1100, 620
    columns = data.get("columns") or ["Criterio", "Opzione A", "Opzione B"]
    rows = data.get("rows") or [
        ["Vantaggi", "Rapidità", "Controllo"],
        ["Limiti", "Costo", "Complessità"],
        ["Uso tipico", "Prototipi", "Produzione"],
    ]
    cols = max(2, len(columns[:6]))
    col_w = (w - 80) / cols
    row_h = max(56, min(92, int((h - 140) / max(1, len(rows[:8]) + 1))))
    h = max(400, 120 + row_h * (len(rows[:8]) + 1))
    out = [_svg_open(w, h, pal, f"Matrice Comparativa · {title}")]
    y0 = 76
    for c_idx, col_name in enumerate(columns[:6]):
        col = _BRANCH_COLORS[c_idx % len(_BRANCH_COLORS)]
        out.append(_node_box(40 + c_idx * col_w, y0, col_w - 6, row_h - 6, str(col_name), pal, stroke=col))
    for r_idx, row in enumerate(rows[:8]):
        ry = y0 + (r_idx + 1) * row_h
        for c_idx in range(cols):
            val = row[c_idx] if c_idx < len(row) else ""
            out.append(_node_box(40 + c_idx * col_w, ry, col_w - 6, row_h - 6, str(val), pal, stroke=pal["border"]))
    out.append("</svg>")
    return "".join(out)


def _build_flowchart(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    steps = data.get("steps") or data.get("nodes") or data.get("stages") or data.get("items") or [
        {"label": "Inizio", "kind": "start"},
        {"label": "Analisi dati", "kind": "process"},
        {"label": "Condizione verificata?", "kind": "decision", "yes": "Procedi", "no": "Rivedi"},
        {"label": "Risultato finale", "kind": "end"},
    ]
    w = 1040
    h = max(520, 120 + len(steps[:8]) * 105)
    cx = w / 2
    out = [_svg_open(w, h, pal, f"Diagramma di Flusso · {title}")]
    y = 82
    for idx, step in enumerate(steps[:8]):
        st = step if isinstance(step, dict) else {"label": str(step), "kind": "process"}
        kind = str(st.get("kind", "process")).casefold()
        label = str(
            st.get("label") or st.get("title") or st.get("name") or st.get("text") or f"Step {idx + 1}"
        )
        if kind == "decision":
            pts = f"{cx},{y} {cx + 140},{y + 34} {cx},{y + 68} {cx - 140},{y + 34}"
            out.append(
                f'<polygon points="{pts}" fill="{pal["card"]}" stroke="{pal["accent2"]}" stroke-width="2"/>'
                f'<text x="{cx}" y="{y + 39}" text-anchor="middle" fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="13" font-weight="700">{_esc(_clip(label, 28))}</text>'
            )
            if st.get("yes"):
                out.append(_node_box(cx + 180, y + 14, 150, 40, f"Sì: {st['yes']}", pal, stroke="#00ff88"))
                out.append(f'<line x1="{cx + 140}" y1="{y + 34}" x2="{cx + 180}" y2="{y + 34}" stroke="#00ff88" stroke-width="2" marker-end="url(#arrowHead)"/>')
            if st.get("no"):
                out.append(_node_box(cx - 330, y + 14, 150, 40, f"No: {st['no']}", pal, stroke="#ff3355"))
                out.append(f'<line x1="{cx - 140}" y1="{y + 34}" x2="{cx - 180}" y2="{y + 34}" stroke="#ff3355" stroke-width="2" marker-end="url(#arrowHead)"/>')
        else:
            rx = 26 if kind in {"start", "end"} else 8
            col = "#00ff88" if kind == "start" else "#ffcc00" if kind == "end" else pal["accent"]
            out.append(_node_box(cx - 135, y + 8, 270, 52, label, pal, stroke=col, rx=rx))
        if idx < len(steps[:8]) - 1:
            out.append(f'<line x1="{cx}" y1="{y + 68}" x2="{cx}" y2="{y + 92}" stroke="{pal["accent"]}" stroke-width="2" marker-end="url(#arrowHead)"/>')
        y += 100
    out.append("</svg>")
    return "".join(out)


def _build_cornell(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1080, 720
    cues = data.get("cues") or data.get("keywords") or ["Concetto 1", "Domanda chiave", "Formula / Regola"]
    notes = data.get("notes") or data.get("points") or ["Spiegazione principale", "Esempio applicato", "Collegamenti"]
    summary = data.get("summary") or "Sintesi finale dei concetti principali in 2-3 frasi."
    out = [_svg_open(w, h, pal, f"Note Cornell · {title}")]
    out.append(
        f'<rect x="36" y="70" width="290" height="470" rx="8" fill="{pal["card"]}" stroke="{pal["accent2"]}" stroke-width="2"/>'
        f'<text x="52" y="98" fill="{pal["accent2"]}" font-family="Segoe UI, sans-serif" font-size="14" font-weight="700">PAROLE CHIAVE / DOMANDE</text>'
        f'<rect x="342" y="70" width="702" height="470" rx="8" fill="{pal["card"]}" stroke="{pal["accent"]}" stroke-width="2"/>'
        f'<text x="360" y="98" fill="{pal["accent"]}" font-family="Segoe UI, sans-serif" font-size="14" font-weight="700">APPUNTI PRINCIPALI</text>'
        f'<rect x="36" y="556" width="1008" height="128" rx="8" fill="{pal["card"]}" stroke="#00ff88" stroke-width="2"/>'
        f'<text x="52" y="584" fill="#00ff88" font-family="Segoe UI, sans-serif" font-size="14" font-weight="700">RIASSUNTO</text>'
    )
    for idx, cue in enumerate(cues[:10]):
        out.append(f'<text x="52" y="{132 + idx * 36}" fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="13">▸ {_esc(_clip(cue, 32))}</text>')
    for idx, note in enumerate(notes[:10]):
        out.append(f'<text x="360" y="{132 + idx * 36}" fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="14">• {_esc(_clip(note, 78))}</text>')
    out.append(f'<text x="52" y="618" fill="{pal["text"]}" font-family="Segoe UI, sans-serif" font-size="14">{_esc(_clip(summary, 120))}</text></svg>')
    return "".join(out)


def _build_venn(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1040, 620
    sets = data.get("sets") or [
        {"label": "Insieme A", "items": ["Proprietà A1", "Proprietà A2"]},
        {"label": "Insieme B", "items": ["Proprietà B1", "Proprietà B2"]},
    ]
    overlap = data.get("overlap") or data.get("intersection") or ["Elemento comune"]
    out = [_svg_open(w, h, pal, f"Diagramma di Venn · {title}")]
    centers = [(375, 320), (665, 320)] if len(sets) <= 2 else [(390, 260), (650, 260), (520, 420)]
    for idx, (cx, cy) in enumerate(centers[: len(sets)]):
        s_dict = sets[idx] if isinstance(sets[idx], dict) else {"label": str(sets[idx]), "items": []}
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        out.append(
            f'<circle cx="{cx}" cy="{cy}" r="185" fill="{col}" fill-opacity="0.16" stroke="{col}" stroke-width="2.5"/>'
            f'<text x="{cx}" y="{cy - 140}" text-anchor="middle" fill="{col}" font-family="Segoe UI, sans-serif" font-size="16" font-weight="800">{_esc(_clip(s_dict.get("label", ""), 26))}</text>'
        )
        offset_x = -55 if idx == 0 else 55 if idx == 1 else 0
        for i_idx, item in enumerate((s_dict.get("items") or [])[:4]):
            out.append(
                f'<text x="{cx + offset_x}" y="{cy - 40 + i_idx * 26}" text-anchor="middle" fill="{pal["text"]}" '
                f'font-family="Segoe UI, sans-serif" font-size="13">• {_esc(_clip(item, 22))}</text>'
            )
    for idx, ov in enumerate(overlap[:4]):
        out.append(
            f'<text x="520" y="{295 + idx * 24}" text-anchor="middle" fill="#ffffff" '
            f'font-family="Segoe UI, sans-serif" font-size="13" font-weight="700">{_esc(_clip(ov, 22))}</text>'
        )
    out.append("</svg>")
    return "".join(out)


def _build_tree_pyramid(title: str, data: dict[str, Any], pal: dict[str, str]) -> str:
    w, h = 1080, 660
    levels = data.get("levels") or [
        {"label": "Sintesi / Principio", "items": [title]},
        {"label": "Pilastri", "items": ["Concetto 1", "Concetto 2"]},
        {"label": "Evidenze & Dettagli", "items": ["Prova A", "Prova B", "Prova C"]},
    ]
    out = [_svg_open(w, h, pal, f"Mappa ad Albero / Piramide · {title}")]
    count = min(len(levels), 6)
    y_step = (h - 130) / max(1, count)
    for idx, lvl in enumerate(levels[:6]):
        col = _BRANCH_COLORS[idx % len(_BRANCH_COLORS)]
        if isinstance(lvl, dict):
            items = lvl.get("items") or [lvl.get("label", f"Livello {idx + 1}")]
        else:
            items = [str(lvl)]
        ry = 86 + idx * y_step
        span_w = min(w - 80, 320 + idx * 140)
        start_x = (w - span_w) / 2
        card_w = span_w / max(1, len(items[:5]))
        for c_idx, text in enumerate(items[:5]):
            out.append(_node_box(start_x + c_idx * card_w + 6, ry, card_w - 12, y_step - 24, str(text), pal, stroke=col))
    out.append("</svg>")
    return "".join(out)


def _wrap_html(title: str, map_type: str, svg: str, pal: dict[str, str]) -> str:
    label = MAP_TYPES[map_type]["label"]
    return (
        "<!DOCTYPE html><html lang='it'><head><meta charset='utf-8'>"
        f"<title>{_esc(title)} · {_esc(label)}</title>"
        f"<style>body{{margin:0;background:{pal['bg']};color:{pal['text']};"
        "font-family:'Segoe UI',sans-serif;display:flex;justify-content:center;align-items:center;min-height:100vh;padding:16px}"
        "svg{max-width:100%;height:auto}</style>"
        f"</head><body>{svg}</body></html>"
    )


def generate_study_map(
    map_type: str,
    title: str,
    data: dict[str, Any] | None = None,
    *,
    theme: str = "dark",
) -> dict[str, str]:
    """Generate a deterministic SVG and standalone HTML document for one of the 13 map types."""
    kind = str(map_type or "").strip().casefold()
    if kind not in MAP_TYPES:
        raise ValueError(f"Unsupported map_type {map_type!r}; choose one of {', '.join(sorted(MAP_TYPES))}.")
    clean_title = str(title or "").strip()
    if not clean_title:
        raise ValueError("title must not be empty.")
    payload = dict(data or {})
    pal = _palette(theme)

    if kind == "mind_map":
        svg = _build_mind_map(clean_title, payload, pal)
    elif kind == "concept_map":
        svg = _build_concept_map(clean_title, payload, pal)
    elif kind == "bullet_map":
        svg = _build_bullet_map(clean_title, payload, pal)
    elif kind in {"thematic_map", "physical_map", "political_map"}:
        svg = _build_geo_map(kind, clean_title, payload, pal)
    elif kind == "timeline":
        svg = _build_timeline(clean_title, payload, pal)
    elif kind == "ishikawa":
        svg = _build_ishikawa(clean_title, payload, pal)
    elif kind == "comparison_matrix":
        svg = _build_comparison_matrix(clean_title, payload, pal)
    elif kind == "flowchart":
        svg = _build_flowchart(clean_title, payload, pal)
    elif kind == "cornell_notes":
        svg = _build_cornell(clean_title, payload, pal)
    elif kind == "venn":
        svg = _build_venn(clean_title, payload, pal)
    else:
        svg = _build_tree_pyramid(clean_title, payload, pal)

    return {
        "map_type": kind,
        "label": MAP_TYPES[kind]["label"],
        "title": clean_title,
        "svg": svg,
        "html": _wrap_html(clean_title, kind, svg, pal),
    }


def save_study_map_export(
    title: str,
    svg: str,
    html_doc: str,
    *,
    fmt: str = "svg",
    output_dir: Path | None = None,
) -> Path:
    """Save generated study map export safely under Documents/Jarvis/Maps or output_dir."""
    ext = str(fmt or "svg").strip().casefold()
    if ext not in {"svg", "html"}:
        raise ValueError("Export format must be 'svg' or 'html'.")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(title or "mappa").strip()).strip("_")[:60] or "mappa"
    target_dir = Path(output_dir).expanduser().resolve() if output_dir else default_maps_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{slug}.{ext}"
    path.write_text(svg if ext == "svg" else html_doc, encoding="utf-8")
    return path
