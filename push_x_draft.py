import re, io, sys, time, json
from pathlib import Path
import markdown, yaml
from PIL import Image
from playwright.sync_api import sync_playwright

COMPOSE_URL = "https://x.com/compose/articles"

def copy_html(html_str: str):
    from AppKit import NSPasteboard, NSPasteboardTypeHTML, NSPasteboardTypeString
    from Foundation import NSData
    wrapped = f'<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>{html_str}</body></html>'
    plain = re.sub(r"<[^>]+>", "", html_str)
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    b = wrapped.encode("utf-8")
    pb.setData_forType_(NSData.dataWithBytes_length_(b, len(b)), NSPasteboardTypeHTML)
    pb.setString_forType_(plain, NSPasteboardTypeString)

def copy_image(img_path: Path):
    from AppKit import NSPasteboard, NSPasteboardTypePNG
    from Foundation import NSData
    img = Image.open(img_path)
    if max(img.size) > 2048:
        img.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = buf.getvalue()
    pb = NSPasteboard.generalPasteboard()
    pb.clearContents()
    from AppKit import NSPasteboardTypeTIFF
    pb.setData_forType_(NSData.dataWithBytes_length_(data, len(data)), NSPasteboardTypePNG)
    tbuf = io.BytesIO()
    img.save(tbuf, format="TIFF")
    tdata = tbuf.getvalue()
    pb.setData_forType_(NSData.dataWithBytes_length_(tdata, len(tdata)), NSPasteboardTypeTIFF)

def parse_md(md_file: Path):
    raw = md_file.read_text(encoding="utf-8")
    base = md_file.parent
    fm, body = {}, raw
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n", raw, re.DOTALL)
    if m:
        fm = yaml.safe_load(m.group(1)) or {}
        body = raw[m.end():]
    title = str(fm.get("title", "")).strip()
    cover = str((base / fm["cover"]).resolve()) if fm.get("cover") else None

    blocks, imgs, chunks = [], [], []
    seen_h1 = False
    for line in body.splitlines():
        s = line.strip()
        if not s:
            continue
        im = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)\)$", s)
        if im:
            p = (base / im.group(2)).resolve()
            if not cover and len(blocks) == 0:
                cover = str(p)
            else:
                imgs.append({"path": str(p), "block_index": len(blocks) - 1})
            continue
        hm = re.match(r"^(#{1,6})\s+(.+)$", s)
        if hm:
            lvl, txt = len(hm.group(1)), hm.group(2).strip()
            if lvl == 1 and not seen_h1:
                seen_h1 = True
                if not title:
                    title = txt
                continue
            lvl = min(max(lvl, 2), 3)
            blocks.append(txt)
            chunks.append(f"{'#' * lvl} {txt}")
            continue
        blocks.append(s)
        chunks.append(s)

    html_body = markdown.markdown("\n\n".join(chunks), extensions=["extra", "sane_lists", "nl2br"])
    return {"title": title, "cover": cover, "html": html_body, "images": imgs, "blocks": len(blocks)}

def find_first(page, selectors):
    for sel in selectors:
        loc = page.locator(sel).first
        try:
            if loc.count() > 0 and loc.is_visible():
                return loc
        except Exception:
            pass
    return None

def dump_controls(page):
    items = page.evaluate("""() => {
        const els = Array.from(document.querySelectorAll('button, a, [role="button"], input[type="file"]'));
        return els.filter(e => {
            const r = e.getBoundingClientRect();
            return e.tagName === 'INPUT' || (r.width > 0 && r.height > 0);
        }).slice(0, 40).map(e => ({
            tag: e.tagName,
            role: e.getAttribute('role'),
            testid: e.getAttribute('data-testid'),
            aria: e.getAttribute('aria-label'),
            text: (e.innerText || '').trim().slice(0, 40)
        }));
    }""")
    print("EDITOR_CONTROLS:", json.dumps(items, ensure_ascii=False, indent=2))

def upload_cover(page, cover_path: str) -> bool:
    print(f"准备上传封面图: {cover_path}", flush=True)
    # 方式 1：页面已有挂载的 file input（即使 hidden 也可直接 set_input_files）
    fi = page.locator('input[type="file"]')
    if fi.count() > 0:
        print(f"检测到 {fi.count()} 个 file input，直接写入封面...", flush=True)
        fi.first.set_input_files(cover_path)
    else:
        # 方式 2：点击封面区按钮触发原生文件选择器
        cover_btn = find_first(page, [
            'button:has-text("Add photos or video")',
            'button:has-text("添加照片或视频")',
            'button:has-text("Add cover")',
            'button:has-text("添加封面")',
            'button:has-text("Add media")',
            'button:has-text("添加媒体")',
            '[aria-label*="Add photos" i]',
            '[aria-label*="添加照片"]',
            '[aria-label*="cover" i]',
            '[aria-label*="封面"]',
            '[role="button"]:has-text("Add photos")',
            '[role="button"]:has-text("添加照片")',
            '[data-testid*="cover" i]',
        ])
        if not cover_btn:
            print("未找到封面上传按钮，打印编辑器控件以便精准适配：", flush=True)
            dump_controls(page)
            return False
        print("点击封面上传按钮并传入文件...", flush=True)
        try:
            with page.expect_file_chooser(timeout=8000) as fc_info:
                cover_btn.click()
            fc_info.value.set_files(cover_path)
        except Exception:
            # 某些情况下点击按钮后才会把 input[type=file] 渲染出来
            time.sleep(1.0)
            fi2 = page.locator('input[type="file"]')
            if fi2.count() > 0:
                fi2.first.set_input_files(cover_path)
            else:
                print("点击封面按钮后仍未触发文件选择器，打印控件：", flush=True)
                dump_controls(page)
                return False

    time.sleep(3.5)
    # 若弹出封面裁切确认框，自动点 Apply / 应用
    apply_btn = find_first(page, [
        'button:has-text("Apply")', 'button:has-text("应用")',
        'button:has-text("Done")', 'button:has-text("完成")',
        'button:has-text("Save")', 'button:has-text("保存")',
        '[data-testid="applyMediaButton"]',
    ])
    if apply_btn:
        print("检测到封面裁切弹窗，点击确认...", flush=True)
        apply_btn.click()
        time.sleep(2.0)
    print("封面上传步骤完成。", flush=True)
    return True

def push(md_path: str, cdp_url: str = "http://127.0.0.1:9222"):
    art = parse_md(Path(md_path).resolve())
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        ctx = browser.contexts[0]
        page = next((pg for pg in ctx.pages if "x.com/compose/articles" in pg.url), None)
        if not page:
            page = ctx.new_page()
        page.goto(COMPOSE_URL, wait_until="domcontentloaded")
        time.sleep(3)
        page.bring_to_front()

        title_sels = [
            'textarea[placeholder*="title" i]', 'textarea[placeholder*="标题"]',
            'div[aria-label*="title" i]', 'div[aria-label*="标题"]',
            '[data-testid*="title" i] textarea', '[data-testid*="title" i][contenteditable="true"]'
        ]
        title_box = find_first(page, title_sels)
        if not title_box:
            create_btn = find_first(page, [
                'a[href*="/compose/articles/edit"]',
                '[aria-label="create" i]', '[aria-label*="create" i]',
                '[aria-label*="write" i]', '[aria-label*="创建"]', '[aria-label*="撰写"]',
                'button:has-text("Create")', 'button:has-text("Write")',
                'button:has-text("创建")', 'button:has-text("撰写")', 'button:has-text("写文章")',
                '[role="button"]:has-text("Create")', '[role="button"]:has-text("创建")',
                '[data-testid="empty_state_button_text"]',
            ])
            if create_btn:
                print("点击新建文章按钮...", flush=True)
                create_btn.click()
                time.sleep(4.0)
                title_box = find_first(page, title_sels)

        if not title_box:
            print(f"未定位到标题框，当前 URL: {page.url}")
            dump_controls(page)
            return

        print("已进入编辑器，URL:", page.url, flush=True)

        cover_ok = False
        if art["cover"] and Path(art["cover"]).exists():
            cover_ok = upload_cover(page, art["cover"])
        else:
            print(f"跳过封面上传（路径不存在或未配置）: {art['cover']}", flush=True)

        title_box = find_first(page, title_sels)
        title_box.click()
        title_box.fill(art["title"])
        time.sleep(0.8)

        body_editor = find_first(page, [
            '.DraftEditor-root [contenteditable="true"]',
            'div[role="textbox"][contenteditable="true"]',
            '[contenteditable="true"]'
        ])
        if not body_editor:
            print("未找到正文编辑区")
            return

        copy_html(art["html"])
        body_editor.click()
        time.sleep(0.4)
        page.keyboard.press("Meta+v")
        time.sleep(2.5)

        inserted = 0
        for media in sorted(art["images"], key=lambda x: x["block_index"], reverse=True):
            if not Path(media["path"]).exists():
                continue
            dom_blocks = body_editor.locator('[data-block="true"]')
            n = dom_blocks.count()
            if n > 0:
                blk = dom_blocks.nth(max(0, min(media["block_index"], n - 1)))
                blk.scroll_into_view_if_needed()
                blk.click()
                page.keyboard.press("End")
                page.keyboard.press("Enter")
            copy_image(Path(media["path"]))
            time.sleep(0.3)
            page.keyboard.press("Meta+v")
            time.sleep(6.5)
            inserted += 1

        time.sleep(3.0)
        print(json.dumps({
            "ok": True,
            "draft_url": page.url,
            "title": art["title"],
            "cover_uploaded": cover_ok,
            "images_inserted": inserted
        }, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    push(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:9222")
