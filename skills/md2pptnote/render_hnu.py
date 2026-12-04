"""Render a paper's argument, figures and tables inside the HNU template, in points."""
import math
import re
import unicodedata
from pathlib import Path

from PIL import Image
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt

from render2pptx import ACCENT, GRAY, _grid_span, _panel_is_landscape, _resolve_fig_path, body_paragraphs
from hnu_template import add_runs, plain_text


RED = "A6232B"
INK = "242424"
BLUE = "1D4999"
MUTED = "505A64"
PALE = "EAF1F6"


def _rgb(value):
    return RGBColor.from_string(value)


def _lines(text, width, size):
    """Allow for wrapped Latin words as well as full-width CJK characters."""
    count = 0
    for paragraph in plain_text(text).split("\n"):
        used = 0
        count += 1
        for token in re.findall(r"[a-zA-Z0-9._/%-]+|.", paragraph):
            advance = sum(1 if unicodedata.east_asian_width(c) in "WF" else 0.6 for c in token) * size
            if used and used + advance > width:
                used = 0
                count += 1
            used += advance
            while used > width:
                used -= width
                count += 1
    return count


def _para(text, size=15, color=INK, bold=False, gap=4):
    return [(text, size, color, bold)], gap


def _metrics(para, width):
    runs, gap = para
    size = max(r[1] for r in runs)
    line_height = size * 1.27
    text = "".join(r[0] for r in runs)
    # Impress may wrap mixed Latin/CJK runs before the estimated last glyph.
    return _lines(text, (width - 3) * 0.92, size) * line_height + 2, gap, line_height


def _text(slide, x, y, w, h, para, align=PP_ALIGN.LEFT):
    box = slide.shapes.add_textbox(Pt(x), Pt(y), Pt(w), Pt(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.alignment = align
    p.space_before = p.space_after = Pt(0)
    p.line_spacing = Pt(_metrics(para, w)[2])
    for value, size, color, bold in para[0]:
        add_runs(p, value, size, color, bold)
    return box


def _body_items(slide_data, size, fig_dir):
    groups = []
    for field in ("subtitle", "claim"):
        value = slide_data.get(field)
        if value and value != slide_data["title"]:
            groups.append([_para(value, size, RED if field == "claim" else MUTED, field == "claim", 7)])
    for el in slide_data["body"]:
        if el["type"] == "formula":
            path = _resolve_fig_path(fig_dir, el["path"])
            if not Path(path).is_file():
                raise ValueError(f"{slide_data['slide_id']} 缺少公式图片 {el['path']}")
            groups.append([(path, el["width_in"] * 72, el["height_in"] * 72)])
            continue
        items = []
        for para in body_paragraphs([el], size):
            segments = para if isinstance(para, list) else [para]
            runs = []
            for value, opts in segments:
                color = opts["color"]
                runs.append((value, max(13, opts["size"]),
                             RED if color == ACCENT else MUTED if color == GRAY else INK,
                             opts.get("bold", False)))
            items.append((runs, segments[-1][1]["space_after"] + 1))
        if items:
            groups.append(items)
    return groups


def _height(item, width):
    if len(item) == 3:  # formula picture, measured at its planned size
        return min(1, width / item[1]) * item[2] + 6
    height, gap, _ = _metrics(item, width)
    return height + gap


def _card(slide, rect, items, fill=PALE):
    x, y, w, max_h = rect
    width = w - 24
    used = sum(_height(item, width) for item in items)
    height = used + 20
    if height > max_h + 0.1:
        raise ValueError("文字超过卡片高度")
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Pt(x), Pt(y), Pt(w), Pt(height))
    bg.name = "HNU:card"
    bg.fill.solid()
    bg.fill.fore_color.rgb = _rgb(fill)
    bg.line.fill.background()
    y += 10
    for item in items:
        h = _height(item, width)
        if len(item) == 3:
            path, original_w, _ = item
            _picture(slide, path, x + 12, y, min(original_w, width), h - 6)
        else:
            _text(slide, x + 12, y, width, h - item[1], item)
        y += h


def _fit_body(slide, data, fig_dir, regions):
    """Fit across the permitted rectangles before lowering type size or requesting a split."""
    for size in (17, 16, 15, 14):
        remaining = _body_items(data, size, fig_dir)
        groups = []
        for rect in regions:
            width, budget = rect[2] - 24, rect[3] - 20
            group = []
            while remaining:
                needed = sum(_height(item, width) for item in remaining[0])
                if needed > budget:
                    break
                budget -= needed
                group.extend(remaining.pop(0))
            if group:
                groups.append((rect, group))
        if not remaining:
            for rect, group in groups:
                _card(slide, rect, group)
            return
    raise ValueError(f"{data['slide_id']} 湖大正文区域放不下全部论证内容，请精简或在 contract 和 plan 中拆页")


def _picture(slide, path, x, y, w, h):
    try:
        with Image.open(path) as image:
            iw, ih = image.size
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法打开图片 {path}") from exc
    scale = min(w / iw, h / ih)
    pw, ph = iw * scale, ih * scale
    return slide.shapes.add_picture(str(path), Pt(x + (w - pw) / 2), Pt(y + (h - ph) / 2),
                                    Pt(pw), Pt(ph))


def _figure(slide, data, fig_dir, rect):
    x, y, w, h = rect
    fig = data["figure"]
    captions = []
    for field, color in (("caption", INK), ("subcaptions", MUTED), ("interpretation", RED), ("source", MUTED)):
        if fig.get(field) and not (field == "interpretation" and fig.get("external")):
            value = ("解读：" if field == "interpretation" else "") + fig[field]
            captions.append(_para(value, 14 if field == "caption" else 13, color, field == "caption", 3))
    caption_h = sum(_height(item, w) for item in captions)
    panels = fig.get("panels") or [{"path": fig["path"]}]
    columns, _ = _grid_span(len(panels))
    if len(data["body"]) > 2:
        columns = 1 if len(panels) <= 2 else 2
    elif len(panels) == 3 and all(_panel_is_landscape(fig_dir, panel) for panel in panels):
        columns = 3
    rows = math.ceil(len(panels) / columns)
    cw = (w - 10 * (columns - 1)) / columns
    ch = (h - caption_h - 8 - 8 * (rows - 1)) / rows
    label_h = 21 if fig.get("panels") else 0
    if ch - label_h < 40:
        raise ValueError(f"{data['slide_id']} 图注或面板超出湖大图片区，请拆页")
    picture_bottom = y
    for i, panel in enumerate(panels):
        col, row = i % columns, i // columns
        row_count = min(columns, len(panels) - row * columns)
        px = x + (columns - row_count) * (cw + 10) / 2 + col * (cw + 10)
        py = y + row * (ch + 8)
        if label_h:
            label = panel.get("label") or f"({chr(97 + i)})"
            _text(slide, px, py, cw, label_h, _para(label, 13, BLUE, True))
        pic = _picture(slide, _resolve_fig_path(fig_dir, panel["path"]), px, py + label_h, cw, ch - label_h)
        picture_bottom = max(picture_bottom, (pic.top + pic.height) / 12700)
    cy = picture_bottom + 8
    for item in captions:
        height = _height(item, w)
        _text(slide, x, cy, w, height - item[1], item)
        cy += height


def _table(slide, data, rect):
    x, y, w, h = rect
    table = data["table"]
    rows = [table["headers"], *table["rows"]]
    weights = table.get("col_widths") or [1] * len(rows[0])
    widths = [w * weight / sum(weights) for weight in weights]
    if min(widths) < 18:
        raise ValueError(f"{data['slide_id']} 表格列宽不足以显示文字，请调整 table.col_widths")
    note = _para(table["note"], 14, RED, True) if table.get("note") else None
    note_h = _height(note, w) + 6 if note else 0
    for size in (15, 14, 13):
        heights = [max(25, max(_lines(str(val), width - 5, size) for val, width in zip(row, widths))
                       * size * 1.3 + 6) for row in rows]
        if sum(heights) + note_h <= h:
            break
    else:
        raise ValueError(f"{data['slide_id']} 湖大表格区域不足，请调整列宽或拆页")
    shape = slide.shapes.add_table(len(rows), len(widths), Pt(x), Pt(y), Pt(w), Pt(sum(heights)))
    tbl = shape.table
    for col, width in zip(tbl.columns, widths):
        col.width = Pt(width)
    for i, row in enumerate(rows):
        tbl.rows[i].height = Pt(heights[i])
        for j, val in enumerate(row):
            cell = tbl.cell(i, j)
            cell.fill.solid()
            cell.fill.fore_color.rgb = _rgb("F8EAEB" if i == 0 else ("FDFBFA" if i % 2 else "FFFFFF"))
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = cell.margin_right = cell.margin_top = cell.margin_bottom = 0
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.CENTER
            p.space_before = p.space_after = Pt(0)
            add_runs(p, str(val), size, "8B1D23" if i == 0 else INK, i == 0)
    if note:
        _text(slide, x, y + sum(heights) + 6, w, note_h - 6, note)
    return y + sum(heights) + note_h


def _toc(slide, data):
    rows = data["body"]
    if len(rows) > 8 or any(el["type"] != "point" for el in rows):
        raise ValueError(f"{data['slide_id']} 目录需要 1–8 条 point")
    active = data.get("active_section")
    if active is not None and (type(active) is not int or not 1 <= active <= len(rows)):
        raise ValueError(f"{data['slide_id']} active_section 须为目录内从 1 开始的序号")
    gap = min(72, 385 / len(rows))
    y = 95 + (385 - len(rows) * gap) / 2
    for number, el in enumerate(rows, 1):
        parts = [_para(el["lead"], 19, RED if number == active else BLUE, True)]
        parts.extend(_para(el[k], 14, MUTED) for k in ("detail", "so_what") if el.get(k))
        heights = [_height(item, 613) for item in parts]
        if sum(heights) > gap + 0.1:
            raise ValueError(f"{data['slide_id']} 目录文字过长，请缩短章节或副注")
        cy = y + (gap - sum(heights)) / 2
        for item, height in zip(parts, heights):
            _text(slide, 300, cy, 613, height - item[1], item)
            cy += height
        y += gap


def render_content(slide, data, fig_dir):
    layout = data["layout"]
    if layout == "toc":
        _toc(slide, data)
    elif data.get("table") and data.get("figure"):
        _table(slide, data, (38.1, 95, 440, 250))
        _figure(slide, data, fig_dir, (495, 95, 423, 250))
        _fit_body(slide, data, fig_dir, [(296, 355, 622, 145)])
    elif data.get("table"):
        # A wide table uses the full area above the seal. Its reading notes sit below.
        body_rect = (296, 355, 622, 145)
        body_height = sum(_height(item, body_rect[2] - 24)
                          for group in _body_items(data, 14, fig_dir) for item in group)
        if body_height + 20 <= body_rect[3] and len(data["table"]["rows"]) <= 7:
            try:
                table_bottom = _table(slide, data, (38.1, 95, 880, 250))
            except ValueError:
                pass  # Table wraps past the upper zone; use the taller right column.
            else:
                body_y = min(355, table_bottom + 18)
                _fit_body(slide, data, fig_dir, [(296, body_y, 622, 500 - body_y)])
                return
        _fit_body(slide, data, fig_dir, [(38.1, 95, 325, 250)])
        _table(slide, data, (381.1, 95, 536.9, 402))
    elif data.get("figure"):
        body_w = 395 if layout in ("point_figure", "question_answer") else 325
        right = 38.1 + body_w + 18
        _fit_body(slide, data, fig_dir, [(38.1, 95, body_w, 250)])
        region = (right, 95, 918 - right, 402)
        _figure(slide, data, fig_dir, region)
    else:
        _fit_body(slide, data, fig_dir, [(38.1, 95, 405, 250), (461, 95, 457, 402)])
