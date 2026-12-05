#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
video-to-text 本地 MCP server（stdio，零第三方依赖；转写时才按需导入 faster-whisper / yt-dlp）。

支持 MCP 的宿主（Google Antigravity、Claude Desktop、Cursor、Cline、Windsurf 等）把它当插件用：
  command: python（或 python3 / 虚拟环境里的 python 完整路径）
  args:    ["<技能目录>/scripts/mcp_server.py"]
配置示例见 assets/mcp-configs/ 与 references/09-mcp.md。

工具：
  check_env        检查 ffmpeg / faster-whisper / yt-dlp / 显卡 / 笔记接口
  transcribe_video 链接或本地文件 → 本地转写 → txt/srt/md/json，返回文件路径和开头预览
  read_transcript  分页读取逐字稿（让宿主 AI 自己写笔记，不需要另配接口）
  make_notes       用 VTT_API_BASE 配置的 OpenAI 兼容接口生成结构化笔记
  verify_notes     校验笔记里的时间点是否都出自逐字稿
  list_templates   列出笔记模板及其内容

协议：每行一条 JSON-RPC 2.0 消息（MCP stdio 传输）。日志只写 stderr，stdout 只输出协议消息。
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vtt_core as core  # noqa: E402

PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"]
SERVER_INFO = {"name": "video-to-text", "version": core.VERSION}

INSTRUCTIONS = (
    "视频转文字工具。规则：只处理公开视频或用户有权使用的文件，不绕过登录/会员/付费限制；"
    "转写在本机完成；笔记只能依据逐字稿，每个要点带 [mm:ss] 时间点，拿不准标（待核）；"
    "没配置 VTT_API_BASE 时，用 read_transcript 读出逐字稿后由你自己按模板写笔记，再用 verify_notes 校验。"
    "长视频转写可能需要几分钟到几十分钟，转写前先告诉用户预计较久。"
)

TOOLS = [
    {
        "name": "check_env",
        "description": "检查本机转写环境：ffmpeg、faster-whisper、yt-dlp、显卡、笔记接口是否就绪。第一次用或出错时先调用。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "transcribe_video",
        "description": "把视频链接（抖音/B站/YouTube 等 yt-dlp 支持的公开视频，可直接粘分享文案）或本地音视频文件，在本机转成带时间点的逐字稿（txt/srt/md/json）。只处理公开或用户有权使用的视频。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "视频链接、分享文案或本地文件绝对路径"},
                "out_dir": {"type": "string", "description": "输出目录绝对路径，默认 <用户主目录>/vtt-output"},
                "model": {"type": "string", "description": "tiny/base/small/medium/large-v3/large-v3-turbo，默认 small"},
                "language": {"type": "string", "description": "zh/en/ja… 或 auto，默认 zh"},
                "chunk_min": {"type": "number", "description": "长音频每段分钟数，默认 20"},
                "notes": {"type": "boolean", "description": "转完是否用配置的接口生成笔记，默认 false"},
                "template": {"type": "string", "enum": core.TEMPLATES, "description": "笔记模板，默认 auto"},
                "preview_chars": {"type": "integer", "description": "返回逐字稿开头多少字作预览，默认 1500"},
            },
            "required": ["input"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_transcript",
        "description": "分页读取逐字稿（带时间点的段落），供你自己整理笔记。传 transcribe_video 返回的 json 路径。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "逐字稿 .json/.txt/.srt 路径"},
                "offset": {"type": "integer", "description": "从第几个字符开始，默认 0"},
                "max_chars": {"type": "integer", "description": "本次最多返回多少字，默认 12000"},
            },
            "required": ["path"],
            "additionalProperties": False,
        },
    },
    {
        "name": "make_notes",
        "description": "用环境变量 VTT_API_BASE / VTT_LLM_MODEL / VTT_API_KEY 配置的 OpenAI 兼容接口，把逐字稿整理成结构化笔记（网课/访谈/科普/会议/通用模板）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "transcript": {"type": "string", "description": "逐字稿 .json 路径"},
                "template": {"type": "string", "enum": core.TEMPLATES, "description": "默认 auto 自动判断"},
                "out": {"type": "string", "description": "笔记输出路径，默认与逐字稿同目录"},
            },
            "required": ["transcript"],
            "additionalProperties": False,
        },
    },
    {
        "name": "verify_notes",
        "description": "校验笔记里引用的 [mm:ss] 时间点是否都能在逐字稿里找到，防止编造。可传笔记文件路径或笔记文本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "transcript": {"type": "string", "description": "逐字稿 .json 路径"},
                "notes_path": {"type": "string", "description": "笔记文件路径（与 notes_text 二选一）"},
                "notes_text": {"type": "string", "description": "笔记文本（与 notes_path 二选一）"},
            },
            "required": ["transcript"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_templates",
        "description": "列出可用笔记模板及完整内容，自己写笔记时照模板结构写。",
        "inputSchema": {"type": "object", "properties": {"name": {"type": "string", "description": "只看某一个模板"}}, "additionalProperties": False},
    },
]


def log(msg: str) -> None:
    print(f"[video-to-text] {msg}", file=sys.stderr, flush=True)


def text_result(obj, is_error: bool = False) -> dict:
    txt = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1)
    return {"content": [{"type": "text", "text": txt}], "isError": is_error}


def transcript_text(t: core.Transcript) -> str:
    return "\n".join(f"[{core.fmt_ts(st)}] {txt}" for st, txt, _ in core.paragraphs(t))


def call_tool(name: str, args: dict) -> dict:
    if name == "check_env":
        return text_result(core.check_env())
    if name == "transcribe_video":
        out = Path(args.get("out_dir") or (Path.home() / "vtt-output"))
        kw = {k: args[k] for k in ("language", "chunk_min") if k in args}
        if args.get("model"):
            kw["model_size"] = args["model"]
        r = core.pipeline(args["input"], out, notes=bool(args.get("notes")),
                          template=args.get("template", "auto"), log=log, **kw)
        jp = r["files"].get("json")
        if jp:
            t = core.load_transcript(Path(jp))
            n = int(args.get("preview_chars", 1500))
            full = transcript_text(t)
            r["preview"] = full[:n] + ("……（未完，用 read_transcript 继续读）" if len(full) > n else "")
            r["total_chars"] = len(full)
        return text_result(r)
    if name == "read_transcript":
        t = core.load_transcript(Path(args["path"]))
        full = transcript_text(t)
        off = max(0, int(args.get("offset", 0)))
        n = max(500, int(args.get("max_chars", 12000)))
        chunk = full[off:off + n]
        nxt = off + len(chunk)
        return text_result({"title": t.title, "duration": core.fmt_ts(t.duration), "total_chars": len(full),
                            "offset": off, "next_offset": nxt if nxt < len(full) else None, "text": chunk})
    if name == "make_notes":
        tp = Path(args["transcript"])
        t = core.load_transcript(tp)
        notes = core.make_notes(t, args.get("template", "auto"), log=log)
        out = Path(args["out"]) if args.get("out") else tp.with_name(core.safe_name(t.title) + ".笔记.md")
        out.write_text(notes, "utf-8")
        return text_result({"notes": str(out), "verify": core.verify_notes(notes, t), "content": notes})
    if name == "verify_notes":
        t = core.load_transcript(Path(args["transcript"]))
        txt = args.get("notes_text")
        if not txt and args.get("notes_path"):
            txt = Path(args["notes_path"]).read_text("utf-8")
        if not txt:
            return text_result("需要 notes_path 或 notes_text 之一", True)
        return text_result(core.verify_notes(txt, t))
    if name == "list_templates":
        names = [args["name"]] if args.get("name") else core.TEMPLATES[1:]
        return text_result({n: core.template_text(n) for n in names})
    return text_result(f"未知工具：{name}", True)


def handle(msg: dict):
    mid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        want = params.get("protocolVersion")
        ver = want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS}}
    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            res = call_tool(name, args)
        except core.VttError as e:
            res = text_result({"error": e.code, "message": e.msg, "hint": e.hint}, True)
        except Exception as e:  # 工具内部错误按 MCP 约定放进结果，不让 server 崩溃
            log(traceback.format_exc())
            res = text_result(f"内部错误：{e}", True)
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> int:
    stdin = sys.stdin.buffer
    out = sys.stdout.buffer
    log(f"started v{core.VERSION}")
    for raw in stdin:
        line = raw.decode("utf-8", "ignore").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out.write((json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n").encode())
            out.flush()
            continue
        batch = msg if isinstance(msg, list) else [msg]
        resps = [r for r in (handle(m) for m in batch) if r is not None]
        for r in resps:
            out.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
            out.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
