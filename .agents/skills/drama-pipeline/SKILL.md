---
name: drama-pipeline
description: AI 短剧全流程工业化总控工作流（选题与剧本 -> 风格与人设 -> 资产与即梦主体 -> 分镜与 CLIP 编译 -> 即梦 CLI / 网页双轨视频生成与补拍 -> ChatCut MCP / 本地脚本双引擎剪辑包装）。当用户要启动新短剧/新系列、按工作流推进某一集、或在任意 Gate 审核通过后继续往下执行时使用。
---

# AI 短剧全流程总控工作流（Drama Pipeline）

本技能是 `ai-drama-pipeline` 仓库的总控状态机，负责把创作方法论、媒体生成工具（`dreamina-canvas-cli`）、剪辑包装引擎（ChatCut MCP / `tools/master_edit.py`）和本地自动化工具箱（`tools/`）串成**“AI 跑全流程、人类只在关键闸门拍板”**的工业化闭环。

## 1. 核心原则

1. **单一事实源**：所有状态以 `projects/<episode_id>/pipeline.json` 为准。每次接手项目，第一步先读 `pipeline.json`，直接从当前 `current_stage` 推进，不重复询问已确认内容。
2. **即梦优先、双轨视频生成**：
   - 生图与生视频默认通过 **即梦 CLI（`dreamina-canvas`）** 执行，遵循本机已安装的 `dreamina-canvas-cli` Skill（优先 Seedream 5.5 2K 生图、Seedance 2.5 音画同出生视频、主体 Element 跨镜引用与积分审批规则）。
   - 同时保留 **网页手动轨（`web_manual`）**：随时可导出参考图目录与可复制提示词，由用户在网页生成回传后自动接管审查与剪辑。
3. **Seedance 2.5 音画同出**：默认 `audio_mode: "seedance_native"`，对白原文、说话人、情绪语调、停顿与环境音效直接写入 CLIP 提示词，无需额外配音；仅在剧本明确要求画外旁白、系统语音或点缀音效时于 `edit_spec.json` 追加音轨。
4. **5-Gate 人类拍板护栏**：
   - 每个阶段完成后，调用 `python3 tools/make_review_page.py --episode <项目目录> --gate <N>` 生成单页本地 HTML 审核看板并交付链接。
   - **未获得 Gate 4 批准及积分上限确认前，严禁提交任何付费视频生成任务**。
5. **Stage 6 双引擎可插拔**：
   - 统一先生成 `05-edit/edit_spec.json`。
   - 环境挂载 ChatCut MCP 时，按 `pipeline/adapters/chatcut-drama-rules.md` 驱动 ChatCut 完成时间线剪辑、ASR 字幕对齐校正与混音（禁自动删静音、禁浮夸口播花字）。
   - 未挂载或需离线重渲时，无缝回退 `python3 tools/master_edit.py --spec <edit_spec.json> --update-pipeline`。
   - 封面与质检统一走 `tools/render_covers.py` 与 `tools/qa_check.py`。

## 2. 六阶段 × 五闸门路由表

| 阶段 | 核心任务与调用工具 | 产出物 | 审核闸门（Gate） |
| :--- | :--- | :--- | :--- |
| **Stage 1<br>选题与剧本** | 1. 新单集先跑 `python3 tools/init_episode.py --episode-id <ID> --title <片名> --series <系列ID>`<br>2. 给出 3 个带“冲突+反转+转发理由”的候选选题<br>3. 选定后扩写完整剧本（前 3 秒钩子、对白、动作、情绪与时长测算） | `01-script/script-v01.md`<br>`review/review_gate_1.html` | **🔒 Gate 1：剧本定稿**<br>确认钩子、反转、台词味、时长与画幅 |
| **Stage 2<br>风格与人设** | 1. **老系列**：继承 `series/<series_id>/` 视觉基准与常驻角色，仅补本集新增设定（无新增可标记 `skipped`）<br>2. **新系列**：编写定调提示词 → 调 `dreamina-canvas`（Seedream 5.5 2K）生成 2–4 张风格定调图，建立系列画布并回写 `canvas_id` / `canvas_url` | `02-assets/style-keyframes/`<br>`review/review_gate_2.html` | **🔒 Gate 2：视觉与人设定调**<br>选定视觉基准与角色气质 |
| **Stage 3<br>独立资产与主体** | 1. 编写缺失的角色四面板、场景九宫格、关键道具提示词<br>2. 调 `dreamina-canvas` 生成并下载至 `02-assets/`，登记稳定 ID 到 `pipeline.json`<br>3. 跨镜复用的核心对象在即梦画布建 **主体（Element）** 并回写 `jimeng_node_id` | `02-assets/<ASSET_ID>_v01.jpg`<br>`review/review_gate_3.html` | **🔒 Gate 3：资产锁库**<br>核对正/侧/背一致性与道具尺度，圈出重抽项，其余锁库 |
| **Stage 4<br>分镜与 CLIP 编译** | 1. 编写结构化分镜 `03-storyboard/storyboard.json`（景别、机位、轴线、起止动作、台词时间、后期叠字需求）<br>2. 编译每条 `04-clips/CLIP_xx_v01.md`（绑定真实即梦节点 ID / `{{node:...}}` 或本地参考图、写入音画同出指令与验收点）<br>3. 汇总本批视频生成预计积分与上限 | `03-storyboard/storyboard.json`<br>`04-clips/CLIP_xx_v01.md`<br>`review/review_gate_4.html` | **🔒 Gate 4：烧积分前终审**<br>确认镜头节奏、台词、资产绑定与视频预算/轨道 |
| **Stage 5<br>视频生成与初审补拍** | 1. **CLI 轨**：通过 `dreamina-canvas` 提交 Seedance 2.5 任务（保存 `nodeId`/`submitId`）→ `operation wait` → 按需超清 → 下载至 `04-clips/raw/`<br>2. **网页轨**：打包参考图与正文，回收用户原片至 `04-clips/raw/`<br>3. 跑 `python3 tools/extract_frames.py --episode <项目目录>` 生成带时间戳联系表<br>4. 逐镜核对脸/服装/比例/动作/反转/声音，记录可用秒段与硬伤 | `04-clips/raw/*.mp4`<br>`04-clips/contact_sheets/*.jpg`<br>`review/review_gate_5.html` | **🔒 Gate 5：原片验收与补拍**<br>勾出需补拍 CLIP（每轮仅修 1–2 变量、保留旧版）或批准进剪辑 |
| **Stage 6<br>剪辑、字幕与包装** | 1. 生成 `05-edit/edit_spec.json`（清晰文字/单据统一放后期叠层，不让视频模型生字）<br>2. **ChatCut MCP 可用**：按 `pipeline/adapters/chatcut-drama-rules.md` 剪辑与 ASR 字幕校正导出<br>3. **本地脚本模式**：跑 `python3 tools/master_edit.py --spec <edit_spec.json> --update-pipeline`<br>4. 跑 `python3 tools/render_covers.py` 生成 3:4 & 16:9 封面<br>5. 跑 `python3 tools/qa_check.py` 做成片质检<br>6. 撰写 `06-release/发布文案.md` 并生成 Gate 6 看板 | `05-edit/*_master_*.mp4`<br>`05-edit/*.srt`<br>`06-release/*_cover_*.jpg`<br>`06-release/发布文案.md`<br>`review/review_gate_6.html` | **✅ Gate 6：终审发布**<br>完整观看成片、核对 QA 报告与双版封面后定档 |

## 3. 系列沉淀规则

每个系列跑通第一集后，把已验证的常驻资产与包装规范回沉到 `series/<series_id>/`：
- 锁定的常驻角色四面板、常驻场景九宫格与即梦画布/主体 ID；
- 确认过的字幕样式与封面预设；
- 下一集通过 `init_episode.py --series <series_id>` 一键继承，持续降低单集制作成本。

## 4. 审核交付规范

每次到达 Gate，向用户汇报精简为 4 项：
1. **当前阶段与审核看板**：给出 `review/review_gate_<N>.html` 的本地链接（如有即梦画布一并提供）。
2. **本轮产出摘要**：做了什么、用了哪些资产/参数、已知风险或待决定项。
3. **积分消耗说明**（如涉及）：列出本次预计消耗与积分上限。
4. **明确拍板指引**：说明回复什么即可放行或触发定点修改。
