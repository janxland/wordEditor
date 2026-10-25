#!/usr/bin/env python3
"""Write custom text and PAGE/NUMPAGES fields into DOCX headers and footers."""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


import argparse
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from ooxml_util import NS, W, XML, q  # noqa: E402


PART_RE = re.compile(r"^word/(header|footer)\d*\.xml$")
PLACEHOLDER_RE = re.compile(
    r"\{(page|pages|sectionpages)(?:-(\d+))?\}|(?<![A-Za-z])([NM])(?![A-Za-z])"
)

# 裸令牌 N / M 的默认前置页偏移：N 扣封面（n=1），M 扣封面+评分表（m=2）。
DEFAULT_PAGE_OFFSET = 1
DEFAULT_PAGES_OFFSET = 2






def _make_run_properties() -> ET.Element:
    rpr = ET.Element(q("rPr"))
    rfonts = ET.SubElement(rpr, q("rFonts"))
    rfonts.set(q("eastAsia"), "宋体")
    rfonts.set(q("ascii"), "宋体")
    rfonts.set(q("hAnsi"), "宋体")
    rfonts.set(q("hint"), "eastAsia")
    return rpr


def _append_text(parent: ET.Element, text: str) -> None:
    if not text:
        return
    run = ET.SubElement(parent, q("r"))
    run.append(_make_run_properties())
    t = ET.SubElement(run, q("t"))
    if text[:1].isspace() or text[-1:].isspace():
        t.set(f"{{{XML}}}space", "preserve")
    t.text = text


def _append_field(parent: ET.Element, instruction: str, cached: str = "1") -> None:
    """以 fldSimple 写域，缓存结果放内部 run。

    cached 是域的缓存结果：看文档的人不更新域（预览器/WPS 兼容模式）时显示的值，
    即"一键成品"要求缓存值本身就是正确值——公式域由 calibrate_field_cache 回填。
    不用 fldChar 复杂域：实测（2026-10-25）LibreOffice 无头导出**不计算**页眉页脚里的
    fldChar 复杂域、直接回显缓存，导致每页页码一样；fldSimple 的 PAGE 会被正常计算。
    """
    fld = ET.SubElement(parent, q("fldSimple"))
    fld.set(q("instr"), f" {instruction} ")
    run = ET.SubElement(fld, q("r"))
    run.append(_make_run_properties())
    t = ET.SubElement(run, q("t"))
    t.text = cached


def _field_instruction(kind: str, offset: str | None) -> str:
    """占位符 → 域指令。

    {page}/{pages} → 原始 PAGE/NUMPAGES；{page-K}/{pages-K} → 公式域 = PAGE - K /
    = NUMPAGES - K（K 由调用方直接给定，扣除封面/评分表/目录等前置页，不做自动检测）；
    裸 N / M → 公式域 = PAGE - n / = NUMPAGES - m，默认 n=1（扣封面）、m=2（扣
    封面+评分表），需改偏移时显式写 {page-K} / {pages-K}。
    """
    if kind == "page":
        return "PAGE" if offset is None else f"= PAGE - {offset}"
    if kind == "pages":
        return "NUMPAGES" if offset is None else f"= NUMPAGES - {offset}"
    if kind == "sectionpages":
        # 本节页数（热域，Word/WPS 原生计算）。"共 M 页扣前置页"的正解：
        # 分节后 M=SECTIONPAGES，避开 Word 把公式里的 NUMPAGES 当书签名
        # 而报「错误！未定义书签」的坑（fldSimple instr 是纯文本，装不下嵌套域）。
        return "SECTIONPAGES"
    if kind == "N":
        return f"= PAGE - {DEFAULT_PAGE_OFFSET}"
    return f"= NUMPAGES - {DEFAULT_PAGES_OFFSET}"


def _append_template(parent: ET.Element, text: str) -> None:
    cursor = 0
    for match in PLACEHOLDER_RE.finditer(text):
        _append_text(parent, text[cursor : match.start()])
        token = match.group(1) or match.group(3)
        _append_field(parent, _field_instruction(token, match.group(2)))
        cursor = match.end()
    _append_text(parent, text[cursor:])


def _set_alignment(ppr: ET.Element, horizontal: str, vertical: str) -> None:
    jc = ppr.find("w:jc", NS)
    if jc is None:
        jc = ET.SubElement(ppr, q("jc"))
    jc.set(q("val"), horizontal)
    text_alignment = ppr.find("w:textAlignment", NS)
    if text_alignment is None:
        text_alignment = ET.SubElement(ppr, q("textAlignment"))
    text_alignment.set(q("val"), vertical)


def _replace_part(xml_bytes: bytes, text: str, horizontal: str, vertical: str) -> bytes:
    root = ET.fromstring(xml_bytes)
    first_paragraph = root.find("w:p", NS)
    style_id = None
    if first_paragraph is not None:
        style = first_paragraph.find("w:pPr/w:pStyle", NS)
        if style is not None:
            style_id = style.get(q("val"))

    for child in list(root):
        root.remove(child)

    paragraph = ET.SubElement(root, q("p"))
    ppr = ET.SubElement(paragraph, q("pPr"))
    if style_id:
        style = ET.SubElement(ppr, q("pStyle"))
        style.set(q("val"), style_id)
    _set_alignment(ppr, horizontal, vertical)
    _append_template(paragraph, text)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def apply_header_footer(
    docx_path: Path,
    *,
    header_text: str | None = None,
    footer_text: str | None = None,
    header_align: str = "center",
    header_vertical_align: str = "center",
    footer_align: str = "center",
    footer_vertical_align: str = "center",
    auto_calibrate: bool = True,
) -> int:
    """Update existing header/footer parts; return the number of changed parts.

    auto_calibrate=True 且文案含 `= NUMPAGES - K` 公式域时，自动用 LibreOffice
    无头渲染实测总页数并回填缓存结果（soffice 不可用则跳过，不影响产物）。
    这是"一键成品"的关键：不依赖打开后更新域，预览器里 M 值即为正确值，
    也不在文档里写任何"请更新域"提示。
    """
    if header_text is None and footer_text is None:
        return 0

    valid_horizontal = {"left", "center", "right", "both", "distribute"}
    valid_vertical = {"top", "center", "baseline", "bottom", "auto"}
    if header_align not in valid_horizontal or footer_align not in valid_horizontal:
        raise ValueError("header/footer horizontal alignment must be left, center, or right")
    if header_vertical_align not in valid_vertical or footer_vertical_align not in valid_vertical:
        raise ValueError("header/footer vertical alignment must be top, center, or bottom")

    changed = 0
    temp_fd, temp_name = tempfile.mkstemp(suffix=".docx", dir=str(docx_path.parent))
    os.close(temp_fd)
    try:
        with zipfile.ZipFile(docx_path, "r") as source, zipfile.ZipFile(temp_name, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                match = PART_RE.match(item.filename)
                if match:
                    kind = match.group(1)
                    replacement = header_text if kind == "header" else footer_text
                    if replacement is not None:
                        data = _replace_part(
                            data,
                            replacement,
                            header_align if kind == "header" else footer_align,
                            header_vertical_align if kind == "header" else footer_vertical_align,
                        )
                        changed += 1
                target.writestr(item, data)
        shutil.copymode(docx_path, temp_name)
        os.replace(temp_name, docx_path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

    if (
        auto_calibrate
        and any(CALIBRATABLE_TOKEN_RE.search(t) for t in (header_text, footer_text) if t)
    ):
        pages = measure_docx_pages(docx_path)
        if pages:
            calibrate_field_cache(docx_path, pages)
    return changed


# ───────────────── 公式域缓存校准（一键成品：打开即正确，无需更新域） ─────────────────

# 触发校准的文案级令牌：裸 M / {pages} / {pages-K}（生成域后均基于 NUMPAGES，
# 缓存可校准）。注意不能只看 "= NUMPAGES" 字面量——"第N页 共M页" 写成裸令牌时
# 文案里没有等号，公式是生成域后才出现的。
CALIBRATABLE_TOKEN_RE = re.compile(r"\{pages(?:-\d+)?\}|(?<![A-Za-z])M(?![A-Za-z])")

# 域指令级：`= NUMPAGES - K`（组1=K）或纯 `NUMPAGES`（组1=None）→ 缓存回填 total-K / total
FORMULA_NUMPAGES_RE = re.compile(r"^(?:=\s*NUMPAGES\s*-\s*(\d+)|NUMPAGES)$")

SOFFICE_CANDIDATES = (
    shutil.which("soffice") or "",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/bin/soffice",
    "/usr/local/bin/soffice",
)


def _soffice_bin() -> str | None:
    for cand in SOFFICE_CANDIDATES:
        if cand and Path(cand).exists():
            return cand
    return None


def measure_docx_pages(docx_path: Path, timeout: int = 120) -> int | None:
    """LibreOffice 无头转 PDF 后数页数；soffice 不可用/失败返回 None（跳过校准）。

    连转两次取一致性：首次转换存在冷启动分页抖动（实测同一 docx 一次 28 页、
    稳定后 21 页）；两次不一致再转第三次取多数，仍不一致返回 None。"""
    soffice = _soffice_bin()
    if soffice is None:
        return None

    def _once() -> int | None:
        with tempfile.TemporaryDirectory() as td:
            try:
                subprocess.run(  # noqa: S603
                    [soffice, "--headless", "--convert-to", "pdf", "--outdir", td, str(docx_path)],
                    capture_output=True,
                    timeout=timeout,
                    check=True,
                )
            except (subprocess.SubprocessError, OSError):
                return None
            pdfs = list(Path(td).glob("*.pdf"))
            if not pdfs:
                return None
            raw = pdfs[0].read_bytes()
            # 数页对象 /Type /Page（不能取 max(/Count)：书签大纲的 Count 会混进来，
            # 实测同一 PDF 大纲 /Count=28 而真实页数=21）
            n_pages = len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", raw))
            if n_pages:
                return n_pages
            counts = [int(m) for m in re.findall(rb"/Count\s+(\d+)", raw)]
            return max(counts) if counts else None

    first = _once()
    second = _once()
    if first is None or second is None:
        return first or second
    if first == second:
        return first
    third = _once()
    votes = [first, second, third]
    for v in votes:
        if v is not None and votes.count(v) >= 2:
            return v
    return None


def calibrate_field_cache(docx_path: Path, total_pages: int) -> int:
    """把 header/footer 中 `= NUMPAGES - K` 公式域的缓存结果回填为 total_pages - K。

    Word/WPS 更新域后重算结果与缓存一致；不更新域的查看器（预览/兼容模式）
    也显示正确页数。返回回填的域个数。
    """
    changed = 0
    temp_fd, temp_name = tempfile.mkstemp(suffix=".docx", dir=str(docx_path.parent))
    os.close(temp_fd)
    try:
        with zipfile.ZipFile(docx_path, "r") as source, zipfile.ZipFile(temp_name, "w") as target:
            for item in source.infolist():
                data = source.read(item.filename)
                if PART_RE.match(item.filename):
                    root = ET.fromstring(data)
                    changed += _calibrate_part(root, total_pages)
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                target.writestr(item, data)
        shutil.copymode(docx_path, temp_name)
        os.replace(temp_name, docx_path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return changed


def _calibrate_part(root: ET.Element, total_pages: int) -> int:
    """单部件回填（fldSimple 结构）：instr 属性命中 NUMPAGES 类的域，把内部缓存
    w:t 改为 total-K / total。"""
    n = 0
    for fld in root.iter(q("fldSimple")):
        instr = (fld.get(q("instr")) or "").strip()
        m = FORMULA_NUMPAGES_RE.fullmatch(instr)
        if not m:
            continue
        offset = int(m.group(1)) if m.group(1) else 0
        for t in fld.iter(q("t")):
            t.text = str(max(0, total_pages - offset))
            n += 1
            break
    return n


def main() -> int:
    parser = argparse.ArgumentParser(description="写入 DOCX 页眉页脚文案与动态页码")
    parser.add_argument("docx", type=Path)
    parser.add_argument("--header-text")
    parser.add_argument("--footer-text")
    parser.add_argument("--header-align", default="center")
    parser.add_argument("--header-vertical-align", default="center")
    parser.add_argument("--footer-align", default="center")
    parser.add_argument("--footer-vertical-align", default="center")
    args = parser.parse_args()
    count = apply_header_footer(
        args.docx,
        header_text=args.header_text,
        footer_text=args.footer_text,
        header_align=args.header_align,
        header_vertical_align=args.header_vertical_align,
        footer_align=args.footer_align,
        footer_vertical_align=args.footer_vertical_align,
    )
    print(f"[apply_docx_header_footer] 完成，更新 {count} 个部件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
