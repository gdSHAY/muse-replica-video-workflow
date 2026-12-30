---
name: muse-replica-video-workflow
description: muse复刻视频全链路工作流：扔给 Muse 视频链接（抖音/B站/TikTok/小红书/YouTube），即可无水印下载、ffprobe 验片、rea-video 拆解、Muse Video 2 原生 @Video1/@Image1 原地重绘并完成 0.5 秒并排抽帧验货与定向返工。当用户扔来参考视频链接/口令或本地视频，要求在 Muse 上复刻、做同款换主体/换装/换背景、锁定对应时间点动作、使用 @Video1 编辑重绘、并排抽帧验收或定向返工时使用。
---

# muse复刻视频全链路工作流

> **扔给 Muse 视频链接，直接出复刻视频。**  
> 端到端闭环：**链接无水印拉片 + `ffprobe` 必验 → `rea-video` 拆解测数 → 标准化纯 ASCII 参考视频 → `@Video1` + `@Image1` 原地重绘 → 0.5 秒并排抽帧与音频能量包络验货 → 局部定向返工**。

## Stage 0 — 链接拉片（必验）、入口与规格核验

1. **若用户给的是视频链接或分享口令（未给本地文件），先无水印拉片并必验**（详见 [references/video-download.md](references/video-download.md)）：
   ```bash
   python scripts/fetch_ref_video.py "<链接或整段分享口令>" -o ~/workspace/video-replica/<YYYYMMDD-slug>
   ```
   - **抖音 / B站 / TikTok / 小红书**：通过 `gdSHAY/douyin-wm-downloader`（按需启动 `bash ~/workspace/start-douyin-wm-downloader.sh`，不常驻）调 `POST http://127.0.0.1:8787/api/parse`；从 `data.qualities` 选最高档直链（无档位时用 `data.video_urls[0]`）直接 `curl -L` 存为 `ref.mp4`。**禁止使用 `/api/download` 代理下载**（Muse 环境会报 `502 SSL` 错误）。
   - **YouTube**：使用 `~/.local/bin/yt-dlp --no-check-certificate`（规避代理证书校验），先 `-F` 查规格再 `--no-playlist -f "bv*+ba/b" --merge-output-format mp4` 下载合并为 `ref.mp4`。
   - **下完必验，不验不开工**：必须跑 `ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,bit_rate -of default=noprint_wrappers=1 ref.mp4` 确认分辨率与流有效后，方可进入 Stage 1。
2. **确认 Muse 入口能力**（参考 [muse2-v2v-spec.md](references/muse2-v2v-spec.md)）：
   - **主路径（Muse Video 2）**：支持上传参考视频 `@Video1` + 参考图 `@Image1..N`，单条 4–30 整数秒、720p/24fps。
   - **降级路径（旧版仅图生/文生）**：无 `@Video1` 槽位时，改用 [prompt-templates.md](references/prompt-templates.md) 的模板 C（首帧 + 10% 网格坐标 + 绝对机位/流速参数，如实提示时间点存在微漂风险）。
3. **确认本地依赖**：`ffmpeg` / `ffprobe`、`curl`、Python ≥ 3.10；如已安装 `rea-video`，优先在 Stage 1 调用。
4. **锁定交付规格**：确认画幅、目标时长、有声/无声、水印方案（默认干净无水印，绝不挪用原片作者水印）。若用户当次明确给出“直接做完、无需中途确认”的全权授权，按原片实测规格自动锁定并推进到底，仅在交付时一次说明规格与偏差。

**完成标准**：`ref.mp4` 已落盘且通过 `ffprobe` 校验；已明确入口模式（Muse Video 2 / 降级 I2V）、交付规格与依赖可用状态。

## Stage 1 — 拆解与标准化预处理

1. **结构拆解（已安装 `rea-video` 时执行）**：
   - 运行 `rea-video survey <source.mp4> -o <workdir>/rea` 与 `rea-video decompose <source.mp4> -o <workdir>/rea --lang zh`，读取 `VIDEO.md` 获取切镜点、画面工艺分类、包装字幕层与音轨线索（`rea-video` 未安装时跳过，直接进入脚本切点检测）。
2. **参考视频标准化**：
   ```bash
   python scripts/prep_muse_ref.py <source.mp4> -o <workdir>/prep
   # 若已有 rea-video 拆解结果，传入真实切点优先按自然切镜分段：
   python scripts/prep_muse_ref.py <source.mp4> -o <workdir>/prep --cuts <workdir>/rea/breakdown.json
   ```
   - 脚本自动输出纯 ASCII 文件名切片（`seg_01_000s_012s.mp4`）、严格 `24 fps`、清除旋转元数据、对齐 Muse 720p 标准尺寸、严格控制在 `[4, 30]` 秒内（`≤ 30s` 保持整段不切；`> 30s` 优先贴近真实切点切分并避免 `< 4s` 尾段），同时生成首帧（`seg_XX_first.png`）、10% 网格图（`seg_XX_grid.png`）、2fps 联系表（`seg_XX_sheet.jpg`）、16k 单声道音轨（`source_audio_16k.wav`）与 `manifest.json`。
   - 原片不足 4 秒时，显式加 `--pad-short` 用末帧定格补齐到 4 秒并在交付说明中标注。
3. **音轨检查纪律**：视频音轨一律交由本地工具（`ffprobe` / `verify_replica.py` 能量包络）读取并输出文本报告，避免主观臆断未听到的声音细节。

**完成标准**：`manifest.json` 已生成，每段文件均为纯 ASCII 名、24fps、无旋转、合规 720p 且时长位于 `[4, 30]` 秒。

## Stage 2 — 定妆与连续性建账

按 [continuity-and-qa.md](references/continuity-and-qa.md) 准备生成前档案：

1. **参考图与画幅匹配**：所有参考图均保存为纯 ASCII 文件名（防 HTTP 400），画幅与获批交付规格一致。
   - **首镜远景约束**：需要远景开场时，先准备独立远景构图参考图，近景定妆图仅用于锁定人物外观特征。
2. **建立跨镜连续性表**：在分镜表外单独记录每镜道具数量与形态、动作起点与**完成态**、光源位置与动机、相邻镜头衔接条件。
3. **存档逐字提示词**：每次提交生成前，先将完整提示词、参考素材映射、目标秒数与上传顺序写入同目录带日期的存档文件（如 `prompts_YYYYMMDD_batch01.md`）。

**完成标准**：参考图均为 ASCII 文件名且画幅匹配；连续性表与首版提示词存档均已落盘。

## Stage 3 — Muse Video 2 `@Video1` 原地重绘生成

读取 [muse2-v2v-spec.md](references/muse2-v2v-spec.md) 与 [prompt-templates.md](references/prompt-templates.md)：

1. **主路径（模板 A，`≤ 30s` 单段优先）**：
   - 上传顺序严格遵守 **素材在前、文本在后**；在提示词首句写明**原地重绘且不向后续写**（`编辑 @Video1，只重绘原片、不向后续写`）。
   - 显式声明与 `@Video1` 完全相等的**精确整数秒时长**（防止模型按默认 10 秒压缩节奏）。
   - 保留原声且入口支持时，在提示词末行单独加：`Preserve @Video1's original audio unchanged.`
2. **长片分段路径（模板 B，`> 30s`）**：
   - 仅按 `manifest.json` 的自然切点分段提交；同一主体的外观/穿搭锚点段落**逐字复用**；若需无缝接续同镜，参考前段末 3 帧状态与 `previous_video` / snapshot 机制。
3. **降级路径（模板 C，无 `@Video1` 入口时）**：
   - 以 10% 网格图读出的百分比坐标锁定景别，用绝对机位高度/俯角、真实地面流速与动作频率替代相对词；屏幕类叙事道具写作“空白发光屏”并由后期叠字；按景别控制描述密度并完整写出负面清单。
4. **生成器上限判定**：若多镜 `ffprobe` 实测分辨率或帧率全部稳定在同一低于目标的规格，记为当前入口上限，停止无意义重抽，转入说明后的升采样/帧率统一方案。

**完成标准**：所有计划分段均已完成生成并落盘，且实测规格与实际发送提示词已回写档案。

## Stage 4 — 回拼、并排时间轴验货与定向返工

1. **多段回拼**：多段成片按 `manifest.json` 顺序用 `ffmpeg` 无损/统一参数回拼，跨段统一饱和度与白平衡；需要替换原字幕/花字或补配音时在后期轨道处理。
2. **自动化验收**：
   ```bash
   python scripts/verify_replica.py \
     --source <workdir>/prep/seg_01_000s_012s.mp4 \
     --replica <replica.mp4> \
     -o <workdir>/qa_seg01 \
     --interval 0.5
   # 可选：压测低码率平台压缩 + 为无声母版补同规格静音 AAC 上传版
   # --simulate-platform-kbps 1500,800 --make-upload-copy
   ```
3. **逐项人工/视觉核验**（对照 `qa_report.md`、`compare_sbs_0p5s.jpg`、`replica_sme_3frame.jpg`）：
   - **规格门**：`ffprobe` 分辨率、帧率、时长误差与音频流符合交付规格。
   - **动作时间轴对齐门**：打开 `compare_sbs_0p5s.jpg` 逐格核对原片（左）与成片（右）在每 `0.5s` 时间点的肢体角度、位置、景别和切镜时机。
   - **完成态三帧门**：核对 `replica_sme_3frame.jpg` 首、中、尾帧，确认道具无缺失/变形、画面无假水印/烧录乱码、末帧停在动作**完成态**。
   - **音频能量包络门**：查看 `qa_report.json` 中 `audio_envelope` 项，核对起止时间误差 `≤ 0.10s`、段间无 `> 0.10s` 异常空洞（未实际试听的成片明确标注“试听待确认”）。
4. **定向返工（模板 D）**：出现局部偏移时，仅针对跑偏的 1–2 个时间窗口或单镜做定向修正与重抽，保留已达标段落；若涉及重大偏离，先记录根因再重跑。
5. **合规交付**：文件名携带规格标签，旧版重命名保留后缀；母版与带静音 AAC 轨的平台上传版分开标注；用一句话汇报实测规格、对齐结论、压缩测试档位与已知偏差。

**完成标准**：`qa_report.md` 关键门禁通过（或诚实标注残余偏差），所有交付文件已按规格命名并附带一句话摘要。

## 参考索引

- [references/video-download.md](references/video-download.md) — 抖音 / B站 / TikTok / 小红书（直链规避 502 SSL）与 YouTube（`yt-dlp --no-check-certificate`）拉片与 `ffprobe` 必验 SOP
- [references/muse2-v2v-spec.md](references/muse2-v2v-spec.md) — Muse Video 2 规格表、4 种参考模式、ASCII/时长硬规与能力边界
- [references/prompt-templates.md](references/prompt-templates.md) — 模板 A/B/C/D（原地重绘、分段续写、降级 I2V、定向返工）
- [references/continuity-and-qa.md](references/continuity-and-qa.md) — 连续性表、提示词存档格式、稳定窗口与五项验货细则
- [scripts/fetch_ref_video.py](scripts/fetch_ref_video.py) — 全平台链接无水印拉片（直链/`yt-dlp`）与 `ffprobe` 必验脚本
- [scripts/prep_muse_ref.py](scripts/prep_muse_ref.py) — 参考视频探测、智能切段、标准化转码、网格图与联系表导出
- [scripts/verify_replica.py](scripts/verify_replica.py) — `ffprobe` 对比、`0.5s` 并排拼图、首中尾三帧、RMS 能量包络与平台上传版打包
