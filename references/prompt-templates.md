# 提示词模板集（A / B / C / D）

> 统一原则：用**具体物理动作、绝对数值、可核查时间码**替代空洞形容词；上传顺序严格保持**参考图/参考视频在前，文本提示词在后**；所有方位统一注明“以观看者视角为准”。

---

## 模板 A：Muse Video 2 原地重绘（首选，4–30s 单段 1:1 锁定）

适用：`@Video1` 已通过 `prep_muse_ref.py` 标准化为 24fps、无旋转、合规 720p、`4–30` 整数秒。

### 中文版

```text
任务：编辑 @Video1，只重绘原片，不向后续写。目标时长严格等于 {INT_SECONDS} 秒，画幅 {ASPECT}，24fps，一镜到底或严格保留 @Video1 原有切镜点。所有左右方位以观看者视角为准。

【参考素材分工】
- @Video1：唯一动作、时间节拍、景别、站位比例与机位运动来源。逐帧保留 @Video1 中主体的动作起止时刻、肢体角度、重心转移、表情变化节奏、道具互动轨迹和镜头推拉摇移。
- @Image1：替换后的主角外观（脸型、五官、发型、肤色、服装款式与材质、关键配饰）。全程严格保持 @Image1 身份一致，禁止漂移、换脸或多余饰品变形。
- @Image2（可选）：目标背景/场景空间布局与光色（若保留原片背景则删去本行并注明“保留 @Video1 原始背景、透视与环境光线”）。

【主体与画面不变量】
{CHARACTER_ANCHOR_VERBATIM}
（若涉及旋转短裙/高速转身，写明同色安全裤并移除易瞬移的零碎手提小包；若画面含手机/显示器，写为“空白发光屏幕，无文字”，文字UI由后期叠加。）

【精确时间线对齐（0.00s–{END_SEC}s）】
- [0.00–{T1}s] 起点状态与 @Video1 第 0 帧构图一致；动作与运镜严格同步 @Video1：{ACTION_1}。
- [{T1}–{T2}s] 同步 @Video1：{ACTION_2}（如有切镜，在此写明切点与新景别）。
- [{T2}–{END_SEC}s] 同步 @Video1 收尾并在末尾停在完成态：{END_COMPLETED_STATE}。

【光影与质感】
自然光学成像质感，主光方向、软硬光比与阴影落点与目标场景一致，保留真实织物褶皱、皮肤微纹理与物理运动模糊，无塑料光泽、无动画速度线、无假字幕/台标/水印。

【声音】
{AUDIO_LINE}
（提示：保留整轨原声且入口支持时，改为在最后单独一行写：Preserve @Video1's original audio unchanged.）
```

### 英文精炼对照（适用于英文指令表现更稳的入口）

```text
Edit @Video1 in place only; do not extend or continue past its ending. Exact duration: {INT_SECONDS} seconds, {ASPECT}, 24fps. All left/right directions are from the viewer's perspective.

Role assignment:
- @Video1 is the sole source for frame-by-frame motion, timing, framing, blocking, cut points, and camera movement.
- Replace the subject's appearance with @Image1 ({CHARACTER_ANCHOR_EN}). Maintain strict identity, hair, and wardrobe consistency throughout.
- {BG_INSTRUCTION: Keep @Video1's original background, perspective, and lighting unchanged / Use @Image2 for the environment layout and lighting.}

Timeline alignment (0.00s–{END_SEC}s):
- [0.00–{T1}s] Match @Video1 frame 0 composition; follow its exact motion and camera timing: {ACTION_1}.
- [{T1}–{T2}s] Follow @Video1: {ACTION_2}.
- [{T2}–{END_SEC}s] Follow @Video1 and settle cleanly into the completed state: {END_COMPLETED_STATE}.

Constraints: photorealistic optics, consistent contact shadows and motion blur; no extra people, no flickering props, no cartoon speed lines, no burned-in text, captions, logos, or watermarks.
{AUDIO_LINE_EN}
```

---

## 模板 B：`> 30s` 长片分段与续写模板

适用：`prep_muse_ref.py` 已按真实切镜点切出多段 `seg_01`、`seg_02`…（每段均在 4–30s 内）。

- **第 1 段**：直接使用模板 A，把 `{CHARACTER_ANCHOR_VERBATIM}` 存入存档文件。
- **第 2 段起（各自带对应原片切片 `@Video1`）**：
  - 将模板 A 的 `{CHARACTER_ANCHOR_VERBATIM}` **一字不改粘贴**。
  - 若入口支持 `previous_video` 且两段属于同一连续镜头，开头补一句：
    ```text
    承接前一段视频末态（{PREV_END_STATE}，参考末 3 帧运动方向与光线位置），同时按本段 @Video1 重绘本段 {INT_SECONDS} 秒动作，不重复前段已完成的动作，不重置机位与道具位置。
    ```
  - 注明本段跨镜不变项：已出现道具的数量与形态、光源方向、人物左右站位。

---

## 模板 C：降级路径（无 `@Video1` 槽位，旧版 I2V / 首帧驱动）

> 诚实提醒：无 `@Video1` 视频输入时，模型对精确毫秒级时间点存在随机采样风险，必须依赖**网格坐标 + 绝对机位 + 真实流速 + 首中尾抽帧**尽量压低漂移。

```text
目标时长严格为 {INT_SECONDS} 秒，画幅 {ASPECT}，24fps。所有左右方位以观看者视角为准。

【首帧与构图锁定（由 10% 网格图实测）】
首帧严格从上传的干净首帧图（纯 ASCII 文件名，图在前、文在后）启动：
- 主体头顶位于画高 {TOP_PCT}%，双眼连线位于画高 {EYE_PCT}%，肩线位于画高 {SHOULDER_PCT}%。
- 若为远景开场，首帧图必须是独立远景图（人物占画高比例小、地标完整入画）。
- 恒定锚点：{CONSTANT_ANCHOR}（全程保持位置与比例关系不变）。

【绝对机位与物理运动（禁止用相对词）】
- 机位：{CAM_ABS_SPEC}（例：三脚架固定平视 / 高度 25 米、俯角 45° 固定机位，不推近、不环绕、不数字变焦；若确有位移，写明起止秒数与绝对位移方向）。
- 加速表现：通过肢体动作频率加快与背景地面相对流速加快体现，严禁出现动画速度线、夸张拖影或卡通风线。

【主体与道具（逐字锁定）】
{CHARACTER_ANCHOR_VERBATIM}
道具规格：{PROP_EXACT_SPEC}（型号、颜色、尺寸、数量、朝向；电子屏幕写作“空白发光屏幕，无文字”）。

【时间轴（0.00s–{END_SEC}s）】
- [0.00–{T1}s] {ACTION_1}（起止姿态与画面坐标范围）
- [{T1}–{T2}s] {ACTION_2}
- [{T2}–{END_SEC}s] 收尾并稳定停在完成态：{END_COMPLETED_STATE}

【声音与负面清单】
声音：{SOUND_DESC}（无配乐/无对白分别写清；版权原曲后期剪辑贴入）。
禁止：面部漂移、换脸、多余手指或肢体、道具凭空消失或数量改变、机位乱推、镜头外突然出现不明强光、假水印、台标、烧录文字、动画速度线、闪烁。
```

---

## 模板 D：定向返工模板（对照 `0.5s` 并排对比图局部修正）

适用：成片整体可用，仅 1–2 个时间窗口跑偏。**不要推倒重写整段提示词**，只针对偏差窗口做外科手术式修补。

```text
返工目标：基于上一版提示词，保持其余时间段与 @Image1 外观描述逐字不变，仅修正以下经 0.5s 并排对比图定位的偏差：

1. 时间窗口 [{BAD_START}s–{BAD_END}s]：
   - 观察到的偏差：{OBSERVED_DIFF}（例：第 3.5s 镜头擅自前推、右手抬起晚了约 0.5s）
   - 修正指令：在此窗口内严格锁定 {FIX_INSTRUCTION}（绝对坐标/与 @Video1 同步的动作节点/固定机位约束）。
   - 禁止项：禁止 {EXPLICIT_BAN}。

2. 若问题发生在段尾：
   - 明确收尾必须停在完成态：{END_COMPLETED_STATE}，在最后 0.5s 保持该状态不继续变化。

其余段落、素材编号、目标时长 {INT_SECONDS} 秒与声音声明保持原样不变。
```
