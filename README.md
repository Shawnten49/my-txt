# 个人小说网站

一个面向个人与可信小团队的本地小说阅读和管理站点，用于把散落在 TXT 文件夹、电子书和受支持来源站点的内容整理成可搜索、可分权限访问的统一书库。

项目采用本地优先的数据管理方式：元数据保存在本地数据库中，章节正文保存在受控目录中，并提供网页阅读、电子书导入、在线章节目录分析和后台下载任务。

## 主要技术栈

| 类别 | 技术 |
| --- | --- |
| 语言 | Python 3.9+ |
| Web 框架 | FastAPI、Uvicorn |
| 页面模板 | Jinja2 |
| 数据访问 | SQLAlchemy、Alembic |
| 默认数据库 | SQLite |
| 浏览器自动化 | Patchright、Chrome CDP |
| 电子书解析 | EbookLib、BeautifulSoup、lxml、mobi |
| 密码存储 | Argon2id |

## 核心功能

- 首页分页浏览小说，并按书名或作者搜索。
- 小说详情页展示作者、分类、章节数和字数等信息。
- 章节目录支持分页，阅读页支持单章和连续模式。
- 阅读页支持单章模式、连续模式、上一章和下一章导航。
- 支持柔和纸色、夜间暖暗两种护眼主题，以及字号、行距、阅读宽度和字体设置。
- 支持从按目录组织的 TXT 文件批量导入小说。
- 支持 TXT、EPUB、MOBI 和 AZW3 电子书预分析、确认与导入。
- 支持从当前已适配的来源站点分析目录，并通过后台任务逐章下载正文。
- 下载任务支持暂停、继续、失败重试和已成功章节保留。
- 支持标准书籍清单维护，以及对“作者不详”小说进行审核式作者匹配。
- 支持游客、普通用户、管理员三级角色和三级书籍访问权限。
- 支持小说搜索、章节查看、访问权限调整以及小说和正文资源删除。

## 项目结构

```text
.
├── app/
│   ├── routers/              # 页面与业务接口
│   ├── services/             # 导入、下载、阅读、权限等业务逻辑
│   ├── templates/            # Jinja2 页面模板
│   ├── static/               # CSS 与前端脚本
│   ├── data/                 # 内置标准书籍初始化数据
│   ├── auth.py               # 登录、角色与访问权限
│   ├── config.py             # 环境变量配置
│   ├── db.py                 # 数据库初始化
│   ├── main.py               # FastAPI 应用入口
│   └── models.py             # 数据模型
├── migrations/               # Alembic 数据库迁移
├── tests/                    # 自动化测试
├── docs/                     # 补充技术文档
├── start.sh                  # 后台启动脚本
├── stop.sh                   # 关闭脚本
└── pyproject.toml
```

根目录的 `data/` 和 `download/` 属于本地运行数据或导入源，默认不会进入 Git 仓库。

## 环境要求

- Python 3.9 或更高版本。
- 能够执行 Bash 脚本的终端。
- 使用在线下载功能时需要 Google Chrome。
- 转换 MOBI/AZW3 时建议安装 Calibre；Calibre 不可用时，系统会尝试直接解析无 DRM 文件。

## 快速开始

### 1. 获取代码

```bash
git clone https://github.com/Shawnten49/my-txt.git
cd my-txt
```

### 2. 创建虚拟环境并安装依赖

启动脚本默认使用项目根目录下的 `.venv`：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
```

### 3. 初始化数据库

```bash
novel-site init-db
```

该命令会执行数据库迁移，并初始化“作者不详”“未分类”、标准书籍清单和管理员账号。

首次启动会创建管理员账号：

```text
用户名：admin
密码：shawn88
```

请在任何非纯本机环境中先修改默认密码。

### 4. 启动网站

```bash
./start.sh
```

默认地址：

```text
http://127.0.0.1:8000
```

关闭网站：

```bash
./stop.sh
```

以前台模式启动：

```bash
NOVEL_FOREGROUND=1 ./start.sh
```

发布到局域网：

```bash
./start.sh --lan
```

`--lan` 会监听 `0.0.0.0` 并尝试输出本机局域网地址。局域网模式会暴露登录和管理入口，请仅在可信网络中使用。

开发模式也可以直接启动：

```bash
uvicorn app.main:app --reload
```

## 导入 TXT 小说

默认导入源目录是项目根目录下的 `download/`。目录中的每个子目录会被视为一本小说，TXT 文件名需要以章节序号开头。

示例：

```text
download/
└── 示例小说/
    ├── 1.开端.txt
    ├── 2.发展.txt
    └── 10.结局.txt
```

先执行空跑检查：

```bash
novel-site import-library --source download --dry-run
```

确认结果后正式导入：

```bash
novel-site import-library --source download
```

也可以指定其他导入目录：

```bash
novel-site import-library --source /path/to/books
```

导入后的正文会复制到受控目录：

```text
data/content/books/<book_id>/
```

重复执行导入不会重复创建同一本小说或同一章节，并会更新章节正文和统计信息。

## 网页功能入口

| 路径 | 用途 |
| --- | --- |
| `/` | 小说首页、搜索与分页 |
| `/books/{book_id}` | 小说详情与章节目录 |
| `/books/{book_id}/chapters/{chapter_id}` | 单章阅读 |
| `/books/{book_id}/chapters/{chapter_id}?mode=continuous` | 连续阅读 |
| `/exclusive-books` | 管理员专属小说 |
| `/downloads` | 下载任务列表 |
| `/downloads/new` | 新建在线下载任务 |
| `/ebooks/import/new` | 导入电子书 |
| `/base-data/books` | 标准书籍与作者分析 |
| `/manage/books` | 小说管理 |
| `/accounts` | 账号管理 |
| `/login` | 登录 |

下载任务、电子书导入、基础数据、小说管理和账号管理仅管理员可访问。

### 搜索示例

按书名或作者搜索公开或登录级小说：

```text
http://127.0.0.1:8000/?q=作者名
```

在专属小说页面中搜索：

```text
http://127.0.0.1:8000/exclusive-books?q=书名
```

首页和专属页面会分别应用各自的访问级别限制。

## 在线目录分析与下载

进入 `/downloads/new`，输入受支持站点的小说详情页地址，选择书籍访问权限，然后分析目录。确认目录后，系统会创建下载任务，由后台线程逐章抓取并入库。

当前来源策略：

- `18mh`：小说详情页、章节目录与正文。
- `xbookcn_blogger`：Blogger 标签页、文章页、分页目录和正文。

分析结果保存在 `data/download_drafts/`，过期时间由 `ANALYSIS_TTL_SECONDS` 控制。

系统默认使用独立 Chrome 数据目录和 CDP 地址 `http://127.0.0.1:9333`。如果 CDP 不可用，会尝试自动启动本机 Chrome。

如目标站点要求 Cloudflare 等人机验证，请在专用 Chrome 窗口中手动完成验证后重试。项目不会自动绕过站点验证。

请仅下载和保存你有权处理的内容，并遵守来源站点的使用规则。

## 电子书导入

进入 `/ebooks/import/new` 上传电子书，系统会：

1. 保存源文件并计算 SHA-256，避免同一文件重复导入。
2. 解析书籍元数据、目录和章节。
3. 支持从合并文本中预分析多本书。
4. 在确认页选择需要导入的书籍。
5. 生成小说、章节 TXT 和章节记录。

支持格式：

```text
.txt
.epub
.mobi
.azw3
```

MOBI/AZW3 优先通过 Calibre 转换为临时 EPUB；Calibre 不可用时尝试直接解析无 DRM 文件。带 DRM 的电子书不受支持。

## 访问权限与角色

| `access_level` | 可见范围 |
| --- | --- |
| `0` | 所有人 |
| `1` | 登录用户和管理员 |
| `2` | 仅管理员 |

游客只能浏览和搜索公开小说。普通用户可以访问公开和登录级小说。管理员普通首页只展示 `0`、`1` 级小说，`2` 级小说通过“专属小说”入口访问。

权限不仅在页面入口校验，也会在小说详情、章节阅读和章节阅读接口中再次校验。

## 章节阅读接口

公开小说可以通过以下接口读取章节内容：

```bash
curl "http://127.0.0.1:8000/api/books/1/chapters/1"
```

返回内容包含小说信息、章节信息、正文段落、上一章、下一章和所属目录页。登录级和管理员专属小说需要使用已登录的浏览器会话 Cookie。

## 数据一致性检查

项目不在数据库中使用外键，关联完整性由应用层维护。可以定期执行：

```bash
novel-site check-integrity
```

清理可安全自动修复的孤儿关联：

```bash
novel-site check-integrity --fix
```

## 配置说明

应用直接读取进程环境变量，**不会自动加载 `.env` 文件**。`.env.example` 仅用于查看可用变量和默认值。

可以在启动前通过 shell 或部署平台注入环境变量：

```bash
export NOVEL_PORT=8080
export AUTH_COOKIE_SECURE=false
./start.sh
```

主要配置：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///<项目目录>/data/app.db` | 数据库连接地址 |
| `CONTENT_ROOT` | `<项目目录>/data/content` | 章节正文根目录 |
| `DOWNLOAD_DRAFTS_ROOT` | `<项目目录>/data/download_drafts` | 下载分析草稿目录 |
| `CHROME_USER_DATA_DIR` | `<项目目录>/data/chrome-profile` | 专用 Chrome 数据目录 |
| `EBOOK_IMPORT_ROOT` | `<项目目录>/data/ebook_imports` | 电子书导入工作目录 |
| `NOVELS_PAGE_SIZE` | `20` | 首页每页小说数 |
| `CHAPTERS_PAGE_SIZE` | `150` | 目录每页章节数 |
| `DOWNLOADS_PAGE_SIZE` | `20` | 下载任务每页数量 |
| `DOWNLOAD_ITEMS_PAGE_SIZE` | `50` | 下载章节明细每页数量 |
| `ANALYSIS_PAGE_SIZE` | `100` | 目录分析预览每页数量 |
| `DOWNLOAD_WORKER_ENABLED` | `true` | 是否启用下载后台线程 |
| `DOWNLOAD_POLL_SECONDS` | `1.5` | 下载队列轮询间隔 |
| `DOWNLOAD_MAX_ATTEMPTS` | `3` | 单章最大尝试次数 |
| `DOWNLOAD_RETRY_BASE_SECONDS` | `1.5` | 下载重试基础等待时间 |
| `DOWNLOAD_REQUEST_DELAY_SECONDS` | `0.3` | 章节请求间隔 |
| `ANALYSIS_TTL_SECONDS` | `7200` | 分析草稿有效期 |
| `PATCHRIGHT_CDP_URL` | `http://127.0.0.1:9333` | Chrome CDP 地址 |
| `PATCHRIGHT_TIMEOUT_MS` | `60000` | 浏览器操作超时 |
| `CHROME_EXECUTABLE` | macOS Chrome 默认路径 | Chrome 可执行文件 |
| `MANAGEMENT_ENABLED` | `true` | 是否启用小说管理 |
| `MANAGEMENT_BOOKS_PAGE_SIZE` | `20` | 小说管理每页数量 |
| `MANAGEMENT_CHAPTERS_PAGE_SIZE` | `100` | 章节管理每页数量 |
| `STANDARD_BOOKS_PAGE_SIZE` | `20` | 标准书籍每页数量 |
| `AUTHOR_ANALYSIS_WORKER_ENABLED` | `true` | 是否启用作者分析线程 |
| `AUTHOR_ANALYSIS_POLL_SECONDS` | `1.5` | 作者分析轮询间隔 |
| `EBOOK_IMPORT_WORKER_ENABLED` | `true` | 是否启用电子书导入线程 |
| `EBOOK_IMPORT_POLL_SECONDS` | `1.5` | 电子书导入轮询间隔 |
| `EBOOK_IMPORT_MAX_FILE_SIZE` | `314572800` | 电子书最大文件字节数 |
| `EBOOK_IMPORT_MAX_CHAPTERS` | `5000` | 单文件最大章节数 |
| `EBOOK_IMPORT_ANALYSIS_PAGE_SIZE` | `100` | 导入预览每页章节数 |
| `CALIBRE_EXECUTABLE` | macOS Calibre 默认路径 | `ebook-convert` 路径 |
| `AUTH_SESSION_COOKIE` | `novel_session` | 登录会话 Cookie 名称 |
| `AUTH_SESSION_SECONDS` | `604800` | 登录会话有效期 |
| `AUTH_COOKIE_SECURE` | `false` | 是否仅通过 HTTPS 发送登录 Cookie |

启动脚本变量：

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `NOVEL_HOST` | `127.0.0.1` | 监听地址 |
| `NOVEL_PORT` | `8000` | 监听端口 |
| `NOVEL_FOREGROUND` | `0` | 设为 `1` 时以前台模式启动 |

## 本地数据与备份

默认运行数据位于：

```text
data/
├── app.db
├── content/
├── download_drafts/
├── chrome-profile/
└── ebook_imports/
```

这些文件已被 `.gitignore` 排除。

备份时至少同时保存：

```text
data/app.db
data/content/
```

SQLite 使用 WAL 模式。在线备份数据库时，建议使用 SQLite 的备份命令，而不是只复制正在写入的数据库文件。

## 测试

```bash
source .venv/bin/activate
pytest
```

## 贡献指南

1. 创建独立分支完成修改。
2. 保持现有代码风格，并为行为变化补充测试。
3. 提交前运行完整测试。
4. 不要提交 `data/`、`download/`、`.env`、密钥文件或本地电子书。
5. 在 Pull Request 中说明变更目的、行为影响和验证方式。

## 开源协议

本项目采用 [Apache License 2.0](LICENSE)。
