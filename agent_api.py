"""x-article-studio 面向 AI Agent 的严格 JSON CLI 网关（stdout 仅输出 JSON，日志走 stderr）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from x_article_studio.sdk import (
    check_article,
    create_article,
    generate_article_images,
    get_tool_schema,
    health_check,
    push_article_draft,
    run_full_pipeline,
)


def _read_json_input(file_arg: str | None) -> dict:
    if file_arg and file_arg != "-":
        return json.loads(Path(file_arg).expanduser().read_text(encoding="utf-8"))
    raw = sys.stdin.read().strip()
    if not raw:
        raise ValueError("未提供 JSON 输入（请传 --payload-file <path> 或通过 stdin 管道输入）。")
    return json.loads(raw)


def _emit(result: dict) -> int:
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    if result.get("ok"):
        return 0
    code = (result.get("error") or {}).get("code", "")
    if code in {"INVALID_INPUT", "VALIDATION_FAILED", "FILE_NOT_FOUND", "ALREADY_EXISTS"}:
        return 2
    if code in {"PUSH_FAILED", "IMAGE_GEN_FAILED"}:
        return 10
    return 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="xpub agent", description="AI Agent 标准 JSON 调用接口")
    sub = p.add_subparsers(dest="action", required=True)

    p_health = sub.add_parser("health", help="检查 Chrome CDP 与即梦 CLI 就绪状态")
    p_health.add_argument("--cdp-url", default="http://127.0.0.1:9222")

    sub.add_parser("schema", help="输出风格枚举、预设与 AI 工具清单")

    p_create = sub.add_parser("create-article", help="从 JSON 载荷创建标准文章目录与配图计划")
    p_create.add_argument("--payload-file", default="-", help="JSON 文件路径，或 '-' 从 stdin 读取")

    p_check = sub.add_parser("check", help="结构化校验 Markdown 与图片完整性")
    p_check.add_argument("article")

    p_gen = sub.add_parser("generate-images", help="按 image_plan.json 批量调用即梦出图")
    p_gen.add_argument("plan")
    p_gen.add_argument("--force", action="store_true")
    p_gen.add_argument("--dry-run", action="store_true")

    p_push = sub.add_parser("push-draft", help="推送文章到 X Articles 草稿箱（绝不发布）")
    p_push.add_argument("article")
    p_push.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    p_push.add_argument("--dry-run", action="store_true")

    p_run = sub.add_parser("run-pipeline", help="一站式全流程执行（建稿 -> 生图 -> 校验 -> 预览 -> 推草稿）")
    p_run.add_argument("--payload-file", default="-", help="JSON 规格文件路径，或 '-' 从 stdin 读取")
    p_run.add_argument("--dry-run", action="store_true", help="覆盖启用预演模式，不消耗积分、不推草稿")

    args = p.parse_args(argv)

    if args.action == "health":
        return _emit(health_check(cdp_url=args.cdp_url))
    if args.action == "schema":
        return _emit(get_tool_schema())
    if args.action == "create-article":
        spec = _read_json_input(args.payload_file)
        return _emit(
            create_article(
                slug=spec["slug"],
                title=spec["title"],
                markdown_body=spec["markdown"],
                cover=spec.get("cover", "./assets/cover.png"),
                tags=spec.get("tags"),
                style=spec.get("style"),
                image_plan_items=spec.get("image_plan"),
                article_date=spec.get("date"),
                overwrite=bool(spec.get("overwrite", True)),
            )
        )
    if args.action == "check":
        return _emit(check_article(args.article))
    if args.action == "generate-images":
        return _emit(generate_article_images(args.plan, force=args.force, dry_run=args.dry_run))
    if args.action == "push-draft":
        return _emit(push_article_draft(args.article, cdp_url=args.cdp_url, dry_run=args.dry_run))
    if args.action == "run-pipeline":
        spec = _read_json_input(args.payload_file)
        if args.dry_run:
            spec["dry_run"] = True
        return _emit(run_full_pipeline(spec))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
