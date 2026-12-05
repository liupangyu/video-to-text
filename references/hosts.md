# 宿主安装指南

同一个文件夹，四种接法。先按 `01-install.md` 装好 Python、ffmpeg、faster-whisper（贴链接还要 yt-dlp），再选你的宿主。

## 1. 支持 skills 目录的 AI：豆包电脑版、WorkBuddy、DSH 等

把整个 `video-to-text` 文件夹（顶层直接是 SKILL.md）放进宿主的技能目录，或者在宿主的「技能 / Skills」页面上传 zip。

| 宿主 | 做法 |
|---|---|
| 豆包电脑版 | 技能管理里「添加技能 / 上传」，选 zip；或放进它的用户技能文件夹。装好后新对话说「用 video-to-text 把这个视频转成文字：<链接>」 |
| WorkBuddy | 技能页面导入 zip，或放进用户目录下 `.workbuddy/skills/` |
| DSH | 放进 DSH 数据目录下的 `skills/` 文件夹，新会话生效；或者装成原生插件（见第 2 节） |
| 其他读 SKILL.md 的宿主 | 放进它的 skills 目录 |

宿主 AI 会按 SKILL.md 的流程执行 `python <技能目录>/scripts/vtt.py ...` 命令，所以宿主要有「执行本机命令」的能力。

## 2. DSH 原生插件

仓库根目录本身就是一个 DSH 插件包（`package.json` 里有 `dsh.manifestVersion` 和 `bundle.patch`）。安装（命令以你的 DSH 版本为准）：

- 在 DSH 的插件页「添加插件」里填 GitHub 仓库地址；或
- 命令行 `dsh plugin add <仓库地址或本地文件夹>`（加 `--profile` 指定配置）。

装完**完全退出 DSH 再打开**。会多出：

- 工具：`video_check_env`、`video_transcribe`、`video_read_transcript`、`video_notes`、`video_verify_notes`
- 命令：`/v2t`（查看环境是否就绪）
- 每轮一小段规则提示（约 200 字）

插件配置（在 profile 的 `cordis.patch.yml` 对应条目的 `config:` 下，见仓库里的 `cordis.patch.yml` 注释）：`pythonPath`、`outDir`、`model`、`language`、`timeoutMinutes`、`env`（可放 `VTT_API_BASE` 等）。不想用时 `disabled: true` 即可，不必卸载。

插件不含任何宿主内部代码，只是把参数交给同目录的 `scripts/vtt.py`。

## 3. 支持 MCP 的 AI：Google Antigravity、Claude Desktop、Cursor、Cline、Windsurf、Gemini CLI、Codex CLI

把 `scripts/mcp_server.py` 配成 MCP server，详见 `09-mcp.md`，示例在 `assets/mcp-configs/`。配好后重启宿主，让它「用 transcribe_video 把这个视频转成文字」。

## 4. 只能跑命令的 AI 或你自己

```
python <技能目录>/scripts/vtt.py run "<链接或文件>" -o "<输出目录>"
python <技能目录>/scripts/vtt.py notes "<输出目录>/<标题>.json" --template lecture
python <技能目录>/scripts/vtt.py verify "<笔记.md>" "<标题.json>"
```

## 规则片段

想让宿主 AI 每次自动遵守铁律（不绕付费、笔记不编造、带时间点），把下面文件的内容追加到宿主的全局规则：

- `assets/rules/AGENTS.md`：追加到 `AGENTS.md`（DSH、Codex、很多编程 AI 都读）
- `assets/rules/GEMINI.md`：追加到 Antigravity / Gemini CLI 的 `GEMINI.md`（用户目录 `.gemini/` 下或项目根目录）

## 验证装好了

| 宿主 | 验证 |
|---|---|
| 任意 | 终端跑 `python scripts/vtt.py doctor`，`ready_transcribe: True` |
| skills 宿主 | 新对话问「你有 video-to-text 技能吗，它能做什么」 |
| DSH 插件 | 新会话输入 `/v2t` |
| MCP 宿主 | MCP Servers 列表里 video-to-text 显示 6 个工具；让它调用 check_env |
