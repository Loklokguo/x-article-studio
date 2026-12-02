# x-article-studio

> **零 API 费用的本地 Markdown → AI 风格化生图 → X Articles 草稿箱自动化工作台（含 AI Agent 严格 JSON CLI 与 Python SDK）**
>
> 由 [@AR_LOK999](https://x.com/AR_LOK999)（阿楽）开源维护。仅分享脱敏后的外围工具与工程脚手架，严格只写入 **X Articles 草稿箱**，绝不自动点击发布。

## 核心能力

- **Chrome CDP 持久化连接（零 API 费用）**：复用本机已登录 X 的专用 Chrome（端口 `9222`），一次登录长期有效。
- **富文本粘贴 + `block_index` 倒序插图**：保留 H2/H3、加粗、斜体、引用、列表与超链接，正文多图按段落索引倒序精准插入。
- **即梦画布 CLI 风格化生图（可选）**：按 `config/x_visual_style.yaml` 统一账号视觉风格，自动将 `21:9` 封面居中无变形裁切为 `5:2`（`1500x600`）。
- **Agent-First 机器接口**：内置 `./xpub agent <action>` 严格 JSON CLI（`stdout` 纯 JSON、`stderr` 走日志、支持 `--dry-run`）与 `x_article_studio.sdk`。

## 快速上手（macOS）

```bash
git clone https://github.com/Loklokguo/x-article-studio.git
cd x-article-studio

uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python playwright markdown PyYAML Pillow httpx pyobjc-framework-Cocoa
cp config/x_visual_style.example.yaml config/x_visual_style.yaml
chmod +x xpub

./xpub chrome
./xpub new my-first-article "我的第一篇 X 长文"
./xpub check articles/2026-12-03-my-first-article/index.md
./xpub push articles/2026-12-03-my-first-article/index.md
```

## AI Agent 接口

```bash
./xpub agent health
./xpub agent schema
./xpub agent run-pipeline --payload-file your_spec.json --dry-run
```

详见 [AGENT_GUIDE.md](AGENT_GUIDE.md) 与 `schemas/` 目录。

## 安全声明

本工具严格遵循 **Draft-Only（仅存草稿）** 设计，绝不自动点击发布按钮。请勿提交 `.x-chrome-profile/` 或 `.env`。

## 作者与许可

- X：[@AR_LOK999](https://x.com/AR_LOK999) ｜ GitHub：[Loklokguo](https://github.com/Loklokguo) ｜ MIT License
