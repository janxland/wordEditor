# Round 06 · 重启复核轮（用户手动触发）

> 第 05 轮判定收敛停链后，用户新增了页脚页码域功能（`第N页 共M页`、默认偏移、
> 自动校准缓存），并要求"继续去冗余"。本轮按状态机重启流程执行：
> **先扫描复核新代码有没有引入多例，再做新符号定向审计，零代码改动。**

## E1 基线

- 轮前 HEAD：`aae927c806e9`
- 工作区 29 个脏文件（含昨日页脚功能改动 + 用户接单遗留 templates/docs），**本轮零触碰**。

## 扫描复核（E4，与收敛基线逐项对比）

| target | 文件 | A0 | A | D.devtool | B+C | 与 05 轮基线 |
|---|---|---|---|---|---|---|
| api-node | 62 | 0 | 0 | 0 | 0 | **持平**（页脚改动新增 3 文件符号未报缺陷） |
| api-python | 40 | 0 | 0 | 3 | 1（D20 KEEP） | **持平** |
| frontend | 79 | 0 | 0 | 0 | 0 | 持平 |
| desktop | 2 | 0 | 0 | 0 | 0 | 持平 |

无 STOP 文件；无新增第一方源码目录（硬规则 7 对账：昨日改动全部落在既有 4 个 target 内）。

## 新符号定向审计（B/C 只扫 export，新代码人工过一遍）

**Node（`ooxml/header-footer.ts` + `stages/header-footer.ts` + `build.ts`）：**
`DEFAULT_PAGE_OFFSET`(2) / `DEFAULT_PAGES_OFFSET`(2) / `CALIBRATABLE_TOKEN_RE`(3) /
`calibrateFieldCache`(4) / `autoCalibrateFooterCache`(3) —— 全部"定义+≥1 使用"，零死符号。
旧名 `HAS_NUMPAGES_FORMULA_RE`（第 06 轮前的中间版）全仓无残留。

**Python（`apply_docx_header_footer.py` + `build.py` + `mcp_server.py` + `bin/we`）：**
`CALIBRATABLE_TOKEN_RE`(2) / `FORMULA_NUMPAGES_RE`(2) / `DEFAULT_PAGE_OFFSET`(2) /
`DEFAULT_PAGES_OFFSET`(2) / `measure_docx_pages`(2) / `calibrate_field_cache`(3) /
`_soffice_bin`(2) / `_field_instruction`(2) —— 全部"定义+使用"，零死符号。

**中间版缺陷已在线修复**（本轮前完成，留痕）：触发条件曾检测文案里的 `= NUMPAGES`
字面量，裸令牌文案永不触发——改为 `CALIBRATABLE_TOKEN_RE` 检测令牌本身，双引擎同修，
端到端验证过两种触发路径。

## 跨引擎事实对账（D16 口径，只判定不改）

昨日功能引入 3 组"跨进程两份"的事实清单，集合/语义等价，登记为 **D23 KEEP**：

| 事实 | Python | Node | 等价性 |
|---|---|---|---|
| 页脚令牌 DSL 正则 | `apply_docx_header_footer.py:28` | `ooxml/header-footer.ts:35` | 主体逐字符一致 |
| soffice 候选路径 | `SOFFICE_CANDIDATES`（which+3 绝对路径） | `SOFFICE_CANDIDATES`（3 绝对路径+PATH 兜底） | 探测集合等价 |
| 默认偏移 n=1/m=2 | `DEFAULT_PAGE_OFFSET/PAGES_OFFSET` | 同名常量 | 值一致 |

处置：同 D20 口径——跨进程边界设计内两份，**不加 NOISE**（保持可报出，第 N 份出现时能被发现）。

## 回归证据

- E2 `tsc --noEmit`：0 error ✓
- E3 `compileall services/api-python`：通过 ✓
- E5 `bin/we templates` / `--help`：正常 ✓
- E6：本轮**零管线代码改动**，免做。

## 结论

**再次收敛。** 四 target 与收敛基线全持平、新符号零死码、跨引擎事实已登记 D23。
本轮唯一产物是文档（本报告 + ITERATION-STATE 回写 + D23 登记），**停止建链**。

## 提交范围

只 `git add` 本轮改到的 2 个文件：`docs/refactor/rounds/round-06.md`、`docs/refactor/ITERATION-STATE.md`。

---

## 追记（同日 · 双引擎对账，用户触发）

**A 令牌映射对拍**：6 组文案（{page}/{pages}/{page-K}/{pages-K}/N/M/混合）双端生成域指令
序列逐条一致（tsx 直调 `applyHeaderFooter` vs `_append_template`）。

**B 校准对拍**：同一真实结构 XML（每域独立 run）喂 `calibrateFieldCache` /
`_calibrate_part`，total=18 → 双端 count=2、caches=['15','18'] 完全一致。

**C HTTP 入口**：Node `options` 泛型透传（BuildOptions 已含 footerText）→ runBuild →
自动校准；Python app.py 显式映射表 → build.py → 自动校准。字段名一致（camelCase）✓。

**D parity full 实跑**：`--footer-text "第N页 共M页"` 完整双链路，**全部件语义一致 ✅**
（含 6 个 footer）；双端 `= NUMPAGES - 2` 域缓存值均为 34（36 页 − 2）。

**对账抓出并修复 1 个真 bug（Node）**：`calibrateFieldCache` 曾用 `run.children`——
`XEl = Element` 是 DOM lib 类型，tsc 认得，但运行时是 @xmldom/xmldom（只有
`childNodes` 无 `children`）→ 生产路径自动校准必崩。已改用项目 `childEls()` 并留注释；
dist 已重建。**教训**：XEl 类型会骗过编译器，OOXML 层新代码一律用 xml.ts 的 util。

**环境注意**：本机 brew python3 无 pyyaml，parity/`spawnSync('python3')` 需
`PATH="/usr/bin:$PATH"` 前置（/usr/bin/python3 有 yaml 6.0.3）。

## 追记2（同日 · 接单实战暴露的域引擎缺陷，双端修复）

亚马逊报告接单（jobs/work/2026-10-25-亚马逊床报告-四人分工/）实测出两条 LO 渲染事实：

1. **LibreOffice 无头导出不计算页眉页脚里的 fldChar 复杂域**（无论单 run 还是多 run
   结构），直接回显缓存值 → 每页页码一样；也**不计算 `= PAGE - K` 公式**。
   fldSimple 的 PAGE / NUMPAGES 则正常计算。→ `_append_field`/`appendField` 改为
   fldSimple；接单实践：N 用普通 PAGE + `pgNumType start=0`（封面计 0），
   M 用 `= NUMPAGES - K` 公式（LO 回显缓存也可，因为缓存被校准为正确值）。
2. **PDF 页数统计被书签大纲污染**：`max(/Count)` 会取到大纲 /Count（28）而非页数
   （21）→ 改数 `/Type /Page` 页对象；另测页加**双次一致性**（冷启动分页抖动），
   不一致转第三次取多数。

双端 tsc/单测/对拍一致；作业件 21 页实测：封面无页脚、页2=第1页、页20=第19页共19页、
页21（评分表）=第20页（用户口径：封面+评分表-2）。

## 追记3（同日 · 接单实战二：Word 公式域书签坑与分节正解）

亚马逊报告页脚在真机 Word 报「错误！未定义书签， NUMPAGES」——**Word 把
fldSimple 公式 `= NUMPAGES - 2` 里的 NUMPAGES 当书签名**（fldSimple 的 instr 是
纯文本属性，装不下嵌套域）。正解（已实现）：

1. 引擎新增 `{sectionpages}` 令牌（双端）→ `SECTIONPAGES` 热域；
2. 接单件做**三节手术**（封面/正文/评审表，把原分页符段落改写为节尾段落，
   1 磅行高防溢页）：正文节 `pgNumType start=1` + 页脚「第{page}页 共{sectionpages}页」
   ——PAGE/SECTIONPAGES 均为热域，Word/WPS/LO 原生计算，无公式无书签；
   封面与评审表节无页眉页脚引用 → 无页码。
3. SECTIONPAGES 的 LO 缓存校准：LO 不计算该域（回显缓存），作业按实测
   （评审表起始页-2=正文节页数）回填，LO 预览也正确。

作业脚本三轮迭代修掉的自伤 bug（留痕防再犯）：① `re.S` 下可选组 `<w:pPr>.*?</w:pPr>`
跨段吞噬标签 → tempered 整段匹配；② `</w:pPr>` 长 8 字符切成 7 → 孤立 `<`；
③ raw 字符串里 `\"` 原样进 XML；④ 分页符分类不能按顺序数（文档有 3 个分页符：
封面后/摘要后/评审表前），按**邻居文本**分类；⑤ body 级 sectPr 定位用「最后一个」
（插入新节后第一个已易主）。

实cutting验证：3 节、分工表 5 行、封面/评审表无页脚、正文第 1..19 页、
SECTIONPAGES 缓存 19。产物：jobs/done/2026-10-25-亚马逊床报告-四人分工/。
