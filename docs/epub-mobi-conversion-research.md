# EPUB / MOBI 小说转 TXT：Python 落地方案

调研日期：2026-11-24

适用项目：当前基于 FastAPI、SQLAlchemy、`book`、`book_item` 和本地章节 TXT 文件的小说站。

## 1. 结论

可以。Python 可以完成 EPUB 和 MOBI 到 TXT 的转换，但建议采用两条不同的处理路径：

1. **EPUB 优先用 EbookLib 原生解析**，按 EPUB spine 顺序提取 XHTML，再转换为纯文本。这样能保留书名、作者、目录和章节边界。
2. **MOBI 优先通过 Calibre 的 `ebook-convert` 转换为 EPUB**，再复用 EPUB 章节解析流程。Calibre 对 MOBI、KF8/AZW3 和旧版 Kindle 格式的兼容性通常最好。
3. **只在“无 DRM、结构简单”的情况下考虑纯 Python `mobi`/KindleUnpack**。它适合作为备选，不建议作为生产环境唯一依赖。
4. **不要直接默认把整本书转换为单个 TXT**。单 TXT 容易丢失章节边界。更合理的流程是：

```text
EPUB ───────────────────────────────┐
                                    ├─ 章节解析 → book_item TXT 文件 → 数据库入库
MOBI/AZW3 → Calibre 转临时 EPUB ────┘
```

## 2. 能力与限制

### EPUB

EPUB 3.3 规范定义了 OCF ZIP 容器、package document、manifest、spine 和 XHTML/SVG content documents。因此 EPUB 可以通过 Python 解压 ZIP、读取 OPF 清单，并按 spine 顺序读取章节。

官方规范：

- W3C EPUB 3.3: <https://www.w3.org/TR/epub-33/>

EPUB 的主要难点不是解压，而是：

- EPUB2/EPUB3 元数据差异。
- NCX、Navigation Document 和实际 spine 顺序不一致。
- XHTML 清理。
- 章节标题可能只在目录中，不在正文标题里。
- 固定版式、图片型漫画和复杂表格不适合高质量纯文本转换。

### MOBI / AZW3

MOBI 是一组 Kindle/MobiPocket 格式，不是一个完全统一的格式。可能包括：

- 旧版 MOBI7。
- KF8/MOBI8。
- MOBI7 + KF8 组合文件。
- Print Replica / PDF 型内容。

不同文件的内部结构可能不同，是否有 DRM 也不同。

Calibre 官方 DRM 文档明确说明，Calibre 不支持打开带 DRM 的电子书，也不会提供 DRM 移除功能：

- <https://manual.calibre-ebook.com/drm.html>

`mobi` 包也明确限定为 “unpack unencrypted mobi files”。

因此本方案只处理用户合法拥有且没有 DRM 的文件。带 DRM 文件应直接提示用户：

```text
该电子书受 DRM 保护，当前导入器不能转换。
请使用无 DRM 的合法版本。
```

## 3. 开源库对比与推荐

| 工具 | 用途 | 当前情况 | 许可证 | 推荐程度 |
|---|---|---|---|---|
| EbookLib | 读取 EPUB2/EPUB3、元数据、目录、spine、封面 | PyPI 0.21，要求 Python 3.10+ | AGPL-3.0 | EPUB 首选 |
| Calibre `ebook-convert` | EPUB/MOBI/AZW3 等电子书转换 | 官方手册明确支持 MOBI 输入和 TXT 输出，Calibre 持续维护 | GPL-3.0 | MOBI 首选、整体兜底 |
| `mobi` | 纯 Python 解包无 DRM MOBI，输出 EPUB/HTML/PDF | PyPI 0.4.1，支持 Python 3.9+ | GPL-3.0-only | 无 Calibre 时的备选 |
| KindleUnpack | 无 DRM Kindle/MOBI 解包 | 仍在维护，支持 MOBI、KF8、组合文件、Print Replica | GPL-3.0 | `mobi` 的上游实现，可参考或 CLI 使用 |
| Beautiful Soup | XHTML 结构清理与段落提取 | PyPI 4.15.0 | MIT | 强烈推荐 |
| html2text | HTML 转可读文本/Markdown | PyPI 2025.4.15 | GPL-3.0 | 可选；许可可接受时使用 |
| lxml | EbookLib 的 XML 解析依赖 | EbookLib 依赖；成熟 | BSD | 推荐 |

> 许可证不是技术问题，但会影响网站源码分发和 AGPL/GPL 合规。上线或对外提供服务前应做许可评估。

### 3.1 最推荐的 EPUB 库：EbookLib

EbookLib 明确支持 EPUB2/EPUB3 的读取和写入，并支持：

- `read_epub()`
- 元数据
- 目录
- spine
- 封面
- manifest items

官方：

- GitHub: <https://github.com/aerkalov/ebooklib>
- PyPI: <https://pypi.org/project/EbookLib/>
- 文档: <https://ebooklib.readthedocs.io/>

截至调研日期，EbookLib 0.21 已发布，要求 Python 3.10+，并带有类型注解。当前项目运行在 Python 3.9.6，不能直接使用 0.21。

有两个选择：

1. **推荐升级项目到 Python 3.10+**，使用 EbookLib 0.21。
2. 暂时使用 EbookLib 0.20，其 PyPI 元数据允许 Python 2.7+，但应接受旧版本和 AGPL 许可。

EbookLib 是 AGPL-3.0。如果网站通过网络向用户提供服务，需要评估 AGPL 对源码提供义务的影响，必要时改用自研 ZIP/XML 解析流程。

### 3.2 最推荐的 MOBI 方案：Calibre

官方手册：

- <https://manual.calibre-ebook.com/generated/en/ebook-convert.html>

转换命令：

```bash
ebook-convert input.mobi output.txt
```

Calibre 官方手册说明：

- 输出格式由输出文件扩展名决定。
- 支持 MOBI 输入选项。
- 支持 TXT 输出。
- TXT 输出支持 UTF-8、Unix 换行、纯文本格式、最大行长度等参数。

TXT 输出示例：

```bash
ebook-convert input.mobi output.txt \
  --input-encoding utf-8 \
  --txt-output-encoding utf-8 \
  --txt-output-formatting plain \
  --newline unix \
  --max-line-length 0
```

不过对小说网站，更推荐：

```bash
ebook-convert input.mobi temp_book.epub --input-encoding utf-8
```

然后把 `temp_book.epub` 交给 EPUB 章节解析器。这样比直接生成单个 TXT 更容易保留目录和章节结构。

Calibre 是外部命令行工具，不是 Python 库。Python 中使用 `subprocess.run()` 以参数列表调用，不要启用 shell，不要拼接用户 URL。

### 3.3 纯 Python MOBI 备选：`mobi`

官方 README：

- <https://github.com/iscc/mobi>
- <https://pypi.org/project/mobi/>

基本用法：

```python
import mobi

tempdir, extracted_path = mobi.extract("book.mobi")
# extracted_path 可能是 .epub、.html 或 .pdf
```

限制：

- 只支持无 DRM 文件。
- 输出可能是 EPUB、HTML 或 PDF。
- PDF/Print Replica 不应继续作为小说正文解析。
- `tempdir` 需要主动删除。
- 许可证为 GPL-3.0-only。
- 依赖 `loguru` 和 `standard-imghdr`。

如果提取结果是 EPUB，可直接复用 EbookLib 流程；如果是 HTML，可使用 BeautifulSoup 清理；如果是 PDF，建议拒绝，除非另行设计 OCR/PDF 文本提取流程。

### 3.4 KindleUnpack

官方 README：

- <https://github.com/kevinhendricks/KindleUnpack>

KindleUnpack 支持：

- 旧版 MOBI7。
- KF8/azw3。
- MOBI7 + KF8 组合文件。
- Print Replica。

它是 `mobi` 包的上游项目，许可证 GPL-3.0。它适合作为 CLI 和底层能力参考，但不建议直接复制其大部分代码到项目。

## 4. 推荐架构

建议给现有项目增加“电子书导入”抽象：

```text
EbookImportPipeline
  ├── detect_format()
  ├── prepare_epub()
  │     ├── EPUB: 原文件
  │     └── MOBI: Calibre 转临时 EPUB
  ├── parse_epub()
  │     ├── 元数据
  │     ├── 封面
  │     ├── spine 顺序
  │     ├── TOC 标题映射
  │     └── 章节 HTML
  ├── normalize_chapter_text()
  ├── persist_book()
  ├── persist_chapters()
  └── cleanup_temp_files()
```

建议模块：

```text
app/services/ebook/
├── base.py
├── converter.py
├── epub_parser.py
├── text_cleaner.py
├── importer.py
└── format_mobi.py
```

新增 CLI：

```bash
python -m app.cli import-ebook path/to/book.epub
python -m app.cli import-ebook path/to/book.mobi
python -m app.cli import-ebook path/to/book.mobi --dry-run
```

如果以后增加网页上传，先把文件放入临时目录并创建后台任务，不要在 HTTP 请求线程里长时间执行 Calibre。

## 5. EPUB 转换流程

### 5.1 读取元数据

使用 EbookLib：

```python
from ebooklib import epub

book = epub.read_epub(str(epub_path))
titles = book.get_metadata("DC", "title")
creators = book.get_metadata("DC", "creator")
langs = book.get_metadata("DC", "language")
```

回退规则：

1. 用 DC title。
2. 没有标题时用文件名。
3. 作者优先 DC creator。
4. 没有作者时关联现有 `author_id=0`。
5. 保留 EPUB language 和 description。

### 5.2 按 spine 处理章节

manifest 的顺序不一定等于阅读顺序。小说正文应该优先按 `book.spine` 处理。

伪代码：

```python
for item_id, linear in book.spine:
    item = book.get_item_with_id(item_id)
    if item is None:
        continue
    if item.get_type() != ebooklib.ITEM_DOCUMENT:
        continue
    if item.get_name() in {"nav.xhtml", "toc.xhtml"}:
        continue
    html = item.get_content().decode("utf-8", errors="replace")
    ...
```

还需要：

- 跳过 EPUB 导航页和纯目录页。
- 用 TOC 构造“文件名 → 章节标题”映射。
- 不要仅依赖 HTML 文件名判断章节。
- 遇到重复 spine 文档时按文档 ID 去重。
- 正文太短的模板页可跳过。

### 5.3 HTML 清理

推荐 Beautiful Soup：

```python
from bs4 import BeautifulSoup

soup = BeautifulSoup(html, "lxml")
```

必须移除：

- `script`
- `style`
- `noscript`
- `nav`
- `svg`
- 页眉、页脚、广告图片链接
- 不参与正文的 `aside`

正文块建议按以下标签提取：

```text
h1, h2, h3, p, blockquote, li
```

每个块：

- `get_text(" ", strip=True)`
- 合并连续空白
- 保留段落间空行
- 不执行任何脚本
- 不保留来源 HTML

普通纯文本优先使用 Beautiful Soup 块提取。若希望保留 Markdown 中的强调、链接和标记，可配置 html2text：

```python
import html2text

converter = html2text.HTML2Text()
converter.ignore_links = True
converter.ignore_images = True
converter.body_width = 0
text = converter.handle(html)
```

注意 html2text 是 GPL-3.0，不是 MIT。

### 5.4 章节标题

标题优先级：

1. EPUB TOC 对当前文档的标题。
2. 正文第一个 `h1`。
3. 正文第一个 `h2`。
4. EPUB manifest 文件名。
5. `第N章`。

不要将目录页、封面页和版权页误当成正文章节。

### 5.5 封面

封面优先级：

1. EPUB3 manifest item 的 `cover-image` 属性。
2. EPUB2 OPF metadata 的 cover。
3. 文件名包含 `cover` 的图片。

封面可以保存到：

```text
data/content/covers/<book_id>/cover.<ext>
```

数据库 `book.cover_path` 保存相对路径。

## 6. MOBI 转换流程

### 6.1 首选 Calibre 到临时 EPUB

```python
subprocess.run(
    [
        "ebook-convert",
        str(source_path),
        str(temp_epub),
        "--input-encoding",
        "utf-8",
    ],
    check=True,
    timeout=300,
    capture_output=True,
    text=True,
)
```

要求：

- 使用参数列表，不使用 `shell=True`。
- 设置超时。
- 临时目录使用 `tempfile.TemporaryDirectory()`。
- 限制输入文件大小。
- 将 Calibre stderr 截断后返回给任务日志。
- 转换失败时区分 DRM、损坏文件和格式不支持。

Calibre 官方：

- <https://manual.calibre-ebook.com/generated/en/ebook-convert.html>

### 6.2 纯 Python `mobi` 备选

```python
import mobi
import tempfile

with tempfile.TemporaryDirectory() as tempdir:
    extracted_dir, epub_or_html = mobi.extract(source)
    # 使用后清理 mobi.extract 自己创建的临时目录
```

`mobi` README 明确只处理 unencrypted MOBI。结果是：

- `.epub`：进入 EPUB 解析流程。
- `.html`：使用 HTML 清理流程，通常可能只有一个章节。
- `.pdf`：这是 Print Replica 或固定版式内容，默认拒绝作为小说 TXT。

### 6.3 不建议的路线

不建议直接将 MOBI 的所有内容读取为一个字符串后按固定长度切片。这样会造成：

- 章节边界不准确。
- 章节标题混入正文。
- 目录丢失。
- 封面和版权页混进第一章。

## 7. 与现有小说数据库集成

当前项目没有数据库外键，导入必须通过应用事务完成。

建议流程：

1. 在临时目录解析电子书，不立即写入数据库。
2. 得到书名、作者、描述、封面和章节列表。
3. 以电子书源文件 SHA-256 生成 `source_key`：

```text
ebook:<sha256>
```

4. 查找已有小说，防止同一文件重复导入。
5. 创建或更新 `book`。
6. 确保“未分类”分类存在，并创建 `book_category`。
7. 为每章分配稳定 `seq_no`。
8. 写入 `data/content/books/<book_id>/<seq_no:04d>.txt`。
9. 创建或更新 `book_item`。
10. 最后统一更新 `book.chapter_count`、`book.word_count` 和 `updated_at`。
11. 所有数据库写入在应用事务中提交。

章节字段建议：

| 字段 | 值 |
|---|---|
| `book_id` | 新小说 ID |
| `seq_no` | 按 spine 或 TOC 阅读顺序递增 |
| `chapter_name` | TOC 或 HTML 标题 |
| `content_path` | `books/<book_id>/<seq_no>.txt` |
| `item_source_url` | 空 |
| `content_status` | `active` 或 `empty` |

文件要求：

- UTF-8 无 BOM。
- LF 换行。
- 空章节保留为 `content_status=empty`，或显式跳过。
- 使用临时文件 + `os.replace()` 原子替换。
- TXT 最大体积受限。

## 8. 建议的 Python 接口

```python
from dataclasses import dataclass
from pathlib import Path
from typing import List


@dataclass
class ParsedChapter:
    seq_no: int
    title: str
    text: str
    source_name: str


@dataclass
class ParsedBook:
    title: str
    authors: List[str]
    language: str | None
    description: str | None
    cover: bytes | None
    chapters: List[ParsedChapter]
    source_format: str
    source_sha256: str


class EbookImporter:
    def inspect(self, path: Path) -> str:
        """返回 epub、mobi、azw3 或 unknown。"""

    def prepare_epub(self, path: Path, temp_dir: Path) -> Path:
        """EPUB 直接返回；MOBI 通过 Calibre 转临时 EPUB。"""

    def parse_epub(self, path: Path) -> ParsedBook:
        """读取元数据、spine、TOC 和章节文本。"""

    def import_book(self, parsed: ParsedBook) -> int:
        """写 book、book_item、TXT 和封面，返回 book_id。"""
```

格式探测建议同时检查扩展名和文件签名：

- EPUB 是 ZIP，文件头通常是 `PK\x03\x04`。
- MOBI 是 PDB 容器，文件头包含 `BOOKMOBI`。
- 扩展名不可作为唯一依据。

## 9. 转换质量检查

入库前检查：

- 标题不为空。
- 至少一个非空章节。
- 章节文本总长度大于阈值。
- 章节顺序没有重复序号。
- 每章 TXT 不是空白。
- 不能把超过总内容 50% 的纯模板文字当作正文。
- 不能把目录页重复放入正文。
- 不能将图片型 EPUB 转成大量空文本。

建议输出导入报告：

```text
格式：EPUB
标题：...
作者：...
章节数：123
有效正文：120
空章节：3
封面：已提取
警告：已跳过 2 个目录/版权模板页
```

## 10. 安全限制

电子书是不可信输入，必须限制：

- 上传文件大小。
- EPUB ZIP 解压后的总大小。
- ZIP 文件数量和解压比例，防止 ZIP bomb。
- 不允许 `../` 路径穿越。
- 不允许在内容根目录之外写文件。
- XHTML 只提取文本，不执行脚本。
- Calibre 子进程设置超时。
- 限制章节数量和每章大小。
- 临时目录使用系统 `TemporaryDirectory`。
- 失败时清理临时文件。

## 11. 测试方案

测试夹具应使用公共领域电子书或项目自建的小型测试文件。

### EPUB

- EPUB2 元数据和章节顺序。
- EPUB3 Navigation Document。
- 有 TOC、无 TOC。
- 中文 UTF-8。
- 重复 spine。
- 空章节。
- 封面提取。
- XHTML 脚本清理。
- 非法路径条目。
- ZIP bomb 限制。

### MOBI

- 无 DRM MOBI7。
- KF8/AZW3。
- MOBI7 + KF8 组合文件。
- 损坏 MOBI。
- DRM MOBI 明确返回不支持。
- Calibre 不存在时的错误提示。
- Calibre 超时和 stderr 截断。
- `mobi` 临时目录清理。

### 数据库

- 同一文件二次导入不重复创建小说。
- 章节序号和标题正确。
- 生成 TXT 路径全部位于 `CONTENT_ROOT`。
- 导入失败时不留下半个小说。
- 无外键情况下，应用事务仍保持一致。

## 12. 当前项目的具体选型建议

当前环境：

```text
Python 3.9.6
ebook-convert 未安装
```

推荐分两步：

### 第一阶段

1. 先把 Python 升级到 3.10+。
2. 安装 EbookLib 0.21。
3. 安装 Beautiful Soup 和 lxml。
4. 实现 EPUB 原生导入。
5. 为 MOBI 增加 Calibre 外部依赖检查和 `--dry-run`。

### 第二阶段

1. 如果服务器允许安装 Calibre，优先使用 `ebook-convert` 的 MOBI→EPUB 中间流程。
2. 如果不能安装 Calibre，可选安装 `mobi` 0.4.1，但仅支持无 DRM MOBI，并要保留详细的失败日志。
3. 暂不支持 DRM、固定版式漫画和 Print Replica。

推荐依赖组合：

```text
Python >= 3.10
EbookLib >= 0.21,<0.22
beautifulsoup4 >= 4.15,<5
lxml
Calibre ebook-convert（外部工具）
```

可选：

```text
mobi >= 0.4.1,<0.5
html2text >= 2025.4.15
```

## 13. 参考来源

1. EbookLib 官方 README 与许可证：
   <https://github.com/aerkalov/ebooklib>
2. EbookLib PyPI:
   <https://pypi.org/project/EbookLib/>
3. EbookLib 官方文档:
   <https://ebooklib.readthedocs.io/>
4. W3C EPUB 3.3 规范:
   <https://www.w3.org/TR/epub-33/>
5. Calibre 官方 `ebook-convert` 手册:
   <https://manual.calibre-ebook.com/generated/en/ebook-convert.html>
6. Calibre 官方 DRM 说明:
   <https://manual.calibre-ebook.com/drm.html>
7. Calibre 源代码仓库:
   <https://github.com/kovidgoyal/calibre>
8. `mobi` 官方 README:
   <https://github.com/iscc/mobi>
9. `mobi` PyPI:
   <https://pypi.org/project/mobi/>
10. KindleUnpack 官方 README:
    <https://github.com/kevinhendricks/KindleUnpack>
11. Beautiful Soup 官方文档:
    <https://www.crummy.com/software/BeautifulSoup/bs4/doc/>
12. html2text 官方 README:
    <https://github.com/Alir3z4/html2text>
13. lxml 官方站点与许可证:
    <https://lxml.de/>

