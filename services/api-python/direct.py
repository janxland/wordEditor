#!/usr/bin/env python3
"""wordEditor 直连构建层 —— CLI 与 MCP 共用的最小实现。

工作区（Workspace）约定：
  工作区 = 输入 Markdown 所在的目录。
  - MD 中的相对图片路径（images/、media/、charts/）以工作区为根解析；
  - 导出的 docx 默认回写到工作区（即与 MD 同目录）；
  - 除非显式指定 --output / output_path，不会向工作区外写任何文件。

不依赖 web/API，直接调用 pipeline/build.py（Pandoc + OOXML 后处理）。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]           # janxland/wordEditor
PIPELINE = Path(__file__).resolve().parent / "pipeline"
CACHE = ROOT / ".cache" / "wordeditor-direct"
CONFIG = ROOT / "config" / "templates.json"
IMAGE_DIRS = ("images", "media", "charts")           # 工作区内会被一起带走的标准资源目录

# 默认模板的**兜底值**。
# 真正的数据源是 config/templates.json 顶层的 "default_template"，正常路径都读它
# （见 list_templates() 与 build.py:88）。这里只是该文件缺失/字段缺失时的最后一道兜底，
# 所以必须与 default_template 保持一致 —— 改模板要改 config/templates.json，不要改这里。
# 同进程内的第二份定义一律 import 本常量（mcp_server.py 已如此），不要再抄字符串。
DEFAULT_TEMPLATE_ID = "hutb-guanke"


def list_templates() -> list[dict]:
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    out = []
    for t in cfg.get("templates", []):
        out.append({
            "id": t["id"],
            "name": t.get("name", t["id"]),
            "default": t["id"] == cfg.get("default_template"),
            "note": t.get("note", ""),
        })
    return out


def _valid_template(tid: str) -> str:
    ids = {t["id"] for t in list_templates()}
    if tid not in ids:
        raise SystemExit(f"未知模板 '{tid}'。可用: {', '.join(sorted(ids))}")
    return tid


def resolve_md(path: str | Path) -> Path:
    """入参可以是 md 文件或工作区目录；目录时优先取与目录同名的 md。"""
    p = Path(path).expanduser().resolve()
    if p.is_file() and p.suffix.lower() == ".md":
        return p
    if p.is_dir():
        named = p / f"{p.name}.md"
        if named.is_file():
            return named
        mds = [m for m in sorted(p.glob("*.md")) if m.name.lower() != "readme.md"]
        if len(mds) == 1:
            return mds[0]
        if mds:  # 多个时取同名优先，否则取最大的
            named = [m for m in mds if m.stem == p.name]
            if named:
                return named[0]
            raise SystemExit(
                "工作区内有多个 md，请直接指定文件：" + "、".join(m.name for m in mds))
        raise SystemExit(f"工作区 {p} 内没有 .md 文件")
    raise SystemExit(f"路径不存在或不是 md: {p}")


def build_to_workspace(
    md_path: str | Path,
    template_id: str = DEFAULT_TEMPLATE_ID,
    output_path: str | Path | None = None,
    keep_job: bool = False,
    extra_args: list[str] | None = None,
) -> Path:
    """把一份 MD（含工作区图片）按模板导出为 docx，默认回写工作区。

    extra_args 透传给 pipeline/build.py，用于 CLI/MCP 暴露高级能力
    （--password-env / --header-text / --footer-text / --author / --remark /
    --doc-title / --header-align / --footer-align / --no-postprocess …）。
    透传而非逐个映射：build.py 的参数表会长大，映射一份就得同步维护一份。
    传错参数由 build.py 自己报错退出，不在这里校验（避免两处参数表）。
    """
    md = resolve_md(md_path)
    template_id = _valid_template(template_id)
    workspace = md.parent                                    # 工作区 = MD 所在目录

    out = Path(output_path).expanduser().resolve() if output_path \
        else workspace / f"{md.stem}.docx"                   # 默认产物回写工作区
    out.parent.mkdir(parents=True, exist_ok=True)

    CACHE.mkdir(parents=True, exist_ok=True)
    job = CACHE / uuid.uuid4().hex
    job.mkdir()
    try:
        shutil.copy2(md, job / md.name)                      # 保持相对路径结构
        for sub in IMAGE_DIRS:
            src = workspace / sub
            if src.is_dir():
                shutil.copytree(src, job / sub)
        # {sectionpages} 页脚：三节手术在块注入后做（clone_core.make_page_number_sections）；
        # 先从 extra_args 摘除，避免 build.py 把页码写进所有 footer 部件
        sect_footer = None
        if "--footer-text" in (extra_args or []):
            i = extra_args.index("--footer-text")
            if i + 1 < len(extra_args) and "{sectionpages" in extra_args[i + 1]:
                sect_footer = extra_args[i + 1]
                del extra_args[i:i + 2]
        cmd = [
            sys.executable, str(PIPELINE / "build.py"),
            "-i", str(job / md.name),
            "-o", str(job / "output.docx"),
            "-t", template_id,
            *(extra_args or []),
        ]
        env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}
        proc = subprocess.run(
            cmd, cwd=str(ROOT), env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if proc.returncode != 0:
            raise SystemExit(
                f"构建失败 (exit {proc.returncode})\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
        produced = job / "output.docx"
        if not produced.is_file():
            raise SystemExit("构建未产出 docx")
        # 复刻模板：封面块注入开头、尾部评审表块注入末尾
        entry = next((t for t in json.loads(CONFIG.read_text(encoding="utf-8"))["templates"]
                      if t["id"] == template_id), {})
        if entry.get("cover_block") or entry.get("tail_block"):
            try:
                from clone_core import inject_cover, inject_tail
                if entry.get("cover_block"):
                    inject_cover(produced, (ROOT / entry["cover_block"]).parent)
                if entry.get("tail_block"):
                    inject_tail(produced, (ROOT / entry["tail_block"]).parent)
                if sect_footer:
                    from clone_core import make_page_number_sections
                    make_page_number_sections(produced, sect_footer)
            except ImportError:
                print("⚠ clone_core 不可用，跳过封面/评审表注入")
        shutil.copy2(produced, out)
    finally:
        if not keep_job:
            shutil.rmtree(job, ignore_errors=True)

    # 进度信息走 stderr：stdout 留给调用方消费（we clone 要输出 JSON）
    for line in (f"工作区: {workspace}", f"模板:   {template_id}",
                 f"输入:   {md}", f"产物:   {out}"):
        print(line, file=sys.stderr)
    return out


if __name__ == "__main__":
    build_to_workspace(*sys.argv[1:])
