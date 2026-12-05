#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
video-to-text 核心库：下载 / 提取音频 / 分段 / 本地转写 / 输出 txt-srt-md-json / 生成笔记 / 校验笔记引用。

设计原则
- 转写全部在本机完成（faster-whisper），音视频不会被上传到任何地方。
- 只有用户自己配置了 VTT_API_BASE 等环境变量时，才会把「文字稿」发给那个接口生成笔记。
- 不写死任何密钥；不读取任何浏览器 cookie；不绕过付费 / 会员 / 登录限制。
- 只依赖 Python 标准库 + ffmpeg；faster-whisper、yt-dlp 为按需导入。

环境变量（全部可选）
  VTT_MODEL_SIZE   默认 small（tiny/base/small/medium/large-v3/large-v3-turbo）
  VTT_DEVICE       auto / cpu / cuda，默认 auto
  VTT_COMPUTE      int8 / float16 / int8_float16 ...，默认自动
  VTT_MODEL_DIR    模型缓存目录（不设则用 faster-whisper 默认缓存）
  VTT_FFMPEG       ffmpeg 可执行文件路径（不在 PATH 上时设置）
  VTT_API_BASE     OpenAI 兼容接口地址，例如 http://127.0.0.1:11434/v1
  VTT_API_KEY      该接口的密钥（本地接口可随便填）
  VTT_LLM_MODEL    该接口上的模型名
  VTT_MOCK_ASR     设为 1 时用假转写器（只给自测用）
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Callable, Iterable

VERSION = "1.0.0"
SR = 16000
MEDIA_EXT = {".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv",
             ".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma"}
TEMPLATES = ["auto", "general", "lecture", "interview", "science", "meeting"]
HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent

Log = Callable[[str], None]


def _default_log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


class VttError(Exception):
    """带中文提示和错误码的异常；code 对应 references/05-errors.md。"""

    def __init__(self, code: str, msg: str, hint: str = ""):
        super().__init__(f"[{code}] {msg}" + (f"\n  建议：{hint}" if hint else ""))
        self.code, self.msg, self.hint = code, msg, hint


# ---------------------------------------------------------------- 基础工具
def ffmpeg_bin() -> str:
    p = os.environ.get("VTT_FFMPEG") or shutil.which("ffmpeg")
    if not p:
        raise VttError("E01", "找不到 ffmpeg", "先安装 ffmpeg 并加入 PATH，或设置环境变量 VTT_FFMPEG 指向 ffmpeg 可执行文件（见 references/01-install.md）")
    return p


def ffprobe_bin() -> str | None:
    f = ffmpeg_bin()
    cand = Path(f).with_name("ffprobe" + (".exe" if f.lower().endswith(".exe") else ""))
    if cand.exists():
        return str(cand)
    return shutil.which("ffprobe")


def run(cmd: list[str], timeout: int | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def is_url(s: str) -> bool:
    return bool(re.match(r"^https?://", s.strip(), re.I))


def extract_url(text: str) -> str | None:
    """从分享文案里抠出链接，例如「3.84 复制打开抖音… https://v.douyin.com/xxxx/ 看看」。"""
    m = re.search(r"https?://[^\s，。！？、\u3000\"'<>]+", text)
    return m.group(0).rstrip(").,;】」") if m else None


def safe_name(s: str, limit: int = 60) -> str:
    s = re.sub(r"[\\/:*?\"<>|\r\n\t#]+", "_", s).strip(" ._")
    s = re.sub(r"_+", "_", s)
    return (s[:limit].rstrip(" ._") or "video")


def fmt_ts(sec: float, srt: bool = False) -> str:
    if sec < 0:
        sec = 0.0
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    if srt:
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_ts(s: str) -> float:
    parts = [float(x) for x in s.replace(",", ".").split(":")]
    v = 0.0
    for p in parts:
        v = v * 60 + p
    return v


def media_duration(path: str | Path) -> float:
    fp = ffprobe_bin()
    if fp:
        r = run([fp, "-v", "error", "-show_entries", "format=duration", "-of", "default=nk=1:nw=1", str(path)])
        try:
            return float(r.stdout.decode().strip())
        except ValueError:
            pass
    # 没有 ffprobe 时从 ffmpeg 的输出里解析
    r = run([ffmpeg_bin(), "-hide_banner", "-i", str(path)])
    m = re.search(r"Duration:\s*(\d+:\d+:\d+\.\d+)", r.stderr.decode("utf-8", "ignore"))
    if not m:
        raise VttError("E03", f"读不出时长：{path}", "文件可能损坏或不是音视频文件")
    return parse_ts(m.group(1))


# ---------------------------------------------------------------- 下载
def fetch(url: str, out_dir: Path, log: Log = _default_log, audio_only: bool = True) -> Path:
    """用 yt-dlp 下载公开视频（默认只下音频，省流量）。不使用 cookie、不绕任何限制。"""
    try:
        import yt_dlp  # type: ignore
    except ImportError:
        raise VttError("E04", "没装 yt-dlp", "pip install -U yt-dlp（见 references/01-install.md）")
    out_dir.mkdir(parents=True, exist_ok=True)
    url = extract_url(url) or url
    opts = {
        "outtmpl": str(out_dir / "%(title).60B [%(id)s].%(ext)s"),
        "format": "bestaudio/best" if audio_only else "best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": False,
        "windowsfilenames": True,
        "retries": 3,
        "socket_timeout": 30,
    }
    ff = os.environ.get("VTT_FFMPEG")
    if ff:
        opts["ffmpeg_location"] = str(Path(ff).parent)
    log(f"下载中：{url}")
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info.get("_type") == "playlist":
                raise VttError("E05", "这是合集/播放列表", "一次只转一个视频：打开合集里具体那一集，复制它自己的链接")
            path = Path(ydl.prepare_filename(info))
    except VttError:
        raise
    except Exception as e:  # yt_dlp.utils.DownloadError 等
        txt = str(e)
        hint = "确认链接能在浏览器里直接打开、视频是公开的；更新 yt-dlp：pip install -U yt-dlp"
        if re.search(r"login|sign in|cookies|登录|private|members|premium|付费|会员|age", txt, re.I):
            hint = "这个视频需要登录、会员或付费才能看。本工具不绕过这些限制：请在平台内正常观看，或用你自己有权使用的本地文件（--input 本地路径）"
        raise VttError("E06", f"下载失败：{txt.splitlines()[-1][:300] if txt else e}", hint)
    if not path.exists():  # 合并或转码后扩展名可能变了
        cands = sorted(out_dir.glob(path.stem + ".*"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not cands:
            raise VttError("E06", "下载完成但找不到文件", "检查输出目录权限和剩余空间")
        path = cands[0]
    log(f"已下载：{path.name}")
    return path


# ---------------------------------------------------------------- 音频
def extract_audio(src: Path, dst: Path, start: float | None = None, dur: float | None = None) -> Path:
    """转成 16kHz 单声道 wav（whisper 的标准输入）。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(dst)]
    r = run(cmd)
    if r.returncode != 0 or not dst.exists() or dst.stat().st_size < 1000:
        err = r.stderr.decode("utf-8", "ignore")[-400:]
        if "does not contain any stream" in err or "Output file #0 does not contain" in err or "matches no streams" in err:
            raise VttError("E07", "这个文件里没有声音轨", "确认视频本身有声音；纯画面视频没有可转的文字")
        raise VttError("E03", f"提取音频失败：{err.strip() or '未知错误'}", "文件可能损坏；换一个格式或重新下载")
    return dst


def plan_chunks(total: float, chunk_sec: float, overlap: float = 0.0) -> list[tuple[float, float]]:
    """把总时长切成若干段，返回 [(开始, 长度)]。最后一段太短（<30%）时并入上一段。"""
    if chunk_sec <= 0 or total <= chunk_sec * 1.3:
        return [(0.0, total)]
    n = math.ceil(total / chunk_sec)
    out = []
    for i in range(n):
        st = i * chunk_sec
        ln = min(chunk_sec + overlap, total - st)
        out.append((st, ln))
    if len(out) >= 2 and out[-1][1] < chunk_sec * 0.3:
        st, _ = out[-2]
        out[-2] = (st, total - st)
        out.pop()
    return out


def load_pcm(wav: Path):
    import numpy as np  # faster-whisper 自带 numpy
    r = run([ffmpeg_bin(), "-v", "error", "-i", str(wav), "-f", "s16le", "-ac", "1", "-ar", str(SR), "-"])
    if r.returncode != 0:
        raise VttError("E03", "读取音频失败", r.stderr.decode("utf-8", "ignore")[-300:])
    return np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768.0


# ---------------------------------------------------------------- 转写
@dataclass
class Seg:
    start: float
    end: float
    text: str
    low_conf: bool = False


@dataclass
class Transcript:
    source: str
    title: str
    language: str
    duration: float
    model: str
    created: str
    segments: list[Seg] = field(default_factory=list)

    def to_json(self) -> dict:
        d = asdict(self)
        d["tool"] = f"video-to-text {VERSION}"
        return d

    @staticmethod
    def from_json(d: dict) -> "Transcript":
        segs = [Seg(**s) for s in d.get("segments", [])]
        return Transcript(d["source"], d["title"], d["language"], d["duration"], d["model"], d["created"], segs)


def zh_prompt(lang: str | None) -> str | None:
    # 让模型输出简体中文并带标点（不加时 tiny/base 经常输出繁体、没有标点）
    if lang in (None, "zh", "auto"):
        return "以下是普通话的句子，使用简体中文，带标点符号。"
    return None


_MODEL_CACHE: dict = {}


def get_model(size: str, device: str, compute: str | None, log: Log):
    key = (size, device, compute)
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError:
        raise VttError("E02", "没装 faster-whisper", "pip install -U faster-whisper（见 references/01-install.md）")
    dev = device
    if dev == "auto":
        try:
            import ctranslate2  # type: ignore
            dev = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            dev = "cpu"
    comp = compute or ("float16" if dev == "cuda" else "int8")
    kw = {"device": dev, "compute_type": comp}
    if os.environ.get("VTT_MODEL_DIR"):
        kw["download_root"] = os.environ["VTT_MODEL_DIR"]
    log(f"加载模型 {size}（{dev}/{comp}），首次使用会自动下载……")
    t = time.time()
    try:
        m = WhisperModel(size, **kw)
    except Exception as e:
        txt = str(e)
        if dev == "cuda" and re.search(r"cuda|cudnn|cublas|dll|\.so", txt, re.I):
            log(f"GPU 加载失败（{txt[:120]}），自动改用 CPU。要用显卡见 references/05-errors.md E09")
            kw.update(device="cpu", compute_type="int8")
            m = WhisperModel(size, **kw)
            dev, comp = "cpu", "int8"
        elif re.search(r"connect|timed out|resolve|huggingface|SSL|proxy", txt, re.I):
            raise VttError("E08", f"模型下载失败：{txt[:200]}", "网络连不上 Hugging Face：设置 HF_ENDPOINT=https://hf-mirror.com 再试，或手动下载模型放进 VTT_MODEL_DIR（见 references/02-models.md）")
        else:
            raise VttError("E10", f"模型加载失败：{txt[:300]}", "见 references/05-errors.md")
    log(f"模型就绪，用时 {time.time() - t:.1f}s")
    _MODEL_CACHE[key] = m
    return m


def _mock_transcribe(audio_len: float, offset: float) -> list[Seg]:
    """假转写器：每 5 秒一句，只用于离线自测。"""
    out, t, i = [], 0.0, 0
    while t < audio_len - 0.5:
        e = min(t + 5.0, audio_len)
        out.append(Seg(round(offset + t, 2), round(offset + e, 2), f"测试句子{int((offset + t) // 5) + 1}。"))
        t, i = e, i + 1
    return out


def transcribe(src: Path, work: Path, *, model_size: str | None = None, language: str | None = "zh",
               device: str | None = None, compute: str | None = None, chunk_min: float = 20,
               vad: bool = True, beam: int = 5, log: Log = _default_log, source_label: str | None = None,
               title: str | None = None) -> Transcript:
    """把一个本地音视频文件转成 Transcript。长音频按 chunk_min 分段、逐段缓存，中断后重跑会跳过已完成的段。"""
    model_size = model_size or os.environ.get("VTT_MODEL_SIZE", "small")
    device = device or os.environ.get("VTT_DEVICE", "auto")
    compute = compute or os.environ.get("VTT_COMPUTE") or None
    lang = None if language in (None, "", "auto") else language
    mock = os.environ.get("VTT_MOCK_ASR") == "1"
    work.mkdir(parents=True, exist_ok=True)
    total = media_duration(src)
    if total <= 0.3:
        raise VttError("E07", "音频太短或没有声音", "确认文件能正常播放并且有声音")
    chunks = plan_chunks(total, chunk_min * 60)
    log(f"时长 {fmt_ts(total)}，分 {len(chunks)} 段转写（模型 {'mock' if mock else model_size}）")
    model = None if mock else get_model(model_size, device, compute, log)
    all_segs: list[Seg] = []
    detected = lang or "auto"
    t0 = time.time()
    for i, (st, ln) in enumerate(chunks, 1):
        cache = work / f"part{i:03d}.json"
        if cache.exists():
            data = json.loads(cache.read_text("utf-8"))
            if data.get("start") == st and data.get("model") == ("mock" if mock else model_size):
                all_segs += [Seg(**s) for s in data["segments"]]
                detected = data.get("language", detected)
                log(f"  第 {i}/{len(chunks)} 段：已有缓存，跳过")
                continue
        wav = extract_audio(src, work / f"part{i:03d}.wav", st if st else None, ln if len(chunks) > 1 else None)
        if mock:
            segs = _mock_transcribe(ln, st)
            detected = lang or "zh"
        else:
            pcm = load_pcm(wav)
            it, info = model.transcribe(pcm, language=lang, vad_filter=vad, beam_size=beam,
                                        initial_prompt=zh_prompt(lang), condition_on_previous_text=False,
                                        word_timestamps=True)
            detected = info.language or detected
            segs = []
            for s in it:
                txt = s.text.strip()
                if not txt:
                    continue
                low = (getattr(s, "avg_logprob", 0) < -1.0) or (getattr(s, "no_speech_prob", 0) > 0.6)
                words = [(float(w.start), float(w.end), w.word) for w in (getattr(s, "words", None) or [])]
                for a, b, t in split_long(float(s.start), float(s.end), txt, words):
                    segs.append(Seg(round(st + a, 2), round(st + b, 2), t, bool(low)))
        cache.write_text(json.dumps({"start": st, "model": "mock" if mock else model_size, "language": detected,
                                     "segments": [asdict(s) for s in segs]}, ensure_ascii=False), "utf-8")
        try:
            wav.unlink()
        except OSError:
            pass
        all_segs += segs
        el = time.time() - t0
        log(f"  第 {i}/{len(chunks)} 段完成（{len(segs)} 句，累计 {el:.0f}s）")
    all_segs = dedupe(all_segs)
    return Transcript(source=source_label or str(src), title=title or src.stem, language=detected,
                      duration=round(total, 2), model="mock" if mock else model_size,
                      created=time.strftime("%Y-%m-%d %H:%M:%S"), segments=all_segs)


PUNCT = set("，。！？；、,.!?;… ")


def split_long(start: float, end: float, text: str, words: list, max_chars: int = 28,
               max_sec: float = 7.0, gap: float = 0.45) -> list:
    """一个识别段太长时（小模型常把几十秒合成一段），按词级时间戳在标点、空格或停顿处切成字幕大小。"""
    if not words or (len(text) <= max_chars and end - start <= max_sec):
        return [(start, end, text)]
    out, buf, bst = [], "", None
    for i, (a, b, w) in enumerate(words):
        if bst is None:
            bst = a
        buf += w
        nxt = words[i + 1][0] if i + 1 < len(words) else None
        clean = buf.strip()
        nxt_w = words[i + 1][2] if i + 1 < len(words) else ""
        brk = (w.strip()[-1:] in PUNCT) or w.endswith(" ") or nxt_w.startswith(" ") or \
            (nxt is not None and nxt - b >= gap)
        if nxt is None or (clean and ((brk and len(clean) >= 8) or len(clean) >= max_chars or b - bst >= max_sec)):
            if clean:
                out.append((bst, b, clean))
            buf, bst = "", None
    return out or [(start, end, text)]


def dedupe(segs: list[Seg]) -> list[Seg]:
    """去掉 whisper 常见的连续重复幻觉（同一句重复 3 次以上只留 1 次），按时间排序。"""
    segs = sorted(segs, key=lambda s: s.start)
    out: list[Seg] = []
    run_n = 0
    for s in segs:
        if out and s.text == out[-1].text:
            run_n += 1
            if run_n >= 2:
                out[-1].end = s.end
                continue
        else:
            run_n = 0
        out.append(s)
    return out


# ---------------------------------------------------------------- 输出
def to_txt(t: Transcript) -> str:
    return "\n".join(f"[{fmt_ts(s.start)}] {s.text}" + (" 〔待核〕" if s.low_conf else "") for s in t.segments) + "\n"


def to_srt(t: Transcript) -> str:
    lines = []
    for i, s in enumerate(t.segments, 1):
        lines += [str(i), f"{fmt_ts(s.start, True)} --> {fmt_ts(s.end, True)}", s.text, ""]
    return "\n".join(lines)


def paragraphs(t: Transcript, gap: float = 2.5, max_chars: int = 220) -> list[tuple[float, str, bool]]:
    """把短句合成段落：停顿超过 gap 秒或段落超过 max_chars 字就换段。"""
    out, buf, st, low, last_end = [], [], None, False, None
    for s in t.segments:
        if buf and ((s.start - (last_end or s.start)) > gap or sum(len(x) for x in buf) > max_chars):
            out.append((st, "".join(buf), low))
            buf, st, low = [], None, False
        if st is None:
            st = s.start
        buf.append(s.text + ("〔待核〕" if s.low_conf else ""))
        low = low or s.low_conf
        last_end = s.end
    if buf:
        out.append((st, "".join(buf), low))
    return out


def to_md(t: Transcript) -> str:
    n_low = sum(1 for s in t.segments if s.low_conf)
    head = [f"# 逐字稿：{t.title}", "",
            f"- 来源：{t.source}",
            f"- 时长：{fmt_ts(t.duration)}　语言：{t.language}　模型：{t.model}",
            f"- 生成时间：{t.created}（video-to-text {VERSION}，本地转写）",
            f"- 句数：{len(t.segments)}　待核句数：{n_low}（〔待核〕= 模型没把握，可能听错）", "",
            "> 这是机器转写稿，人名、术语、数字请对照原视频核实。", ""]
    body = [f"**[{fmt_ts(st)}]** {txt}\n" for st, txt, _ in paragraphs(t)]
    return "\n".join(head) + "\n".join(body)


def write_outputs(t: Transcript, out_dir: Path, formats: Iterable[str] = ("txt", "srt", "md", "json")) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    base = out_dir / safe_name(t.title)
    files = {}
    for f in formats:
        p = base.with_suffix(f".{f}") if f != "md" else Path(str(base) + ".逐字稿.md")
        if f == "txt":
            p.write_text(to_txt(t), "utf-8")
        elif f == "srt":
            p.write_text(to_srt(t), "utf-8")
        elif f == "md":
            p.write_text(to_md(t), "utf-8")
        elif f == "json":
            p.write_text(json.dumps(t.to_json(), ensure_ascii=False, indent=1), "utf-8")
        else:
            continue
        files[f] = str(p)
    return files


def load_transcript(path: Path) -> Transcript:
    """读 json（首选）或 txt/srt 逐字稿。"""
    txt = path.read_text("utf-8", errors="ignore")
    if path.suffix == ".json":
        return Transcript.from_json(json.loads(txt))
    segs = []
    if path.suffix == ".srt":
        for m in re.finditer(r"(\d+:\d+:\d+,\d+)\s*-->\s*(\d+:\d+:\d+,\d+)\s*\n(.+?)(?:\n\n|\Z)", txt, re.S):
            segs.append(Seg(parse_ts(m.group(1)), parse_ts(m.group(2)), m.group(3).strip().replace("\n", " ")))
    else:
        for m in re.finditer(r"^\[(\d+:\d+(?::\d+)?)\]\s*(.+)$", txt, re.M):
            st = parse_ts(m.group(1))
            segs.append(Seg(st, st, m.group(2).replace("〔待核〕", "").strip(), "〔待核〕" in m.group(2)))
        for i in range(len(segs) - 1):
            segs[i].end = segs[i + 1].start
    if not segs:
        raise VttError("E11", f"{path.name} 里没找到带时间点的句子", "请传 transcribe 生成的 .json / .txt / .srt")
    dur = segs[-1].end or segs[-1].start
    return Transcript(str(path), path.stem.replace(".逐字稿", ""), "auto", dur, "unknown", "", segs)


# ---------------------------------------------------------------- 笔记
def template_text(name: str) -> str:
    p = SKILL_ROOT / "assets" / "templates" / f"{name}.md"
    if not p.exists():
        raise VttError("E12", f"没有模板 {name}", f"可选：{', '.join(TEMPLATES[1:])}")
    return p.read_text("utf-8")


def guess_template(t: Transcript) -> str:
    text = "".join(s.text for s in t.segments[:400])
    score = {
        "lecture": len(re.findall(r"同学|这节课|知识点|考点|例题|公式|我们来看|第[一二三四五六七八九十\d]+[章节讲]|作业", text)),
        "interview": len(re.findall(r"嘉宾|主持|您|请问|你怎么看|欢迎|访谈|播客|聊聊", text)),
        "meeting": len(re.findall(r"会议|议题|同步一下|进度|负责人|截止|下周|排期|待办|对齐", text)),
        "science": len(re.findall(r"研究|实验|科学家|原理|数据|发现|为什么|宇宙|细胞|论文", text)),
    }
    best = max(score, key=score.get)
    return best if score[best] >= 3 else "general"


def chunk_transcript_text(t: Transcript, max_chars: int = 6000) -> list[str]:
    parts, buf, n = [], [], 0
    for st, txt, low in paragraphs(t):
        line = f"[{fmt_ts(st)}] {txt}"
        if buf and n + len(line) > max_chars:
            parts.append("\n".join(buf))
            buf, n = [], 0
        buf.append(line)
        n += len(line)
    if buf:
        parts.append("\n".join(buf))
    return parts


RULES = """你是严谨的笔记整理员。铁律：
1. 只根据给你的逐字稿写，逐字稿里没有的内容一个字都不要加，不要用你自己的知识补充、引申或纠正。
2. 每个要点后面用 [mm:ss] 或 [hh:mm:ss] 标出它在逐字稿里的时间点，时间点必须是逐字稿里真实出现过的。
3. 逐字稿里带〔待核〕、明显听错、前后矛盾或你拿不准的地方，原样保留并标「（待核）」，不要猜。
4. 人名、数字、术语按逐字稿原样写；逐字稿可能有同音错字，只在非常明显时用「（疑为：xx）」提示，不要直接改。
5. 用简体中文输出 Markdown。"""


def _chat(messages: list[dict], timeout: int = 300) -> str:
    base = (os.environ.get("VTT_API_BASE") or os.environ.get("OPENAI_BASE_URL") or "").rstrip("/")
    key = os.environ.get("VTT_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    model = os.environ.get("VTT_LLM_MODEL") or os.environ.get("OPENAI_MODEL") or ""
    if not base or not model:
        raise VttError("E13", "没配置笔记用的模型接口", "设置 VTT_API_BASE（如 http://127.0.0.1:11434/v1）、VTT_LLM_MODEL、VTT_API_KEY 后再生成笔记；或者让当前对话里的 AI 直接读逐字稿写笔记（见 SKILL.md 第 5 步）")
    url = base + ("/chat/completions" if not base.endswith("/chat/completions") else "")
    body = json.dumps({"model": model, "messages": messages, "temperature": 0.2}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key or 'none'}"})
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
            return data["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "ignore")[:300]
            if e.code in (401, 403):
                raise VttError("E14", f"接口拒绝（{e.code}）：{msg}", "检查 VTT_API_KEY 是否正确、是否有这个模型的权限")
            if e.code == 429:
                raise VttError("E15", "接口限流（429）", "稍后再试或换一个模型；不要连续重试")
            last = f"HTTP {e.code}: {msg}"
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = str(e)
        except (KeyError, ValueError) as e:
            raise VttError("E16", f"接口返回格式不对：{e}", "确认这是 OpenAI 兼容接口（/v1/chat/completions）")
        time.sleep(2 * (attempt + 1))
    raise VttError("E16", f"调用接口失败：{last}", "检查 VTT_API_BASE 地址能否访问")


def build_note_messages(t: Transcript, template: str, part: str, idx: int, total: int) -> list[dict]:
    return [{"role": "system", "content": RULES},
            {"role": "user", "content": f"视频：{t.title}\n这是逐字稿第 {idx}/{total} 部分。请提炼这一部分的要点（带时间点），供最后合并成笔记。\n\n{part}"}]


def make_notes(t: Transcript, template: str = "auto", log: Log = _default_log, max_chars: int = 6000) -> str:
    tpl = guess_template(t) if template == "auto" else template
    tpl_body = template_text(tpl)
    parts = chunk_transcript_text(t, max_chars)
    log(f"笔记模板：{tpl}；逐字稿分 {len(parts)} 块交给模型")
    if len(parts) == 1:
        material = parts[0]
        intro = "以下是完整逐字稿"
    else:
        digests = []
        for i, p in enumerate(parts, 1):
            log(f"  提炼第 {i}/{len(parts)} 块……")
            digests.append(f"## 第 {i} 部分要点\n" + _chat(build_note_messages(t, tpl, p, i, len(parts))))
        material = "\n\n".join(digests)
        intro = "以下是逐字稿分块提炼出的要点（时间点均来自逐字稿）"
    msgs = [{"role": "system", "content": RULES},
            {"role": "user", "content": f"视频：{t.title}（时长 {fmt_ts(t.duration)}）\n请严格按下面的模板写成笔记，模板里某一节逐字稿没涉及就写「视频中未提到」。\n\n=== 模板 ===\n{tpl_body}\n\n=== {intro} ===\n{material}"}]
    notes = _chat(msgs)
    footer = (f"\n\n---\n*本笔记由模型根据本地逐字稿整理（模板：{tpl}），时间点可用 `vtt.py verify` 校验；"
              f"内容以原视频为准，标「待核」处请回看原片。*\n")
    return notes + footer


def verify_notes(notes_text: str, t: Transcript, tol: float = 3.0) -> dict:
    """检查笔记里引用的时间点是否都落在逐字稿里（防止模型编时间点）。"""
    cites = re.findall(r"\[(\d{1,2}:\d{2}(?::\d{2})?)\]", notes_text)
    starts = [s.start for s in t.segments]
    bad, ok = [], 0
    for c in cites:
        v = parse_ts(c)
        hit = any(s.start - tol <= v <= max(s.end, s.start) + tol for s in t.segments) or \
            any(abs(v - x) <= tol for x in starts)
        if hit:
            ok += 1
        else:
            bad.append(c)
    return {"citations": len(cites), "matched": ok, "unmatched": bad,
            "pass": len(cites) > 0 and not bad,
            "note": "没有任何时间点引用" if not cites else ("全部能在逐字稿里找到" if not bad else "以下时间点在逐字稿里找不到，可能是模型编的")}


# ---------------------------------------------------------------- 环境检查
def check_env() -> dict:
    res = {"version": VERSION, "python": sys.version.split()[0], "platform": sys.platform}
    try:
        f = ffmpeg_bin()
        r = run([f, "-version"])
        res["ffmpeg"] = r.stdout.decode("utf-8", "ignore").splitlines()[0][:80]
    except VttError as e:
        res["ffmpeg"] = None
        res["ffmpeg_hint"] = e.hint
    for mod in ("faster_whisper", "yt_dlp", "ctranslate2", "numpy"):
        try:
            m = __import__(mod)
            v = getattr(m, "__version__", None) or getattr(getattr(m, "version", None), "__version__", "ok")
            res[mod] = str(v)
        except Exception:
            res[mod] = None
    try:
        import ctranslate2  # type: ignore
        res["cuda_devices"] = ctranslate2.get_cuda_device_count()
    except Exception:
        res["cuda_devices"] = 0
    res["model_size"] = os.environ.get("VTT_MODEL_SIZE", "small")
    res["notes_api"] = bool((os.environ.get("VTT_API_BASE") or os.environ.get("OPENAI_BASE_URL")) and
                            (os.environ.get("VTT_LLM_MODEL") or os.environ.get("OPENAI_MODEL")))
    missing = [k for k in ("ffmpeg", "faster_whisper") if not res.get(k)]
    res["ready_transcribe"] = not missing
    res["ready_url"] = not missing and bool(res.get("yt_dlp"))
    res["missing"] = missing + ([] if res.get("yt_dlp") else ["yt_dlp（只影响贴链接）"])
    return res


# ---------------------------------------------------------------- 一条龙
def resolve_input(inp: str, work: Path, log: Log = _default_log) -> tuple[Path, str]:
    """返回 (本地文件, 来源说明)。inp 可以是链接、分享文案或本地路径。"""
    s = inp.strip().strip('"').strip("'")
    url = s if is_url(s) else extract_url(s)
    if url and not Path(s).exists():
        return fetch(url, work / "download", log), url
    p = Path(os.path.expanduser(s))
    if not p.exists():
        raise VttError("E17", f"找不到文件：{s}", "检查路径；Windows 路径含空格要整体加引号")
    if p.suffix.lower() not in MEDIA_EXT:
        log(f"提醒：{p.suffix} 不是常见音视频扩展名，仍尝试处理")
    return p, str(p)


def pipeline(inp: str, out_dir: Path, *, notes: bool = False, template: str = "auto",
             log: Log = _default_log, keep_media: bool = False, **tkw) -> dict:
    out_dir = Path(out_dir)
    work = out_dir / ".vtt-work"
    src, label = resolve_input(inp, work, log)
    sub = work / safe_name(src.stem, 40)
    t = transcribe(src, sub, source_label=label, log=log, **tkw)
    files = write_outputs(t, out_dir)
    result = {"title": t.title, "duration": fmt_ts(t.duration), "segments": len(t.segments),
              "low_conf": sum(1 for s in t.segments if s.low_conf), "language": t.language,
              "model": t.model, "files": files}
    if notes:
        n = make_notes(t, template, log)
        p = Path(str(out_dir / safe_name(t.title)) + ".笔记.md")
        p.write_text(n, "utf-8")
        result["files"]["notes"] = str(p)
        result["verify"] = verify_notes(n, t)
    if not keep_media and src.parent == work / "download":
        try:
            src.unlink()
        except OSError:
            pass
    return result
