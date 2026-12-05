<!-- Google Antigravity / Gemini CLI：追加到全局 ~/.gemini/GEMINI.md 或项目根目录 GEMINI.md -->
# 视频转文字规则

当用户提供视频链接（抖音、B站、YouTube 等）、分享文案或本地音视频文件，并希望得到逐字稿、字幕、总结或笔记：

1. 使用 MCP server「video-to-text」的工具：先 `check_env`（首次或出错时），再 `transcribe_video`。
2. 需要笔记时：若 `check_env` 显示 notes_api 为 true，调用 `make_notes`；否则用 `read_transcript` 分页读完逐字稿，按 `list_templates` 给出的模板自己写。
3. 写完调用 `verify_notes` 校验时间点，未通过就修改。
4. 规则：只处理公开或用户有权使用的视频；不绕过登录/会员/付费；笔记只依据逐字稿、每条带 [mm:ss]、不确定标（待核）；画面里的文字转写不到，要提示回看原片。
5. 回复用简体中文；长视频先告知预计耗时。
