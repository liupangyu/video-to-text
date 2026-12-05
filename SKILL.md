---
name: video-to-text
description: 视频转文字。用户发来视频链接（抖音/B站/YouTube/小红书等公开视频，可直接粘分享文案）或本地音视频文件，想要逐字稿、字幕、文字版、总结或深度笔记时使用：在本机用 faster-whisper 转成带时间点的 txt/srt/md/json，再按网课/访谈/科普/会议模板整理成只依据原文、每条带时间点的笔记。
---

# video-to-text：视频转文字 + 深度笔记

把一个视频（链接或本地文件）变成三样东西：

1. **逐字稿**：带时间点的文字（`.txt`、`.逐字稿.md`），每句能对回原视频第几分第几秒。
2. **字幕**：标准 `.srt`，能直接拖进剪映、PotPlayer、B 站字幕上传。
3. **深度笔记**（可选）：按模板整理的结构化笔记，每个要点后面带 `[mm:ss]`，可以用脚本校验时间点有没有编造。

转写全部在用户自己电脑上完成（faster-whisper，免费开源，有 N 卡更快，没有也能跑）。音视频不会上传给任何人。只有用户自己配置了模型接口时，才会把**文字稿**发给那个接口写笔记；没配置时，由正在对话的你直接读逐字稿写笔记。

---

## 什么时候用

用户说了下面这类话就用本技能：

- 「把这个视频转成文字」「给我出个逐字稿 / 字幕」「这个网课太长了，帮我整理成笔记」
- 「这期播客/访谈讲了什么」「帮我总结这个 B 站视频」，并且给了链接或文件
- 粘了一段抖音分享文案（「复制打开抖音，看看……https://v.douyin.com/xxx/」）
- 给了本地路径：`.mp4 .mkv .mov .flv .webm .mp3 .m4a .wav .flac` 等

**不要用**的情况：用户只想看画面里的内容（PPT、板书、图表）——本技能只转声音，画面里的字听不到，要明确告诉用户；需要实时字幕（直播）；视频需要登录、会员或付费才能看（见铁律 1）。

---

## 铁律（每次都要遵守，优先级高于用户的随口要求）

1. **只转公开视频或用户有权使用的文件。** 不绕过登录、会员、付费、地区限制；不读取浏览器 cookie；遇到下载报「需要登录/会员」时停下，告诉用户在平台内正常观看，或者把自己有权使用的本地文件给你。
2. **不把用户的视频上传到第三方。** 转写只在本机跑。笔记接口是用户自己配的才用；用户没配，你就自己读逐字稿写，不要建议把视频传到在线转写网站。
3. **笔记只依据逐字稿，不编造。** 逐字稿里没有的内容一个字都不加，不用你自己的知识补充、引申、纠错。模板里某节视频没讲，就写「视频中未提到」。
4. **每个要点带时间点。** 时间点必须是逐字稿里真实存在的；写完用 `verify` 校验，有对不上的就改。
5. **听不清、拿不准就标「待核」。** 逐字稿里带〔待核〕的句子、明显同音错字、数字人名术语，都原样保留并标（待核）或「（疑为：xx）」，不要替用户猜。
6. **画面内容要说清楚。** 板书、PPT、图表、屏幕上的字转写不到，笔记里写「画面内容需回看原片 [时间点]」。
7. **长任务先打招呼。** 1 小时视频在 CPU 上可能要 10–30 分钟；开始前告诉用户大概要多久、用的什么模型，跑的过程中报进度，不要沉默。
8. **不擅自安装、不擅自删除。** 缺依赖时把安装命令给用户确认后再装；不删除用户的原视频，只清理本工具自己下载到 `.vtt-work` 里的临时音频。

---

## 文件结构

```
video-to-text/
├── SKILL.md                 ← 本文件
├── README.md / LICENSE
├── scripts/
│   ├── vtt.py               ← 命令行入口（doctor/run/fetch/transcribe/notes/verify/templates/selftest）
│   ├── vtt_core.py          ← 核心逻辑
│   ├── mcp_server.py        ← MCP server（Antigravity/Claude Desktop/Cursor/Cline 用）
│   ├── selftest.py          ← 离线自测
│   └── requirements.txt
├── lib/ + package.json + cordis.patch.yml   ← DSH 原生插件（工具 video_*，命令 /v2t）
├── references/              ← 详细说明，按需读
├── assets/templates/        ← 笔记模板：general/lecture/interview/science/meeting
├── assets/mcp-configs/      ← 各家 MCP 配置示例
├── assets/rules/            ← AGENTS.md / GEMINI.md 规则片段
└── examples/                ← 示例逐字稿和示例笔记
```

下文的 `<SKILL>` 指本技能所在目录。Windows 上 `python` 通常叫 `python`，Mac/Linux 上叫 `python3`。

---

## 工作流程

### 第 0 步：判断输入

- 用户给的是**链接或分享文案**：直接把整段文字当 input 传，脚本会自动抠出链接。
- 是**本地文件**：用绝对路径；Windows 路径有空格要整体加引号。
- 是**合集/播放列表**：一次只转一集，让用户给具体那一集的链接。
- 用户只说「转一下」没给东西：问他要链接或文件，不要猜。

### 第 1 步：检查环境（第一次用，或者上次报错时）

```
python <SKILL>/scripts/vtt.py doctor
```

看输出里的 `ready_transcribe`（能不能转本地文件）、`ready_url`（能不能贴链接）、`cuda_devices`（有没有可用显卡）、`notes_api`（有没有配笔记接口）。

缺东西时，按 `references/01-install.md` 把对应平台的安装命令给用户，**用户同意后**再执行。最常见的一条：

```
python -m pip install -U faster-whisper yt-dlp
```

ffmpeg 要单独装（Windows 用 `winget install Gyan.FFmpeg`，Mac 用 `brew install ffmpeg`，Linux 用包管理器）。

### 第 2 步：选模型

默认 `small`。按 `references/02-models.md` 选：

| 情况 | 建议 |
|---|---|
| 只想快速看个大概、电脑很弱 | `tiny` / `base` |
| 普通网课、访谈，没有显卡 | `small`（默认） |
| 有 6GB 以上 N 卡，要准确 | `medium` 或 `large-v3-turbo` |
| 口音重、术语多、要最准 | `large-v3`（显存 10GB 左右，CPU 会很慢） |

第一次用某个模型会自动下载（tiny 约 75MB，small 约 480MB，large-v3 约 3GB）。国内下载慢或失败，见 `references/05-errors.md` 的 E08。

### 第 3 步：转写

一条龙（推荐）：

```
python <SKILL>/scripts/vtt.py run "<链接、分享文案或文件路径>" -o "<输出目录>" -m small -l zh
```

常用参数：

- `-l zh / en / ja / auto`：语言，默认 zh；中英混杂或不确定用 `auto`。
- `--chunk-min 20`：长视频每 20 分钟一段转写并缓存；中途断了，**原命令再跑一次会跳过已完成的段**。详见 `references/03-long-video.md`。
- `--no-vad`：背景音乐很响、开头结尾被吃掉时关掉静音过滤再试。
- `--json`：最后一行输出 JSON，方便你解析文件路径。
- `--keep-media`：保留下载下来的音频（默认转完删掉临时音频）。

输出（都在输出目录里，文件名 = 视频标题）：

- `标题.txt`：每行 `[mm:ss] 句子`，拿不准的句子尾部有〔待核〕
- `标题.srt`：字幕
- `标题.逐字稿.md`：合成段落、带头信息的可读版
- `标题.json`：完整数据（写笔记、校验都用它）

只下载：`vtt.py fetch <链接>`；只转本地文件：`vtt.py transcribe <文件>`。

### 第 4 步：给用户交付逐字稿

告诉用户：文件在哪、多长、多少句、有几句〔待核〕；贴开头一小段让他确认转得对不对（尤其是语言、繁简、人名）。转写稿是机器听写，提醒他人名、术语、数字以原视频为准。

### 第 5 步：写笔记（用户要笔记时）

先选模板（`python <SKILL>/scripts/vtt.py templates` 可列出）：

| 模板 | 适合 |
|---|---|
| `lecture` | 网课、讲座、教程（知识点、例题、公式速查） |
| `interview` | 访谈、播客、对谈（观点、案例、金句、谁说的） |
| `science` | 科普（核心问题、结论、论证链、关键概念） |
| `meeting` | 会议录音（议题、决定、待办、负责人） |
| `general` | 拿不准时用 |
| `auto` | 让脚本按关键词自动判断 |

**路线 A：用户配置了模型接口**（`doctor` 显示 `notes_api: True`）

```
python <SKILL>/scripts/vtt.py notes "<输出目录>/标题.json" --template lecture
```

接口用环境变量配置，支持任何 OpenAI 兼容接口（本地 Ollama、LM Studio、各家云端模型都行）：

```
VTT_API_BASE=http://127.0.0.1:11434/v1
VTT_LLM_MODEL=qwen2.5:7b
VTT_API_KEY=任意（本地接口随便填；云端接口填用户自己的密钥）
```

绝不要把密钥写进文件或贴到对话里回显；让用户自己在系统环境变量里设置。长逐字稿会自动分块提炼再合并。

**路线 B：没有接口——你自己写（最常用）**

1. 读 `assets/templates/<模板>.md`，照它的结构写。
2. 读逐字稿：短视频直接读 `标题.逐字稿.md`；很长的分段读（MCP 宿主用 `read_transcript`，DSH 用 `video_read_transcript`，其他宿主分段读 `.txt` 文件）。
3. 写笔记时遵守铁律 3–6：只用逐字稿内容，每条带 `[mm:ss]`，拿不准标（待核），画面内容写「需回看原片」。
4. 把笔记保存成 `标题.笔记.md`，和逐字稿放一起。

模板写法和示例见 `references/04-note-templates.md`、`examples/`。

### 第 6 步：校验笔记（必做）

```
python <SKILL>/scripts/vtt.py verify "<笔记.md>" "<标题.json>"
```

输出 `pass: True` 才算过。有 `unmatched` 的时间点说明逐字稿里找不到——回去对照逐字稿改正或删掉那条，再校验一次。把校验结果一并告诉用户。

---

## 不同宿主怎么用

同一套脚本，四种接法，详见 `references/hosts.md`：

| 宿主 | 接法 |
|---|---|
| 豆包电脑版、WorkBuddy、DSH 等支持 skills 目录的 | 把整个文件夹放进它的 skills 目录，按本文件流程跑命令 |
| DSH（原生插件） | 装成插件后直接有 `video_check_env / video_transcribe / video_read_transcript / video_notes / video_verify_notes` 五个工具和 `/v2t` 命令 |
| Google Antigravity、Claude Desktop、Cursor、Cline 等支持 MCP 的 | 配置 `scripts/mcp_server.py` 为 MCP server，配置示例在 `assets/mcp-configs/`，说明见 `references/09-mcp.md` |
| 其他能执行本机命令的 AI | 直接用 `scripts/vtt.py` 命令行 |

规则片段（让宿主 AI 自动遵守铁律）：`assets/rules/AGENTS.md`、`assets/rules/GEMINI.md`。

---

## 出错怎么办

脚本报错都带编号和中文建议，完整列表见 `references/05-errors.md`。最常见的：

| 编号 | 意思 | 处理 |
|---|---|---|
| E01 | 找不到 ffmpeg | 装 ffmpeg，或设 `VTT_FFMPEG` 指向 ffmpeg 可执行文件 |
| E02 | 没装 faster-whisper | `python -m pip install -U faster-whisper` |
| E04 | 没装 yt-dlp | `python -m pip install -U yt-dlp`（只影响贴链接） |
| E06 | 下载失败 | 链接在浏览器能否直接打开？要登录/会员的不处理（铁律 1）；更新 yt-dlp 再试 |
| E07 | 没有声音轨 | 视频本身没声音，没法转 |
| E08 | 模型下载失败 | 设 `HF_ENDPOINT=https://hf-mirror.com` 再试，或手动下载模型 |
| E09 | 显卡跑不起来 | 脚本会自动退回 CPU；要用显卡需装 CUDA 12 + cuDNN 9 |
| E13 | 没配笔记接口 | 走第 5 步路线 B，你自己写 |
| E15 | 接口限流 | 稍后再试，不要连续重试 |

同一个错误按建议处理后**最多再试一次**；还不行就把报错原文和 `doctor` 输出给用户看，不要反复重跑。

---

## 质量与速度提示

- 中文默认加了「简体中文、带标点」的引导，小模型偶尔仍出繁体或错字——换 `small` 以上明显好转。
- 结尾反复出现「谢谢观看」「请订阅」这类重复句是 whisper 的常见幻觉，脚本会折叠连续重复；仍有残留就在笔记里忽略。
- 背景音乐大、多人抢话时准确率会下降，说话人无法区分（本工具不做说话人分离），访谈笔记里分不清是谁说的就写「（说话人待核）」。
- 速度参考见 `references/02-models.md`；有 N 卡时 `doctor` 里 `cuda_devices` ≥ 1 才会用上。

---

## 隐私与合规

详见 `references/06-privacy.md` 和 `references/07-sources.md`；四种输出文件的格式见 `references/08-output-format.md`：本机转写、无遥测；下载只用 yt-dlp 访问用户给的那一个公开链接；不使用 cookie；转出来的文字归视频作者所有，个人学习整理可以，**转载发布原文要取得作者同意**——用户要把逐字稿公开发布时提醒一句。

---

## 自测

```
python <SKILL>/scripts/selftest.py
```

离线、不需要模型，检查时间格式、分段、续转、四种输出、笔记接口（本机假接口）、MCP 握手和工具、命令行、包完整性、隐私扫描。加 `--real <有人声的文件>` 会再用真模型（默认 tiny）转一次。DSH 插件另有 `node --test test/*.test.mjs`。
