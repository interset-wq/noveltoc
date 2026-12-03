# 项目集成指南

noveltoc 是纯标准库实现（Python 3.10+，零第三方依赖），可以作为一个库
直接嵌入小说阅读器、书站后端或批量处理脚本。

## 安装

```bash
python -m pip install noveltoc
# 或从源码：
python -m pip install -e .
```

规则数据（`rules.json`）随包分发，安装即可用，无需额外配置。

## 最小示例

```python
from noveltoc import parse

book = parse("某书.txt")

print(book.title, book.author, book.encoding, book.depth)

# 两层章节树（自动判定深度；depth=1/2 可强制）
for vol in book.tree.children:            # 单层书时 children 即全部章节
    for ch in vol.children or [vol]:
        print(vol.title, "->", ch.title)

# 扁平章节列表（阅读顺序），每章带正文在全文中的字符区间
for ch in book.chapters:
    print(ch.title, ch.body_start, ch.body_end)
```

## 读取章节正文

`parse()` 会为每个标题计算正文区间（标题行之后、下一标题行之前），
切片即得正文，无需二次扫描：

```python
first = book.chapters[0]
text = book.body(first)                   # 章节正文
text = book.body(3)                       # 也接受 0-based 序号
```

阅读器做分页/进度时，`body_start / body_end` 就是该章在全文中的字符偏移，
可与 `line_no` 一起持久化。`body()` 也直接接受章节树节点：

```python
text = book.body(book.tree.children[0])   # 卷/章节点同样可取正文
```

## 导出

```python
book.export_epub("某书.epub")
book.export_html("某书.html")
book.export_markdown("某书.md")
```

## Web 服务集成（FastAPI 示例）

```python
import hashlib
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, UploadFile
from noveltoc import parse

app = FastAPI()
CACHE: dict[str, dict] = {}   # 生产环境请换成数据库/Redis


def _key(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()  # 内容寻址，同一本书只解析一次


@app.post("/books/import")
async def import_book(file: UploadFile):
    data = await file.read()
    key = _key(data)
    if key in CACHE:
        return CACHE[key]                  # 命中缓存直接返回

    path = Path("data") / file.filename
    path.write_bytes(data)
    book = parse(path)                     # CPU 密集，建议放后台任务
    result = {
        "title": book.title,
        "depth": book.depth,
        "chapters": [
            {"title": c.title, "level": c.level,
             "body_start": c.body_start, "body_end": c.body_end}
            for c in book.chapters
        ],
    }
    CACHE[key] = result
    return result
```

要点：

- **解析是 CPU 密集型**（约 12MB/s），Web 场景请放进后台任务队列
  （如 FastAPI `BackgroundTasks`、arq、Celery），不要阻塞事件循环；
- **以内容哈希为缓存键**：同一文件重复导入直接命中，天然幂等。

## 批量导入（多进程）

单进程吞吐约 12MB/s。导入整个书库时按核数并行，近似线性加速：

```python
from multiprocessing import Pool
from noveltoc import parse

def import_one(path: str):
    book = parse(path)
    return path, len(book.chapters)

if __name__ == "__main__":
    paths = ["a.txt", "b.txt", "c.txt"]
    with Pool(4) as pool:                  # 3.6GB 语料四核约 75 秒
        for path, n in pool.imap_unordered(import_one, paths):
            print(path, n, "chapters")
```

## 目录人工修正闭环

自动检测置信度不够时，把可编辑索引进 API 暴露给前端：

1. `parse()` 后把 `book.to_dict()` 的 `toc` 渲染成可编辑列表；
2. 用户删除/恢复/改名条目后，把编辑结果保存为 jsonl（格式见
   [usage.md](usage.md) 的「编辑索引」）；
3. 重新应用编辑后的索引：

```python
from noveltoc.indexfile import apply_index, load_index
from noveltoc.model import Book

entries = load_index("book.toc.jsonl")     # 用户编辑后的文件
headings = apply_index(book._book.document, entries)
```

同一格式的作品很多时，`learn` 可以把人工修正固化成 profile，
之后同款书自动识别，无需再修。

## 定制识别规则

标题形态定义在包内 `rules.json`（借鉴 legado 的 `txtTocRule`），
一条规则一种形态：

```json
{"id": "chapter", "name": "第X章/节/回/话/幕/期", "enable": true,
 "level": 2, "kind": "chapter", "example": "第一章 标题",
 "regex": "^第\\s*(?P<num>{num})\\s*(?P<unit>[章节節回话話幕期])(?P<rest>.*)$"}
```

- 站点方遇到特有标题形态时，加一条规则即可，不用改代码；
- `enable: false` 可停用某条规则；
- `{num}` 占位符由 `num_class` 统一替换为数字字符类。

作者自创样式则不必动规则文件：用 `learn` 固化成 profile，
随书或随站点携带。

## 性能与资源

| 指标 | 数值 |
|---|---|
| 单线程吞吐 | ~12MB/s（3.6GB 语料约 5 分钟/核） |
| 内存 | 与文本体积同量级，建议单本书解析后及时释放 |
| 依赖 | 无（纯标准库） |
