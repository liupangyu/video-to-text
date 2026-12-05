#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
video-to-text 命令行入口。

  python vtt.py doctor                              检查环境（ffmpeg / faster-whisper / yt-dlp / 显卡）
  python vtt.py run <链接或文件> [-o 输出目录]       一条龙：下载→转写→输出 txt/srt/md/json
  python vtt.py run <链接或文件> --notes            同上，再用你配置的模型接口生成笔记
  python vtt.py fetch <链接> [-o 目录]              只下载（默认只下音频）
  python vtt.py transcribe <本地文件> [-o 目录]      只转写本地文件
  python vtt.py notes <逐字稿.json> [--template lecture]   只生成笔记
  python vtt.py verify <笔记.md> <逐字稿.json>       校验笔记里的时间点都来自逐字稿
  python vtt.py selftest                            离线自测（不需要模型、不联网）

所有命令加 --json 时，最后一行输出机器可读的 JSON，方便 AI 解析。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vtt_core as core  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


def add_asr_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("-m", "--model", default=None, help="tiny/base/small/medium/large-v3/large-v3-turbo，默认 small 或 VTT_MODEL_SIZE")
    p.add_argument("-l", "--language", default="zh", help="zh / en / ja ... 或 auto（自动识别），默认 zh")
    p.add_argument("--device", default=None, help="auto / cpu / cuda")
    p.add_argument("--compute", default=None, help="int8 / float16 / int8_float16")
    p.add_argument("--chunk-min", type=float, default=20, help="长音频每段分钟数，默认 20；0 = 不分段")
    p.add_argument("--no-vad", action="store_true", help="关闭静音过滤（音乐/背景声多时可能更全）")
    p.add_argument("--beam", type=int, default=5, help="beam size，调小更快")


def asr_kwargs(a) -> dict:
    return dict(model_size=a.model, language=a.language, device=a.device, compute=a.compute,
                chunk_min=a.chunk_min, vad=not a.no_vad, beam=a.beam)


def emit(obj: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False))
        return
    for k, v in obj.items():
        if isinstance(v, dict):
            print(f"{k}:")
            for kk, vv in v.items():
                print(f"  {kk}: {vv}")
        else:
            print(f"{k}: {v}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="vtt.py", description="视频转文字：本地转写 + 可选笔记")
    ap.add_argument("--version", action="version", version=f"video-to-text {core.VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="检查环境")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("run", help="一条龙")
    p.add_argument("input", help="视频链接 / 分享文案 / 本地文件路径")
    p.add_argument("-o", "--out", default="vtt-output")
    p.add_argument("--notes", action="store_true", help="转完再生成笔记（需要配置 VTT_API_BASE 等）")
    p.add_argument("--template", default="auto", choices=core.TEMPLATES)
    p.add_argument("--keep-media", action="store_true", help="保留下载的音频文件")
    p.add_argument("--json", action="store_true")
    add_asr_args(p)

    p = sub.add_parser("fetch", help="只下载")
    p.add_argument("url")
    p.add_argument("-o", "--out", default="vtt-output/download")
    p.add_argument("--video", action="store_true", help="下载完整视频（默认只下音频）")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("transcribe", help="只转写本地文件")
    p.add_argument("file")
    p.add_argument("-o", "--out", default="vtt-output")
    p.add_argument("--json", action="store_true")
    add_asr_args(p)

    p = sub.add_parser("notes", help="根据逐字稿生成笔记")
    p.add_argument("transcript", help="transcribe 生成的 .json（推荐）/.txt/.srt")
    p.add_argument("--template", default="auto", choices=core.TEMPLATES)
    p.add_argument("-o", "--out", default=None, help="笔记输出路径，默认与逐字稿同目录")
    p.add_argument("--max-chars", type=int, default=6000, help="每块交给模型的最大字数")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("verify", help="校验笔记时间点")
    p.add_argument("notes")
    p.add_argument("transcript")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("templates", help="列出笔记模板")

    sub.add_parser("selftest", help="离线自测")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "doctor":
            r = core.check_env()
            emit(r, a.json)
            return 0 if r["ready_transcribe"] else 2
        if a.cmd == "run":
            r = core.pipeline(a.input, Path(a.out), notes=a.notes, template=a.template,
                              keep_media=a.keep_media, **asr_kwargs(a))
            emit(r, a.json)
            return 0
        if a.cmd == "fetch":
            path = core.fetch(a.url, Path(a.out), audio_only=not a.video)
            emit({"file": str(path)}, a.json)
            return 0
        if a.cmd == "transcribe":
            src = Path(a.file)
            if not src.exists():
                raise core.VttError("E17", f"找不到文件：{a.file}", "检查路径")
            out = Path(a.out)
            t = core.transcribe(src, out / ".vtt-work" / core.safe_name(src.stem, 40), **asr_kwargs(a))
            files = core.write_outputs(t, out)
            emit({"title": t.title, "duration": core.fmt_ts(t.duration), "segments": len(t.segments),
                  "low_conf": sum(1 for s in t.segments if s.low_conf), "files": files}, a.json)
            return 0
        if a.cmd == "notes":
            tp = Path(a.transcript)
            t = core.load_transcript(tp)
            n = core.make_notes(t, a.template, max_chars=a.max_chars)
            out = Path(a.out) if a.out else tp.with_name(core.safe_name(t.title) + ".笔记.md")
            out.write_text(n, "utf-8")
            emit({"notes": str(out), "verify": core.verify_notes(n, t)}, a.json)
            return 0
        if a.cmd == "verify":
            t = core.load_transcript(Path(a.transcript))
            r = core.verify_notes(Path(a.notes).read_text("utf-8"), t)
            emit(r, a.json)
            return 0 if r["pass"] else 3
        if a.cmd == "templates":
            for n in core.TEMPLATES[1:]:
                first = core.template_text(n).splitlines()[0]
                print(f"{n:10s} {first}")
            return 0
        if a.cmd == "selftest":
            import selftest
            return selftest.main()
    except core.VttError as e:
        print(f"出错了 {e}", file=sys.stderr)
        if getattr(a, "json", False):
            print(json.dumps({"error": e.code, "message": e.msg, "hint": e.hint}, ensure_ascii=False))
        return 1
    except KeyboardInterrupt:
        print("已中断。已转完的分段有缓存，重跑同一命令会接着转。", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
