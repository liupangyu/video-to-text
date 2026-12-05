# 09 MCP server

`scripts/mcp_server.py` 是一个零第三方依赖的 MCP server（stdio 传输，JSON-RPC 2.0，每行一条消息），协议版本兼容 2024-11-05 / 2025-03-26 / 2025-06-18。日志只写 stderr，stdout 只输出协议消息。

## 工具

| 工具 | 参数 | 作用 |
|---|---|---|
| `check_env` | 无 | 检查 ffmpeg、faster-whisper、yt-dlp、显卡、笔记接口 |
| `transcribe_video` | `input`（必填）、`out_dir`、`model`、`language`、`chunk_min`、`notes`、`template`、`preview_chars` | 下载/转写，返回文件路径 + 开头预览 |
| `read_transcript` | `path`（必填）、`offset`、`max_chars` | 分页读逐字稿，返回 `next_offset` |
| `make_notes` | `transcript`（必填）、`template`、`out` | 用配置的接口写笔记 |
| `verify_notes` | `transcript`（必填）、`notes_path` 或 `notes_text` | 校验时间点 |
| `list_templates` | `name` | 返回模板内容 |

`out_dir` 不填默认 `用户主目录/vtt-output`。所有路径用**绝对路径**。工具出错时返回 `isError: true` 和 `{"error": "E编号", "message", "hint"}`，server 不会崩。

## 通用配置

```json
{
  "mcpServers": {
    "video-to-text": {
      "command": "python",
      "args": ["<技能目录>/scripts/mcp_server.py"],
      "env": { "VTT_MODEL_SIZE": "small" }
    }
  }
}
```

- `command`：Windows 一般是 `python`，Mac/Linux 是 `python3`；用了虚拟环境就写那个环境里 python 的完整路径。
- `args`：mcp_server.py 的绝对路径。Windows 路径在 JSON 里反斜杠要写两个 `\\`，或者直接用正斜杠 `C:/Users/...`。
- `env`：可选，见 SKILL.md 的环境变量；笔记接口的密钥建议放系统环境变量，不要写进配置文件再分享。

各家示例文件在 `assets/mcp-configs/`。

## 各宿主的配置位置（以你安装的版本为准）

| 宿主 | 怎么打开配置 |
|---|---|
| Google Antigravity | Agent 面板右上角「…」→ MCP Servers → Manage MCP Servers → View raw config，会打开 `mcp_config.json`（位于用户目录 `.gemini` 下，具体子目录随版本不同）。粘贴 `mcpServers` 段，保存后**完全退出 Antigravity 再打开**，在 MCP Servers 列表里能看到 video-to-text 和 6 个工具 |
| Gemini CLI | 用户目录 `.gemini/settings.json` 的 `mcpServers` |
| Claude Desktop | 设置 → 开发者 → 编辑配置，即 `claude_desktop_config.json`（Windows 在 `%APPDATA%\Claude\`，Mac 在 `~/Library/Application Support/Claude/`），改完重启 |
| Cursor | 设置 → MCP → Add new MCP server，或编辑用户目录 `.cursor/mcp.json`（项目级是项目里的 `.cursor/mcp.json`） |
| Cline（VS Code） | Cline 面板 → MCP Servers → Configure，即 `cline_mcp_settings.json` |
| Windsurf | 设置里的 MCP 配置，即用户目录 `.codeium/windsurf/mcp_config.json` |
| Codex CLI | `~/.codex/config.toml`，见 `assets/mcp-configs/codex.config.toml` |

## 手动测试

不打开任何宿主，也能确认 server 正常：

```
python scripts/selftest.py
```

第 [9] 部分会启动 server、握手、列工具、调用一次转写（假转写器）。想手动看：

```
echo {"jsonrpc":"2.0","id":1,"method":"tools/list"} | python scripts/mcp_server.py
```

（Mac/Linux 用单引号包住 JSON。）

## 超时

宿主一般对单次工具调用有超时限制。长视频：先告诉用户要较久；超时了再调用一次 `transcribe_video`（同一 `out_dir`），已转完的分段会跳过。特别长的建议在终端里跑命令行。
