# AI 声音模仿器（本地声音工作台）

把一段对话文本拆分成带角色的台词片段，为每个角色绑定音色，在时间轴上逐段合成语音、混音并导出 **MP3 / WAV / SRT** 的本地 Web 应用。

- **前端**：Vue 3 + TypeScript + Vite + Pinia + Vue Router + Element Plus + WaveSurfer.js + Axios
- **后端**：Python 3.11 + FastAPI + Pydantic v2 + SQLAlchemy 2 + SQLite + Redis / RQ（可选）+ FFmpeg
- **语音**：默认 **Mock 测试音**（无需 GPU 即可跑通全流程，界面明确标注）；配置后启用 **Fun-CosyVoice3-0.5B-2512** 零样本音色克隆（真实推理）；GPT-SoVITS 仅预留 Provider 接口
- **测试**：pytest（后端 83 项）+ Vitest（前端 23 项）+ Playwright（端到端核心流程）

> **合规声明**：本项目只用于自有声音或已获明确授权的声音制作。请勿用它冒充他人、伪造身份或从事任何违法用途；克隆音色前必须勾选授权确认，导出文件元数据会写入「AI 生成语音」。详见[隐私、安全与合规](#13-隐私安全与合规)。

## 最快上手（Windows，推荐）

1. 获取代码：`git clone https://github.com/Ljyrising/ai-voice-imitator.git`（或页面右上角 Download ZIP 解压）。
2. 双击项目根目录 **`setup.bat`**：自动创建 Python 虚拟环境、安装依赖、构建前端；问到是否安装真实模型栈时输入 **`Y`**（需本机已有 Python 3.11+ 与 Node.js 20+；模型约 5.1 GB，可断点续传）。
3. 双击 **`start.bat`**：约 5 秒后自动打开浏览器 `http://127.0.0.1:8000`。

只想先体验界面与流程：`setup.bat` 询问时输入 **`N`**（跳过模型与 GPU 依赖，安装更快），之后双击 **`start-mock.bat`**（Mock 测试音，不是真实人声）。

macOS / Linux 或想用 Docker：见下文第 4、5、6 节。

---

## 1. 功能清单

| 模块 | 已实现能力 |
| --- | --- |
| 项目管理 | 新建 / 重命名 / 删除（连带清理片段、音频、导出文件）、项目列表与进度概览 |
| 对话导入 | 按行拆分；识别 `角色名：台词`（中英文冒号）；无角色名视为旁白；无效角色前缀回退为旁白；导入后自动绑定默认音色并排布时间 |
| 片段编辑 | 新增 / 删除 / 复制 / 上移 / 下移；修改角色名、台词、开始/结束时间（`mm:ss.SSS`）；实时校验重叠、逆序、超长与时长可行性 |
| 角色绑定 | 按角色一次性批量绑定音色，受影响片段标记「待更新」，只重生成未就绪片段 |
| 时间轴 | 每段可设目标时长（开始→结束）、音色、语速 0.75–1.35、音量 0.1–2.0、情绪、允许轻微超时；「自动排布」按总时长与文字长度水位分配；预估算所需语速；台词过长给出建议时长并可一键采用 |
| 预设音色 | 4 种内置音色：温和女声、清晰男声、年轻女声、沉稳男声（名称/简介/场景/试听/参考文本），音频为本项目用 CosyVoice 3 合成的示例音频，非真实人物声音 |
| 自定义克隆 | 上传 MP3 / WAV / M4A（5–60 秒，推荐 8–15 秒，单文件 ≤ 30 MB）；ffprobe 校验真实容器；转单声道、去首尾静音、VAD 选清晰片段（>15 秒自动截取）、响度标准化；faster-whisper 识别参考文本（可修改）；必须勾选授权确认；可选「生成后删除原始上传文件」；可重命名 / 试听 / 删除（清理参考音频、特征与缓存） |
| 语音生成 | 单段 / 全部 / 强制全部 / 只重试失败片段；异步执行不阻塞；状态：排队中 → 预处理中 → 生成中 → 混音中 → 已完成 / 失败 / 已取消；总进度与当前片段；取消；失败重试；单段失败不影响其他片段；相同文本+音色+参数内容寻址缓存 |
| 时间轴合成 | 模型语速 + FFmpeg `atempo` 在 0.75–1.35 倍内调整；短于目标用自然停顿/静音补齐（不无限拉伸）；长于目标**绝不截断**：超出容差直接报错并提示建议时长，或由用户显式开启「允许轻微超时」；误差控制在 `max(0.2 秒, 目标时长 2%)`；片段间空白保留为静音 |
| 播放器 | WaveSurfer 波形 + 时间轴刻度；点击片段跳转；播放高亮当前片段；播放 / 暂停 / 停止 / 5 秒快进快退 / 倍速；片段试听；完整混音试听 |
| 导出 | MP3（192 kbps）/ WAV（16-bit）/ SRT / 全部；响度标准化（-16 LUFS，两遍 loudnorm）；拼接无爆音（短淡入淡出）；文件名 `{项目名}_{YYYYmmdd_HHMMSS}.{fmt}`；元数据写入 `AI 生成语音`；SRT 时间与片段实际时间一致 |
| 安全与隐私 | 上传重新命名、大小与真实格式校验、路径穿越防护、统一错误格式、日志不记录台词/参考文本正文、临时文件定时清理、删除项目/音色时清理文件、默认不联网上传任何数据 |
| 健康检查 | `GET /api/health` 返回 Provider / FFmpeg / Redis / GPU / ASR 状态，前端顶栏显示 Mock 或 GPU 状态 |

---

## 2. 目录结构

```text
AI 声音模仿器/
├─ backend/
│  ├─ app/
│  │  ├─ api/              # FastAPI 路由：projects / segments / voices / jobs / files / health
│  │  ├─ services/
│  │  │  ├─ tts/           # BaseTTSProvider、MockTTSProvider、CosyVoice3Provider、GPTSoVITS(预留)、registry
│  │  │  ├─ audio_processing.py  # VAD、参考音频预处理、片段拟合、loudnorm、混音、SRT
│  │  │  ├─ dialogue_parser.py   # 对话拆行与角色识别
│  │  │  ├─ timing.py            # 时长估算、自动排布、校验、拟合建议
│  │  │  ├─ generation_service.py / job_service.py / export_service.py
│  │  │  ├─ voice_service.py / asr_service.py / cache.py / cleanup_service.py
│  │  │  ├─ task_runner.py       # inline 线程池 或 RQ
│  │  │  └─ storage.py           # 受控路径解析（防路径穿越）
│  │  ├─ assets/presets/   # 4 个内置预设音色参考音频（已构建，随仓库提交）
│  │  ├─ config.py / models.py / schemas.py / main.py / worker.py
│  ├─ scripts/
│  │  ├─ check_env.py        # 环境体检（Python/依赖/FFmpeg/Redis/GPU/源码/模型/ASR）
│  │  ├─ fetch_cosyvoice.py  # 下载 CosyVoice 推理源码并自动打兼容补丁（不依赖 GitHub 直连）
│  │  ├─ download_models.py  # 从 ModelScope 断点续传下载模型并校验大小
│  │  ├─ verify_cosyvoice.py # 真实推理验证：加载耗时 / RTF / 显存；--repeat N 稳定性
│  │  └─ build_presets.py    # 用 CosyVoice 3 重新生成 4 个预设音色
│  ├─ tests/               # pytest 83 项（解析/时间/音频/音色 API/端到端 Mock 流程/安全）
│  ├─ requirements.txt / requirements-dev.txt / requirements-cosyvoice.txt
│  ├─ Dockerfile / .dockerignore
│  └─ data/                # 运行时数据（gitignore）：app.db、voices、projects、exports、cache、tmp、models
├─ frontend/
│  ├─ src/                 # views(Projects/Voices/Workspace)、components、stores、api、utils、composables
│  ├─ e2e/workspace.spec.ts
│  ├─ playwright.config.ts
│  ├─ Dockerfile / nginx.conf
│  └─ package.json
├─ third_party/CosyVoice/  # 推理源码（gitignore，由 scripts/fetch_cosyvoice.py 获取）
├─ tools/ffmpeg-*/         # 可选便携版 FFmpeg（gitignore）
├─ scripts/                # 预留
├─ docker-compose.yml
├─ .env.example
└─ README.md
```

运行时数据默认位于 `backend/data/`（可改 `DATA_DIR`）：

```
data/
├─ app.db                 # SQLite（WAL）
├─ tmp/                   # 上传临时文件（定时清理）
├─ voices/<voice_id>/     # reference.wav、original.*（可选保留）
├─ projects/<project_id>/ # 各片段生成音频
├─ cache/tts/<voice_id>/  # 内容寻址 TTS 缓存
├─ exports/<project_id>/  # 导出的 MP3/WAV/SRT
├─ presets/               # 预设音色运行副本
└─ models/                # CosyVoice 3 权重
```

---

## 3. 环境要求

| 组件 | 要求 | 本项目验证环境 |
| --- | --- | --- |
| 操作系统 | Windows 10/11 或 Linux | Windows 11 |
| Python | 3.11（3.12 未验证） | 3.11.9 |
| Node.js | ≥ 20（Vite 6） | 22.23.4 |
| FFmpeg / ffprobe | ≥ 6（需含 `loudnorm`、`atempo`、`libmp3lame`） | 9.1 essentials（`tools/ffmpeg-9.1-essentials_build`） |
| Redis | 仅 `TASK_BACKEND=rq` 或 Docker Compose 需要 | Docker 29.10 / Redis 7（Compose） |
| GPU（真实推理） | NVIDIA CUDA 12.1 兼容，显存 ≥ 8 GB 推荐 | RTX 4060 Laptop 8 GB |
| 浏览器 | 支持 WebAudio 的现代浏览器 | Microsoft Edge（Playwright e2e） |

> 没有 GPU 也能使用：`TTS_PROVIDER=cosyvoice3` 在 CPU 上可运行但速度较慢（约 2–5 倍实时，界面会提示）；`TTS_PROVIDER=mock` 不需要任何模型。

---

## 4. 快速开始（本地，不走 Docker）

### 4.0 Windows 一键初始化（推荐，含 GitHub 克隆后的首次使用）

首次使用（或从 GitHub `git clone` 之后）先双击项目根目录的 **`setup.bat`**，脚本会按步骤完成：

1. 检查 Python 3.11+ 并在 `backend\.venv` 创建虚拟环境（已存在则跳过）；
2. 安装 `backend\requirements.txt`；
3. 交互询问是否安装真实模型栈（输入 `Y`）：依次安装 PyTorch 2.3.1 + cu121、`requirements-cosyvoice.txt`、拉取 CosyVoice 源码并打补丁、下载约 5.1 GB 模型（全部步骤幂等，已完成的会跳过；也可提前设置 `SETUP_FULL=N` 只做 Mock 所需的基础安装，供自动化使用）；
4. 安装前端依赖并执行 `npm run build`，生成 `frontend\dist`。

完成后双击 `start.bat`（真实模型）或 `start-mock.bat`（Mock）即可，无需打开终端。脚本均为纯 ASCII + CRLF，仅使用相对路径，不包含任何本机绝对路径或密钥；国内网络可在运行前 `set PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple` 加速 pip。

### 4.1 后端

```bash
cd backend
python -m venv .venv

# Windows (Git Bash)
source .venv/Scripts/activate
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Linux:                 source .venv/bin/activate

# 国内网络建议用镜像（约 1 分钟）
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements-dev.txt
```

FFmpeg：安装并加入 PATH，或把便携版解压到 `tools/ffmpeg-*/bin/`，或在 `.env` 设置 `FFMPEG_BINARY` / `FFPROBE_BINARY`。本机已使用 `tools/ffmpeg-9.1-essentials_build` 验证。

### 4.2 前端

```bash
cd frontend
npm install --registry=https://registry.npmmirror.com
npm run dev          # http://localhost:5173 ，/api 由 Vite 代理到 http://127.0.0.1:8000
```

### 4.3 启动

**Windows 一键启动（推荐）**：在项目根目录双击脚本即可，无需打开终端：

| 脚本 | 作用 | 说明 |
| --- | --- | --- |
| `setup.bat` | **首次环境初始化**（克隆仓库后先运行一次） | 创建 venv、安装基础与真实模型依赖、拉取源码、下载模型、构建前端；幂等可重跑。 |
| `start.bat` | **真实模型模式**（CosyVoice 3，单端口 `:8000`） | 自动设置 `TTS_PROVIDER=cosyvoice3`、模型与源码路径，约 5 秒后自动打开浏览器；首次生成时加载模型约 20 秒。启动前会检查 venv、前端构建、PyTorch/CosyVoice 依赖、源码与模型，缺失时给出明确的下一步提示。 |
| `start-mock.bat` | **Mock 快速体验**（测试音，不加载模型） | 几秒内启动，界面明确标注 Mock，适合只验证界面与流程。 |

关闭启动窗口或按 `Ctrl+C` 即停止服务。脚本会先 `cd` 到 `backend` 再启动 uvicorn，并以相对路径传入源码/模型目录，因此移动项目位置后仍可用。

**手动启动**：

```bash
# 终端 1：后端（默认读取 backend/data，TTS_PROVIDER 默认 mock，TASK_BACKEND 默认 inline）
cd backend
.venv/Scripts/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Linux: .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 终端 2：前端开发服务器
cd frontend && npm run dev
```

打开 <http://localhost:5173>。也可以只跑后端：先 `cd frontend && npm run build`，后端会自动托管 `frontend/dist`，访问 <http://127.0.0.1:8000>（单端口、同源，无需 CORS）。

API 文档：<http://127.0.0.1:8000/api/docs>（OpenAPI JSON：`/api/openapi.json`）。

> 默认 `TTS_PROVIDER=mock`：生成的是一段按音节节奏合成的测试音，**不是真实人声**。界面顶部横幅、项目页、任务横幅、片段卡片和导出说明都会明确标注「Mock 测试音」。

### 4.4 配置

```bash
cp .env.example .env    # 按需修改；backend 启动时读取项目根 .env 和 backend/.env
```

常用项：`TTS_PROVIDER`、`TASK_BACKEND`、`DATA_DIR`、`COSYVOICE_REPO_DIR`、`COSYVOICE_MODEL_DIR`、`ASR_ENABLED`、`MAX_UPLOAD_MB`、`FFMPEG_BINARY`。完整说明见 `.env.example`。

---

## 5. 启用真实 CosyVoice 3（零样本克隆）

### 5.1 安装 PyTorch（CUDA）

```bash
cd backend
# CUDA 12.1（RTX 4060 验证通过：torch 2.3.1+cu121）
.venv/Scripts/python -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu121
# 无 GPU（CPU 推理）：
# .venv/Scripts/python -m pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cpu
```

### 5.2 安装 CosyVoice 推理依赖

```bash
.venv/Scripts/python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements-cosyvoice.txt
```

关键版本（已在本机验证）：`numpy==1.26.4`、`onnxruntime`（CPU 版即可，GPU 可选 `onnxruntime-gpu`）、`transformers==4.51.3`、`openai-whisper==20231117`（构建时若报 `No module named pkg_resources`，先装 `setuptools<81` 再加 `--no-build-isolation`）、`protobuf==4.25.9`、`wetext`、`matplotlib`（`matcha.hifigan.xutils` 需要）。

### 5.3 获取 CosyVoice 源码（自动打兼容补丁）

```bash
.venv/Scripts/python scripts/fetch_cosyvoice.py
```

- 来源：jsDelivr 上的 `FunAudioLLM/CosyVoice`；jsDelivr 快照缺少的 CosyVoice 3 文件（`cosyvoice/flow/DiT/*`、`matcha.utils`、`matcha.hifigan.xutils` 等）从同版本公开镜像 `leezhao415/MirrorVoice-CosyVoice3-App` 补齐。GitHub 不可直连时无需代理或 VPN。
- 脚本会幂等地应用以下**最小兼容补丁**（`third_party/CosyVoice` 已被 `.gitignore` 忽略，不会被提交）：
  1. `cosyvoice/cli/frontend.py`：仅当 `onnxruntime` 实际提供 `CUDAExecutionProvider` 时才请求 CUDA EP，避免 CPU 版 onnxruntime 初始化报错（自动回退 CPU）。
  2. `third_party/Matcha-TTS/matcha/utils/__init__.py` 与 `pylogger.py`：去掉推理不需要的 Lightning 训练依赖。
  3. `cosyvoice/dataset/processor.py`：`pyarrow`、`pyworld` 改为可选导入（`cosyvoice3.yaml` 会按名字引用这些函数，但推理不会调用）。

### 5.4 下载 CosyVoice 3 权重（ModelScope，约 5.1 GB）

```bash
.venv/Scripts/python scripts/download_models.py            # 断点续传，默认下载 12 个必需文件
.venv/Scripts/python scripts/download_models.py --check    # 校验大小
```

默认下载到 `backend/data/models/Fun-CosyVoice3-0.5B-2512/`：`cosyvoice3.yaml`、`campplus.onnx`、`speech_tokenizer_v3.onnx`、`llm.pt`、`flow.pt`、`hift.pt`、`CosyVoice-BlankEN/*`。训练用文件（`flow.decoder.estimator.fp32.onnx`、`llm.rl.pt`、`speech_tokenizer_v3.batch.onnx`）默认跳过，需要时加 `--include-optional`。

### 5.5 环境体检与真实推理验证

```bash
.venv/Scripts/python scripts/check_env.py
.venv/Scripts/python scripts/verify_cosyvoice.py                 # 预热 + 一次约 27 秒中文合成
.venv/Scripts/python scripts/verify_cosyvoice.py --repeat 3      # 多次测量 RTF 分布
.venv/Scripts/python scripts/verify_cosyvoice.py --repeat 20 --text "短句……"  # 连续 20 段稳定性
```

`verify_cosyvoice.py` 直接调用生产代码 `CosyVoice3Provider.synthesize()`，输出 WAV 与 `report.json`（加载耗时、合成耗时、音频时长、RTF、显存、进程 RSS）。

### 5.6 切到真实模型

在 `.env` 中：

```dotenv
TTS_PROVIDER=cosyvoice3
COSYVOICE_REPO_DIR=third_party/CosyVoice
COSYVOICE_MODEL_DIR=backend/data/models/Fun-CosyVoice3-0.5B-2512
COSYVOICE_FP16=true
```

重启后端，`GET /api/health` 中 `tts.provider=cosyvoice3`、`tts.ready=true`；首次生成时加载模型（约 20–70 秒，受磁盘缓存影响，日志会打印 `CosyVoice model loaded in ...`），之后常驻内存复用。前端状态徽标会从「Mock 测试音」变为真实模型 + GPU。

### 5.7 自定义音色克隆与 ASR

- 默认 `ASR_ENABLED=true`、`ASR_MODEL=small`、`ASR_DEVICE=cpu`、`ASR_COMPUTE_TYPE=int8`，首次识别会从 `HF_ENDPOINT`（默认 `https://hf-mirror.com`）下载 faster-whisper 模型（约 460 MB）。如网络不可用，可在克隆界面手动填写参考文本，或设置 `ASR_ENABLED=false`（此时不填参考文本的音色在真实模型下不能生成，界面会提示）。
- 保存的是**参考音频 + 参考文本**（零样本克隆，不训练独立模型），界面与 README 均有说明。
- 参考音频预处理：允许 5–60 秒；推荐 8–15 秒（超出推荐范围返回警告，6.5 秒提示「建议 8 秒以上」，>15 秒自动截取最清晰片段）；统一为 16 kHz 单声道 WAV，去首尾静音、VAD 检测有效语音、响度归一到 -18 LUFS。

### 5.8 预设音色来源与重建

`backend/app/assets/presets/preset_*.wav` 是 4 个已构建的示例音频（长度约 6.3–7.7 秒，16 kHz 单声道，随仓库提交），由 `scripts/build_presets.py` 使用 CosyVoice 3 零样本合成 —— 参考音频是 CosyVoice 仓库内 Apache-2.0 许可的示例片段 `asset/zero_shot_prompt.wav`，再经 FFmpeg 轻微变调/变速得到 4 种可区分音色（变调量 0 / -4.5 / +2.2 / -7.0 半音，具体参数见 `backend/app/assets/presets/manifest.json` 与脚本）。**它们不是任何真实人物的声音，也不针对任何真实人物进行模仿。** 重建：

```bash
.venv/Scripts/python scripts/build_presets.py
```

若仓库中没有预置 WAV（例如裁剪了二进制文件），首次启动会用明显标注的 Mock 占位音兜底，并在日志中警告。

---

## 6. Docker Compose 启动

```bash
cp .env.example .env
docker compose up -d --build          # frontend + backend + worker + redis
# 访问 http://localhost:8080 （nginx 托管前端并反向代理 /api 到 backend:8000）
docker compose ps
docker compose logs -f backend worker
```

- 服务：`frontend`（nginx + 构建产物，端口 8080）、`backend`（FastAPI，端口 8000 供调试）、`worker`（RQ Worker，`python -m app.worker`）、`redis`（持久化卷 `redis-data`）。
- Compose 中 `TASK_BACKEND=rq`、`REDIS_URL=redis://redis:6379/0`、`DATA_DIR=/data`，`./backend/data` 挂载到 `/data`，`./third_party/CosyVoice` 只读挂载到 `/opt/CosyVoice`。
- 默认镜像只安装基础依赖，以 **Mock 模式** 跑通全流程。使用真实模型：
  1. 在宿主机执行第 5.3、5.4 节（源码与模型位于 `third_party/CosyVoice`、`backend/data/models/...`）；
  2. `.env` 设 `TTS_PROVIDER=cosyvoice3`、`COMPOSE_INSTALL_COSYVOICE=true`（构建镜像时安装 PyTorch cu121 与 `requirements-cosyvoice.txt`，镜像较大且耗时长）；
  3. 取消 `docker-compose.yml` 中 `worker` 的 `deploy.resources.reservations.devices` 注释（需要 NVIDIA 驱动 + NVIDIA Container Toolkit），然后 `docker compose up -d --build`。
- 国内网络可在 `.env` 设置 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`、`NPM_REGISTRY=https://registry.npmmirror.com`，或用 `DOCKER_REGISTRY_MIRROR` 替换基础镜像前缀。
- `docker compose up` 需要 `.env` 存在（先复制 `.env.example`）；不要把真实 `.env` 提交到版本库（已在 `.gitignore`）。

---

## 7. 时间轴与时长控制规则

1. **目标时长**：每段时间范围 `[start_time, end_time]`（秒，微秒精度），目标时长 = 结束 − 开始；重叠、逆序、越界会在保存与生成前被拒绝并返回可读错误。
2. **自然时长估算**（`timing.estimate_speech_duration`）：中文每字约 0.21 秒、英文按词、标点处加停顿并限制停顿上限；用于自动排布、语速估算与「台词过长」提示。
3. **自动排布**（`compute_auto_layout`）：给定总时长与片段间隔，按每段文字权重水位分配时间，每段最小 0.8 秒，毫秒取整且总时长守恒；总时长不足以容纳最小时长/间隔时返回 `duration_too_short` 与最小可行总时长。
4. **语速可行性**（`fit_advisory`）：若目标时长需要的语速超出「用户语速 0.75–1.35 × 自动加速上限 1.35」能覆盖的范围（或过短导致静音填充超过目标一半），提示不可行并给出建议最短时长；工作台可一键把结束时间改为建议值。
5. **拟合音频**（`fit_segment_audio`）：
   - 先按用户语速用模型侧参数（CosyVoice 语速）或默认 1.0；
   - 若仍长于目标，自动再加速至多 1.35 倍（总倍率仍限制在 `atempo` 0.75–1.35 的有效区间内）；
   - 仍短于目标：在尾部补静音（必要时在句间插入自然停顿），**不会无限拉伸**（拉伸不超过上限）；
   - 仍长于目标：默认抛 `audio_fit_failed` 并给出「延长至至少 X 秒」与建议；用户显式打开 `allow_overrun` 时，接受不超过 `max(0.5 秒, 目标 10%)` 的轻微超时并在片段上标记，否则不生成；
   - **任何情况下都不剪切台词**。
6. **误差上限**：`max(0.2 秒, 目标时长 × 2%)`（`timing.tolerance_for`）；该容差同时用于校验提示与测试断言。
7. **混音**：每段按绝对开始时间放置，片段之间的空白保留静音；拼接处加短淡入淡出防止爆音；两遍 `loudnorm`（-16 LUFS / -1.5 dBTP）后编码。
8. **元数据**：MP3（ID3）与 WAV（INFO）写入 `comment` 含「AI 生成语音」、`title` 含项目名、`genre` 含 `AI generated`；SRT 使用每段实际开始/结束时间，台词前缀 `角色名：`。

---

## 8. API 一览

统一前缀 `/api`，统一错误格式：

```json
{ "error": { "code": "validation_error", "message": "可读中文提示", "details": [{"field": "name", "message": "不能为空"}] } }
```

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 模型 / FFmpeg / Redis / GPU / ASR 状态 |
| POST | `/api/maintenance/cleanup` | 手动清理过期临时文件 |
| POST / GET | `/api/projects` | 创建项目 / 项目列表 |
| GET / PUT / DELETE | `/api/projects/{id}` | 项目详情（含片段）/ 更新 / 删除（连带清理文件） |
| POST | `/api/projects/{id}/segments/import` | 导入对话文本（拆分、可选自动排布、替换或追加） |
| POST | `/api/projects/{id}/segments` | 新增片段 |
| PUT / DELETE | `/api/segments/{id}` | 修改片段（文本、角色、时间、音色、语速、音量、情绪、allow_overrun）/ 删除 |
| POST | `/api/segments/{id}/duplicate` | 复制片段 |
| POST | `/api/segments/{id}/generate` | 单段生成（返回任务） |
| GET | `/api/segments/{id}/audio` | 试听片段（已拟合时长的 WAV） |
| POST | `/api/projects/{id}/segments/bind-voice` | 按角色批量绑定音色 |
| POST | `/api/projects/{id}/segments/reorder` | 重排片段顺序 |
| POST | `/api/projects/{id}/auto-layout` | 按总时长自动排布 |
| GET | `/api/projects/{id}/validate` | 校验时间轴、音色、时长可行性 |
| POST | `/api/projects/{id}/generate` | 生成项目（默认只生成未就绪片段；`force=true` 全部重生成） |
| POST | `/api/projects/{id}/export` | 导出 `mp3` / `wav` / `srt` / `all` |
| GET | `/api/voices` | 音色列表（预设 + 克隆） |
| POST | `/api/voices/clone` | 上传克隆（multipart：file、name、consent、delete_original、reference_text 可选） |
| PUT / DELETE | `/api/voices/{id}` | 重命名、改简介/参考文本 / 删除（清理文件与缓存） |
| GET | `/api/voices/{id}/preview` | 试听参考音频 |
| GET | `/api/jobs/{id}` | 任务状态、进度、当前片段、失败详情 |
| POST | `/api/jobs/{id}/cancel` | 取消任务（幂等） |
| POST | `/api/jobs/{id}/retry` | 仅重试失败/未就绪片段 |
| GET | `/api/files/{id}` | 下载或内联播放导出文件（`?download=1` 强制附件） |

任务状态：`queued / preprocessing / generating / mixing / completed / failed / cancelled`；片段状态：`draft / queued / generating / ready / stale / failed / cancelled`。

---

## 9. 测试

```bash
# 后端 83 项（Mock 模式 + 临时数据目录，无需 GPU/Redis/模型）
cd backend && .venv/Scripts/python -m pytest -q

# 前端类型检查 / 单元测试 / 构建
cd frontend && npm run typecheck && npm run test && npm run build

# 端到端（使用本机 Microsoft Edge；后端以 Mock 模式托管已构建的 dist）
cd frontend && npx playwright test
```

覆盖范围：

- **后端**：对话解析、时间估算/自动排布/可行性建议、VAD 与参考音频预处理、片段拟合（静音补齐、自动加速、拒绝截断、允许轻微超时）、混音与 SRT、MP3 元数据、音色上传校验（伪造格式、容器不匹配、超大、纯静音、非法文件名）与删除清理、授权确认必填、完整 Mock 工作流（导入 5 段→绑定→生成→缓存命中→混音→导出→下载）、失败隔离与重试、取消幂等、时间轴 CRUD 校验、统一错误格式、路径穿越防护、临时文件清理。
- **前端**：时间/时间轴工具、保存队列；Vitest 23 项。
- **Playwright**：创建项目 → 导入 5 段对话 → 角色绑定音色 → 生成 → 播放混音 → 导出并校验 MP3/WAV/SRT 下载；音色库 4 个预设可试听。

---

## 10. CosyVoice 3 真实推理实测

环境：Windows 11，RTX 4060 Laptop（8 GB，驱动默认功耗策略），`torch 2.3.1+cu121`，`COSYVOICE_FP16=true`，模型 `Fun-CosyVoice3-0.5B-2512`，参考音频 `asset/zero_shot_prompt.wav`（约 4.8 秒），测试文本 115 个汉字（约 27 秒语音）。

| 指标 | 实测值 |
| --- | --- |
| 模型加载耗时（冷启动，含 ONNX 会话初始化） | 约 19.7–68.5 秒（受操作系统磁盘缓存影响明显；`preload` 后常驻复用） |
| 模型显存占用（torch 已分配 / 峰值保留） | 约 3.3–3.6 GB / 4.2 GB 以内；`nvidia-smi` 约 3.7 GB（8 GB 显卡可留出约 4 GB 余量） |
| 进程常驻内存（RSS） | 约 3.0–3.2 GB（含 CUDA 上下文） |
| 115 字中文长段合成音频时长 | 25.16–26.96 秒 |
| 长段合成耗时 / RTF（fp16，已启用参考特征缓存） | 29.6–35.5 秒 / **RTF 1.175–1.315**；3 次复测均值 1.206、中位数 1.216、最大 1.226（另一次独立实测 1.136） |
| 连续 20 段短句（每段约 6–9 秒语音） | **20/20 成功、0 失败**；合成 RTF 均值 **0.94**、中位数 0.946、最小 0.812、最大 1.012；RSS 峰值 3.19 GB；显存峰值 3.43 GB allocated / 3.74 GB reserved |

**分段耗时（profiler 实测，26 秒音频）**：

| 阶段 | 耗时 | 占比 | 备注 |
| --- | --- | --- | --- |
| LLM 自回归语音 token 生成（Qwen2 0.5B, fp16） | 约 20–25 秒（693 token，约 27–34 token/s） | 约 75–85% | 主导瓶颈，与 GPU 单卡解码速度线性相关 |
| Flow Matching / DiT 声码（含 22 层 DiT × 25 步） | 约 5.4 秒（RTF≈0.20） | 约 15% | 已用 fp16 autocast |
| HiFT 声码器 | 约 0.85 秒（RTF≈0.03） | 约 3% | |
| 参考音频特征提取（campplus + speech_tokenizer ONNX，CPU） | 冷启动约 1.9 秒/次 | — | 已按参考音频缓存，后续片段与长文本分块不再重复计算 |

**结论与瓶颈分析**：

- **长段（单条约 27 秒、115 字）**：本机 RTX 4060 Laptop 8 GB 上 RTF 在 **1.14–1.32** 之间波动，**未稳定达到 ≤1.0**。随序列增长，LLM 自回归解码的每 token 耗时上升（574 token 的长分块上下文不断变长），RTF 从短句的约 0.94 退化到约 1.0–1.1，再叠加固定开销（参考音频 ONNX 编码约 1.9 秒/冷启动、文本分块、声码器启动）后落到 1.2 左右。
- **短句多段（真实对白场景）**：连续 20 段、每段 6–9 秒语音 **全部成功**，平均 RTF **0.94 ≤ 1.0**（最大 1.012 出现在首段，含首次声码器预热）。因此以 5–10 秒片段为主的对话项目整体体验接近或低于实时。
- 瓶颈不在声码器：LLM 占约 75–85%，Flow（22 层 DiT × 25 步）约 15%（RTF≈0.20），HiFT 约 3%（RTF≈0.03）。已做的优化：fp16、参考特征缓存（每个片段省约 1.5–2 秒，长文本分块不再重复编码）、常驻模型、跳过训练专用 ONNX。尝试过但**更慢**的方案：`stream=True` 流式分块解码（实测 RTF 1.46–1.56，分块反复调用声码器与缓存管理开销更大，已弃用）。
- 若要稳定把 30 秒长段压到 1.0 以下，建议：① 桌面级 GPU（4070/4080 及以上，LLM 解码速度约为本机 1.5–3 倍）；② 接入上游 vLLM 后端（`load_vllm=True`，需另装 vLLM，Windows 支持有限，建议 Linux/Docker 部署）；③ TensorRT-LLM / `load_trt=True`（本机未安装 TensorRT，且需先导出 engine）；④ 业务侧把长段拆成 5–10 秒台词并按片段并行（多 worker / 多卡），可同时降低单段耗时与总等待时间。

> 说明：文中 RTF 定义与验收口径一致：`合成耗时 ÷ 音频有效时长`（不含模型冷加载）。

**接口级真实模型冒烟（`TTS_PROVIDER=cosyvoice3`，独立的数据目录）**：

- `GET /api/health` → `status=ok`、`provider=cosyvoice3`、`provider_ready=true`、`is_mock=false`，GPU 识别为 `NVIDIA GeForce RTX 4060 Laptop GPU`，无警告。
- 创建项目 → 导入 3 段带角色对白（旁白 / 小明 / 小红，分别绑定温和女声 / 清晰男声 / 年轻女声，目标总时长 16 秒）→ `POST /generate` 轮询至 `completed`：3/3 片段 `ready`，实际时长 5.664 s / 6.611 s / 3.425 s，空白间隙 0.15 s 保留。
- 未命中缓存（`cache_hits=0`）时：模型加载 **19.61 s**，任务总耗时 **39.58 s**（3 段不同角色、合计 15.7 秒音频，含加载）；相同内容二次生成命中缓存（`cache_hits=3`）仅 **3.7 s**（纯混音与编码）。
- 导出 `format=all` 成功：MP3 321,805 字节、WAV 768,226 字节、SRT 263 字节；`GET /api/files/{id}` 三者均返回 200 且内容一致，文件名包含项目名称与时间戳。
- 反例验证（目标时长不足时）：3 段总时长设为 9 秒时，第 2 段因“语速 1.35× 仍超出目标时长”按设计失败并给出可操作提示（“请延长至至少 3.72 秒…”），其余 2 段仍成功并保留，任务状态 `failed` 且错误信息定位到具体片段——符合“不截断、单段失败不影响其他片段”的要求。

---

## 11. 常见错误与修复

| 现象 | 原因 | 修复 |
| --- | --- | --- |
| `/api/health` 显示 `ffmpeg_missing`，导出/生成报 503 | PATH 中没有 ffmpeg | 安装 FFmpeg 或解压便携版到 `tools/ffmpeg-*/bin`，或设置 `FFMPEG_BINARY` / `FFPROBE_BINARY` |
| `pip install` 超时 | 官方 PyPI 不可达 | 使用 `-i https://pypi.tuna.tsinghua.edu.cn/simple`；torch 用 `--index-url https://download.pytorch.org/whl/cu121` |
| `fetch_cosyvoice.py` 失败 | jsDelivr 不通 | 检查网络/代理；CDN 失败会回退 `git clone`（GitHub 不可达时需代理） |
| `CosyVoice 3 模型未就绪：模型目录中未找到权重` | 未下载模型或缺文件 | `python scripts/download_models.py`，再 `--check` 校验；确认 `.env` 中 `COSYVOICE_MODEL_DIR` 正确（相对路径以项目根为基准） |
| 加载模型报 `ModuleNotFoundError: matcha` / `lightning` / `pyarrow` | 源码未打补丁或依赖缺失 | 重新运行 `python scripts/fetch_cosyvoice.py`；安装 `requirements-cosyvoice.txt`（含 `matplotlib`） |
| `onnxruntime` 报 `CUDAExecutionProvider ... not in available provider names` | 使用 CPU 版 onnxruntime 且请求了 CUDA EP | 重新运行 `fetch_cosyvoice.py` 应用补丁（自动回退 CPU），或安装匹配 CUDA/cuDNN 的 `onnxruntime-gpu` |
| 生成报 `provider_not_ready` / `model_load_failed` | 模型未就绪或加载失败 | 运行 `python scripts/check_env.py`，查看后端日志中的完整堆栈 |
| 首次生成很慢（20–30 秒无输出） | 首次调用加载 5 GB 模型 | 正常现象；加载完成后进度条开始推进 |
| 报 `音色缺少参考文本` | 克隆时 ASR 不可用且未手填参考文本 | 在音色库编辑该音色补全参考文本，或启用 ASR |
| ASR 首次识别卡住/失败 | 下载 faster-whisper 模型失败 | 检查 `HF_ENDPOINT` 网络；或手动填写参考文本、设 `ASR_ENABLED=false` |
| 显存不足（OOM） | 8 GB 以下显存或其它程序占用 | 关闭占用显卡的程序；设置 `COSYVOICE_FP16=true`；或改用 CPU（较慢） |
| `来自路径/文件的错误`、`invalid_path` | 访问数据目录之外的文件被拒绝 | 属安全策略，不要配置 `DATA_DIR` 指向系统目录 |
| 上传报 `file_too_large` / `unsupported_file_type` / `media_type_mismatch` | 超出 30 MB / 扩展名不支持 / 内容与扩展名不符 | 压缩或裁剪到 5–60 秒，转换为真实 MP3/WAV/M4A |
| `project_busy`（409） | 该项目有生成任务进行中 | 等待完成或先取消，再进行编辑/再次生成 |
| `audio_fit_failed` | 目标时长容纳不下台词 | 按提示延长该段时间或整体时长；或勾选「允许轻微超时」 |
| 删除音色 409 `voice_in_use` | 仍有片段引用该音色 | 先在项目中把这些片段改绑其他音色 |
| 端口占用 | 8000 / 5173 被占 | 更换端口 `--port 8001`，并把 `frontend/vite.config.ts` 代理目标同步改掉 |
| Playwright 报浏览器不存在 | 未安装 Edge / Chromium | 安装 Microsoft Edge，或 `npx playwright install chromium` 并把 `playwright.config.ts` 的 `channel` 去掉 |
| Docker 构建前端 `npm ci` 失败 | npm 官方源不可达 | `.env` 设置 `NPM_REGISTRY=https://registry.npmmirror.com` 后重建 |

---

## 12. 设计说明

- **双任务后端**：`TASK_BACKEND=inline` 用线程池（本地开发/测试，无需 Redis）；`TASK_BACKEND=rq` 把任务投递到 RQ，由 `worker` 进程执行（Docker Compose）。取消通过 `cancel_requested` 轮询 + 队列取消实现；服务重启时中断任务标记为失败并允许重试。
- **Provider 抽象**：`BaseTTSProvider.health()/synthesize()`；`MockTTSProvider` 输出确定性、按文字长度节奏化的谐波测试音并清晰标注 Mock；`CosyVoice3Provider` 懒加载、线程锁保护、失败写入 `_load_error`；`GPTSoVITSProvider` 预留 501。业务代码只依赖 `TTSRequest/TTSResult`，新增引擎无需改动生成管线。
- **生成流水线**（`generation_service`）：每段独立 try/except → 参数/时间校验 → 缓存查找（`sha256(voice_id, 文本, 参考文本/时长, 语速, 音量, 情绪, provider 版本)`）→ Provider 合成 → 语速/音量拟合 → 时长校验 → `ready`；全部片段 `ready` 且无失败时才混音生成最新 `mix` 资产并更新项目；单段失败只标记该段，其他片段保持可用，导出会被 409 拒绝并指出未就绪片段。
- **存储安全**：所有文件访问都经过 `storage.resolve_rel_path / ensure_within_root`，拒绝 `..`、绝对路径、盘符路径与数据目录外路径；上传文件名重新生成；`remove_tree` 拒绝删除数据根目录或其父级。
- **前端状态**：Pinia setup stores；片段编辑采用串行保存队列（`enqueueSave` / `waitForSaves`），避免并发 PUT 乱序；试听使用全局 `useVoicePreview()` 单例，离开页面自动停止。

---

## 13. 隐私、安全与合规

- **默认完全本地**：不上传任何对话文本、音频或参考音频到第三方云；唯一的外部网络请求是首次下载开源模型/依赖与可选的 ASR 模型下载。
- **授权确认**：创建克隆音色必须勾选「我确认已获得声音所有者的明确授权」，未勾选后端直接拒绝（422 `consent_required`），不会保存文件。
- **数据最小化**：`delete_original_after_generation`（默认开启）会在预处理完成后立即删除用户上传的原始文件，只保留标准化后的参考音频；删除音色时清理 `voices/<id>`、`cache/tts/<id>` 与临时文件。
- **日志**：只记录任务 ID、片段 ID、耗时、错误类型；不记录台词正文、参考文本内容或参考音频内容。
- **导出标注**：MP3/WAV 元数据写入「AI 生成语音」；界面在各处以横幅和声明提醒遵守授权范围与平台规则、不得冒充他人。
- **不做的事**：不提供绕过授权、伪造身份、冒充他人或规避平台检测的功能；不内置未经授权的真实人物声音。
- **服务端部署**：如暴露到公网，请自行在反向代理层加认证与 HTTPS；本项目未内置用户账号体系（定位为本地/内网工具）。

---

## 14. 已知限制

1. **真实模型 RTF 未稳定 ≤1.0**：见第 10 节实测与瓶颈分析（笔记本 4060 8 GB 约 1.0–1.3）。
2. **Windows 下 ONNX Runtime 为 CPU 版**：speech_tokenizer 首段参考特征提取约 1.6–2 秒（已缓存）；安装 `onnxruntime-gpu` 可进一步降低。
3. **预设音色是合成示例音频**：4 个预设由同一示例参考音频变调/变速派生，音色差异有限，仅用于演示与快速开始；正式使用建议克隆自有授权声音。
4. **情绪参数**：CosyVoice 3 零样本模式当前忽略情绪字段（保留字段供 GPT-SoVITS/指令模型使用）；界面已注明。
5. **CPU 推理很慢**：可用但约 2–5 倍实时，界面会提示。
6. **GPT-SoVITS**：仅预留 Provider 占位，返回 501，未实现真实调用。
7. **Docker 中真实模型**：镜像默认只带 Mock 依赖；`INSTALL_COSYVOICE=true` 构建耗时且未在本机完整验证（GPU 透传需 NVIDIA Container Toolkit）。
8. **单机 SQLite + 内联线程池**适合个人/小团队；并发用户多时请使用 `TASK_BACKEND=rq` 并自行迁移到 PostgreSQL 等数据库。
9. **SRT** 只包含开始/结束时间与文本（含角色前缀），不包含样式；台词内的换行会被压缩为空格。
10. **模型许可**：Fun-CosyVoice3 权重与 CosyVoice 源码遵循其上游许可（Apache-2.0 等），商用前请自行阅读上游 LICENSE。

---

## 15. 后续优化建议

- 接入 vLLM / TensorRT-LLM / TensorRT DiT 引擎，或升级到 ≥12 GB 显存显卡，把 LLM 解码推入 RTF < 0.5。
- 利用 CosyVoice 3 的 Instruct 模式支持情绪、方言、语速指令，替代当前「情绪仅存字段」。
- 实现 GPT-SoVITS Provider（参考音频 + 参考文本 → 推理服务 HTTP），复用现有 `BaseTTSProvider` 接口。
- 片段级并行生成（多 worker / 多卡队列）与基于文本分块的句级时间戳对齐。
- 更精细的时长拟合：句内停顿插入、基于对齐的微调，进一步降低误差与「允许轻微超时」比例。
- 音色相似度与质量自检（ASR 回识 CER、说话人相似度打分）并在界面提示。
- 用户体系与多租户隔离、对象存储、任务优先级与配额；前端按路由拆分减少首屏体积（当前 Element Plus 全量引入，构建有 chunk 体积警告）。

---

## 16. 上传到 GitHub

**上传内容**：仅源代码、配置模板、测试、预设参考音频（`backend/app/assets/presets/*.wav`）与文档。以下内容由 `.gitignore` 自动排除，不会进入仓库：`.env`、`backend/.venv`、`backend/data/`（数据库、用户项目、缓存、上传音频、模型权重）、`third_party/CosyVoice`、`third_party/Matcha-TTS`、`tools/ffmpeg*`、`frontend/node_modules`、`frontend/dist`、测试产物。克隆后的仓库体积约十几 MB。

**推送步骤**（Git Bash，GitHub 主域经代理不可达时注意 `https://` 远端与代理设置）：

```bash
cd <你的项目目录>
git init
git add .
git status                    # 确认没有 .env / venv / data / 模型 被加入
git commit -m "feat: AI voice imitator (FastAPI + Vue3 + CosyVoice 3)"
git branch -M main
git remote add origin https://github.com/<your-account>/<repo>.git
git push -u origin main
```

**协作者/新机器克隆后**：只需 `git clone` → 双击根目录 `setup.bat`（选 `Y` 安装真实模型栈）→ 双击 `start.bat`。脚本全部使用相对路径，不依赖原作者的本机目录；`.gitattributes` 强制 `*.bat` 以 CRLF 检出，`*.wav` 等二进制资产不做换行转换。macOS/Linux 用户按第 4、5 节的手动命令执行（`.venv/bin/python`、`uvicorn` 等）。

**隐私提醒**：提交前确认没有把个人录音、生成结果、`backend/data` 或 API Key 放入仓库；如需公开示例音频，请使用自有授权或合成素材。

---

## 17. 许可证与第三方组件

- 本项目代码：可自行补充 LICENSE（如 MIT）。
- 第三方：FastAPI、Vue、Element Plus、WaveSurfer、FFmpeg（须遵守 LGPL/GPL 条款）、CosyVoice 源码与 Fun-CosyVoice3 权重、faster-whisper、ModelScope 等，均遵循各自上游许可；FFmpeg 便携版未提交到仓库，由用户自行安装或放入 `tools/`。

