"""x-article-studio 完整流水线编排器：格式预检、本地仿真预览、即梦批量出图与一键推草稿。"""

from __future__ import annotations

import argparse
import html
import json
import subprocess
import sys
from pathlib import Path

from gen_x_images import generate_one, load_cfg
from push_x_draft import parse_md, push as push_to_x

ROOT = Path(__file__).resolve().parent


def cmd_check(md_path: Path, as_json: bool = False) -> int:
    art = parse_md(md_path)
    errors = []
    warnings = []

    if not art["title"]:
        errors.append("缺少文章标题（请在 frontmatter 设置 title 或正文添加首个 # H1）。")
    if art["cover"] and not Path(art["cover"]).exists():
        errors.append(f"封面图不存在: {art['cover']}")
    for idx, img in enumerate(art["images"], start=1):
        if not Path(img["path"]).exists():
            errors.append(f"正文配图 #{idx} 不存在: {img['path']}")

    raw = md_path.read_text(encoding="utf-8")
    if "[^" in raw:
        warnings.append("检测到脚注语法 [^...]，X Articles 不支持原生脚注，建议改为行内链接。")
    if "<div" in raw.lower() or "<table" in raw.lower():
        warnings.append("检测到裸 HTML 标签，X Articles 编辑器可能会丢弃该块。")

    summary = {
        "file": str(md_path),
        "title": art["title"],
        "cover": art["cover"],
        "cover_exists": bool(art["cover"] and Path(art["cover"]).exists()),
        "blocks": art["blocks"],
        "content_images": len(art["images"]),
        "warnings": warnings,
        "errors": errors,
        "ok": len(errors) == 0,
    }
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"文章: {md_path}")
        print(f"标题: {art['title']}")
        print(f"封面: {art['cover'] or '无'} ({'存在' if summary['cover_exists'] else '缺失/无'})")
        print(f"正文块数: {art['blocks']} | 正文配图: {len(art['images'])}")
        for w in warnings:
            print(f"[告警] {w}")
        for e in errors:
            print(f"[错误] {e}")
        print("校验通过。" if summary["ok"] else "校验未通过，请先修复上方错误。")
    return 0 if summary["ok"] else 1


def cmd_preview(md_path: Path, open_browser: bool = True) -> int:
    art = parse_md(md_path)
    out = ROOT / ".build" / f"{md_path.parent.name}_preview.html"
    out.parent.mkdir(parents=True, exist_ok=True)

    cover_html = ""
    if art["cover"] and Path(art["cover"]).exists():
        cover_html = f'<div class="cover"><img src="{Path(art["cover"]).as_uri()}" alt="cover"></div>'

    imgs_html = ""
    if art["images"]:
        items = []
        for idx, m in enumerate(art["images"], start=1):
            p = Path(m["path"])
            tag = f'<img class="inline-img" src="{p.as_uri()}">' if p.exists() else "<em>文件缺失</em>"
            items.append(f'<li><b>配图 {idx}</b>（插入在第 {m["block_index"] + 1} 块后）<br>{tag}</li>')
        imgs_html = f'<section class="card"><h3>正文配图定位清单</h3><ol>{"".join(items)}</ol></section>'

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(art["title"])} - X 预览</title>
<style>
body {{ margin:0; padding:36px 20px 80px; background:#fff; color:#0f1419; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif; line-height:1.75; }}
.wrap {{ max-width:700px; margin:0 auto; }}
.badge {{ display:inline-block; padding:4px 12px; border-radius:999px; background:#eff3f4; color:#536471; font-size:12px; margin-bottom:16px; }}
.cover img {{ width:100%; aspect-ratio:5/2; object-fit:cover; border-radius:14px; margin-bottom:24px; }}
h1 {{ font-size:32px; line-height:1.28; font-weight:800; margin:0 0 22px; }}
article h2 {{ font-size:24px; margin:30px 0 12px; }}
article h3 {{ font-size:19px; margin:24px 0 10px; }}
article p, article li {{ font-size:17px; }}
article blockquote {{ margin:18px 0; padding:4px 0 4px 16px; border-left:3px solid #1d9bf0; color:#536471; }}
article a {{ color:#1d9bf0; text-decoration:none; }}
.card {{ margin-top:32px; padding:16px 20px; border-radius:12px; background:#f7f9f9; border:1px solid #eff3f4; }}
.inline-img {{ max-width:100%; max-height:260px; border-radius:8px; margin-top:8px; }}
</style></head><body><div class="wrap">
<div class="badge">X Articles 本地仿真预览 · {art["blocks"]} 块 · {len(art["images"])} 张配图</div>
{cover_html}
<h1>{html.escape(art["title"])}</h1>
<article>{art["html"]}</article>
{imgs_html}
</div></body></html>"""
    out.write_text(doc, encoding="utf-8")
    print(f"已生成本地预览页: {out}")
    if open_browser:
        subprocess.run(["open", str(out)], check=False)
    return 0


def cmd_batch_img(plan_path: Path, force: bool = False) -> int:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    cfg = load_cfg()
    default_style = plan.get("style") or cfg["default_style"]
    base_dir = plan_path.parent
    results = []

    for item in plan.get("items", []):
        out_path = (base_dir / item["out"]).resolve()
        if out_path.exists() and not force:
            print(f"[跳过] 目标图片已存在（如需重生成请加 --force）: {out_path}", flush=True)
            results.append({"slot": item.get("slot"), "output": str(out_path), "skipped": True})
            continue
        res = generate_one(
            cfg=cfg,
            prompt=item["prompt"],
            title=item.get("title") or item.get("slot", "X配图"),
            preset_name=item.get("preset", "article_inline"),
            style_name=item.get("style") or default_style,
            output_path=out_path,
        )
        results.append({"slot": item.get("slot"), **res})

    print(json.dumps({"ok": True, "generated": results}, ensure_ascii=False, indent=2))
    return 0


def cmd_ship(md_path: Path, cdp_url: str, force_img: bool = False) -> int:
    plan_path = md_path.parent / "image_plan.json"
    if plan_path.exists():
        print(f"检测到配图计划 {plan_path}，自动检查并补全缺失配图...", flush=True)
        cmd_batch_img(plan_path, force=force_img)
    rc = cmd_check(md_path)
    if rc != 0:
        return rc
    push_to_x(str(md_path), cdp_url=cdp_url)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(prog="pipeline", description="x-article-studio 流水线编排器")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_chk = sub.add_parser("check", help="校验 Markdown 格式与图片路径")
    p_chk.add_argument("article")
    p_chk.add_argument("--json", action="store_true")

    p_pre = sub.add_parser("preview", help="生成本地仿真 X Articles 预览页")
    p_pre.add_argument("article")
    p_pre.add_argument("--no-open", action="store_true")

    p_bat = sub.add_parser("batch-img", help="按 image_plan.json 批量调用即梦出图")
    p_bat.add_argument("plan")
    p_bat.add_argument("--force", action="store_true", help="强制重新生成已存在的图片")

    p_ship = sub.add_parser("ship", help="一键执行：补全配图 -> 格式预检 -> 推送 X 草稿箱")
    p_ship.add_argument("article")
    p_ship.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    p_ship.add_argument("--force-img", action="store_true")

    args = p.parse_args()
    if args.cmd == "check":
        return cmd_check(Path(args.article).resolve(), as_json=args.json)
    if args.cmd == "preview":
        return cmd_preview(Path(args.article).resolve(), open_browser=not args.no_open)
    if args.cmd == "batch-img":
        return cmd_batch_img(Path(args.plan).resolve(), force=args.force)
    if args.cmd == "ship":
        return cmd_ship(Path(args.article).resolve(), cdp_url=args.cdp_url, force_img=args.force_img)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
