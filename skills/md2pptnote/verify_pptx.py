#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""结构校验：python-pptx 重开 PPTX，检查 slide/图片/notes/越界/几何重叠。

用法: python verify_pptx.py final_presentation_cn.pptx
返回 JSON 结构报告。视觉检查由主模型读取实际渲染页图完成，本脚本只检查结构。

默认版按相交面积检查。湖大版根据对象层序区分底托与前景，并检查印章留白。
"""
import json, sys
from itertools import combinations
from pptx import Presentation
from pptx.util import Pt

W_EMU = 12192000   # 13.333 in
H_EMU = 6858000    # 7.5 in
OVERLAP_MIN_AREA = int(0.02 * 914400 * 914400)   # 0.02 in² 换算 EMU²
OVERLAP_RATIO = 0.30


def _bbox(sh):
    try:
        l, t, w, h = sh.left, sh.top, sh.width, sh.height
        if l is None or t is None or w is None or h is None:
            return None
        return (l, t, l + w, t + h)
    except Exception:
        return None


def _intersect_area(a, b):
    """两 bbox (l,t,r,b) 的相交面积（EMU²），不相交返回 0。"""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0
    return w * h


def _area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


_COVER_LAYERS = {"HNU:band", "HNU:divider", "HNU:logo", "HNU:title", "HNU:byline"}
_PAGE_FURNITURE = _COVER_LAYERS | {"HNU:background", "HNU:rule", "HNU:seal", "HNU:section", "HNU:page"}


def _hnu_overlay(behind, front, outer, inner):
    """Only the object underneath can be a container, and it must enclose its child."""
    if not (outer[0] <= inner[0] and outer[1] <= inner[1]
            and outer[2] >= inner[2] and outer[3] >= inner[3]):
        return False
    if behind == "HNU:background":
        return front in _COVER_LAYERS
    if behind == "HNU:band":
        return front in {"HNU:title", "HNU:byline", "HNU:divider"}
    return behind == "HNU:card" and front not in _PAGE_FURNITURE


def inspect(path: str) -> dict:
    prs = Presentation(path)
    hnu = prs.core_properties.identifier == "md2pptnote:hnu"
    width, height = (prs.slide_width, prs.slide_height) if hnu else (W_EMU, H_EMU)
    slides = len(prs.slides)
    pictures = 0
    notes_count = 0
    out_of_bounds = 0
    overlaps = 0
    seal_intrusions = 0
    hnu_issues = []
    for number, slide in enumerate(prs.slides, 1):
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            notes_count += 1
        shapes = list(slide.shapes)
        content_page = hnu and all(sh.name != "HNU:background" for sh in shapes)
        boxes = []
        for sh in shapes:
            try:
                if sh.shape_type == 13:  # PICTURE
                    pictures += 1
            except Exception:
                pass
            b = _bbox(sh)
            if b is None:
                continue
            l, t, r, bottom = b
            if l < 0 or t < 0 or r > width or bottom > height:
                out_of_bounds += 1
                if hnu:
                    hnu_issues.append(f"{number}: 越界 {sh.name}")
            if content_page and sh.name != "HNU:seal" and l < Pt(280.1) and bottom > Pt(345):
                seal_intrusions += 1
                hnu_issues.append(f"{number}: 侵入印章留白 {sh.name}")
            if hnu and sh.name == "HNU:rule" and t == bottom:
                # The connector has a zero-height transform but a visible stroke.
                half = (sh.line.width or 0) // 2
                b = (l, t - half, r, bottom + half)
            boxes.append((sh.name, b))
        for (behind, a), (front, b) in combinations(boxes, 2):
            inter = _intersect_area(a, b)
            if hnu:
                if inter and not _hnu_overlay(behind, front, a, b):
                    overlaps += 1
                    hnu_issues.append(f"{number}: 重叠 {behind} / {front}")
            elif inter > OVERLAP_MIN_AREA:
                smaller = min(_area(a), _area(b))
                if smaller and inter / smaller > OVERLAP_RATIO:
                    overlaps += 1
    report = {
        "slides": slides,
        "pictures": pictures,
        "notes": notes_count,
        "missing_notes": slides - notes_count,
        "out_of_bounds": out_of_bounds,
        "overlaps": overlaps,
        "ok": out_of_bounds == 0 and (slides - notes_count) == 0 and overlaps == 0 and seal_intrusions == 0
    }
    if hnu:
        report.update(seal_intrusions=seal_intrusions, geometry_issues=hnu_issues)
    return report


def main():
    if len(sys.argv) < 2:
        print("用法: python verify_pptx.py <file.pptx>")
        sys.exit(1)
    rep = inspect(sys.argv[1])
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    if not rep["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
