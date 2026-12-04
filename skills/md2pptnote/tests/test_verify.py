# -*- coding: utf-8 -*-
"""verify_pptx.py 测试。"""
import sys, tempfile, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import verify_pptx as v

def _make_deck(tmpdir: str, n_slides: int, n_pics: int, notes: bool) -> str:
    """用 python-pptx 造一个已知结构的 pptx。"""
    from pptx import Presentation
    prs = Presentation()
    prs.slide_width = 12192000
    prs.slide_height = 6858000
    for i in range(n_slides):
        s = prs.slides.add_slide(prs.slide_layouts[6])
        if notes:
            s.notes_slide.notes_text_frame.text = f"note {i}"
        if i < n_pics:
            from PIL import Image
            p = os.path.join(tmpdir, f"pic{i}.png")
            Image.new("RGB", (50, 50), "white").save(p)
            s.shapes.add_picture(p, 0, 0, width=914400, height=914400)
    out = os.path.join(tmpdir, "deck.pptx")
    prs.save(out)
    return out

def test_report_structure():
    with tempfile.TemporaryDirectory() as td:
        deck = _make_deck(td, 5, 2, True)
        rep = v.inspect(deck)
        assert rep["slides"] == 5
        assert rep["pictures"] == 2
        assert rep["notes"] == 5

def test_detect_missing_notes():
    with tempfile.TemporaryDirectory() as td:
        deck = _make_deck(td, 3, 0, False)
        rep = v.inspect(deck)
        assert rep["missing_notes"] == 3

def test_bounds_check():
    with tempfile.TemporaryDirectory() as td:
        from pptx import Presentation
        from pptx.util import Inches
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        s = prs.slides.add_slide(prs.slide_layouts[6])
        from pptx.enum.shapes import MSO_SHAPE
        # 越界形状
        s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(14), Inches(1), Inches(2), Inches(2))
        out = os.path.join(td, "oob.pptx")
        prs.save(out)
        rep = v.inspect(out)
        assert rep["out_of_bounds"] == 1

def test_overlap_detected():
    """两图片相交 > 30% 较小元素 → overlaps >= 1。"""
    with tempfile.TemporaryDirectory() as td:
        from pptx import Presentation
        from pptx.util import Inches
        from PIL import Image
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        s = prs.slides.add_slide(prs.slide_layouts[6])
        p = os.path.join(td, "p.png")
        Image.new("RGB", (50, 50), "white").save(p)
        s.shapes.add_picture(p, Inches(1), Inches(1), Inches(3), Inches(3))
        s.shapes.add_picture(p, Inches(2), Inches(1), Inches(3), Inches(3))  # 与上图重叠 2in 宽
        out = os.path.join(td, "ov.pptx")
        prs.save(out)
        rep = v.inspect(out)
        assert rep["overlaps"] >= 1
        assert rep["ok"] is False

def test_overlap_clean_layout():
    """正常布局（不相交）→ overlaps == 0。"""
    with tempfile.TemporaryDirectory() as td:
        from pptx import Presentation
        from pptx.util import Inches
        from PIL import Image
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        s = prs.slides.add_slide(prs.slide_layouts[6])
        s.notes_slide.notes_text_frame.text = "x"
        p = os.path.join(td, "p.png")
        Image.new("RGB", (50, 50), "white").save(p)
        s.shapes.add_picture(p, Inches(1), Inches(1), Inches(3), Inches(3))
        s.shapes.add_picture(p, Inches(5), Inches(1), Inches(3), Inches(3))
        out = os.path.join(td, "cl.pptx")
        prs.save(out)
        rep = v.inspect(out)
        assert rep["overlaps"] == 0
        assert rep["ok"] is True

def _hnu_geometry_report(td, objects, style="md2pptnote:hnu"):
    """Objects are added back to front as on real slides."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
    from pptx.util import Pt
    fixture = Path(__file__).parent / "fixtures" / "placeholder.png"
    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(960), Pt(540)
    prs.core_properties.identifier = style
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.notes_slide.notes_text_frame.text = "几何检查"
    for name, kind, rect in objects:
        x, y, w, h = (Pt(v) for v in rect)
        if kind == "picture":
            shape = slide.shapes.add_picture(str(fixture), x, y, w, h)
        elif kind == "card":
            shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x, y, w, h)
        elif kind == "line":
            shape = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x, y, x + w, y + h)
            shape.line.width = Pt(5)
        else:
            shape = slide.shapes.add_textbox(x, y, w, h)
            shape.text = name
        shape.name = name
    path = Path(td) / "geometry.pptx"
    prs.save(path)
    return v.inspect(path)


def test_hnu_cover_layers_and_card_containment():
    with tempfile.TemporaryDirectory() as td:
        cover = [
            ("HNU:background", "picture", (0, 0, 960, 540)),
            ("HNU:band", "card", (144, 362, 816, 178)),
            ("HNU:logo", "picture", (758, 9, 160, 51)),
            ("HNU:title", "text", (216, 362, 715, 88)),
            ("HNU:byline", "text", (216, 450, 685, 90)),
        ]
        assert _hnu_geometry_report(td, cover)["ok"]
        assert not _hnu_geometry_report(td, cover, style="")["ok"]
        content = [
            ("HNU:card", "card", (310, 110, 400, 140)),
            ("Evidence", "text", (320, 120, 360, 100)),
        ]
        assert _hnu_geometry_report(td, content)["ok"]
        assert not _hnu_geometry_report(td, list(reversed(content)))["ok"]


def test_hnu_rejects_seal_and_foreground_collisions():
    with tempfile.TemporaryDirectory() as td:
        for kind in ("picture", "card"):
            # The lower-left reserved area starts above the printed artwork.
            report = _hnu_geometry_report(td, [
                ("HNU:seal", "picture", (12, 356, 272, 184)),
                ("HNU:card" if kind == "card" else "Evidence", kind, (50, 330, 180, 20)),
            ])
            assert not report["ok"] and report["seal_intrusions"] == 1

        protected = [
            ("HNU:logo", "picture", (758, 9, 160, 51)),
            ("Evidence", "picture", (752, 57, 70, 13)),
        ]
        card_spill = [
            ("HNU:card", "card", (310, 100, 400, 140)),
            ("Caption", "text", (320, 228, 350, 13)),
        ]
        foreground = [
            ("Caption", "text", (300, 390, 320, 30)),
            ("Evidence", "picture", (400, 320, 350, 74)),
        ]
        rule = [
            ("HNU:rule", "line", (0, 71.5, 960, 0)),
            ("Evidence", "picture", (400, 72, 350, 74)),
        ]
        for objects in (protected, card_spill, foreground, rule):
            report = _hnu_geometry_report(td, objects)
            assert not report["ok"] and report["overlaps"] == 1, report


def test_hnu_foreground_outside_actual_canvas():
    with tempfile.TemporaryDirectory() as td:
        report = _hnu_geometry_report(td, [("Caption", "text", (900, 500, 61, 20))])
        assert not report["ok"] and report["out_of_bounds"] == 1

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS {name}")
    print("ALL TESTS PASSED")
