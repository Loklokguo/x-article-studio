import argparse
import json
import subprocess
import sys
from pathlib import Path
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parent

def load_cfg():
    return yaml.safe_load((ROOT / "config" / "x_visual_style.yaml").read_text(encoding="utf-8"))

def run_cli(args):
    proc = subprocess.run(args, capture_output=True, text=True)
    out = proc.stdout.strip()
    if not out:
        raise RuntimeError(f"CLI 无输出 (exit={proc.returncode}): {proc.stderr.strip()}")
    # 兼容多行 JSON 事件输出，取最后一条 JSON 对象
    lines = [ln for ln in out.splitlines() if ln.strip().startswith("{")]
    data = json.loads(lines[-1]) if lines else json.loads(out)
    if proc.returncode != 0 or not data.get("ok", False):
        raise RuntimeError(f"CLI 返回失败 (exit={proc.returncode}):\n{json.dumps(data, ensure_ascii=False, indent=2)}")
    return data

def find_key(obj, keys):
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for v in obj.values():
            found = find_key(v, keys)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = find_key(item, keys)
            if found:
                return found
    return None

def center_crop_5_2(img_path: Path, target_w: int = 1500, target_h: int = 600):
    img = Image.open(img_path)
    w, h = img.size
    target_ratio = target_w / target_h
    cur_ratio = w / h
    if cur_ratio > target_ratio:
        new_w = int(h * target_ratio)
        left = (w - new_w) // 2
        box = (left, 0, left + new_w, h)
    else:
        new_h = int(w / target_ratio)
        top = (h - new_h) // 2
        box = (0, top, w, top + new_h)
    cropped = img.crop(box).resize((target_w, target_h), Image.Resampling.LANCZOS)
    cropped.save(img_path, format="PNG")

def generate_one(cfg, prompt: str, title: str, preset_name: str, style_name: str, output_path: Path):
    jm = cfg["jimeng"]
    preset = cfg["presets"][preset_name]
    style = cfg["styles"][style_name]
    full_prompt = f"{prompt.strip()}{style['suffix']}"

    print(f"[1/3] 提交即梦生图节点: {title} ({preset['ratio']}, {jm['model']}, 风格={style['name']})", flush=True)
    create_res = run_cli([
        jm["bin"], "node", "create", "image",
        "--project-id", jm["project_id"],
        "--mode", "t2i",
        "--model", jm["model"],
        "--ratio", preset["ratio"],
        "--resolution", jm["resolution"],
        "--count", "1",
        "--prompt", full_prompt,
        "--title", title,
        "--run", "--non-interactive", "--format", "json",
    ])
    submit_id = find_key(create_res.get("data", {}), ["submitId", "submit_id"])
    if not submit_id:
        raise RuntimeError(f"未获取到 submitId，原始返回:\n{json.dumps(create_res, ensure_ascii=False, indent=2)}")

    print(f"[2/3] 任务已提交，等待即梦生成完成...", flush=True)
    wait_res = run_cli([
        jm["bin"], "operation", "wait", submit_id,
        "--project-id", jm["project_id"],
        "--format", "json",
    ])
    resource_id = find_key(wait_res.get("data", {}), ["selectedResourceId", "resourceId", "resource_id"])
    if not resource_id:
        raise RuntimeError(f"未获取到 resourceId，原始返回:\n{json.dumps(wait_res, ensure_ascii=False, indent=2)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(output_path.stem + ".__tmp__" + output_path.suffix)
    if tmp_path.exists():
        tmp_path.unlink()
    print(f"[3/3] 下载图片到 {output_path}", flush=True)
    run_cli([
        jm["bin"], "resource", "download", resource_id,
        "--project-id", jm["project_id"],
        "--output", str(tmp_path),
        "--format", "json",
    ])
    tmp_path.replace(output_path)
    if preset.get("crop_to_5_2"):
        center_crop_5_2(output_path)
        print(f"    -> 已自动无变形居中裁切为 X Articles 5:2 封面 (1500x600)", flush=True)
    return {"output": str(output_path), "canvas_url": jm["canvas_url"]}

def main():
    p = argparse.ArgumentParser(description="调用即梦画布 CLI 为 X 文章/推文按统一风格生成配图")
    p.add_argument("--prompt", required=True, help="核心画面描述（自动叠加账号风格词）")
    p.add_argument("--title", default="X配图", help="画布节点标题")
    p.add_argument("--preset", choices=["article_cover", "article_inline", "tweet_wide", "tweet_square"], default="article_cover")
    p.add_argument("--style", default="", help="风格名（留空使用 config 默认风格）")
    p.add_argument("--out", required=True, help="本地保存路径（如 articles/.../assets/cover.png）")
    args = p.parse_args()

    cfg = load_cfg()
    style_name = args.style or cfg["default_style"]
    res = generate_one(cfg, args.prompt, args.title, args.preset, style_name, Path(args.out).resolve())
    print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
