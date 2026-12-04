from __future__ import annotations

import argparse
import dataclasses
from pathlib import Path
from typing import List, Optional

from alembic import command
from alembic.config import Config

from app.config import PROJECT_ROOT, Settings
from app.db import create_database_engine, create_session_factory, init_database
from app.services.integrity import check_integrity, fix_integrity
from app.services.importer import ImportReport, import_library


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="个人小说网站管理命令")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-db", help="初始化数据库和基础数据")
    init_parser.add_argument("--database-url", default=None, help="SQLAlchemy 数据库地址")

    import_parser = subparsers.add_parser("import-library", help="导入目录中的小说")
    import_parser.add_argument(
        "--source",
        type=Path,
        default=PROJECT_ROOT / "download",
        help="包含小说文件夹的源目录",
    )
    import_parser.add_argument(
        "--content-root",
        type=Path,
        default=None,
        help="网站管理的正文根目录",
    )
    import_parser.add_argument("--database-url", default=None, help="SQLAlchemy 数据库地址")
    import_parser.add_argument(
        "--dry-run", action="store_true", help="只检查并输出导入结果，不写入数据库"
    )

    integrity_parser = subparsers.add_parser(
        "check-integrity", help="检查应用层逻辑关联的一致性"
    )
    integrity_parser.add_argument(
        "--fix", action="store_true", help="清理可安全修复的孤儿关联"
    )
    integrity_parser.add_argument(
        "--database-url", default=None, help="SQLAlchemy 数据库地址"
    )
    return parser


def _settings_for_args(args: argparse.Namespace) -> Settings:
    settings = Settings()
    replacements = {}
    if getattr(args, "database_url", None):
        replacements["database_url"] = args.database_url
    if getattr(args, "content_root", None):
        replacements["content_root"] = args.content_root.expanduser().resolve()
    if replacements:
        settings = dataclasses.replace(settings, **replacements)
    return settings


def _upgrade_database(settings: Settings) -> None:
    config = Config(str(settings.project_root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", settings.database_url)
    command.upgrade(config, "head")


def _print_report(report: ImportReport) -> None:
    mode = "空跑检查" if report.dry_run else "导入完成"
    print(f"{mode}：共 {len(report.book_names)} 本小说")
    print(f"  新建小说：{report.books_created}")
    print(f"  更新小说：{report.books_updated}")
    print(f"  新建章节：{report.chapters_created}")
    print(f"  更新章节：{report.chapters_updated}")
    print(f"  空章节：{report.empty_chapters}")
    print(f"  标记缺失章节：{report.missing_chapters}")
    print(f"  忽略文件：{report.ignored_files}")
    for warning in report.warnings:
        print(f"  提醒：{warning}")


def run(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    settings = _settings_for_args(args)
    settings.ensure_directories()
    engine = create_database_engine(settings.database_url)
    _upgrade_database(settings)
    init_database(engine)

    if args.command == "init-db":
        print(f"数据库已初始化：{settings.database_url}")
        return 0

    if args.command == "import-library":
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            report = import_library(
                session=session,
                source_root=args.source,
                content_root=settings.content_root,
                dry_run=args.dry_run,
            )
        _print_report(report)
        return 0

    if args.command == "check-integrity":
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            issues = check_integrity(session)
            if not issues:
                print("数据一致性检查通过，没有发现孤儿关联")
                return 0
            for issue in issues:
                print(f"{issue.message}：{issue.count} 条")
            if args.fix:
                fix_integrity(session)
                remaining = check_integrity(session)
                print(f"自动修复完成，剩余问题：{len(remaining)} 项")
                return 0 if not remaining else 1
            print("使用 --fix 可以清理可自动修复的孤儿关联")
            return 1

    parser.error("未知命令")
    return 2


def main() -> None:
    raise SystemExit(run())


if __name__ == "__main__":
    main()
