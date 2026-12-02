"""x-article-studio 面向 AI Agent 的标准 Python SDK（强结构化返回、幂等状态、严格仅存草稿）。"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gen_x_images import generate_one, load_cfg
from pipeline import cmd_preview
from push_x_draft import parse_md, push as _push_raw


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _ok(action: str, data: dict[str, Any], next_steps: list[str] | None = None) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "ok": True,
        "action": action,
        "timestamp": _now_iso(),
        "data": data,
        "error": None,
        "next_steps": next_steps or [],
    }


def _err(action: str, code: str, message: str, detail: Any = None, next_steps: list[str] | None = None) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "ok": False,
        "action": action,
        "timestamp": _now_iso(),
        "data": None,
        "error": {
            "code": code,
            "message": message,
            "detail": detail,
        },
        "next_steps": next_steps or [],
    }


def get_tool_schema() -> dict[str, Any]:
    """返回项目配置、可用风格/比例枚举以及 AI 工具清单。"""
    cfg = load_cfg()
    manifest_path = ROOT / "schemas" / "tool_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    return _ok(
        "schema",
        {
            "project_root": str(ROOT),
            "default_style": cfg.get("default_style"),
            "styles": {k: v.get("name") for k, v in cfg.get("styles", {}).items()},
            "presets": cfg.get("presets", {}),
            "jimeng_model": cfg.get("jimeng", {}).get("model"),
            "jimeng_canvas_url": cfg.get("jimeng", {}).get("canvas_url"),
            "manifest": manifest,
        },
    )


def health_check(cdp_url: str = "http://127.0.0.1:9222") -> dict[str, Any]:
    """一键环境自检：校验虚拟环境、即梦 CLI 鉴权与积分、Chrome 9222 CDP 连通状态。"""
    cfg = load_cfg()
    jm_bin = cfg["jimeng"]["bin"]

    # 1. 检查 Chrome CDP
    cdp_ok = False
    cdp_tabs: list[str] = []
    cdp_error = None
    try:
        with urllib.request.urlopen(f"{cdp_url.rstrip('/')}/json/list", timeout=2.5) as resp:
            pages = json.loads(resp.read().decode("utf-8"))
            cdp_ok = True
            cdp_tabs = [p.get("url", "") for p in pages if p.get("type") == "page"]
    except Exception as exc:
        cdp_error = str(exc)

    # 2. 检查即梦 CLI 登录态与积分
    jm_ok = False
    jm_info: dict[str, Any] = {}
    jm_error = None
    try:
        proc = subprocess.run([jm_bin, "auth", "account", "--format", "json"], capture_output=True, text=True, timeout=15)
        if proc.returncode == 0 and proc.stdout.strip():
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
            jm_ok = bool(payload.get("ok"))
            d = payload.get("data", {})
            jm_info = {
                "display_name": d.get("displayName"),
                "is_vip": d.get("isVip"),
                "vip_level": d.get("vipLevel"),
                "available_credits": d.get("availableCredits"),
                "canvas_url": cfg["jimeng"].get("canvas_url"),
            }
        else:
            jm_error = (proc.stderr or proc.stdout).strip()
    except Exception as exc:
        jm_error = str(exc)

    next_steps: list[str] = []
    if not cdp_ok:
        next_steps.append("运行 `./xpub chrome` 启动已登录 X 的专用 Chrome（端口 9222）。")
    if not jm_ok:
        next_steps.append("运行 `dreamina-canvas auth login --format json` 完成即梦授权。")

    return _ok(
        "health",
        {
            "project_root": str(ROOT),
            "chrome_cdp": {"url": cdp_url, "ready": cdp_ok, "tabs": cdp_tabs[:8], "error": cdp_error},
            "jimeng_cli": {"bin": jm_bin, "ready": jm_ok, "account": jm_info, "error": jm_error},
            "all_ready": cdp_ok and jm_ok,
        },
        next_steps=next_steps,
    )


def create_article(
    slug: str,
    title: str,
    markdown_body: str,
    cover: str = "./assets/cover.png",
    tags: list[str] | None = None,
    style: str | None = None,
    image_plan_items: list[dict[str, Any]] | None = None,
    article_date: str | None = None,
    overwrite: bool = True,
) -> dict[str, Any]:
    """由 AI 直接传入正文与配图计划，落盘标准文章目录（index.md + image_plan.json + assets/）。"""
    clean_slug = slug.strip().lower().replace(" ", "-")
    day = article_date or date.today().isoformat()
    art_dir = ROOT / "articles" / f"{day}-{clean_slug}"
    assets_dir = art_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    md_path = art_dir / "index.md"
    if md_path.exists() and not overwrite:
        return _err("create-article", "ALREADY_EXISTS", f"文章文件已存在: {md_path}")

    tag_list = tags or ["思考", "笔记"]
    frontmatter = (
        "---\n"
        f'title: "{title.replace(chr(34), chr(39))}"\n'
        f'cover: "{cover}"\n'
        f"tags: {json.dumps(tag_list, ensure_ascii=False)}\n"
        'status: "draft"\n'
        'author: "Author"\n'
        f'created_at: "{day}"\n'
        "---\n\n"
    )
    body = markdown_body.lstrip()
    if not body.startswith("# "):
        body = f"# {title}\n\n{body}"
    md_path.write_text(frontmatter + body.rstrip() + "\n", encoding="utf-8")

    plan_path = art_dir / "image_plan.json"
    if image_plan_items is not None:
        cfg = load_cfg()
        plan_obj = {
            "style": style or cfg["default_style"],
            "items": image_plan_items,
        }
        plan_path.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return _ok(
        "create-article",
        {
            "article_dir": str(art_dir),
            "markdown_path": str(md_path),
            "image_plan_path": str(plan_path) if plan_path.exists() else None,
            "assets_dir": str(assets_dir),
        },
        next_steps=[
            f"调用 generate-images 生成配图（如有 image_plan.json）",
            f"调用 check 与 push-draft 推送到 X Articles 草稿箱",
        ],
    )


def check_article(md_path: str | Path) -> dict[str, Any]:
    """结构化校验 Markdown 排版与图片完整性。"""
    path = Path(md_path).expanduser().resolve()
    if not path.exists():
        return _err("check", "FILE_NOT_FOUND", f"找不到文章文件: {path}")

    art = parse_md(path)
    errors: list[str] = []
    warnings: list[str] = []
    missing_images: list[str] = []

    if not art["title"]:
        errors.append("缺少文章标题")
    if art["cover"] and not Path(art["cover"]).exists():
        errors.append(f"封面图不存在: {art['cover']}")
        missing_images.append(art["cover"])
    for idx, img in enumerate(art["images"], start=1):
        if not Path(img["path"]).exists():
            errors.append(f"正文配图 #{idx} 不存在: {img['path']}")
            missing_images.append(img["path"])

    raw = path.read_text(encoding="utf-8")
    if "[^" in raw:
        warnings.append("包含脚注语法 [^...]，X Articles 不支持原生脚注。")
    if "<div" in raw.lower() or "<table" in raw.lower():
        warnings.append("包含裸 HTML 标签，X Articles 可能会丢弃。")

    data = {
        "markdown_path": str(path),
        "title": art["title"],
        "cover": art["cover"],
        "cover_exists": bool(art["cover"] and Path(art["cover"]).exists()),
        "blocks": art["blocks"],
        "content_images": art["images"],
        "missing_images": missing_images,
        "warnings": warnings,
        "errors": errors,
    }
    if errors:
        return _err("check", "VALIDATION_FAILED", "文章校验未通过", detail=data)
    return _ok("check", data)


def generate_article_images(
    plan_path: str | Path,
    force: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """按 image_plan.json 批量调用即梦画布 CLI 生成配图（支持 dry_run 与幂等跳过）。"""
    path = Path(plan_path).expanduser().resolve()
    if not path.exists():
        return _err("generate-images", "FILE_NOT_FOUND", f"找不到配图计划: {path}")

    plan = json.loads(path.read_text(encoding="utf-8"))
    cfg = load_cfg()
    default_style = plan.get("style") or cfg["default_style"]
    base_dir = path.parent
    results: list[dict[str, Any]] = []

    for item in plan.get("items", []):
        out_path = (base_dir / item["out"]).resolve()
        style_name = item.get("style") or default_style
        preset_name = item.get("preset", "article_inline")
        if dry_run:
            results.append(
                {
                    "slot": item.get("slot"),
                    "preset": preset_name,
                    "style": style_name,
                    "output": str(out_path),
                    "exists": out_path.exists(),
                    "will_generate": force or (not out_path.exists()),
                }
            )
            continue

        if out_path.exists() and not force:
            results.append({"slot": item.get("slot"), "output": str(out_path), "skipped": True})
            continue

        # 捕获 stdout 进度信息重定向至 stderr，保持主 stdout 严格纯 JSON
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            res = generate_one(
                cfg=cfg,
                prompt=item["prompt"],
                title=item.get("title") or item.get("slot", "X配图"),
                preset_name=preset_name,
                style_name=style_name,
                output_path=out_path,
            )
        if buf.getvalue().strip():
            print(buf.getvalue().strip(), file=sys.stderr, flush=True)
        results.append({"slot": item.get("slot"), "skipped": False, **res})

    return _ok(
        "generate-images",
        {
            "plan_path": str(path),
            "dry_run": dry_run,
            "canvas_url": cfg["jimeng"].get("canvas_url"),
            "items": results,
        },
    )


def push_article_draft(
    md_path: str | Path,
    cdp_url: str = "http://127.0.0.1:9222",
    dry_run: bool = False,
) -> dict[str, Any]:
    """将本地文章推送到 X Articles 草稿箱（严格只存草稿，绝不发布）。"""
    chk = check_article(md_path)
    if not chk["ok"]:
        return chk
    if dry_run:
        return _ok("push-draft", {"dry_run": True, "cdp_url": cdp_url, "article": chk["data"]})

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            _push_raw(str(Path(md_path).resolve()), cdp_url=cdp_url)
    except Exception as exc:
        if buf.getvalue().strip():
            print(buf.getvalue().strip(), file=sys.stderr, flush=True)
        return _err(
            "push-draft",
            "PUSH_FAILED",
            str(exc),
            next_steps=["确认已运行 `./xpub chrome` 且 Chrome 中已登录 X 账号。"],
        )

    raw_out = buf.getvalue().strip()
    parsed: dict[str, Any] = {}
    for line in reversed(raw_out.splitlines()):
        pass
    # 提取最后一段 JSON 回执
    json_start = raw_out.rfind("{")
    if json_start != -1:
        try:
            parsed = json.loads(raw_out[json_start:])
        except json.JSONDecodeError:
            parsed = {"raw_log": raw_out}
    return _ok("push-draft", parsed)


def run_full_pipeline(spec: dict[str, Any]) -> dict[str, Any]:
    """AI 一站式完整流水线入口：建稿 -> 即梦批量生图 -> 校验 -> 本地预览 -> 推送 X 草稿箱。"""
    dry_run = bool(spec.get("dry_run", False))
    cdp_url = str(spec.get("cdp_url", "http://127.0.0.1:9222"))
    force_images = bool(spec.get("force_images", False))
    should_push = bool(spec.get("push_draft", True))
    build_preview = bool(spec.get("build_preview", True))

    stages: dict[str, Any] = {}

    # 阶段 1：如传入现有 markdown_path 则直接复用，否则根据 slug/title/markdown 创建新文章
    if spec.get("markdown_path"):
        md_path = Path(spec["markdown_path"]).expanduser().resolve()
        plan_path = Path(spec["image_plan_path"]).expanduser().resolve() if spec.get("image_plan_path") else (md_path.parent / "image_plan.json")
        stages["create_article"] = {"reused": True, "markdown_path": str(md_path)}
    else:
        required = ["slug", "title", "markdown"]
        missing = [k for k in required if not spec.get(k)]
        if missing:
            return _err("run-pipeline", "INVALID_INPUT", f"缺少必填字段: {', '.join(missing)}")
        created = create_article(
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
        if not created["ok"]:
            return created
        md_path = Path(created["data"]["markdown_path"])
        plan_path = Path(created["data"]["image_plan_path"]) if created["data"].get("image_plan_path") else (md_path.parent / "image_plan.json")
        stages["create_article"] = created["data"]

    # 阶段 2：按 image_plan.json 批量生图（支持幂等跳过与 dry_run）
    if plan_path.exists():
        img_res = generate_article_images(plan_path, force=force_images, dry_run=dry_run)
        if not img_res["ok"]:
            return _err("run-pipeline", "IMAGE_GEN_FAILED", "即梦配图生成失败", detail={"stages": stages, "error": img_res["error"]})
        stages["generate_images"] = img_res["data"]
    else:
        stages["generate_images"] = {"skipped": True, "reason": "no image_plan.json"}

    # 阶段 3：Markdown 与图片预检
    chk_res = check_article(md_path)
    if not chk_res["ok"] and not dry_run:
        return _err("run-pipeline", "CHECK_FAILED", "文章预检未通过", detail={"stages": stages, "check": chk_res["error"]})
    stages["check"] = chk_res["data"] if chk_res["ok"] else chk_res["error"]

    # 阶段 4：生成本地仿真预览页（不强制弹窗）
    if build_preview and not dry_run:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cmd_preview(md_path, open_browser=False)
        stages["preview"] = {"html_path": str(ROOT / ".build" / f"{md_path.parent.name}_preview.html")}

    # 阶段 5：推送至 X Articles 草稿箱（绝不自动发布）
    if should_push:
        push_res = push_article_draft(md_path, cdp_url=cdp_url, dry_run=dry_run)
        if not push_res["ok"]:
            return _err("run-pipeline", "PUSH_FAILED", "推送 X 草稿箱失败", detail={"stages": stages, "push_error": push_res["error"]}, next_steps=push_res.get("next_steps"))
        stages["push_draft"] = push_res["data"]
    else:
        stages["push_draft"] = {"skipped": True, "reason": "push_draft=false"}

    # 持久化任务状态（便于 AI 断点续跑与审计）
    state_file = md_path.parent / ".job_state.json"
    if not dry_run:
        state_file.write_text(
            json.dumps({"updated_at": _now_iso(), "markdown_path": str(md_path), "stages": stages}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return _ok(
        "run-pipeline",
        {
            "dry_run": dry_run,
            "markdown_path": str(md_path),
            "job_state_path": str(state_file) if state_file.exists() else None,
            "stages": stages,
        },
        next_steps=["草稿已保存在 X Articles 草稿箱，请人工预览确认后再点击发布。"] if (should_push and not dry_run) else [],
    )
