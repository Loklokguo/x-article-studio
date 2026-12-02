# AGENT_GUIDE — 供 AI Agent 调用本项目的标准接入规范

本项目（`/path/to/x-article-studio`）提供 **严格 JSON CLI**（`./xpub agent <action>`）与 **Python SDK**（`x_article_studio.sdk`）两套机器接口，方便 Gemini、Claude Code、Codex、DeepSeek Harness 或自定义工作流直接调用。

## 核心契约

1. **纯净 JSON 输出**：所有 `./xpub agent ...` 命令的 `stdout` 仅输出合法 JSON（`{"schema_version":"1.0","ok":true|false,"action":"...","data":{...},"error":null|{...},"next_steps":[...]}`），过程日志统一输出到 `stderr`。
2. **标准退出码**：`0` 成功、`2` 输入/校验错误、`10` 外部前置条件未就绪（Chrome 9222 未开或即梦未授权）、`1` 运行异常。
3. **幂等与断点续跑**：`generate-images` 与 `run-pipeline` 默认跳过本地已存在的图片（除非传 `force_images: true`），并在文章目录下写入 `.job_state.json` 记录各阶段回执。
4. **严格安全边界**：永远只推送到 **X Articles 草稿箱**，绝不自动点击发布；调用前支持 `--dry-run` 预演（不消耗即梦积分、不写入 X 草稿）。

## AI Agent 推荐调用顺序

### 1. 环境自检与能力发现

```bash
./xpub agent health
./xpub agent schema
```

- 确认 `data.all_ready == true`（Chrome CDP 9222 已启动且即梦 CLI 授权有效）。

### 2. 一站式全流程调用（推荐）

将提炼好的文章正文与配图计划写成 JSON，通过 stdin 或 `--payload-file` 传入：

```bash
./xpub agent run-pipeline --payload-file - <<'JSON'
{
  "slug": "ai-workflow-demo",
  "title": "我的 X 长文标题",
  "style": "cinematic_photo",
  "markdown": "> 核心摘要\n\n## 一、核心观点\n\n正文支持 **加粗** 与 [链接](https://x.com)。\n\n![配图说明](./assets/fig-01.png)\n",
  "image_plan": [
    {
      "slot": "cover",
      "preset": "article_cover",
      "title": "文章封面",
      "prompt": "画面核心描述",
      "out": "./assets/cover.png"
    },
    {
      "slot": "fig-01",
      "preset": "article_inline",
      "title": "正文配图01",
      "prompt": "正文配图画面核心描述",
      "out": "./assets/fig-01.png"
    }
  ],
  "push_draft": true,
  "dry_run": false
}
JSON
```

### 3. Python SDK 直接调用（适用于 DeepSeek Harness / Agent 编排脚本）

```python
import sys
sys.path.insert(0, "/path/to/x-article-studio/src")
from x_article_studio import health_check, run_full_pipeline

status = health_check()
if status["data"]["all_ready"]:
    receipt = run_full_pipeline({
        "markdown_path": "/path/to/x-article-studio/articles/2026-12-01-smoke-test/index.md",
        "push_draft": True,
        "dry_run": False,
    })
    print(receipt["data"]["stages"]["push_draft"]["draft_url"])
```
