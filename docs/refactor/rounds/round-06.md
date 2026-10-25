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
