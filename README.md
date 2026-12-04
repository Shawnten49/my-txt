# 个人小说网站

一个使用 FastAPI、SQLAlchemy 和 Jinja2 构建的个人小说阅读站。小说元数据保存在数据库中，章节正文继续保存在受控的 TXT 文件目录里。

## 功能

- 首页分页展示全部小说。
- 小说详情页展示作者、分类、字数、章节数等信息。
- 章节目录分页加载，并标记空章节或缺失章节。
- 阅读页顶部和底部均提供上一章、目录、下一章导航。
- 上一章、下一章会跳过没有正文的章节。
- 阅读页支持单章模式和连续模式；连续模式接近章节末尾时自动加载下一章。
- 阅读页支持柔和纸色、夜间暖暗护眼主题，以及字号、行距和阅读宽度调节。
- 导入命令可重复执行，不会重复创建小说或章节。
- TXT 正文只通过应用读取，不直接暴露为静态文件。
- 下载任务支持 URL 分析、分页、搜索和后台章节入库。
- 下载分析由 Patchright 通过本机 Chrome 的 CDP 端口完成。
- 数据库不使用外键，关联完整性由应用事务和检查命令维护。
- 小说管理支持分页搜索、章节查看和资源清理删除。
- 支持 TXT、EPUB、MOBI、AZW3 电子书预分析、确认和章节导入。
- 支持标准书籍清单维护，以及无作者小说的审核式作者匹配。
- 支持游客、普通用户、管理员三级权限，以及书籍访问级别控制。

## 环境要求

- Python 3.9 或更高版本

## 安装

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
```

## 初始化与导入

先应用数据库迁移：

```bash
source .venv/bin/activate
alembic upgrade head
```

再检查导入结果：

```bash
python -m app.cli import-library --source download --dry-run
```

正式导入：

```bash
python -m app.cli import-library --source download
```

导入器会把正文规范化后复制到 `data/content/books/<book_id>/`。原始 `download` 目录不会被修改。

## 启动

后台启动：

```bash
./start.sh
```

关闭：

```bash
./stop.sh
```

脚本默认监听 `127.0.0.1:8000`，日志保存在 `.run/novel-site.log`。如果需要修改监听地址或端口：

```bash
NOVEL_HOST=0.0.0.0 NOVEL_PORT=8080 ./start.sh
```

发布到局域网：

```bash
./start.sh --lan
```

`--lan` 会监听 `0.0.0.0`，启动后输出本机地址和检测到的局域网 IPv4 访问地址。如果服务已经在运行，需要先执行 `./stop.sh`，再以局域网模式启动。

局域网模式会允许同一网络中的设备访问小说管理和删除功能，请只在可信网络中启用。

开发时也可以在前台启动：

```bash
source .venv/bin/activate
uvicorn app.main:app --reload
```

打开 <http://127.0.0.1:8000>。

## 连续阅读

任意章节地址增加 `?mode=continuous` 即可启用连续模式，例如：

```text
/books/1/chapters/1?mode=continuous
```

连续模式通过 `/api/books/<book_id>/chapters/<chapter_id>` 按需读取章节，滚动接近页面底部时自动追加下一章。自动跳过的无正文章节与普通模式一致，加载失败时可重试或手动打开下一章。

## 护眼阅读

阅读页的“护眼模式”按钮可打开阅读设置：

- 柔和纸色和夜间暖暗两套低疲劳主题。
- 16–24px 字号、1.7–2.3 行距调节。
- 舒适、标准、宽屏三种阅读宽度。
- 宋体系或黑体系字体。
- 自动入夜和 45 分钟休息提醒。

设置保存在浏览器 `localStorage`，不会写入数据库。连续模式中后续追加的章节会自动继承当前护眼设置。

## 下载任务

启动脚本会先执行数据库迁移，再启动网站和后台下载线程：

```bash
./start.sh
```

访问 `/downloads`，粘贴小说详情页地址并分析目录。确认后点击“开始任务”，后台线程会：

1. 创建或更新来源小说。
2. 按顺序抓取章节正文。
3. 将正文保存到 `data/content/books/<book_id>/`。
4. 创建 `book_item` 并回写下载明细状态。

系统默认使用独立 Chrome 用户目录和 CDP 地址 `http://127.0.0.1:9333`。如果该端口没有 Chrome，首次分析或下载时会自动启动本机 Chrome。

分析草稿保存在 `data/download_drafts/`，默认两小时后过期。

当前来源策略：

- `18mh`：根据小说详情页提取章节目录和正文；输入章节 URL 时会自动转换为对应小说详情页。
- `xbookcn_blogger`：支持 Blogger 标签页、文章页和“较旧文章”翻页，自动识别章节目录并过滤内容简介等非章节文章。

不同站点的 URL 识别、目录提取和正文提取位于独立策略类中，下载线程会使用任务保存的策略名继续抓取，不依赖通用流程中的站点分支。

下载任务列表支持：

- 下载中任务协作式暂停。
- 暂停任务继续执行，并保留已经成功的章节。
- 失败任务重试，只重新排队失败、中断和未开始的章节。

任务每次进入下载执行都会生成独立运行令牌。暂停后快速继续时，上一轮延迟返回的请求不会写入新的执行轮次。

## 电子书导入

顶部“导入电子书”入口进入 `/ebooks/import/new`，支持：

- TXT 单书导入及常见多书合并文本拆分。
- EPUB 元数据、spine、TOC 和章节正文提取。
- 多层 EPUB TOC 会按文档路径合并父标题与首个同页子项，并按 fragment 切分同页章节。
- MOBI/AZW3 优先使用 Calibre 转换为临时 EPUB。
- Calibre 不可用时使用 `mobi`/KindleUnpack 直接解包无 DRM 文件。
- 预分析后修改候选书名、选择要导入的书籍。
- 确认后生成小说、章节 TXT 和 `book_item`。
- 源文件 SHA-256 幂等，同一文件不会重复创建导入任务。
- 当前版本不推断电子书作者，生成小说统一关联“作者不详”。

导入流程使用 `ebook_import`、`ebook_import_book`、`ebook_import_item` 三张表，均不使用数据库外键。章节正文在预分析阶段暂存于 `data/ebook_imports/`。

当前项目使用 Python 3.9，因此使用兼容的 EbookLib 0.20。升级至 Python 3.10+ 后可升级 EbookLib 0.21。带 DRM 的电子书不支持转换。

## 基础数据与作者分析

顶部“基础数据管理”入口进入 `/base-data/books`：

- 初始加载 79 本标准书籍，按规范化书名幂等初始化。
- 支持书名、国家、作者、译者和别名搜索。
- 支持新增和修改标准书籍。
- “分析书籍作者”只分析 `author_id=0` 的小说。
- 精确匹配会预选，相似匹配作为建议展示，必须由用户审核。
- 用户确认后才创建缺失作者，并回写 `book.author_id`。

分析运行和逐书审核结果保存在 `book_author_analysis_run` 与 `book_author_analysis_item`，均不使用数据库外键。

## 登录与访问权限

系统初始化管理员账号：

```text
用户名：admin
密码：shawn88
```

密码仅以 Argon2id 哈希保存。首次登录后建议修改初始密码。

访问级别：

- `0`：所有人可见。
- `1`：登录用户可见。
- `2`：管理员专属。

游客首页只显示公开小说；普通用户可见公开和登录级小说；管理员的普通首页只显示 0、1 级，2 级小说通过首页黑金“专属小说”入口进入。

下载任务、导入电子书、基础数据管理、小说管理和账号管理全部要求管理员权限。

## 配置

可以通过环境变量覆盖默认配置：

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `DATABASE_URL` | `sqlite:///<项目目录>/data/app.db` | SQLAlchemy 数据库地址 |
| `CONTENT_ROOT` | `<项目目录>/data/content` | 受控正文目录 |
| `NOVELS_PAGE_SIZE` | `20` | 首页每页小说数 |
| `CHAPTERS_PAGE_SIZE` | `150` | 目录每页章节数 |
| `DOWNLOADS_PAGE_SIZE` | `20` | 下载任务列表每页数 |
| `DOWNLOAD_ITEMS_PAGE_SIZE` | `50` | 下载章节明细每页数 |
| `ANALYSIS_PAGE_SIZE` | `100` | 分析结果每页章节数 |
| `DOWNLOAD_WORKER_ENABLED` | `true` | 是否启动后台下载线程 |
| `PATCHRIGHT_CDP_URL` | `http://127.0.0.1:9333` | 专用 Chrome CDP 地址 |
| `CHROME_USER_DATA_DIR` | `data/chrome-profile` | Chrome 独立用户目录 |
| `MANAGEMENT_ENABLED` | `true` | 是否启用小说管理模块 |
| `MANAGEMENT_BOOKS_PAGE_SIZE` | `20` | 小说管理每页数量 |
| `MANAGEMENT_CHAPTERS_PAGE_SIZE` | `100` | 管理页章节每页数量 |
| `EBOOK_IMPORT_ROOT` | `data/ebook_imports` | 电子书上传及暂存目录 |
| `EBOOK_IMPORT_WORKER_ENABLED` | `true` | 是否启动电子书导入线程 |
| `EBOOK_IMPORT_MAX_FILE_SIZE` | `314572800` | 上传文件大小上限 |
| `EBOOK_IMPORT_MAX_CHAPTERS` | `5000` | 单文件最大章节数 |
| `EBOOK_IMPORT_ANALYSIS_PAGE_SIZE` | `100` | 章节预览每页数量 |
| `CALIBRE_EXECUTABLE` | Calibre 默认安装路径 | `ebook-convert` 可执行文件 |
| `STANDARD_BOOKS_PAGE_SIZE` | `20` | 基础数据每页数量 |
| `AUTHOR_ANALYSIS_WORKER_ENABLED` | `true` | 是否启用作者分析线程 |
| `AUTHOR_ANALYSIS_POLL_SECONDS` | `1.5` | 作者分析轮询间隔 |
| `AUTH_SESSION_COOKIE` | `novel_session` | 登录会话 Cookie 名 |
| `AUTH_SESSION_SECONDS` | `604800` | 登录会话有效期 |
| `AUTH_COOKIE_SECURE` | `false` | HTTPS 部署时应设为 `true` |

如果目标站点显示 Cloudflare 安全验证，请在专用 Chrome 窗口中手动完成验证后重新分析。系统不会自动绕过站点验证。

## 小说管理

顶部“小说管理”入口进入 `/manage/books`，支持：

- 按书名、原始名称、作者或来源 URL 搜索小说。
- 分页查看章节，并按章节名、序号、来源或正文地址搜索。
- 通过自定义确认框删除某本小说及其全部章节、分类关联、关联下载任务和 TXT 正文。

删除操作使用 CSRF 校验，并在数据库事务失败时尝试恢复隔离文件。仍有未开始或下载中的关联任务时会拒绝删除。

## 测试

```bash
source .venv/bin/activate
pytest
```

## 数据结构

- `book`：小说主表。
- `book_item`：章节目录与正文文件地址。
- `author`：作者，其中 `id=0` 固定表示“作者不详”。
- `category`：小说分类。
- `book_category`：小说与分类的多对多关联。
- `download_main`：下载任务主表。
- `download_item`：下载章节明细表。

正文文件路径始终按相对路径保存。读取时会规范化路径并确认目标仍位于 `CONTENT_ROOT` 内。

所有表均不使用数据库外键。删除、关联写入和中断恢复等行为由应用服务层负责。

## 数据一致性检查

```bash
source .venv/bin/activate
python -m app.cli check-integrity
```

确认报告无误后，可清理能够自动修复的孤儿关联：

```bash
python -m app.cli check-integrity --fix
```

## 备份

备份时应同时保存 `data/app.db` 与 `data/content/`。SQLite 使用 WAL 模式，在线备份数据库时建议使用 SQLite 的备份命令。

