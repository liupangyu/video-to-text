# 01 安装依赖

需要三样东西：**Python 3.9+**、**ffmpeg**、Python 包 **faster-whisper**（转写）和 **yt-dlp**（贴链接下载，只转本地文件可以不装）。

装完运行 `python scripts/vtt.py doctor`，`ready_transcribe: True` 就能用了。

---

## Windows 10 / 11

1. **Python**：从 python.org 下载 3.10–3.12 安装包，安装时勾选 **Add python.exe to PATH**。
   或者用命令：`winget install Python.Python.3.12`
   验证：打开新的 cmd 或 PowerShell，输入 `python --version`。
   - 如果输入 `python` 弹出微软商店：设置 → 应用 → 高级应用设置 → 应用执行别名，关掉两个 python 的别名。
2. **ffmpeg**：`winget install Gyan.FFmpeg`，装完**关掉再重开**终端，`ffmpeg -version` 能出版本号即可。
   - 没有 winget：到 ffmpeg 官网的 Windows builds 页面下载 zip，解压到任意目录，把里面的 `bin` 文件夹加入 PATH；或者不加 PATH，设置环境变量 `VTT_FFMPEG=<解压目录>\bin\ffmpeg.exe`。
3. **Python 包**：
   ```
   python -m pip install -U faster-whisper yt-dlp
   ```
   国内网络慢可加镜像：`-i https://pypi.tuna.tsinghua.edu.cn/simple`
4. **N 卡加速（可选）**：faster-whisper 的 GPU 版需要 CUDA 12 和 cuDNN 9 的运行库。最省事的办法：
   ```
   python -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12==9.*
   ```
   然后把这两个包里的 `bin` 目录加入 PATH（位置在 Python 的 `site-packages\nvidia\cublas\bin` 和 `site-packages\nvidia\cudnn\bin`）。显卡驱动要较新（支持 CUDA 12）。不配也没关系，脚本会自动用 CPU。

## macOS

```
brew install python ffmpeg
python3 -m pip install -U faster-whisper yt-dlp
```

Apple 芯片上 faster-whisper 用 CPU 跑（int8），M1 以上转 small 模型速度可以接受。没有 Homebrew 先到 brew.sh 按说明装。

## Linux（Ubuntu / Debian）

```
sudo apt update && sudo apt install -y python3 python3-venv python3-pip ffmpeg
python3 -m venv ~/.venvs/vtt
~/.venvs/vtt/bin/pip install -U faster-whisper yt-dlp
```

之后用 `~/.venvs/vtt/bin/python scripts/vtt.py ...` 运行。新版 Ubuntu 不允许直接往系统 Python 装包（externally-managed-environment），所以推荐虚拟环境。NVIDIA 显卡同样需要 CUDA 12 + cuDNN 9 运行库，可用上面的 pip 包方式，并把库目录加入 `LD_LIBRARY_PATH`。

## 推荐：用虚拟环境

任何平台都可以单独建一个环境，不污染系统：

```
python -m venv vtt-env
# Windows
vtt-env\Scripts\python -m pip install -r scripts/requirements.txt
# Mac / Linux
vtt-env/bin/python -m pip install -r scripts/requirements.txt
```

宿主（MCP 配置、DSH 插件配置）里把 python 写成这个环境里 python 的**完整路径**即可。

## 模型存放位置

模型首次使用自动下载到 Hugging Face 默认缓存（用户目录下 `.cache/huggingface`）。想放到别的盘：设置 `VTT_MODEL_DIR=<目录>`。国内下载见 `05-errors.md` E08。

## 升级

```
python -m pip install -U faster-whisper yt-dlp
```

yt-dlp 要经常升级：视频网站改版后旧版本会下载失败（E06）。
