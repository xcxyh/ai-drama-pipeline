# AI Drama Pipeline

> 一套 **“AI 跑全流程 + 人类 5 闸门审核”** 的 AI 短剧工业化生成工作流：从选题剧本、风格人设、资产建库、结构化分镜、即梦 CLI / 网页双轨生片，到 ChatCut MCP / 本地纯脚本双引擎剪辑包装与自动质检。

## 核心特点

- **6 阶段 × 5 审核闸门（Human-in-the-Loop）**：AI 自动承接所有重体力活，在关键节点（定剧本、锁风格、锁资产、烧视频积分前、进终剪前）生成单页本地 HTML 审核看板，人只负责看片拍板。
- **状态机驱动（`pipeline.json`）**：跨会话不失忆，精准记录阶段进度、审批状态、资产版本、即梦画布/主体节点 ID 与 CLIP 映射。
- **系列常驻复用（`series/`）**：把世界观、常驻主角四面板、常驻场景九宫格、字幕样式与封面模板沉淀到系列库，单集一键继承，越做越快。
- **即梦 CLI 双轨制 + Seedance 2.5 音画同出**：原生契合即梦 `dreamina-canvas`（Seedream 5.5 2K 生图、Seedance 2.5 音画同出生视频、主体 Element 跨镜一致性），同时保留网页手动回传通道。
- **Stage 6 可插拔双引擎**：统一中间协议 `edit_spec.json`，支持 **ChatCut MCP**（内置剧情短剧克制风护栏，禁自动删静音/禁廉价口播花字）与 **零第三方依赖本地纯脚本引擎**（`ffmpeg` + macOS 原生 CoreText 电影字幕与 3:4 / 16:9 双版封面）无缝切换。

---

## 全流程架构

```mermaid
flowchart LR
  S1["Stage 1<br/>选题与剧本"] --> G1{"Gate 1<br/>审剧本"}
  G1 --> S2["Stage 2<br/>风格与人设"]
  S2 --> G2{"Gate 2<br/>锁风格"}
  G2 --> S3["Stage 3<br/>独立资产与主体"]
  S3 --> G3{"Gate 3<br/>锁资产"}
  G3 --> S4["Stage 4<br/>分镜与 CLIP 编译"]
  S4 --> G4{"Gate 4<br/>烧积分前终审"}
  G4 --> S5["Stage 5<br/>双轨视频生成与抽帧"]
  S5 --> G5{"Gate 5<br/>原片验收/补拍"}
  G5 --> S6["Stage 6<br/>剪辑/字幕/封面/QA"]
  S6 --> G6["Gate 6<br/>终审发布"]
```

---

## 目录结构

```text
ai-drama-pipeline/
├── AGENTS.md                           # Agent 协作与质量红线
├── .agents/skills/drama-pipeline/      # 总控状态机 Skill（克隆即用）
│   └── SKILL.md
├── pipeline/
│   ├── schemas/                        # 4 套 JSON Schema（唯一事实源协议）
│   │   ├── series.schema.json
│   │   ├── pipeline.schema.json
│   │   ├── storyboard.schema.json
│   │   └── edit_spec.schema.json
│   └── adapters/
│       └── chatcut-drama-rules.md      # ChatCut MCP 剧情短剧护栏规范
├── series/
│   └── _template/                      # 系列常驻配置模板
│       └── series.json
├── tools/                              # 零第三方依赖 Python + ffmpeg + CoreText 工具箱
│   ├── common.py
│   ├── init_episode.py                 # 初始化新单集 & 继承系列资产
│   ├── extract_frames.py               # 批量抽帧生成带时间戳 Contact Sheet
│   ├── make_review_page.py             # 生成 Gate 1..6 单页 HTML 审核看板
│   ├── master_edit.py                  # 本地纯脚本剪辑 + -14 LUFS + CoreText 字幕烧录
│   ├── render_covers.py                # 一键渲染 3:4 + 16:9 双版封面
│   ├── qa_check.py                     # 成片自动质检（分辨率/fps/音轨/黑帧/静音/响度）
│   └── README.md
├── tests/
│   └── smoke_test.py                   # 全链路端到端冒烟测试
└── projects/                           # 本地单集运行目录（默认被 .gitignore 忽略）
```

---

## 环境依赖

- **必需**：
  - macOS（字幕与封面渲染使用系统原生 AppKit/CoreText JXA，无需安装浏览器或字体插件）
  - Python 3.9+（仅使用标准库，零 `pip` 依赖）
  - `ffmpeg` / `ffprobe`（`brew install ffmpeg`）
- **可选（按需挂载）**：
  - **即梦 CLI（`dreamina-canvas`）**：用于自动化生图、主体 Element 创建与 Seedance 2.5 视频生成
  - **ChatCut Desktop + MCP**：用于 Stage 6 可视化多轨时间线剪辑与 ASR 逐词字幕对齐（未安装时自动回退本地脚本）

---

## 快速开始

### 1. 运行端到端冒烟测试（验证本机环境）

```bash
python3 tests/smoke_test.py
```

### 2. 初始化一个新单集

```bash
python3 tools/init_episode.py \
  --episode-id 001-demo-episode \
  --title "示例单集" \
  --series _template \
  --aspect 9:16 \
  --engine chatcut_mcp
```

### 3. 配合 AI Agent 推进全流程

在支持 Project Skills 的 AI 编码/创作助手中打开本仓库，调用 `drama-pipeline` Skill 即可按状态机推进：
- 启动新集：`使用 drama-pipeline，为 001-demo-episode 构思 3 个选题并推进到 Gate 1`
- 审核放行：`Gate 1 通过，继续推进到 Gate 2`
- 生成看板：`python3 tools/make_review_page.py --episode projects/001-demo-episode --gate 5`

详细命令行参数见 [tools/README.md](tools/README.md)。

---

## Roadmap

- [x] v0.1：6 阶段 × 5 闸门状态机协议、即梦 CLI 双轨规范、本地全链路剪辑/字幕/封面/QA 工具箱与自动化冒烟测试
- [ ] v0.2：ChatCut MCP 实战适配器验证与 ASR 字幕自动回填 `edit_spec.json`
- [ ] v0.3：跨平台字幕/封面渲染回退（Linux / Pillow 或 HTML 渲染后端）
- [ ] v0.4：即梦画布批量任务编排器（自动管理多节点并发、重试与积分账单汇总）

## License

[MIT](LICENSE)
