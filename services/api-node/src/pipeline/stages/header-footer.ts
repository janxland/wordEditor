/** 页眉页脚：对应 apply_docx_header_footer.py。 */
import { execFile } from 'node:child_process';
import { existsSync } from 'node:fs';
import { mkdtemp, readFile, readdir } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { promisify } from 'node:util';
import { parseXml, serializeEl } from '../ooxml/xml.js';
import { openDocxSession, type PartPatch } from '../ooxml/zip.js';
import {
  applyHeaderFooter,
  calibrateFieldCache,
  checkAlignments,
  CALIBRATABLE_TOKEN_RE,
  HEADER_FOOTER_PART_RE,
  type Alignments,
} from '../ooxml/header-footer.js';
import type { StageRun } from './context.js';

function alignments(horiz?: string, vert?: string): Alignments {
  return { horizontal: horiz ?? 'center', vertical: vert ?? 'center' };
}

export async function applyHeaderFooterStage(ctx: StageRun): Promise<void> {
  const { headerText, footerText } = ctx.options;
  if (headerText == null && footerText == null) return;

  ctx.log('[后处理] 写入页眉页脚 …');
  const header = alignments(ctx.options.headerAlign, ctx.options.headerVerticalAlign);
  const footer = alignments(ctx.options.footerAlign, ctx.options.footerVerticalAlign);
  checkAlignments(header, footer);

  const parts = await ctx.zip.listParts();
  const patches: Record<string, PartPatch> = {};
  let count = 0;
  for (const part of parts) {
    const kind = part.match(HEADER_FOOTER_PART_RE)?.[1];
    const text = kind === 'header' ? headerText : kind === 'footer' ? footerText : undefined;
    if (text == null) continue;
    const aligns = kind === 'header' ? header : footer;
    patches[part] = (source) => {
      if (!source) return null;
      const root = parseXml(source).documentElement;
      applyHeaderFooter(root, text, aligns);
      return serializeEl(root);
    };
    count += 1;
  }

  await ctx.zip.patch(patches);
  ctx.log(`[apply_docx_header_footer] 完成，更新 ${count} 个部件`);
}

// ───────── 公式域缓存自动校准（须在 zip.flush() 落盘之后执行） ─────────

const execFileAsync = promisify(execFile);

const SOFFICE_CANDIDATES = [
  '/Applications/LibreOffice.app/Contents/MacOS/soffice',
  '/usr/bin/soffice',
  '/usr/local/bin/soffice',
  'soffice',
];

function sofficeBin(): string | null {
  return SOFFICE_CANDIDATES.find((c) => (path.isAbsolute(c) ? existsSync(c) : true)) ?? null;
}

/** LibreOffice 无头转 PDF 后数页数；soffice 不可用/失败返回 null。等价 Python measure_docx_pages。
 *  连转两次取一致性（首次转换有冷启动分页抖动），不一致再转第三次取多数。 */
async function measureDocxPages(docxPath: string, timeoutMs = 120_000): Promise<number | null> {
  const bin = sofficeBin();
  if (bin == null) return null;

  const once = async (): Promise<number | null> => {
    const dir = await mkdtemp(path.join(tmpdir(), 'we-pages-'));
    try {
      await execFileAsync(
        bin,
        ['--headless', '--convert-to', 'pdf', '--outdir', dir, docxPath],
        { timeout: timeoutMs },
      );
      const pdf = (await readdir(dir)).find((f) => f.endsWith('.pdf'));
      if (!pdf) return null;
      const raw = await readFile(path.join(dir, pdf));
      // 数页对象 /Type /Page（不能取 max(/Count)：书签大纲的 Count 会混进来，
      // 实测同一 PDF 大纲 /Count=28 而真实页数=21）
      const nPages = [...raw.toString('latin1').matchAll(/\/Type\s*\/Page(?![a-zA-Z])/g)].length;
      if (nPages > 0) return nPages;
      const counts = [...raw.toString('latin1').matchAll(/\/Count\s+(\d+)/g)].map((m) => Number(m[1]));
      return counts.length ? Math.max(...counts) : null;
    } catch {
      return null;
    }
  };

  const first = await once();
  const second = await once();
  if (first == null || second == null) return first ?? second;
  if (first === second) return first;
  const votes = [first, second, await once()];
  for (const v of votes) {
    if (v != null && votes.filter((x) => x === v).length >= 2) return v;
  }
  return null;
}

/**
 * 一键成品收尾：文案含 NUMPAGES 类令牌（裸 M / {pages-K}）时，实测总页数并回填
 * 缓存结果，让"共 M 页"不更新域也正确（等价 Python apply_header_footer 的
 * auto_calibrate 分支）。必须在 runPostprocess 落盘之后调用——构建中途的 docx
 * 缺后处理内容，页数不准。返回实测页数；未触发/soffice 不可用返回 null。
 */
export async function autoCalibrateFooterCache(
  docxPath: string,
  texts: ReadonlyArray<string | undefined>,
  log?: (line: string) => void,
): Promise<number | null> {
  if (!texts.some((t) => t && CALIBRATABLE_TOKEN_RE.test(t))) return null;
  const pages = await measureDocxPages(docxPath);
  if (pages == null) return null;

  const zip = await openDocxSession(docxPath);
  const parts = await zip.listParts();
  const patches: Record<string, PartPatch> = {};
  let count = 0;
  for (const part of parts) {
    if (!HEADER_FOOTER_PART_RE.test(part)) continue;
    patches[part] = (source) => {
      if (!source) return null;
      const root = parseXml(source).documentElement;
      count += calibrateFieldCache(root, pages);
      return serializeEl(root);
    };
  }
  await zip.patch(patches);
  await zip.flush();
  log?.(`[apply_docx_header_footer] 公式域缓存已校准：实测 ${pages} 页，回填 ${count} 个域`);
  return pages;
}
