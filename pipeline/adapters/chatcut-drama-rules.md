# ChatCut MCP 短剧剪辑适配规范（Stage 6 主力执行器）

本文件定义当本机已安装并挂载 ChatCut Desktop / `chatcut_desktop` MCP 时，AI 如何基于统一的 `edit_spec.json` 驱动 ChatCut 完成短剧剪辑、字幕与包装，避免 ChatCut 默认的“口播切片风”破坏剧情短剧质感。

## 1. 启用条件与自动回退

- 开始 Stage 6 前，先检测当前会话是否已连接 `chatcut` / `chatcut_desktop` MCP 工具。
- **已连接且用户未指定本地模式**：使用 ChatCut MCP 组装多轨时间线、生成并校对逐词字幕、微调转场与混音，导出无水印母版视频到 `05-edit/`；随后**仍调用本地 `tools/render_covers.py` 和 `tools/qa_check.py`** 生成 3:4 / 16:9 双版封面并跑成片质检。
- **未连接、额度不足或用户要求离线重渲**：直接无缝回退到 `python3 tools/master_edit.py`，消费同一份 `edit_spec.json` 出片，零改写。

## 2. 剧情短剧 5 条硬护栏（覆盖 ChatCut 默认口播策略）

1. **严禁自动删除静音与呼吸停顿（`forbid_auto_silence_cut: true`）**
   - 黑色喜剧与剧情短片的 0.5s–1.5s 沉默、对视、迟疑动作是核心节奏。
   - 只能按 `edit_spec.json` 中 `segments[].start_sec / end_sec` 精剪入出点，禁止对整条轨道执行“一键去气口/去静音”。
2. **保留 Seedance 2.5 原声环境与对白质感（`keep_seedance_native_audio: true`）**
   - 默认不剥离原片音轨、不叠盖多余 TTS 配音；仅做接缝淡入淡出（20–30ms）、统一响度（-14 LUFS）以及 `audio.bgm` / `audio.extra_tracks` 中显式声明的声效。
3. **ASR 字幕必须用剧本原文校对**
   - 允许用 ChatCut ASR 自动提取 Seedance 2.5 原声的精确起止时间戳，但字幕文本必须逐句对齐 `01-script/` 或 `edit_spec.json` 的台词原文，修正同音错字与专有名词。
4. **严禁廉价口播大花字与高频弹动效（`forbid_flashy_pop_captions: true`）**
   - 字幕样式统一遵守系列 `series.json` 的克制电影风：底部安全区单行/双行、无廉价描边大块色底、不逐字跳动弹缩放；只有关键反讽词允许用系列 `accent_color` 做局部高亮。
5. **时间线双向 QA**
   - ChatCut 导出前，必须读回时间线状态检查：无轨道错位、无黑场缝隙、字幕不出安全区、总时长与目标一致。

## 3. ChatCut MCP 标准执行序列

1. 读取单集 `pipeline.json` 与 `05-edit/edit_spec.json`，核对 Gate 5 已通过的所有 `raw_video_path`。
2. 在 ChatCut 创建工程，设置画幅与帧率与 `edit_spec.video` 完全一致（如 `1080x1920 @ 30fps` 或 `2560x1440 @ 30fps`）。
3. 按 `segments` 顺序导入并裁切视频片段，音频接缝加 20–30ms 交叉/微淡化防爆音。
4. 触发 ASR 提取台词时间轴 → 用剧本原文覆盖校正文本 → 套用系列电影字幕规范，并同步导出 `.srt` 留底。
5. 如有 `overlays`（单据证物/片头虚构角标）或 `audio.bgm` / `extra_tracks`，按时间戳精确上轨并压低 BGM 闪避。
6. 导出成片至 `05-edit/<episode_id>_master_<version>.mp4`。
7. 调用本地 `tools/render_covers.py` 出 3:4 与 16:9 双版封面，调用 `tools/qa_check.py` 产出质检报告，最后调用 `tools/make_review_page.py --gate 6` 生成终审看板交用户确认。
