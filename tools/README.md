# AI 短剧工作流本地工具箱（`tools/`）

仅依赖 Python 3 标准库 + 本机 `ffmpeg`/`ffprobe` + macOS 原生 AppKit/CoreText（`osascript -l JavaScript`），无任何第三方 Python 依赖。

## 命令速查

### 1. 初始化新单集（自动继承系列常驻配置与资产）
```bash
python3 tools/init_episode.py \
  --episode-id 001-demo-episode \
  --title 示例单集 \
  --series _template \
  --aspect 9:16 \
  --engine chatcut_mcp
```

### 2. 原片自动抽帧生成 Contact Sheet（支撑 Gate 5 审片）
```bash
# 按 pipeline.json 批量处理所有已入库 CLIP
python3 tools/extract_frames.py --episode projects/001-demo-episode --frames 6

# 或对单个视频生成联系表
python3 tools/extract_frames.py --video raw.mp4 --output sheet.jpg --frames 6
```

### 3. 生成 Gate 1..6 单页可视化审核看板（HTML）
```bash
python3 tools/make_review_page.py --episode projects/001-demo-episode --gate 5
```

### 4. 纯脚本化成片（ChatCut MCP 未启用时的零依赖兜底 / 离线重渲）
```bash
python3 tools/master_edit.py \
  --spec projects/001-demo-episode/05-edit/edit_spec.json \
  --update-pipeline
```
- 自动等比居中裁切防拉伸、保留 Seedance 2.5 原声停顿、可选 BGM/旁白混音、-14 LUFS 响度归一化、静态单据 PNG 叠层、导出 `.srt` 并用 macOS CoreText 烧录电影级中英混排字幕。

### 5. 自动生成 3:4 抖音主页封面 + 16:9 横版封面
```bash
python3 tools/render_covers.py \
  --spec projects/001-demo-episode/05-edit/edit_spec.json \
  --video projects/001-demo-episode/05-edit/001-demo-episode_master_v01.mp4 \
  --update-pipeline
```

### 6. 成片自动质检（分辨率/画幅/帧率/音轨/黑帧/长静音/响度）
```bash
python3 tools/qa_check.py \
  --video projects/001-demo-episode/05-edit/001-demo-episode_master_v01.mp4 \
  --spec projects/001-demo-episode/05-edit/edit_spec.json \
  --out projects/001-demo-episode/05-edit/qa_report.json \
  --update-pipeline
```
