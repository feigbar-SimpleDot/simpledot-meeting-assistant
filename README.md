# SimpleDot Meeting Assistant

多人语音分离与识别服务 - 基于 **SpeechBrain ECAPA-TDNN** + **Whisper/SenseVoice**

## 功能特性

- 🎯 **说话人分离**：自动识别多人对话中的不同说话人（SpeechBrain ECAPA-TDNN，多语言支持）
- 🎤 **语音识别**：基于 SenseVoice 的高精度中文识别
- 📝 **Markdown 输出**：生成带时间戳的对话记录与会议纪要
- 🚀 **Docker 部署**：一键启动，支持 GPU 加速

## 环境要求

- NVIDIA GPU（16GB+ 显存，推荐 4060Ti 16GB）
- Docker + docker compose
- NVIDIA Container Toolkit

## 快速开始

### 1. 安装依赖

```bash
# 安装 NVIDIA Container Toolkit（如果未安装）
distribution=$(. /etc/os-release;echo $ID$VERSION_ID)
curl -s -L https://nvidia.github.io/libnvidia-container/gpgkey | sudo apt-key add -
curl -s -L https://nvidia.github.io/libnvidia-container/$distribution/libnvidia-container.list | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
sudo systemctl restart docker
```

### 2. 配置环境

```bash
# 复制环境变量模板
cp .env.example .env

# 编辑 .env，配置业务服务所需环境变量
nano .env

# 业务服务安装依赖
pip install -r requirements.txt
```

如果是模型机部署，请安装：

```bash
pip install -r requirements-model.txt
```

- `requirements.txt` 仅用于业务服务，不包含 `torch` / `SpeechBrain`
- `requirements-model.txt` 在 `requirements.txt` 基础上追加模型推理依赖，供模型机使用

**注意**：国内用户无需特殊网络配置，代码已内置 HuggingFace 镜像站（hf-mirror.com）。

HuggingFace Token 申请地址：https://huggingface.co/settings/tokens（选择 Read 权限）

### 3. 启动服务

```bash
# 一键启动
./start.sh

# 或者手动启动
docker compose up -d
```

### 4. 使用 API

访问 **http://localhost:8023/docs** 查看 API 文档

#### 上传音频

```bash
curl -X POST "http://localhost:8023/api/v1/upload" \
  -F "file=@your_meeting.wav"
```

上传后会自动进入完整流程：`new -> recognizing -> recognized -> generating -> completed`。

如果说话人分离或识别结果为空，任务会直接标记为 `invalid`，不会进入纪要生成，也不能重试。

返回示例：
```json
{
  "status": "success",
  "message": "文件上传成功",
  "file_id": "abc123-def456",
  "file_path": "/app/audio/abc123-def456.wav"
}
```

#### 手动触发处理音频（异步）

处理大文件需要较长时间，采用异步方式：

```bash
# 启动处理任务（支持多种参数）
curl -X POST "http://localhost:8023/api/v1/process/{file_id}?num_speakers=3&model_type=speechbrain"
```

**Query 参数说明：**

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `num_speakers` | int | 否 | 指定说话人数量（1-10），不指定则自动检测 |
| `min_duration` | float | 否 | 最小语音片段时长（秒），默认 0.5 |
| `model_type` | string | 否 | 说话人分离模型：`speechbrain`（默认）或 `campplus` |

返回 file_id：
```json
{
  "file_id": "uuid-here",
  "status": "pending",
  "message": "任务已创建，使用 speechbrain 模型处理",
  "created_at": "2025-01-15T14:00:00"
}
```

```bash
# 2. 轮询任务状态（使用 file_id）
curl -X GET "http://localhost:8023/api/v1/task/{file_id}"
```

状态示例：
```json
{
  "file_id": "uuid-here",
  "status": "completed",  // new -> recognizing -> recognized -> generating -> completed / failed
  "message": "处理完成",
  "created_at": "2025-01-15T14:00:00",
  "completed_at": "2025-01-15T14:05:00"
}
```

任务状态说明：

| 状态 | 说明 |
|------|------|
| `new` | 新建（收到音频文件） |
| `recognizing` | 识别中（提交语音识别） |
| `recognized` | 已识别（获得语音文本） |
| `generating` | 生成中（提交会议纪要接口） |
| `completed` | 已完成（获得会议纪要） |
| `failed` | 处理失败 |
| `invalid` | 无效任务（未识别到有效语音，不可重试） |

### OpenClaw 配置

服务会在本机直接调用 OpenClaw agent，不再通过上传 markdown 到远端服务生成纪要。

`.env` 中可调整以下参数：

```bash
FFMPEG_PATH=/opt/homebrew/bin/ffmpeg
OPENCLAW_AGENT_COMMAND="openclaw agent --agent meeting-assistant --message {message} --timeout 300"
OPENCLAW_BIN_DIR=/opt/homebrew/bin
OPENCLAW_AGENT_RUN_TIMEOUT=200
OPENCLAW_AGENT_TASK_TIMEOUT=300
```

说明：

- `FFMPEG_PATH` 用于显式指定 ffmpeg 路径，适合业务服务的 `PATH` 未包含 ffmpeg 的场景
- `OPENCLAW_AGENT_COMMAND` 支持用 `{message}` 占位完整提示词
- 如果命令里已经写了 `--timeout`，则优先使用命令中的值
- 部署时确保业务服务与 `openclaw` 在同一台机器，且命令可直接执行

如果日志中出现 `[Errno 2] No such file or directory: 'ffmpeg'`，请在 `.env` 中配置 `FFMPEG_PATH`。常见取值：macOS(Homebrew) 为 `/opt/homebrew/bin/ffmpeg`，Linux 为 `/usr/bin/ffmpeg`。

```bash
# 3. 获取处理结果（使用 file_id）
curl -X GET "http://localhost:8023/api/v1/task/{file_id}/result" \
  -o result.json
```

或者直接获取 Markdown 文件：
```bash
curl -X GET "http://localhost:8023/api/v1/result/{file_id}" \
  -o result.md
```

#### 获取 JSON 格式结果（用于 Web 展示）

```bash
curl -X GET "http://localhost:8023/api/v1/result/{file_id}/json"
```

返回示例：
```json
{
  "file_id": "abc123-def456",
  "file_name": "abc123-def456.wav",
  "created_at": "2025-01-15T14:00:00",
  "duration": "01:23:45",
  "speakers": ["SPEAKER_00", "SPEAKER_01", "SPEAKER_02"],
  "segments": [
    {
      "speaker": "SPEAKER_00",
      "start": 0.0,
      "end": 15.0,
      "text": "大家好，欢迎参加本次会议。"
    }
  ]
}
```

#### 列出已处理文件

```bash
curl -X GET "http://localhost:8023/api/v1/files"
```

返回示例：
```json
{
  "files": [
    {
      "file_id": "abc123-def456",
      "file_name": "abc123-def456.md",
      "created_at": 1705322400
    }
  ]
}
```

#### 删除处理结果

```bash
curl -X DELETE "http://localhost:8023/api/v1/files/{file_id}"
```

返回示例：
```json
{
  "message": "已删除 3 个文件"
}
```

#### 更新会议纪要

```bash
curl -X POST "http://localhost:8023/api/v1/task/{file_id}/meeting-summary" \
  -H "Content-Type: application/json" \
  -d '{"meeting_summary": "# 会议纪要内容..."}'
```

返回示例：
```json
{
  "message": "会议纪要已更新",
  "file_id": "abc123-def456"
}
```

#### 获取任务日志

```bash
curl -X GET "http://localhost:8023/api/v1/task/{file_id}/logs"
```

返回示例：
```json
{
  "logs": [
    {
      "id": 1,
      "file_id": "abc123-def456",
      "level": "INFO",
      "message": "任务已创建（收到音频文件）",
      "created_at": "2025-01-15T14:00:00"
    }
  ]
}
```

## 目录结构

```
simpledot-meeting-assistant/
├── docker-compose.yml      # Docker 编排配置
├── Dockerfile              # Docker 构建文件
├── requirements.txt        # 业务服务依赖
├── requirements-model.txt  # 模型服务依赖
├── start.sh               # 快速启动脚本
├── .env.example           # 环境变量模板
├── app/
│   ├── main.py            # FastAPI 入口
│   ├── database.py       # SQLite 数据库模块
│   ├── api/
│   │   ├── routes.py      # API 路由
│   │   └── schemas.py     # 数据模型
│   └── services/
│       ├── diarization.py # 说话人分离
│       ├── transcriber.py # 语音识别
│       └── merger.py      # 结果合并
├── audio/                 # 音频文件目录（挂载）
├── output/                # 输出目录（挂载）
└── cache/                 # 模型缓存目录（挂载）
```

## 语音识别配置

### SenseVoice

语音识别复用已部署的 SenseVoice 服务（`<MODEL_HOST>:50001`），无需额外配置模型。

如需修改 API 地址，在 `app/services/sensevoice.py` 中更改：

```python
class SenseVoiceTranscriber:
    def __init__(self, api_url: str = "http://<MODEL_HOST>:50001/api/v1/asr"):
```

## 支持的格式

### 原生音频格式（直接处理）

- `.wav`（推荐）
- `.mp3`
- `.flac`
- `.ogg`
- `.webm`

### 自动转换格式

上传以下格式时，系统会自动调用 ffmpeg 转换为 WAV 格式：

**音频格式：**
- `.m4a`, `.aac`, `.wma`, `.aiff`, `.opus`, `.ac3`, `.dts`

**视频格式：**
- `.mp4`, `.avi`, `.mkv`, `.mov`, `.flv`, `.wmv`, `.m4v`

## 输出示例

```markdown
# 会议记录: meeting.wav

**总时长**: 01:23:45
**说话人数**: 3
**说话人**: SPEAKER_00, SPEAKER_01, SPEAKER_02
**生成时间**: 2025-01-15 14:30:00

---

## 对话内容

**SPEAKER_00** `[00:00:00 → 00:00:15]`

大家好，欢迎参加本次会议。

---
```

## 常见问题

### Q: 提示模型下载错误

A: 国内用户无需配置，代码已内置 HuggingFace 镜像站。确保网络可以访问 hf-mirror.com

### Q: GPU 无法使用

A: 检查 NVIDIA 驱动和 Container Toolkit 是否正确安装：
```bash
docker run --rm --gpus all nvidia/cuda:12.3-base-ubuntu22.04 nvidia-smi
```

### Q: 内存不足

A: 减小 Whisper 模型大小，或关闭其他占用 GPU 的程序。

## 停止服务

```bash
docker compose down
```

## License

MIT
