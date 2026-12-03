# noveltoc

从中文网文 txt 中提取章节目录，并导出为 Markdown、HTML 或 EPUB。项目只使用 Python 标准库，不依赖第三方解析库。

## 特性

- 自动探测编码：UTF-8、GB18030、Big5、UTF-16。
- 识别常见标题：`第X卷`、`第X章`、`第X节/回/话/幕/期`、`番外`、`序章`、`终章`、Markdown 标题、数字标题、卷号 + 章号等。
- 兜底识别无编号体系：`【第一卷】`/`【第2.5卷 番外篇】` 形式的卷标记、`第286 标题`（丢了「章」字）、
  以及整本按缩进排版的 txt 里顶格的短行标题（「早晨了」「变成女生了？！」）；`（2）` 这类续篇行会继承
  上一条标题（「内衣风波（2）」）。
- 作者自创的 `Day.1`/`Ep12`/`幕三` 样式靠统计确认（同前缀 ≥8 次、编号递增、空行分隔），也可由 profile 教会。
- 支持一层或两层目录；`auto` 模式会在检测到多个卷时保留卷/章层级。
- 生成可人工编辑的 JSONL 索引：删除行即排除，去掉行首 `# ` 即纳入候选，也可直接修改标题和层级。
- 可从修正后的索引学习 profile，用于批量处理同格式作品。
- 导出时保留书名、作者和开头简介等内容。
- 输出单文件 Markdown、单文件 HTML 或 EPUB 3（含 NCX 兼容目录）。

## 安装

需要 Python 3.10+。

```powershell
git clone https://github.com/interset-wq/noveltoc.git
cd noveltoc
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

Linux / macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

## 使用

查看检测结果和候选标题：

```powershell
noveltoc inspect .\book.txt --limit 20 --rejected
```

提取目录并生成可编辑索引：

```powershell
noveltoc extract .\book.txt
# 默认输出 book.toc.jsonl
```

应用人工修正后的索引：

```powershell
noveltoc apply .\book.txt .\book.toc.jsonl -o .\book.toc.json
```

从修正索引学习 profile：

```powershell
noveltoc learn .\book.txt .\book.toc.jsonl -o .\book.profile.json
noveltoc extract .\another.txt --profile .\book.profile.json
```

作者自创标题样式（`Day.1`、`Ep12`、`幕三` 之类）不必改代码：`extract` 输出里的
`custom_label` 行直接留在索引里，`learn` 会把同前缀样式固化成 profile 的
`labels` 字段，下次遇到同款只要出现 3 次即成立。

不确定该教什么时，先让工具自己报出来：

```powershell
noveltoc inspect .\book.txt --suggest
```

它列出"前缀 + 编号"反复出现却没被认出的形状（次数 + 样例），由人确认后再
`extract` / `learn`。

导出：

```powershell
noveltoc convert .\book.txt -f epub
noveltoc convert .\book.txt -f md --index .\book.toc.jsonl
noveltoc convert .\book.txt -f html --depth 2
```

常用参数：

- `--depth auto|1|2`：自动、强制一层或强制两层目录。
- `--min-confidence 0.60`：降低该值可召回更多候选标题，也可能引入误判。
- `--allow-unnumbered`：允许无编号标题。
- `--include-meta`：把简介、作者的话等元信息纳入目录。
- `--profile FILE`：使用学习到的 profile。

## 编辑索引

`.toc.jsonl` 每行一个 JSON 对象，`line` 是源文件中的 1-based 行号：

```json
{"line": 18, "level": 2, "title": "第一章 干完这一票，你就可以……"}
```

- 删除某行：排除该标题。
- 去掉行首的 `# `：把被拒绝的候选重新纳入。
- 修改 `title` / `level`：改正标题或层级。
- 新增行：至少提供 `line`，其余字段可选。

## 导出说明

- Markdown：按目录标题生成标题层级。
- HTML：生成带内置样式的单文件页面。
- EPUB：生成 EPUB 3 目录，并附带 NCX 以兼容旧阅读器。

## 语料库与跑分

无版权测试语料库（spec 见 `docs/superpowers/specs/2026-12-03-toc-corpus-design.md`）：

```powershell
# 1. 把公版书切分为段落碎片池（一段一行，heading 已剔除）
noveltoc fragment --base corpus/base -o corpus/fragments

# 2. 统计真实网文的章节字数结构（head/tail/中位均值）与段落长度
noveltoc chapterstats .\某本真实网文.txt

# 3. 从人工制作的 EPUB 提取 TOC 表（可再批量改写标题规避版权）
noveltoc epub-toc .\某书.epub --seed 42

# 4. 按 TOC 表组装虚拟网文，golden 目录同步派生
noveltoc synthesize --toc corpus\toc\某书.json -o corpus/variants

# 5. 跑分：P/R/F1 + 模拟编辑收敛成本
noveltoc bench corpus --json
```

## 开发

```powershell
python -m unittest discover -s tests -v
uvx ruff check src tests
```

项目结构：

```text
src/noveltoc/
  reader.py     编码探测与文本读取
  detect.py     标题检测与目录构建
  model.py      书籍/标题/目录模型
  indexfile.py  JSONL 索引与 profile 学习
  export/       Markdown、HTML、EPUB 导出
tests/
  test_noveltoc.py
```

## 说明

标题识别基于启发式规则。不同网站、不同整理版本的 txt 格式差异很大，建议先用 `inspect` 检查，再通过索引修正后导出。
