"""Build editable HNU slide furniture from the user's reference PowerPoint."""

import os
import re
import unicodedata
from copy import deepcopy
from io import BytesIO
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Pt


# Only these visual elements of the supplied 960 × 540 pt template enter the deck.
# The logo and seal have intentional image crops in the template itself.
_FRAMES = {
    "background": (MSO_SHAPE_TYPE.PICTURE, (0, 0, 960, 540)),
    "band": (MSO_SHAPE_TYPE.AUTO_SHAPE, (143.55, 361.75, 816.45, 178.25)),
    "divider": (MSO_SHAPE_TYPE.LINE, (215.75, 449.6, 52.55, 0)),
    "logo": (MSO_SHAPE_TYPE.PICTURE, (758.05, 8.75, 160.2, 50.95)),
    "seal": (MSO_SHAPE_TYPE.PICTURE, (11.55, 356.05, 271.75, 183.95)),
    "rule": (MSO_SHAPE_TYPE.LINE, (-0.75, 71.5, 961.55, 0)),
}


def _find_shape(slides, role):
    shape_type, frame = _FRAMES[role]
    for slide in slides:
        for shape in slide.shapes:
            if shape.shape_type != shape_type:
                continue
            box = (shape.left, shape.top, shape.width, shape.height)
            if all(abs(value.pt - expected) <= 2 for value, expected in zip(box, frame)):
                return shape
    raise ValueError(f"湖大模板缺少标准构件 {role}，请提供 HNU Skill 的 hnu_base_template.pptx")


def _add_art(slide, role, source):
    x, y, w, h = (source.left, source.top, source.width, source.height)
    if role in ("background", "logo", "seal"):
        shape = slide.shapes.add_picture(BytesIO(source.image.blob), x, y, w, h)
        shape.crop_left, shape.crop_right = source.crop_left, source.crop_right
        shape.crop_top, shape.crop_bottom = source.crop_top, source.crop_bottom
    elif role == "band":
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
        # Copy the original native solid fill including its alpha, without sample text.
        fill = source._element.spPr.find("a:solidFill", namespaces=source._element.nsmap)
        if fill is None:
            raise ValueError("湖大模板的红色底框缺少实色填充")
        shape.fill.solid()
        current = shape._element.spPr.solidFill
        current.getparent().replace(current, deepcopy(fill))
        shape.line.fill.background()
    else:
        if role == "rule":
            # Its source line extends slightly beyond both page edges.
            x, w = Pt(0), Pt(960)
        shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y, x + w, y + h)
        shape.line.width = source.line.width
        shape.line.color.rgb = RGBColor.from_string("FFFFFF" if role == "divider" else "A6232B")
    shape.name = f"HNU:{role}"


_INLINE = re.compile(r"(\*\*|__|`|(?<![\w*])\*)(?=\S)(.+?)(?<=\S)\1")


def plain_text(value):
    return _INLINE.sub(r"\2", str(value))


def add_runs(paragraph, value, size, color, bold=False):
    """Translate inline Markdown into editable runs; leave scientific operators intact."""
    def write(text, strong, italic=False):
        if not text:
            return
        run = paragraph.add_run()
        run.text = text
        run.font.name = "Microsoft YaHei"
        run.font.size = Pt(size)
        run.font.bold = strong
        run.font.italic = italic
        run.font.color.rgb = RGBColor.from_string(color)
        east_asian = OxmlElement("a:ea")
        east_asian.set("typeface", "Microsoft YaHei")
        run._r.get_or_add_rPr().append(east_asian)

    start = 0
    for match in _INLINE.finditer(str(value)):
        write(value[start:match.start()], bold)
        marker, text = match.groups()
        write(text, bold or marker in ("**", "__"), marker == "*")
        start = match.end()
    write(value[start:], bold)


def _text(slide, name, value, frame, size, color, bold=False, align=PP_ALIGN.LEFT):
    shape = slide.shapes.add_textbox(*(Pt(v) for v in frame))
    shape.name = f"HNU:{name}"
    tf = shape.text_frame
    tf.margin_top = tf.margin_bottom = tf.margin_left = tf.margin_right = Pt(0)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.word_wrap = False
    p = tf.paragraphs[0]
    p.alignment = align
    add_runs(p, value, size, color, bold)


def _text_width(text, size):
    # A conservative em count for the one-line headers. Latin and CJK are mixed
    # frequently in scientific titles. Wide Latin letters need more than half an em.
    widths = {"W": 1.0, "M": 0.95, "w": 0.85, "m": 0.95, " ": 0.32}
    return sum(1.0 if unicodedata.east_asian_width(ch) in "WF" else
               widths.get(ch, 0.67 if ch.isupper() else 0.58) for ch in plain_text(text)) * size


def _extra_notes(s, short_title=None):
    """Keep cover or closing-page metadata which sits outside the template's red band."""
    page = [s.get("speaker_note", "")]
    if short_title and s["title"] != short_title:
        page.append(s["title"])
    page.extend(s.get(key) for key in ("section", "subtitle", "claim", "footer"))
    for item in s.get("body", []):
        for key in ("lead", "detail", "so_what", "question", "answer", "takeaway",
                    "term", "explain", "claim", "evidence", "data", "axes", "legend", "shows"):
            value = item.get(key)
            if value:
                page.extend(value if isinstance(value, list) else [value])
    return "\n".join(dict.fromkeys(t for t in page if t))


class HnuTemplate:
    """One empty presentation plus the artwork used for planned HNU pages."""

    def __init__(self, template_path=None):
        if template_path is None:
            codex_root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
            template_path = (codex_root / "skills" / "academic-native-ppt-design-HNU-style"
                             / "templates" / "hnu_base_template.pptx")
        path = Path(template_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"找不到湖大模板 {path}。请安装湖大风格 Skill 或指定 --hnu-template")
        source = Presentation(path)
        if abs(source.slide_width.pt - 960) > 1 or abs(source.slide_height.pt - 540) > 1:
            raise ValueError("湖大模板画布应为 960 × 540 pt")
        if not len(source.slides):
            raise ValueError("湖大模板缺少封面")
        self.cover = {role: _find_shape([source.slides[0]], role)
                      for role in ("background", "band", "divider", "logo")}
        self.content = {role: _find_shape(source.slides, role) for role in ("rule", "seal")}
        self.closing = next((slide for slide in source.slides if any(
            shape.has_text_frame and "汇报完毕" in shape.text for shape in slide.shapes)), None)
        self.prs = Presentation()
        self.prs.core_properties.identifier = "md2pptnote:hnu"
        self.prs.slide_width, self.prs.slide_height = source.slide_width, source.slide_height

    def add_page(self, s, meta, index):
        """Append exactly one slide. index is its one-based position in the plan."""
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        layout = s["layout"]
        note = s["speaker_note"]
        if layout == "cover":
            short = meta.get("cover_title", s["title"])
            if not isinstance(short, str) or not plain_text(short).strip() or len(plain_text(short)) > 17 or "\n" in short or "\r" in short:
                raise ValueError(f"{s['slide_id']} 湖大封面需要单行且不超过17字的 meta.cover_title")
            for role, source in self.cover.items():
                _add_art(slide, role, source)
            _text(slide, "title", short, (215.75, 361.75, 715, 87.85),
                  40 if len(short) >= 15 else 42, "FFFFFF", True)
            byline = "　".join(str(meta[key]) for key in ("speaker", "date") if meta.get(key))
            if byline:
                if "\n" in byline or "\r" in byline or _text_width(byline, 24) > 680:
                    raise ValueError(f"{s['slide_id']} 湖大封面的汇报人与日期需精简为单行")
                _text(slide, "byline", byline, (215.75, 449.6, 685, 90.4), 24, "FFFFFF", True)
            note = _extra_notes(s, short)
        elif layout == "closing":
            if self.closing is None:
                raise ValueError(f"{s['slide_id']} 湖大模板缺少结束页")
            for role in ("background", "band", "logo"):
                _add_art(slide, role, _find_shape([self.closing], role))
            title = s["title"]
            if "\n" in title or _text_width(title, 40) > 730:
                raise ValueError(f"{s['slide_id']} 湖大结束页标题需精简为单行")
            _text(slide, "title", title, (187.3, 406.9, 744.7, 87.8), 40, "FFFFFF", True)
            note = _extra_notes(s)
        else:
            _add_art(slide, "logo", self.cover["logo"])
            for role, source in self.content.items():
                _add_art(slide, role, source)
            title = " ".join(s["title"].splitlines())
            if _text_width(title, 26) > 710:
                raise ValueError(f"{s['slide_id']} 湖大正文标题超过单行宽度，请精简 title")
            _text(slide, "title", title, (38.1, 9, 710, 42), 26, "A6232B", True)
            if s.get("section"):
                _text(slide, "section", s["section"], (38.1, 51, 710, 17), 13, "666666")
            _text(slide, "page", f"{index:02d}", (894, 513.75, 36, 19.5), 14,
                  "666666", align=PP_ALIGN.RIGHT)
        slide.notes_slide.notes_text_frame.text = note
        return slide
