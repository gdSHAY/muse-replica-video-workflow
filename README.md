# muse复刻视频工作流

面向 **Meta Muse / Muse Video 2** 的原生参考视频 **1:1 动作复刻** Agent Skill。  
将「结构拆解 + 原生 `@Video1` / `@Image1` 原地重绘 + 跨镜连续性与 0.5 秒并排抽帧验货」融合成一条零外部 GPU 门槛的端到端工作流，并内置两个零第三方依赖（仅标准库 + `ffmpeg`/`ffprobe`）的跨平台自动化脚本。

```mermaid
flowchart LR
    A["原片 source.mp4"] --> B["rea-video 拆解（可选）"]
    B --> C["prep_muse_ref.py<br/>24fps / 720p / 纯ASCII / 4-30s分段 + 10%网格"]
    C --> D["定妆 + 跨镜连续性表 + 提示词存档"]
    D --> E["Muse Video 2<br/>@Video1 + @Image1 原地重绘（不续写）"]
    E --> F["verify_replica.py<br/>ffprobe + 0.5s并排对比 + 首中尾三帧 + 能量包络"]
    F -->|通过| G["规格化交付（含可选静音AAC上传版）"]
    F -->|局部偏移| H["模板 D 定向返工 1-2 个窗口"]
    H --> E
```

## 核心特性

1. **走原生 `@Video1` 原地重绘，告别纯文字盲写**：用 Muse Video 2 的 `@Video1` + `@Image1` 角色分工语法锁死动作与对应时间点，显式限定“只重绘原片、不向后续写”，避免普通 I2V 动作时间漂移。
2. **预处理防坑自动化（`scripts/prep_muse_ref.py`）**：
   - 自动探测分辨率、旋转元数据、帧率与精确时长；
   - 自动匹配 Muse 720p 标准画幅（`1280×720` / `720×1280` / `960×720` / `720×960` / `720×720` / `1680×720`）；
   - 统一 `24fps`、清除旋转元数据、纯 ASCII 文件名（规避上游 HTTP 400）；
   - `> 30s` 视频支持读取 `rea-video` `breakdown.json` 或自动切点检测，智能切分为严格位于 `[4, 30]` 秒内的合规片段；
   - 同步输出干净首帧、10% 坐标网格图、联系表、16k 单声道 WAV 与 `manifest.json`。
3. **跨镜连续性与 0.5s 并排验货（`scripts/verify_replica.py`）**：
   - 对比 `ffprobe` 规格差异（时长、帧率、画幅、旋转、音频流）；
   - 生成每 `0.5s` 同时间码**左原片 / 右成片并排对照图**（`compare_sbs_0p5s.jpg`），一眼查动作与时间点偏移；
   - 生成**首 / 中 / 尾完成态三帧图**（`replica_sme_3frame.jpg`）；
   - 纯 Python 计算 20ms RMS 音频能量包络，精确抓出 `> 0.10s` 的起止时间偏差与死寂空洞；
   - 可选平台低码率压缩模拟（`--simulate-platform-kbps`）与无损视频流静音 AAC 上传版（`--make-upload-copy`）。
4. **双路径兼容**：入口不支持 `@Video1` 时自动切换到模板 C（10% 网格坐标 + 绝对机位/地面流速 + 负面清单），成片局部跑偏走模板 D 定向返工。

## 目录结构

```text
muse-replica-video-workflow/
├── SKILL.md                           # Agent Skill 主入口（5 阶段流程与完成标准）
├── references/
│   ├── muse2-v2v-spec.md              # Muse Video 2 规格表、4 种参考模式与能力边界
│   ├── prompt-templates.md            # 模板 A/B/C/D（原地重绘/分段续写/降级I2V/定向返工）
│   └── continuity-and-qa.md           # 跨镜连续性表、存档规范与五项验货细则
├── scripts/
│   ├── prep_muse_ref.py               # 参考视频预处理与智能分段脚本
│   └── verify_replica.py              # 并排抽帧、能量包络与平台压缩验收脚本
├── README.md
├── LICENSE                            # MIT
└── .gitignore
```

## 安装

### 方式一：通过 `npx skills` 安装

```bash
npx skills add gdSHAY/muse-replica-video-workflow
```

### 方式二：Git 克隆到 Agent Skills 目录

```bash
# Claude Code / 兼容 Agent Skills 规范的平台
git clone https://github.com/gdSHAY/muse-replica-video-workflow.git ~/.claude/skills/muse-replica-video-workflow

# Muse / Codex / 其他支持 SKILL.md 的目录同理，将本仓库整体放入其 skills 目录即可
```

### 环境依赖

- **Python ≥ 3.10**（纯标准库，无需 `pip install` 第三方包）
- **FFmpeg & ffprobe**（Windows / macOS / Linux 均可）
- **可选**：[JuneYaooo/rea-video](https://github.com/JuneYaooo/rea-video)（提供更精确的切镜点、包装层与工艺识别）

## 脚本快速用法

```bash
# 1. 预处理参考视频（可传入 --cuts breakdown.json 沿用 rea-video 切点）
python scripts/prep_muse_ref.py source.mp4 -o ./work/prep

# 2. 对 < 4s 的短视频补齐末帧到 4s（Muse Video 2 最短参考时长）
python scripts/prep_muse_ref.py short.mp4 -o ./work/prep --pad-short

# 3. 验收成片（0.5s 并排对比 + 首中尾三帧 + 音频能量包络）
python scripts/verify_replica.py --source ./work/prep/seg_01_000s_012s.mp4 --replica replica.mp4 -o ./work/qa

# 4. 可选：模拟平台压缩 + 为无声母版生成静音 AAC 上传版（不重压视频流）
python scripts/verify_replica.py --source ./work/prep/seg_01_000s_012s.mp4 --replica silent_master.mp4 \
  -o ./work/qa --simulate-platform-kbps 1500,800 --make-upload-copy
```

## 触发示例

- 「用 muse复刻视频工作流 拆解并复刻这条视频：`/path/to/source.mp4`」
- 「把这条舞蹈视频用 Muse `@Video1` 换成 `@Image1` 的角色，动作和时间点保持一致」
- 「对照原片和刚生成的成片做 0.5 秒并排验货，把跑偏的那段给我定向返工指令」

## 能力边界与合规提醒

- **模型边界**：纯 Muse 原生工作流无需外挂 GPU；但 `Muse Video 2` 仍属多模态生成式编辑模型，面对极高速手部近景魔术、大面积拐角镜面反射或长段普通话精准对口型时仍可能局部微漂。若需零像素级动作硬锁，请配合外挂 GPU 的 ComfyUI 管线（如 `SCAIL-2` / `Wan-Animate-2`）。
- **合规边界**：本工作流仅用于学习拆解、自测与已获授权的自有素材创作。严禁挪用他人水印、肖像、受版权保护的成片与音乐进行未授权商用，发布前请遵守各平台 AI 内容标识规范。

## 致谢与灵感来源（Credits & References）

本仓库为融合最佳实践后的原创工程化编写，核心思路参考并致谢以下开源项目：

- [JuneYaooo/rea-video](https://github.com/JuneYaooo/rea-video)（Apache-2.0）— 逐镜头视频逆向拆解与 `VIDEO.md` 规范
- [hiwise/qm-muse-skill](https://github.com/hiwise/qm-muse-skill)（MIT）— `ai-video-replica` 跨镜连续性、动作完成态与能量包络验收思路
- [Jasper1277/muse-video-replica](https://github.com/Jasper1277/muse-video-replica)（MIT）— 10% 网格构图坐标、Muse 常见工程硬坑与定向返工方法
- [masonmosen/muse-video-prompt-skill](https://github.com/masonmosen/muse-video-prompt-skill)（MIT）— Muse Video 2 时长/边界与抽帧闭环实测经验
- [dichenxiang/muse-video-prompt](https://github.com/dichenxiang/muse-video-prompt) — Muse Video 2 多模态参考（`@Video1` / `@Image1`）分工与编辑语义参考

## License

[MIT License](LICENSE)
