# 05 常见报错

脚本报错格式：`出错了 [E编号] 说明  建议：…`。加 `--json` 时最后一行是 `{"error": "E编号", "message": …, "hint": …}`。

| 编号 | 含义 | 处理 |
|---|---|---|
| **E01** | 找不到 ffmpeg | 安装 ffmpeg（见 01-install.md）；装完重开终端。或设 `VTT_FFMPEG=ffmpeg 完整路径` |
| **E02** | 没装 faster-whisper | `python -m pip install -U faster-whisper`；确认装进的是你运行脚本的那个 python（`python -m pip` 而不是 `pip`） |
| **E03** | 读不出时长 / 提取音频失败 | 文件损坏、下载不完整或格式特殊。先用播放器试能不能播；重新下载；或用 ffmpeg 转成 mp3 再转写 |
| **E04** | 没装 yt-dlp | `python -m pip install -U yt-dlp`（只影响贴链接） |
| **E05** | 链接是合集/播放列表 | 打开合集里具体一集，复制那一集自己的链接 |
| **E06** | 下载失败 | ① 浏览器里能否直接打开？② 短链接（如 v.douyin.com）过期就重新复制；③ `pip install -U yt-dlp`（网站改版很常见）；④ 提示需要登录/会员/付费：**本工具不处理**，请在平台内观看，或使用你有权使用的本地文件；⑤ 网络问题：海外站点需要能正常访问 |
| **E07** | 没有声音轨 / 太短 | 视频本身没声音，没有可转的文字 |
| **E08** | 模型下载失败 | 连不上 Hugging Face。设镜像后重试：Windows `set HF_ENDPOINT=https://hf-mirror.com`（PowerShell：`$env:HF_ENDPOINT="https://hf-mirror.com"`），Mac/Linux `export HF_ENDPOINT=https://hf-mirror.com`。也可以手动下载 `Systran/faster-whisper-<模型名>` 仓库的全部文件到一个文件夹，然后 `-m <那个文件夹路径>` |
| **E09** | 显卡跑不起来（cublas / cudnn / dll 报错） | 脚本会自动退回 CPU 继续。想用显卡：装 CUDA 12 + cuDNN 9 运行库（01-install.md），驱动升级到较新版本；显存不够换小模型或 `--compute int8_float16` |
| **E10** | 模型加载失败（其他原因） | 模型文件下载不完整：删掉 Hugging Face 缓存里对应模型文件夹重下；内存不够换小模型 |
| **E11** | 逐字稿里没找到时间点 | `notes`/`verify` 要传本工具生成的 `.json`（推荐）、`.txt` 或 `.srt` |
| **E12** | 没有这个模板 | 可选 general / lecture / interview / science / meeting / auto |
| **E13** | 没配置笔记接口 | 正常情况。让对话里的 AI 读逐字稿自己写（SKILL.md 第 5 步路线 B）；或设置 `VTT_API_BASE`、`VTT_LLM_MODEL`、`VTT_API_KEY` |
| **E14** | 接口拒绝 401/403 | 密钥错误、过期，或没有这个模型的权限 |
| **E15** | 接口限流 429 | 等一会儿再试或换模型；**不要连续重试** |
| **E16** | 接口调用失败 / 返回格式不对 | 地址要写到 `/v1` 为止（脚本会自动加 `/chat/completions`）；确认是 OpenAI 兼容接口；本地服务（Ollama 等）是否启动 |
| **E17** | 找不到文件 | 路径写错；Windows 路径含空格整体加引号；MCP/插件里要用绝对路径 |

## 不是报错但效果不好

| 现象 | 原因 / 处理 |
|---|---|
| 输出繁体字 | 小模型常见，换 small 以上；或转完用 OpenCC 转简体 |
| 没有标点 / 一句很长 | 小模型常见，换大一档模型 |
| 结尾反复「谢谢观看」「字幕由…提供」 | Whisper 幻觉，脚本已折叠连续重复；残留的在笔记里忽略 |
| 开头/结尾的话丢了 | 背景音乐被当成静音过滤掉，加 `--no-vad` 重转 |
| 专有名词总是错 | 换 large-v3；笔记里标（疑为：xx） |
| 时间点整体偏移 | 截取片段转写的，时间点要加上片段起点 |
| Windows 终端中文乱码 | 先执行 `chcp 65001`；脚本本身用 UTF-8 输出，文件用 UTF-8 保存 |
| `python` 打开了微软商店 | 关掉「应用执行别名」里的 python，或用 `py` 命令 |
| pip 报 externally-managed-environment | Linux/Mac 新版系统 Python 不让装包，用虚拟环境（01-install.md） |
| PyAV 版本冲突（`open() got an unexpected keyword argument`） | 本工具用 ffmpeg 自己解码音频，不走 PyAV，不受影响；你自己直接调 faster-whisper 时才会遇到，升级 faster-whisper 即可 |
