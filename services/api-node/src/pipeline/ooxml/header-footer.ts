/**
 * 页眉页脚文案与动态页码：等价于 apply_docx_header_footer.py。
 *
 * 只重写**已存在**的 word/header*.xml / word/footer*.xml：清空部件根节点后写入单个
 * 段落，沿用原首段的 pStyle，`{page}` / `{pages}`（以及裸 `N` / `M`）换成
 * PAGE / NUMPAGES 域，Word 打开时自动重算。
 *
 * 扣除前置页：`{pages-K}`（K 为非负整数，如 `{pages-2}`）写入公式域
 * `= NUMPAGES - K`，用于"第 N 页 共 M 页"里 M 不含封面/评分表/目录等前置页的场景。
 * K 由调用方直接给定，不做自动检测；"第 N 页"从正文起算由模板分节的 pgNumType
 * 重启页码决定（PAGE 域自动跟随分节编号），本模块不感知分节。
 *
 * 两个默认偏移：裸令牌 `N` → 公式域 `= PAGE - n`（默认 n=1，扣封面），
 * 裸令牌 `M` → 公式域 `= NUMPAGES - m`（默认 m=2，扣封面+评分表）。
 * 需要改偏移时显式写 `{page-K}` / `{pages-K}`；`{page}` / `{pages}` 恒为原始 PAGE /
 * NUMPAGES，不受默认偏移影响。
 */
import {
  addEl,
  attr,
  child,
  childEls,
  setAttr,
  setText,
  type XDoc,
  type XEl,
} from './xml.js';/** 与 Python 一致：`\d*` —— header.xml 这类无编号命名也要认。 */
export const HEADER_FOOTER_PART_RE = /^word\/(header|footer)\d*\.xml$/;

const HORIZONTAL_ALIGNS = new Set(['left', 'center', 'right', 'both', 'distribute']);
const VERTICAL_ALIGNS = new Set(['top', 'center', 'baseline', 'bottom', 'auto']);

const PLACEHOLDER_RE =
  /\{(page|pages|sectionpages)(?:-(\d+))?\}|(?<![A-Za-z])([NM])(?![A-Za-z])/g;

/** 裸令牌 N / M 的默认前置页偏移：N 扣封面（n=1），M 扣封面+评分表（m=2）。 */
export const DEFAULT_PAGE_OFFSET = 1;
export const DEFAULT_PAGES_OFFSET = 2;

export interface Alignments {
  readonly horizontal: string;
  readonly vertical: string;
}

/** 校验对齐取值，等价 Python 改写前的两次集合检查。 */
export function checkAlignments(header: Alignments, footer: Alignments): void {
  if (!HORIZONTAL_ALIGNS.has(header.horizontal) || !HORIZONTAL_ALIGNS.has(footer.horizontal)) {
    throw new Error('header/footer horizontal alignment must be left, center, or right');
  }
  if (!VERTICAL_ALIGNS.has(header.vertical) || !VERTICAL_ALIGNS.has(footer.vertical)) {
    throw new Error('header/footer vertical alignment must be top, center, or bottom');
  }
}

/** 用一个文案段落替换整个页眉/页脚部件；就地改写根节点，序列化由调用方（阶段）负责。 */
export function applyHeaderFooter(root: XEl, text: string, aligns: Alignments): void {  const firstParagraph = childEls(root, 'w:p')[0];
  const styleId = firstParagraph
    ? attr(child(firstParagraph, 'w:pPr/w:pStyle'), 'w:val')
    : undefined;

  while (root.firstChild) root.removeChild(root.firstChild);

  const paragraph = addEl(root, 'w:p');
  const ppr = addEl(paragraph, 'w:pPr');
  if (styleId) setAttr(addEl(ppr, 'w:pStyle'), 'w:val', styleId);
  setAttr(addEl(ppr, 'w:jc'), 'w:val', aligns.horizontal);
  setAttr(addEl(ppr, 'w:textAlignment'), 'w:val', aligns.vertical);

  let cursor = 0;
  for (const match of text.matchAll(PLACEHOLDER_RE)) {
    const start = match.index ?? 0;
    appendText(paragraph, text.slice(cursor, start));
    const token = match[1] ?? match[3];
    if (token === 'page') {
      appendField(paragraph, match[2] != null ? `= PAGE - ${match[2]}` : 'PAGE');
    } else if (token === 'pages') {
      appendField(paragraph, match[2] != null ? `= NUMPAGES - ${match[2]}` : 'NUMPAGES');
    } else if (token === 'sectionpages') {
      // 本节页数（热域）。"共 M 页扣前置页"的正解：分节后 M=SECTIONPAGES，
      // 避开 Word 把公式里的 NUMPAGES 当书签名而报「错误！未定义书签」。
      appendField(paragraph, 'SECTIONPAGES');
    } else if (token === 'N') {
      appendField(paragraph, `= PAGE - ${DEFAULT_PAGE_OFFSET}`);
    } else {
      appendField(paragraph, `= NUMPAGES - ${DEFAULT_PAGES_OFFSET}`);
    }
    cursor = start + match[0].length;
  }
  appendText(paragraph, text.slice(cursor));
}

// ─────────────────────────────── run 构造 ───────────────────────────────

/** 宋体 rPr：页眉页脚不随正文样式，显式钉死字体。 */
function runProperties(doc: XDoc): XEl {
  const rpr = doc.createElement('w:rPr');
  const rfonts = doc.createElement('w:rFonts');
  for (const [key, value] of [
    ['eastAsia', '宋体'],
    ['ascii', '宋体'],
    ['hAnsi', '宋体'],
    ['hint', 'eastAsia'],
  ]) {
    setAttr(rfonts, `w:${key}`, value);
  }
  rpr.appendChild(rfonts);
  return rpr;
}

function appendText(parent: XEl, text: string): void {
  if (!text) return;
  const run = addEl(parent, 'w:r');
  run.appendChild(runProperties(run.ownerDocument));
  const t = addEl(run, 'w:t');
  setText(t, text);
  if (/^\s|\s$/.test(text)) setAttr(t, 'xml:space', 'preserve');
}

/**
 * 以 fldSimple 写域，缓存结果放内部 run。
 *
 * cached 是域的缓存结果：不更新域的查看器（预览/WPS 兼容模式）显示的值。"一键成品"
 * 要求缓存值本身就是正确值——`= NUMPAGES - K` 公式域由 calibrateFieldCache 回填。
 * 不用 fldChar 复杂域：实测（2026-10-25）LibreOffice 无头导出**不计算**页眉页脚里的
 * fldChar 复杂域、直接回显缓存，导致每页页码一样；fldSimple 的 PAGE 会被正常计算。
 */
function appendField(parent: XEl, instruction: string, cached = '1'): void {
  const fld = addEl(parent, 'w:fldSimple');
  setAttr(fld, 'w:instr', ` ${instruction} `);
  const run = addEl(fld, 'w:r');
  run.appendChild(runProperties(run.ownerDocument));
  setText(addEl(run, 'w:t'), cached);
}

// ───────────── 公式域缓存校准（一键成品：打开即正确，无需更新域） ─────────────

/**
 * 触发校准的文案级令牌：裸 M / {pages} / {pages-K}（生成域后均基于 NUMPAGES，缓存可校准）。
 * 注意不能只看 "= NUMPAGES" 字面量——"第N页 共M页" 写成裸令牌时文案里没有等号，
 * 公式是生成域后才出现的。
 */
export const CALIBRATABLE_TOKEN_RE = /\{pages(?:-\d+)?\}|(?<![A-Za-z])M(?![A-Za-z])/;

/** 域指令级：`= NUMPAGES - K`（组1=K）或纯 `NUMPAGES`（组1无）→ 缓存回填 total-K / total。 */
const NUMPAGES_FIELD_RE = /^(?:=\s*NUMPAGES\s*-\s*(\d+)|NUMPAGES)$/;

/**
 * 把 header/footer 部件里 NUMPAGES 类域（`= NUMPAGES - K` 或纯 NUMPAGES）的缓存结果
 * 回填为 totalPages - K / totalPages。Word/WPS 更新域后的重算结果与缓存一致；不更新域
 * 的查看器也显示正确页数。返回回填的域个数。等价 Python 的 _calibrate_part。
 */
/**
 * 把 header/footer 部件里 NUMPAGES 类域（`= NUMPAGES - K` 或纯 NUMPAGES）的缓存结果
 * 回填为 totalPages - K / totalPages。多 run 域结构：按段落做线性状态机——
 * instrText 命中 → 找 separate → 其后第一个 w:t（可能在后续 run 里）改写，
 * 遇 fldChar end 未找到则放弃该域。Word/WPS 更新域后的重算结果与缓存一致；
 * 不更新域的查看器也显示正确页数。返回回填的域个数。等价 Python 的 _calibrate_part。
 */
/**
 * 把 header/footer 部件里 NUMPAGES 类 fldSimple 域（`= NUMPAGES - K` 或纯 NUMPAGES）
 * 的缓存结果回填为 totalPages - K / totalPages。Word/WPS 更新域后的重算结果与缓存
 * 一致；不更新域的查看器也显示正确页数。返回回填的域个数。等价 Python 的 _calibrate_part。
 */
export function calibrateFieldCache(root: XEl, totalPages: number): number {
  let n = 0;
  for (const fld of Array.from(root.getElementsByTagName('w:fldSimple'))) {
    const instr = (fld.getAttribute('w:instr') ?? '').trim();
    const m = NUMPAGES_FIELD_RE.exec(instr);
    if (!m) continue;
    const offset = m[1] ? Number(m[1]) : 0;
    const t = Array.from(fld.getElementsByTagName('w:t'))[0];
    if (t != null) {
      setText(t, String(Math.max(0, totalPages - offset)));
      n += 1;
    }
  }
  return n;
}
