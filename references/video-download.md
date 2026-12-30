# 链接无水印拉片与必验流程（Muse 全链路 Stage 0）

> **muse复刻视频全链路工作流，扔给 Muse 视频链接，直接出复刻视频。**  
> 本模块负责把抖音 / B站 / TikTok / 小红书 / YouTube 的分享口令或链接直接落盘为经过 `ffprobe` 校验的 `ref.mp4`，再无缝衔接 Stage 1 的 `rea-video` 拆解与 `prep_muse_ref.py` 预处理。

> 建议项目目录名使用纯 ASCII（例如 `~/workspace/video-replica/20261230-demo`），避免后续 Muse 上传阶段因非 ASCII 路径报错。

---

## 方式 A：自动化脚本（推荐）

```bash
python scripts/fetch_ref_video.py "<分享口令或视频链接>" \
  -o ~/workspace/video-replica/<YYYYMMDD-slug>
```

脚本自动识别平台（或用 `--platform` 显式指定）、按需启动 `douyin-wm-downloader`、挑选最高档直链直接下载（绝不走 `/api/download` 代理）、YouTube 走 `yt-dlp --no-check-certificate`，并在末尾执行强制 `ffprobe` 验片与输出 `download_meta.json`。

---

## 方式 B：手工分步命令（Muse 环境实测可用）

### 1. 抖音 / B站 / TikTok / 小红书（`gdSHAY/douyin-wm-downloader`，按需启动、不常驻）

先启动本地解析服务（监听 `127.0.0.1:8787`）：

```bash
bash ~/workspace/start-douyin-wm-downloader.sh
# 服务在 http://127.0.0.1:8787
```

把整段分享口令或链接丢给 `/api/parse` 解析接口（多平台通用时可将 `platform` 设为 `"auto"`，或显式指定 `"douyin"` / `"bilibili"` / `"tiktok"` / `"xiaohongshu"`）：

```bash
curl -s -X POST http://127.0.0.1:8787/api/parse \
  -H 'Content-Type: application/json' \
  -d '{"text":"<整段抖音分享口令或链接>","platform":"douyin"}'
```

从返回 JSON 里检查 `data.qualities` 档位列表，挑选最高档直链（没有档位时用 `data.video_urls[0]`），然后用 `curl -L` 直接下载存成项目目录的 `ref.mp4`：

```bash
mkdir -p ~/workspace/video-replica/<日期-片名>
curl -L "<最高档直链>" -o ~/workspace/video-replica/<日期-片名>/ref.mp4
```

**关键避坑：**
- **不用 `/api/download` 代理下载**：该接口在 Muse 容器机器上会报 `502 SSL` 错误，直接 `curl -L` 拉直链是通的。
- **防盗链请求头（按平台按需补充）**：若直链返回 403，给 `curl -L` 补上对应 `Referer`：
  - TikTok：`-H "Referer: https://www.tiktok.com/"`
  - 小红书：`-H "Referer: https://www.xiaohongshu.com/"`
  - B站：`-H "Referer: https://www.bilibili.com/"`
- **B站音视频分离合流**：若 B站高清结果同时返回了独立的 `data.audio.url`，分别 `curl -L` 下载视频轨 `_tmp_v.m4s` 和音频轨 `_tmp_a.m4s`（均带 B站 `Referer`），再执行：
  ```bash
  ffmpeg -y -v error -i _tmp_v.m4s -i _tmp_a.m4s -c copy ref.mp4
  ```

### 2. YouTube（`~/.local/bin/yt-dlp`，当前 v2026.12.12）

先查看可用规格，再按最高规格下载并合并为 `ref.mp4`：

```bash
~/.local/bin/yt-dlp --no-check-certificate -F "<YouTube链接>"
~/.local/bin/yt-dlp --no-check-certificate --no-playlist \
  -f "bv*+ba/b" --merge-output-format mp4 \
  -o "~/workspace/video-replica/<日期-片名>/ref.%(ext)s" "<YouTube链接>"
```

**必带参数：**
- `--no-check-certificate`：解决 Muse 容器代理证书校验问题，必须携带。

### 3. 下完必验，不验不开工

每次拉片完成后，必须执行 `ffprobe` 校验：

```bash
ffprobe -v error -select_streams v:0 \
  -show_entries stream=width,height,r_frame_rate,bit_rate \
  -of default=noprint_wrappers=1 ref.mp4
```

验收门槛：
- `ref.mp4` 存在且文件非空；
- `ffprobe` 退出码为 0，且 `width` 与 `height` 均为正整数（拦截 403/502 返回的 HTML 错误页或残缺流）；
- 未通过严禁进入 Stage 1 拆解与复刻。
