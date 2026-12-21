#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""md_to_docx.py — 把跨年龙追踪 md 底稿转换为同名 Word（保留标题/表格/列表排版）。

用法：python3 tools/md_to_docx.py <input.md> <output.docx>
行内 **加粗** 会转为 bold run；表格、引用、列表分别处理。中文字体 Helvetica Neue。
"""
import sys, re
from docx import Document
from docx.shared import Pt, RGBColor
from docx.oxml.ns import qn

FONT = "Helvetica Neue"


def set_font(run, size, bold=False, color=None):
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor(*color)


def add_inline(paragraph, text, size, base_bold=False, color=None):
    """按 ** 拆分行内加粗。"""
    parts = re.split(r"\*\*(.+?)\*\*", text)
    for i, seg in enumerate(parts):
        if seg == "":
            continue
        bold = base_bold or (i % 2 == 1)
        set_font(paragraph.add_run(seg), size, bold=bold, color=color)


def is_table_sep(cells):
    return all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in cells if c.strip())


def main(src, out):
    lines = open(src, encoding="utf-8").read().split("\n")
    doc = Document()
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i].rstrip()
        # 表格块
        if line.lstrip().startswith("|") and line.rstrip().endswith("|"):
            block = []
            while i < n and lines[i].lstrip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            rows = []
            for b in block:
                cells = [c.strip() for c in b.strip("|").split("|")]
                if is_table_sep(cells):
                    continue
                rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                t = doc.add_table(rows=len(rows), cols=width)
                t.style = "Table Grid"
                for ri, r in enumerate(rows):
                    for ci in range(width):
                        cell = t.cell(ri, ci)
                        cell.paragraphs[0].clear()
                        txt = r[ci] if ci < len(r) else ""
                        add_inline(cell.paragraphs[0], txt, 9, base_bold=(ri == 0))
            doc.add_paragraph()
            continue
        # 标题
        m = re.match(r"(#{1,6})\s+(.*)", line)
        if m:
            level = len(m.group(1))
            size = {1: 18, 2: 15, 3: 13, 4: 12}.get(level, 11)
            p = doc.add_paragraph()
            add_inline(p, m.group(2), size, base_bold=True)
            i += 1
            continue
        # 引用
        if line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(12)
            add_inline(p, line.lstrip("> ").strip(), 9.5, color=(120, 120, 120))
            i += 1
            continue
        # 列表
        if re.match(r"[-*]\s+", line):
            p = doc.add_paragraph(style="List Bullet")
            add_inline(p, re.sub(r"^[-*]\s+", "", line), 10.5)
            i += 1
            continue
        # 普通段落 / 空行
        if line.strip():
            p = doc.add_paragraph()
            add_inline(p, line, 10.5)
        else:
            pass
        i += 1
    doc.save(out)
    print("saved", out)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
