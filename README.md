# video-to-text · 视频转文字

贴一个视频链接（抖音 / B 站 / YouTube 等公开视频，分享文案整段粘贴也行）或本地音视频文件，**在你自己电脑上**转成带时间点的逐字稿和字幕，再按「网课 / 访谈 / 科普 / 会议」模板整理成每条都带时间点、可校验的深度笔记。

- **免费、本地**：用开源的 [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 转写，视频不上传任何地方；有 N 卡更快，没有也能跑。
- **四种输出**：`.txt`（每句带时间点）、`.srt` 字幕、`.逐字稿.md`、`.json`。
- **笔记不编造**：只依据逐字稿，每个要点带 `[mm:ss]`，自带 `verify` 校验时间点；听不清的标「待核」。
- **长视频**：自动分段、断点续转。
- **一套脚本，四种用法**：Skill（豆包电脑版 / WorkBuddy / DSH）· DSH 原生插件 · MCP server（Antigravity / Claude Desktop / Cursor / Cline…）· 命令行。

> 只处理公开视频或你有权使用的文件，不绕过登录、会员、付费限制，不读取 cookie。

---

## 1. 装依赖（一次）

| 系统 | 命令 |
|---|---|
| Windows | `winget install Python.Python.3.12` · `winget install Gyan.FFmpeg` · 重开终端后 `python -m pip install -U faster-whisper yt-dlp` |
| macOS | `brew install python ffmpeg` · `python3 -m pip install -U faster-whisper yt-dlp` |
| Linux | `sudo apt install python3-venv ffmpeg` · 建虚拟环境后 `pip install -U faster-whisper yt-dlp` |

检查：`python scripts/vtt.py doctor`（看到 `ready_transcribe: True` 即可）。详细步骤、显卡加速、国内下载模型：[references/01-install.md](references/01-install.md)。

## 2. 选一种用法

### A. 当 Skill 用（豆包电脑版、WorkBuddy、DSH 等）

下载 Release 里的 zip（顶层直接是 `SKILL.md`），在宿主的技能页面上传，或解压进它的 skills 目录。然后对 AI 说：

> 用 video-to-text 把这个视频转成文字并整理成笔记：<链接>

### B. DSH 原生插件

在 DSH 插件页「添加插件」填本仓库地址，或命令行：

```
dsh plugin add https://github.com/liupangyu/video-to-text
```

（命令和入口以你的 DSH 版本为准。）完全退出 DSH 再打开，新会话输入 `/v2t` 检查环境。插件提供 `video_check_env` / `video_transcribe` / `video_read_transcript` / `video_notes` / `video_verify_notes` 五个工具。可在 `cordis.patch.yml` 的 `config:` 里设置 `pythonPath`、`outDir`、`model`、`env` 等。

### C. MCP server（Google Antigravity、Claude Desktop、Cursor、Cline、Windsurf、Gemini CLI、Codex CLI）

```json
{
  "mcpServers": {
    "video-to-text": {
      "command": "python",
      "args": ["<仓库路径>/scripts/mcp_server.py"]
    }
  }
}
```

零第三方依赖的 stdio server，6 个工具：`check_env`、`transcribe_video`、`read_transcript`、`make_notes`、`verify_notes`、`list_templates`。各家配置位置和示例：[references/09-mcp.md](references/09-mcp.md)、[assets/mcp-configs/](assets/mcp-configs/)。

### D. 命令行

```
python scripts/vtt.py run "https://www.bilibili.com/video/BVxxxx" -o out
python scripts/vtt.py run "./videos/第一讲.mp4" -m large-v3-turbo --chunk-min 20
python scripts/vtt.py notes out/标题.json --template lecture
python scripts/vtt.py verify out/标题.笔记.md out/标题.json
```

## 3. 笔记

两种方式：

1. **让对话里的 AI 自己写**（不用配任何东西）：它读逐字稿，按 `assets/templates/` 里的模板写，再用 `verify` 校验。
2. **自动生成**：配置任意 OpenAI 兼容接口（本地 Ollama / LM Studio，或云端模型）：

   ```
   VTT_API_BASE=http://127.0.0.1:11434/v1
   VTT_LLM_MODEL=qwen2.5:7b
   VTT_API_KEY=local
   ```

   然后 `vtt.py notes ...` 或 `run ... --notes`。密钥只从环境变量读取，不写入任何文件。

模板：`general`（通用）、`lecture`（网课）、`interview`（访谈）、`science`（科普）、`meeting`（会议），`auto` 自动判断。

## 4. 模型怎么选

没显卡用默认 `small`；有 6GB 以上 N 卡用 `large-v3-turbo`；要最准用 `large-v3`；只想试试用 `tiny`。对照表：[references/02-models.md](references/02-models.md)。

## 5. 目录

```
SKILL.md                 技能说明（AI 读这个）
scripts/vtt.py           命令行入口
scripts/vtt_core.py      核心：下载、转写、输出、笔记、校验
scripts/mcp_server.py    MCP server
scripts/selftest.py      离线自测
lib/ package.json cordis.patch.yml test/   DSH 插件
references/              安装、模型、长视频、模板、报错、隐私、来源、格式、MCP、宿主
assets/templates/        笔记模板
assets/mcp-configs/      MCP 配置示例
assets/rules/            AGENTS.md / GEMINI.md 规则片段
examples/                示例逐字稿与笔记
```

## 6. 自测

```
python scripts/selftest.py          # 离线：格式、分段、续转、笔记(假接口)、MCP、命令行、包完整性、隐私扫描
python scripts/selftest.py --real 有人声的文件.mp3   # 再用真模型 tiny 转一次
npm test                            # DSH 插件（node --test）
```

## 7. 常见问题

报错带编号（E01–E17），对照 [references/05-errors.md](references/05-errors.md)。最常见：没装 ffmpeg（E01）、yt-dlp 太旧下载失败（E06，`pip install -U yt-dlp`）、模型下载不动（E08，设 `HF_ENDPOINT=https://hf-mirror.com`）。

## 致谢

[faster-whisper](https://github.com/SYSTRAN/faster-whisper)（MIT）、[OpenAI Whisper](https://github.com/openai/whisper)（MIT）、[yt-dlp](https://github.com/yt-dlp/yt-dlp)（Unlicense）、[FFmpeg](https://ffmpeg.org/)。本项目不包含它们的代码，运行时按需调用。

## 许可

MIT © 2026 liupangyu。转写出的文字内容版权归原视频作者，个人学习整理可以，公开发布原文请取得作者许可。
