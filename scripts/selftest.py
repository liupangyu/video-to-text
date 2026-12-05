#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
离线自测：不需要 whisper 模型、不联网（只连本机 127.0.0.1 上的假接口）。
需要：Python 3.9+、ffmpeg。用法：python selftest.py  或  python vtt.py selftest
可选：python selftest.py --real <有人声的音频/视频>  额外用真模型（VTT_MODEL_SIZE，默认 tiny）转一次。
"""
from __future__ import annotations

import http.server
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import vtt_core as core  # noqa: E402

PASS, FAIL = 0, 0
FAILS = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        FAILS.append(name)
        print(f"  ✗ {name}  {detail}")


def quiet(_msg):
    pass


def gen_media(d):
    ff = core.ffmpeg_bin()
    files = {"audio": d / "tone.wav", "video": d / "clip.mp4", "silent": d / "noaudio.mp4"}
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                    "-ac", "1", "-ar", "16000", str(files["audio"])], check=True)
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=75",
                    "-f", "lavfi", "-i", "sine=frequency=330:duration=75", "-shortest",
                    "-c:v", "mpeg4", "-c:a", "aac", str(files["video"])], check=True)
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=3",
                    "-c:v", "mpeg4", str(files["silent"])], check=True)
    return files


class MockAPI(http.server.BaseHTTPRequestHandler):
    calls = []
    mode = "ok"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n).decode("utf-8"))
        MockAPI.calls.append({"auth": self.headers.get("Authorization"), "body": body})
        if MockAPI.mode in ("401", "429"):
            self.send_response(int(MockAPI.mode))
            self.end_headers()
            self.wfile.write(b'{"error":"x"}')
            return
        user = body["messages"][-1]["content"]
        ts = re.findall(r"\[(\d{2}:\d{2})\]", user)
        first = ts[0] if ts else "00:00"
        last = ts[-1] if ts else "00:00"
        content = f"## 一句话总结\n测试视频 [{first}]\n\n## 核心观点\n- 观点一 [{first}]\n- 观点二 [{last}]"
        out = json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(out)


def start_mock():
    srv = http.server.HTTPServer(("127.0.0.1", 0), MockAPI)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/v1"


class MCP:
    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, str(HERE / "mcp_server.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.i = 0

    def send(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.i += 1
            msg["id"] = self.i
        self.p.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
        self.p.stdin.flush()
        if notify:
            return None
        return json.loads(self.p.stdout.readline().decode("utf-8"))

    def tool(self, name, args):
        r = self.send("tools/call", {"name": name, "arguments": args})
        res = r["result"]
        txt = res["content"][0]["text"]
        try:
            data = json.loads(txt)
        except ValueError:
            data = txt
        return res.get("isError", False), data

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=10)


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    print(f"video-to-text {core.VERSION} 自测")
    tmp = Path(tempfile.mkdtemp(prefix="vtt-selftest-"))
    S = core.Seg

    print("[1] 时间格式")
    check("fmt_ts 分秒", core.fmt_ts(75.4) == "01:15")
    check("fmt_ts 小时", core.fmt_ts(3725) == "01:02:05")
    check("fmt_ts srt", core.fmt_ts(3.5, True) == "00:00:03,500")
    check("parse_ts 往返", abs(core.parse_ts(core.fmt_ts(3725.0)) - 3725) < 0.01)
    check("parse_ts srt", abs(core.parse_ts("00:01:02,250") - 62.25) < 1e-6)

    print("[2] 链接与文件名")
    share = "7.15 复制打开抖音，看看【某作者的作品】别再这样用AI了 https://v.douyin.com/AbC123xy/ k@D.ux 05/12"
    check("从分享文案抠链接", core.extract_url(share) == "https://v.douyin.com/AbC123xy/", str(core.extract_url(share)))
    check("B站链接", core.extract_url("看这个【标题】https://www.bilibili.com/video/BV1xx411c7mD?p=2，不错") ==
          "https://www.bilibili.com/video/BV1xx411c7mD?p=2")
    check("is_url", core.is_url("https://youtu.be/x") and not core.is_url("C:\\a.mp4"))
    check("safe_name 去非法字符", core.safe_name('a/b:c*?"<>|d') == "a_b_c_d")
    check("safe_name 空", core.safe_name("///") == "video")

    print("[3] 分段规划")
    check("短音频不分段", core.plan_chunks(600, 1200) == [(0.0, 600)])
    pc = core.plan_chunks(3700, 1200)
    check("长音频分 3 段且尾段并入", len(pc) == 3 and abs(sum(l for _, l in pc) - 3700) < 1e-6, str(pc))
    check("chunk=0 不分段", core.plan_chunks(9999, 0) == [(0.0, 9999)])
    pc2 = core.plan_chunks(5000, 1200)
    check("覆盖全长无缝", all(abs(pc2[i][0] + pc2[i][1] - pc2[i + 1][0]) < 1e-6 for i in range(len(pc2) - 1)))

    print("[4] 去重复幻觉")
    d = core.dedupe([S(0, 1, "a"), S(1, 2, "谢谢观看"), S(2, 3, "谢谢观看"), S(3, 4, "谢谢观看"), S(4, 5, "谢谢观看"), S(5, 6, "b")])
    check("连续重复折叠", [s.text for s in d].count("谢谢观看") == 2 and d[-1].text == "b", str([s.text for s in d]))

    print("[5] 媒体处理（ffmpeg）")
    try:
        files = gen_media(tmp)
        ok_media = True
    except Exception as e:
        ok_media = False
        files = {}
        check("生成测试媒体", False, str(e))
    if ok_media:
        check("读取时长", abs(core.media_duration(files["video"]) - 75) < 1.5)
        w = core.extract_audio(files["video"], tmp / "x.wav")
        check("提取 16k 单声道 wav", w.exists() and abs(core.media_duration(w) - 75) < 1.5)
        w2 = core.extract_audio(files["video"], tmp / "y.wav", 30, 10)
        check("按区间截取", abs(core.media_duration(w2) - 10) < 0.6)
        try:
            core.extract_audio(files["silent"], tmp / "z.wav")
            check("无声视频报 E07", False, "没有报错")
        except core.VttError as e:
            check("无声视频报 E07", e.code == "E07", e.code)

    print("[6] 一条龙（假转写器）")
    os.environ["VTT_MOCK_ASR"] = "1"
    t = None
    if ok_media:
        logs = []
        out = tmp / "out"
        r = core.pipeline(str(files["video"]), out, log=logs.append, chunk_min=0.5)
        nexp = len(core.plan_chunks(core.media_duration(files["video"]), 30))
        check(f"分段数 = {nexp}", nexp >= 2 and any(f"分 {nexp} 段" in x for x in logs), ";".join(logs[:2]))
        f = r["files"]
        check("四种输出都在", all(Path(f[k]).exists() for k in ("txt", "srt", "md", "json")))
        t = core.load_transcript(Path(f["json"]))
        starts = [s.start for s in t.segments]
        check("时间点递增且跨段连续", starts == sorted(starts) and max(starts) > 45, str(starts[-3:]))
        check("最后一句不超过总时长", t.segments[-1].end <= t.duration + 0.01)
        srt = core.load_transcript(Path(f["srt"]))
        check("srt 可读回", len(srt.segments) == len(t.segments))
        txt = core.load_transcript(Path(f["txt"]))
        check("txt 可读回", len(txt.segments) == len(t.segments))
        md = Path(f["md"]).read_text("utf-8")
        check("md 有标题和时间点", md.startswith("# 逐字稿：") and "**[00:00]**" in md)
        logs2 = []
        core.pipeline(str(files["video"]), out, log=logs2.append, chunk_min=0.5)
        check("断点续转：第二次走缓存", sum("已有缓存" in x for x in logs2) == nexp, ";".join(logs2))
        try:
            core.pipeline(str(tmp / "不存在.mp4"), out, log=quiet)
            check("文件不存在报 E17", False)
        except core.VttError as e:
            check("文件不存在报 E17", e.code == "E17")

    print("[7] 模板与分块")
    lec = core.Transcript("x", "课", "zh", 100, "mock", "", [S(i, i + 1, "同学们这节课我们讲例题和公式，知识点很重要") for i in range(10)])
    check("自动判断网课模板", core.guess_template(lec) == "lecture")
    gen = core.Transcript("x", "杂", "zh", 100, "mock", "", [S(0, 1, "今天天气不错")])
    check("不明确时用通用模板", core.guess_template(gen) == "general")
    for n in core.TEMPLATES[1:]:
        check(f"模板 {n} 存在", "待核" in core.template_text(n))
    big = core.Transcript("x", "长", "zh", 3000, "mock", "",
                          [S(i * 4.0, i * 4.0 + 3.9, "这是一句比较长的测试内容用来凑字数。" * 3) for i in range(600)])
    parts = core.chunk_transcript_text(big, 6000)
    check("长逐字稿分块", len(parts) > 3 and all(len(p) <= 6400 for p in parts), str([len(p) for p in parts][:5]))

    print("[8] 笔记（本机假接口）")
    for k in ("VTT_API_BASE", "OPENAI_BASE_URL", "VTT_LLM_MODEL", "OPENAI_MODEL"):
        os.environ.pop(k, None)
    try:
        core.make_notes(gen, "general")
        check("未配置接口报 E13", False)
    except core.VttError as e:
        check("未配置接口报 E13", e.code == "E13")
    base = start_mock()
    os.environ.update(VTT_API_BASE=base, VTT_LLM_MODEL="mock-model", VTT_API_KEY="test-key-123")
    MockAPI.calls.clear()
    if t is not None:
        notes = core.make_notes(t, "general", log=quiet)
        check("单块笔记只调 1 次", len(MockAPI.calls) == 1)
        check("带上 Authorization", MockAPI.calls[0]["auth"] == "Bearer test-key-123")
        check("提示词包含铁律", "逐字稿里没有的内容" in MockAPI.calls[0]["body"]["messages"][0]["content"])
        check("模板内容送进去了", "一句话总结" in MockAPI.calls[0]["body"]["messages"][-1]["content"])
        v = core.verify_notes(notes, t)
        check("笔记时间点校验通过", v["pass"], str(v))
        v2 = core.verify_notes(notes + "\n- 编的 [59:59]", t)
        check("能抓出编造的时间点", not v2["pass"] and "59:59" in v2["unmatched"])
        check("没有时间点判不通过", not core.verify_notes("没有引用", t)["pass"])
    MockAPI.calls.clear()
    core.make_notes(big, "lecture", log=quiet)
    check("长逐字稿：分块提炼 + 合并", len(MockAPI.calls) == len(parts) + 1, f"{len(MockAPI.calls)} vs {len(parts) + 1}")
    MockAPI.mode = "401"
    try:
        core.make_notes(gen, "general", log=quiet)
        check("401 报 E14", False)
    except core.VttError as e:
        check("401 报 E14", e.code == "E14")
    MockAPI.mode = "429"
    MockAPI.calls.clear()
    try:
        core.make_notes(gen, "general", log=quiet)
        check("429 报 E15 且不重试", False)
    except core.VttError as e:
        check("429 报 E15 且不重试", e.code == "E15" and len(MockAPI.calls) == 1)
    MockAPI.mode = "ok"

    print("[9] MCP server（stdio）")
    if ok_media:
        env = dict(os.environ, VTT_MOCK_ASR="1", PYTHONIOENCODING="utf-8")
        m = MCP(env)
        try:
            r = m.send("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "selftest", "version": "1"}})
            check("握手 initialize", r["result"]["serverInfo"]["name"] == "video-to-text"
                  and r["result"]["protocolVersion"] == "2025-06-18")
            m.send("notifications/initialized", notify=True)
            check("ping", m.send("ping")["result"] == {})
            tl = m.send("tools/list")["result"]["tools"]
            names = {x["name"] for x in tl}
            check("列出 6 个工具", names == {"check_env", "transcribe_video", "read_transcript", "make_notes",
                                         "verify_notes", "list_templates"}, str(names))
            check("每个工具有 inputSchema", all(x["inputSchema"]["type"] == "object" for x in tl))
            err, env_r = m.tool("check_env", {})
            check("check_env", not err and "ffmpeg" in env_r)
            err, tr = m.tool("transcribe_video", {"input": str(files["audio"]), "out_dir": str(tmp / "mcp"), "chunk_min": 0})
            ok_tr = (not err) and isinstance(tr, dict) and Path(tr["files"]["json"]).exists() and "[00:00]" in tr["preview"]
            check("transcribe_video", ok_tr, str(tr)[:200])
            if ok_tr:
                err, rd = m.tool("read_transcript", {"path": tr["files"]["json"], "max_chars": 500})
                check("read_transcript", not err and rd["text"].startswith("[00:00]"))
                err, vf = m.tool("verify_notes", {"transcript": tr["files"]["json"], "notes_text": "- 要点 [00:05]"})
                check("verify_notes", not err and vf["pass"])
                err, mn = m.tool("make_notes", {"transcript": tr["files"]["json"], "template": "general"})
                check("make_notes（假接口）", not err and Path(mn["notes"]).exists(), str(mn)[:200])
            err, lt = m.tool("list_templates", {"name": "meeting"})
            check("list_templates", not err and "待办事项" in lt["meeting"])
            err, bad = m.tool("transcribe_video", {"input": str(tmp / "nope.mp4")})
            check("错误放进 isError 不崩溃", err and bad["error"] == "E17")
            r = m.send("no/such/method")
            check("未知方法 -32601", r.get("error", {}).get("code") == -32601)
            check("server 仍存活", m.send("ping")["result"] == {})
        finally:
            m.close()

    print("[10] 命令行")
    env = dict(os.environ, VTT_MOCK_ASR="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, str(HERE / "vtt.py"), "doctor", "--json"], capture_output=True, env=env)
    try:
        dj = json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])
        check("doctor --json", "ffmpeg" in dj and "ready_transcribe" in dj)
    except Exception as e:
        check("doctor --json", False, str(e))
    if ok_media:
        r = subprocess.run([sys.executable, str(HERE / "vtt.py"), "run", str(files["audio"]), "-o", str(tmp / "cli"),
                            "--chunk-min", "0", "--json"], capture_output=True, env=env)
        try:
            rj = json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])
            check("run --json", Path(rj["files"]["srt"]).exists())
        except Exception as e:
            check("run --json", False, r.stderr.decode("utf-8", "ignore")[-300:] or str(e))
        r = subprocess.run([sys.executable, str(HERE / "vtt.py"), "run", str(tmp / "nope.mp4"), "--json"], capture_output=True, env=env)
        check("出错返回码 1 + JSON 错误", r.returncode == 1 and '"E17"' in r.stdout.decode("utf-8"))

    print("[11] 包完整性")
    sk = (ROOT / "SKILL.md").read_text("utf-8") if (ROOT / "SKILL.md").exists() else ""
    fm = re.match(r"^---\n(.*?)\n---\n", sk, re.S)
    check("SKILL.md 有 frontmatter", bool(fm))
    if fm:
        check("frontmatter 有 name", re.search(r"^name:\s*video-to-text\s*$", fm.group(1), re.M) is not None)
        check("frontmatter 有 description", re.search(r"^description:\s*\S", fm.group(1), re.M) is not None)
    refs = set(re.findall(r"((?:references|assets)/[\w\-./]+\.(?:md|json))", sk))
    missing = [x for x in refs if not (ROOT / x).exists()]
    check(f"SKILL.md 引用的 {len(refs)} 个文件都存在", bool(refs) and not missing, str(missing))
    for cfg in sorted((ROOT / "assets" / "mcp-configs").glob("*.json")):
        try:
            json.loads(cfg.read_text("utf-8"))
            check(f"配置示例 {cfg.name} 是合法 JSON", True)
        except Exception as e:
            check(f"配置示例 {cfg.name} 是合法 JSON", False, str(e))

    print("[12] 隐私扫描（包内不应有密钥 / 私人路径 / IP）")
    pats = {
        "API 密钥": r"\b(sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_\-]{30,}|ghp_[A-Za-z0-9]{30,})",
        "Windows 私人盘符路径": r"\b[D-Zd-z]:\\",
        "非本机 IP": r"\b(?!127\.0\.0\.1\b)(?!0\.0\.0\.0\b)\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
    }
    hits = []
    for p in ROOT.rglob("*"):
        if "node_modules" in p.parts:
            continue
        if p.is_file() and p.suffix in (".md", ".py", ".js", ".mjs", ".json", ".txt", ".yml", ".yaml") and p.name != "selftest.py":
            s = p.read_text("utf-8", errors="ignore")
            for label, pat in pats.items():
                for mm in re.finditer(pat, s):
                    hits.append(f"{p.relative_to(ROOT)}: {label}: {mm.group(0)[:40]}")
    check("没有疑似隐私内容", not hits, "\n    " + "\n    ".join(hits[:10]))

    if "--real" in argv:
        i = argv.index("--real")
        src = Path(argv[i + 1])
        os.environ.pop("VTT_MOCK_ASR", None)
        size = os.environ.get("VTT_MODEL_SIZE", "tiny")
        print(f"[13] 真模型转写：{src.name}（模型 {size}）")
        tr = core.transcribe(src, tmp / "real", model_size=size, chunk_min=0)
        text = "".join(s.text for s in tr.segments)
        print("    " + text[:200])
        check("真模型出了文字", len(text) > 5)

    print(f"\n结果：{PASS} 通过，{FAIL} 失败")
    if FAILS:
        print("失败项：" + "；".join(FAILS))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
