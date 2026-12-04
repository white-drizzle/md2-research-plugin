"""End-to-end HNU tests use an original miniature template, independent of an installation."""
import json
import os
import sys
import tempfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE, MSO_SHAPE_TYPE
from pptx.util import Pt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from render2pptx import main as render
from verify_pptx import inspect


def _png(size, color, text=""):
    image = Image.new("RGB", size, color)
    if text:
        ImageDraw.Draw(image).text((4, 4), text, fill="black")
    stream = BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


def _template(path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(960), Pt(540)
    unused = _png((19, 27), "orange")
    logo = _png((32, 10), "teal")
    for role in ("cover", "content", "closing"):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        slide.shapes.add_picture(BytesIO(logo), Pt(758), Pt(9), Pt(160), Pt(51))
        if role == "content":
            seal = _png((55, 37), "silver")
            slide.shapes.add_picture(BytesIO(seal), Pt(12), Pt(356), Pt(272), Pt(184))
            slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Pt(0), Pt(71.5),
                                       Pt(960), Pt(71.5)).line.width = Pt(5)
            slide.shapes.add_picture(BytesIO(unused), Pt(100), Pt(120), Pt(60), Pt(70))
        else:
            bg = _png((96, 54), "lightblue" if role == "cover" else "beige")
            slide.shapes.add_picture(BytesIO(bg), 0, 0, Pt(960), Pt(540))
            band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Pt(143.55), Pt(361.75),
                                          Pt(816.45), Pt(178.25))
            band.fill.solid()
            band.fill.fore_color.rgb = RGBColor.from_string("9D1D22")
            if role == "cover":
                slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Pt(215.75), Pt(449.6),
                                           Pt(268.3), Pt(449.6)).line.width = Pt(3)
        box = slide.shapes.add_textbox(Pt(120), Pt(120), Pt(200), Pt(44))
        box.text = "旧课题未使用的汇报人" + (" 汇报完毕" if role == "closing" else "")
    prs.save(path)
    return unused


def _plan():
    base = json.loads((Path(__file__).parent / "fixtures" / "sample_plan.json").read_text(encoding="utf-8"))
    for index, slide in enumerate(base["slides"], 4):
        old_id, new_id = slide["slide_id"], f"s{index:02d}"
        slide["slide_id"] = new_id
        if "figure" in slide:
            fig = slide["figure"]
            fig["bound_to"] = fig["bound_to"].replace(old_id, new_id, 1)
    qa = base["slides"][2]
    qa["body"].append({"type": "formula", "path": "formula.png", "width_in": 2.4, "height_in": 0.6})
    multi = base["slides"][-1]
    multi["figure"]["subcaptions"] = "(a) 对照条件 (b) 第一组 (c) 第二组"
    multi["body"].append({"type": "figread", "legend": "蓝线代表对照", "shows": "两组均高于对照"})

    full = "一项讨论工程参数与测量误差的研究报告"
    cover = {"slide_id": "s01", "layout": "cover", "title": full, "subtitle": "Measurement study",
             "body": [{"type": "note", "term": "汇报用途", "explain": "文献精读"}], "speaker_note": "介绍论文。"}
    info = {"slide_id": "s02", "layout": "point_figure", "title": "论文信息",
            "body": [{"type": "point", "lead": full, "detail": "Measurement study"}],
            "figure": {"path": "placeholder.png", "caption": "期刊封面", "source": "Source: 期刊封面",
                       "external": True}, "speaker_note": "文献出处。"}
    toc = {"slide_id": "s03", "layout": "toc", "title": "汇报提纲",
           "body": [{"type": "point", "lead": "01 · 误差", "detail": "真实测量条件"}],
           "speaker_note": "介绍章节。"}
    closing = {"slide_id": "s10", "layout": "closing", "title": "交流讨论",
               "body": [], "speaker_note": "欢迎讨论。"}
    return {"meta": {"style": "hnu", "cover_title": "测量误差研究"},
            "slides": [cover, info, toc, *base["slides"], closing]}


def _visible(slide):
    return "\n".join(sh.text for sh in slide.shapes if sh.has_text_frame)


def test_hnu_keeps_two_panel_directions_and_inline_emphasis():
    from render_hnu import render_content
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        for name, color in (("upper", "salmon"), ("lower", "skyblue")):
            (root / f"{name}.png").write_bytes(_png((240, 80), color))
        s = _plan()["slides"][-2]
        s["body"] = [{"type": "point", "lead": "上图为 *in vivo*，下图为对照", "fig_ref": "6"}]
        s["figure"]["panels"] = [{"path": "upper.png"}, {"path": "lower.png"}]
        prs = Presentation()
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        render_content(slide, s, root)
        upper, lower = [sh for sh in slide.shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert upper.left == lower.left and upper.top + upper.height < lower.top
        assert "*in vivo*" not in _visible(slide)
        assert any(r.text == "in vivo" and r.font.italic for sh in slide.shapes if sh.has_text_frame
                   for p in sh.text_frame.paragraphs for r in p.runs)


def test_hnu_narrow_table_column_reports_the_page():
    from render_hnu import render_content
    s = next(s for s in _plan()["slides"] if s["layout"] == "full_table")
    s["table"]["col_widths"] = [1, 500, 500]
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    try:
        render_content(slide, s, Path("."))
    except ValueError as exc:
        assert s["slide_id"] in str(exc) and "col_widths" in str(exc)
    else:
        raise AssertionError("expected a column width error")


def test_hnu_plan_renders_evidence_and_template_roles():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        template = root / "reference.pptx"
        old_figure = _template(template)
        figures = root / "assets" / "figures"
        figures.mkdir(parents=True)
        wide = _png((240, 80), "skyblue", "signal")
        formula = _png((160, 40), "white", "y = 2x")
        (figures / "placeholder.png").write_bytes(wide)
        (figures / "formula.png").write_bytes(formula)
        plan = _plan()
        panel_art = [wide, _png((60, 120), "pink"), _png((100, 100), "lightgreen")]
        for i, panel in enumerate(plan["slides"][8]["figure"]["panels"]):
            panel["path"] = f"panel-{i}.png"
            (figures / panel["path"]).write_bytes(panel_art[i])
        plan_path, output = root / "plan.json", root / "hnu.pptx"
        plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
        with patch.dict(os.environ, {"CODEX_HOME": str(root / "no-installed-skills")}):
            render(str(plan_path), str(output), hnu_template=str(template))

        prs = Presentation(output)
        report = inspect(output)
        assert report["ok"] and report["slides"] == len(plan["slides"]), report
        for slide, data in zip(prs.slides, plan["slides"]):
            assert data["speaker_note"] in slide.notes_slide.notes_text_frame.text
            assert "旧课题" not in _visible(slide)
            assert data["title"] in _visible(slide) or data["layout"] == "cover"
        assert "测量误差研究" in _visible(prs.slides[0])
        assert "汇报人" not in _visible(prs.slides[0]) and "2026年9月" not in _visible(prs.slides[0])
        assert plan["slides"][0]["title"] in _visible(prs.slides[1])
        assert "Source: 期刊封面" in _visible(prs.slides[1])
        assert "真实测量条件" in _visible(prs.slides[2])
        assert "如图 2b 所示" in _visible(prs.slides[3]) and "Source: Fig. 2b" in _visible(prs.slides[3])
        formula_pics = [sh for sh in prs.slides[5].shapes if sh.shape_type == MSO_SHAPE_TYPE.PICTURE]
        assert any(sh.image.blob == formula for sh in formula_pics)
        tables = [sh.table for sh in prs.slides[6].shapes if sh.has_table]
        assert len(tables) == 1 and tables[0].cell(1, 1).text == "20–22°C/s"
        panels = [sh for sh in prs.slides[8].shapes
                  if sh.shape_type == MSO_SHAPE_TYPE.PICTURE and sh.image.blob in panel_art]
        assert [sh.image.blob for sh in panels] == panel_art
        assert all(abs(sh.width / sh.height - ratio) < 0.001 for sh, ratio in zip(panels, (3, 0.5, 1)))
        assert all(sh.crop_left == sh.crop_right == sh.crop_top == sh.crop_bottom == 0 for sh in panels)
        for value in ("(a)", "(b)", "(c)", "蓝线代表对照", "两组均高于对照",
                      "如图 6 所示", "Source: Fig. 6, [P9]", plan["slides"][8]["figure"]["subcaptions"]):
            assert value in _visible(prs.slides[8]), value
        with ZipFile(output) as package:
            assert old_figure not in [package.read(name) for name in package.namelist() if name.startswith("ppt/media/")]


def test_default_is_independent_and_hnu_reports_actionable_errors():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        plan = _plan()
        plan["slides"] = plan["slides"][:1]
        plan_path, output = root / "plan.json", root / "out.pptx"

        def run(mode, template=None):
            plan["meta"]["style"] = mode
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            render(str(plan_path), str(output), hnu_template=template)

        with patch.dict(os.environ, {"CODEX_HOME": str(root / "empty-skills")}):
            run("default")
            assert "HNU:background" not in [sh.name for sh in Presentation(output).slides[0].shapes]
            try:
                run("hnu")
            except FileNotFoundError as exc:
                assert "--hnu-template" in str(exc)
            else:
                raise AssertionError("missing template should identify the location option")
            template = root / "reference.pptx"
            _template(template)
            del plan["meta"]["cover_title"]
            try:
                run("hnu", str(template))
            except ValueError as exc:
                assert "s01" in str(exc) and "cover_title" in str(exc)
            else:
                raise AssertionError("a long HNU cover title needs an explicit short title")
