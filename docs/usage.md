# 使用指南

noveltoc 从中文网文 txt 中提取章节目录，并可导出为 Markdown、HTML 或 EPUB。
全部功能只依赖 Python 标准库（3.10+）。

## 安装

```bash
python -m pip install -e .        # 本仓库源码安装
# 或发布后：
python -m pip install noveltoc
```

安装后提供 `noveltoc` 命令行工具，同时可作为库嵌入（见 [integration.md](integration.md)）。

## 工作流总览

```
inspect   先看看这本书长什么样，识别出了哪些标题、漏掉了哪些
   │
extract   提取目录，生成可人工编辑的 .toc.jsonl 索引
   │
 (编辑)    在 jsonl 里删行/增行/改标题
   │
 apply    应用编辑后的索引，得到最终目录 JSON
   │
convert   导出为 Markdown / HTML / EPUB
   │
  learn   同格式的书很多时，把修正固化成 profile 复用
```

## 1. 检查：inspect

```powershell
noveltoc inspect .\book.txt --limit 20 --rejected
```

- 列出识别出的标题（行号、层级、置信度）与被拒绝的候选；
- `--suggest` 额外列出"前缀 + 编号"反复出现却没被认出的形状（次数 + 样例），
  适合发现作者自创的标题样式。

## 2. 提取：extract

```powershell
noveltoc extract .\book.txt
# 默认输出 book.toc.jsonl
```

自动探测编码（UTF-8 / GB18030 / Big5 / UTF-16），识别常见标题：
`第X卷`、`第X章`、`第X节/回/话/幕/期`、`番外`、`序章`、Markdown 标题、
数字标题、`第X卷第Y章` 连写、`【第X卷】` 卷标记等。规则数据见
`src/noveltoc/rules.json`，可直接编辑或增删。

### 特殊书型

- **无编号标题**（整本书的卷/章都只有文字标题）：大文件上识别几乎一无所获时，
  会自动进入宽候选模式（也可手动 `--wide`），把所有可能是标题的行都列出来，
  由人删除误报。
- **`===` 分割线分章**：分割线数量明显多于识别标题时，按分割线切分章节；
  分割线后的短行会作为标题，无标题行则自动生成 `第N章`。
- **作者自创样式**（`Day.1`、`Ep12`、`幕三`）：同前缀出现 ≥8 次且编号递增时
  自动确认，无需改代码。

## 3. 编辑索引

`.toc.jsonl` 每行一个 JSON 对象，`line` 是源文件中的 1-based 行号：

```json
{"line": 18, "level": 2, "title": "第一章 干完这一票，你就可以……"}
```

- 删除某行：排除该标题。
- 去掉行首的 `# `：把被拒绝的候选重新纳入。
- 修改 `title` / `level`：改正标题或层级。
- 新增行：至少提供 `line`，其余字段可选。

编辑完成后，重新应用：

```powershell
noveltoc extract .\book.txt --index .\book.toc.jsonl
# 以编辑后的索引为准，重新解析正文并归一化回写 jsonl
```

## 4. 应用与学习

```powershell
# 应用修正后的索引，得到最终目录 JSON
noveltoc apply .\book.txt .\book.toc.jsonl -o .\book.toc.json

# 把修正固化成 profile，用于批量处理同格式作品
noveltoc learn .\book.txt .\book.toc.jsonl -o .\book.profile.json
noveltoc extract .\another.txt --profile .\book.profile.json
```

## 5. 导出：convert

```powershell
noveltoc convert .\book.txt -f epub
noveltoc convert .\book.txt -f md  --index .\book.toc.jsonl
noveltoc convert .\book.txt -f html --depth 2
```

- Markdown：按目录标题生成标题层级。
- HTML：带内置样式的单文件页面。
- EPUB：EPUB 3 目录，附带 NCX 兼容旧阅读器。

## 6. 质检：audit

批量扫描已生成的 `.toc.jsonl`，自动标出可疑目录：

```powershell
noveltoc audit txt/ txt/n --json > audit_report.json
```

检查项：章号跳变、相邻章号重复、重复标题、低置信度条目、章节数偏少。
输出的清单即人工核对任务列表。

## 常用参数

| 参数 | 说明 |
|---|---|
| `--depth auto\|1\|2` | 自动、强制一层或强制两层目录 |
| `--min-confidence 0.60` | 降低该值可召回更多候选标题，也可能引入误判 |
| `--allow-unnumbered` | 允许无编号标题 |
| `--include-meta` | 把简介、作者的话等元信息纳入目录 |
| `--profile FILE` | 使用学习到的 profile |
| `--wide` | 宽候选模式：宁可多收，交给人工删选 |
| `--cover IMAGE`（EPUB） | 内嵌封面图（jpg/png/gif/webp/svg），写入 OPF cover-image |

## 编程接口

如果需要在 Python 项目里嵌入，而不是用命令行，见 [integration.md](integration.md)。
