# SimpleDot Meeting Assistant API 文档

> 业务服务地址：`http://<BIZ_HOST>:8023`
> 模型服务地址：`http://<MODEL_HOST>:8001`
> 基础路径：`/api/v1`
> 最后更新：2026-04-02

---

## 概述

SimpleDot Meeting Assistant 会议语音分离系统，提供音频上传、说话人分离、语音识别、会议纪要生成等功能。

当前采用双机部署：业务服务运行在 `<BIZ_HOST>`，说话人分离模型服务运行在
`<MODEL_HOST>`。业务服务只通过 `DIARIZATION_SERVICE_URL` 访问模型服务，不在本机
加载 diarization 模型；`docker-compose.yml` 仅用于模型机部署，业务机继续采用常规
Python / FastAPI 方式运行。会议纪要生成已并入业务服务本身，在业务机本机直接调用
OpenClaw agent，不再通过上传 markdown 到远端会议纪要服务。

### 任务状态流转

```
new → recognizing → recognized → generating → completed
        ↓               ↓              ↓
      failed         invalid        failed
```

| 状态 | 说明 |
|------|------|
| `new` | 新建（已上传，等待队列处理） |
| `recognizing` | 识别中（说话人分离 + 语音识别） |
| `recognized` | 已识别（获得语音文本，等待生成纪要） |
| `generating` | 生成中（正在生成会议纪要） |
| `completed` | 已完成 |
| `failed` | 失败（需手动重试） |
| `invalid` | 无效（未识别到有效语音，不会继续处理，也不可重试） |

### 心跳机制

- **识别中/生成中任务**：超过 10 分钟无心跳更新 → 自动标记为 `failed`
- **新建任务**：超过 10 分钟未被队列拾取 → 自动标记为 `failed`
- **无效任务**：说话人分离结果为空、无法形成有效语音片段、或识别文本为空时 → 直接标记为 `invalid`

---

## 接口列表

### 1. 上传音频 `POST /api/v1/upload`

上传音频文件，自动进入识别队列；识别完成后会自动继续生成会议纪要。

**请求格式：** `multipart/form-data`

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | File | ✅ | 音频/视频文件 |
| `num_speakers` | int | 否 | 指定说话人数量（1-10），不填则自动检测 |
| `meeting_overview` | string | 否 | 会议概述，供纪要生成参考 |
| `model_type` | string | 否 | 识别模型类型：`speechbrain`（默认）或 `campplus` |

**支持的格式：**
- 音频：WAV, MP3, M4A, FLAC, OGG, WEBM
- 视频：所有 ffmpeg 支持的视频格式（自动转换）

**响应：**

```json
{
  "status": "success",
  "message": "文件上传成功，已自动加入处理队列",
  "file_id": "550e8400-e29b-41d4-a716-446655440000",
  "file_path": "/app/app/audio/550e8400-e29b-41d4-a716-446655440000.wav",
  "converted": false,
  "original_format": null
}
```

**cURL 示例：**

```bash
curl -X POST http://<BIZ_HOST>:8023/api/v1/upload \
  -F "file=@meeting.wav" \
  -F "num_speakers=3" \
  -F "meeting_overview=季度工作总结会议" \
  -F "model_type=speechbrain"
```

---

### 2. 查询任务列表 `GET /api/v1/files`

获取所有任务列表。

**响应：**

```json
{
  "files": [
    {
      "file_id": "550e8400-e29b-41d4-a716-446655440000",
      "status": "completed",
      "created_at": "2026-04-01T10:30:00.000000",
      "updated_at": "2026-04-01T10:35:00.000000",
      "num_speakers": 3,
      "meeting_overview": "季度工作总结会议",
      "last_heartbeat_at": "2026-04-01T10:35:00.000000"
    }
  ],
  "queue_status": {
    "recognize_running": false,
    "recognize_queue_size": 0,
    "generate_running": false,
    "generate_queue_size": 0
  }
}
```

---

### 3. 查询任务状态 `GET /api/v1/task/{file_id}`

查询单个任务的详细状态。

**响应：**

```json
{
  "file_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "completed",
  "message": "",
  "created_at": "2026-04-01T10:30:00.000000",
  "completed_at": "2026-04-01T10:35:00.000000",
  "num_speakers": 3,
  "meeting_overview": "季度工作总结会议"
}
```

---

### 4. 获取任务处理结果 `GET /api/v1/task/{file_id}/result`

获取数据库中的结构化语音识别结果。仅 `completed` 状态可获取。

**响应：**

```json
{
  "speakers": ["SPEAKER_00", "SPEAKER_01"],
  "total_duration": 1830.5,
  "segments": [
    {
      "speaker": "SPEAKER_00",
      "text": "大家好，我们开始今天的会议。",
      "start_time": 0.0,
      "end_time": 6.8
    }
  ],
  "markdown_content": "# 会议记录\n\n..."
}
```

---

### 5. 获取处理结果文件 `GET /api/v1/result/{file_id}`

下载 Markdown 格式的处理结果文件。

**响应：** 文件下载（`Content-Type: text/markdown`）

**cURL 示例：**

```bash
curl -O http://<BIZ_HOST>:8023/api/v1/result/550e8400-e29b-41d4-a716-446655440000
```

---

### 6. 获取结果（JSON格式）`GET /api/v1/result/{file_id}/json`

获取结构化的处理结果，用于 Web 界面展示。

**响应：**

```json
{
  "file_id": "550e8400-e29b-41d4-a716-446655440000",
  "file_name": "550e8400-e29b-41d4-a716-446655440000.wav",
  "created_at": "2026-04-01T10:35:00.000000",
  "duration": "00:15:30",
  "speakers": ["SPEAKER_01", "SPEAKER_02", "SPEAKER_03"],
  "segments": [
    {
      "speaker": "SPEAKER_01",
      "start": 0.0,
      "end": 15.5,
      "text": "大家好，今天我们来总结一下本季度的工作。"
    }
  ]
}
```

---

### 7. 删除任务 `DELETE /api/v1/files/{file_id}`

删除任务及所有关联文件（音频、结果、日志）。

**响应：**

```json
{
  "message": "已删除任务及 3 个文件"
}
```

---

### 8. 手动重试 `POST /api/v1/task/{file_id}/retry`

重试失败的任务。

- 如果任务无识别结果 → 重新提交识别
- 如果任务有识别结果 → 重新生成会议纪要
- `invalid` 任务不可重试，会直接返回 400

**响应：**

```json
{
  "message": "已重新提交识别",
  "file_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

---

### 9. 获取会议纪要 `GET /api/v1/task/{file_id}/meeting-summary`

获取已生成的会议纪要文本。

**响应：**

```json
{
  "file_id": "550e8400-e29b-41d4-a716-446655440000",
  "meeting_summary": "## 会议纪要\n\n### 参会人员\n..."
}
```

---

### 10. 更新会议纪要 `POST /api/v1/task/{file_id}/meeting-summary`

更新任务的会议纪要文本。

**请求：**

```json
{
  "meeting_summary": "## 会议纪要\n\n### 参会人员\n..."
}
```

**响应：**

```json
{
  "message": "会议纪要已更新",
  "file_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

---

### 11. 获取任务日志 `GET /api/v1/task/{file_id}/logs`

获取任务的处理日志。

**响应：**

```json
{
  "logs": [
    {"id": 1, "file_id": "550e8400-e29b-41d4-a716-446655440000", "level": "INFO", "message": "任务已创建", "created_at": "2026-04-01T10:30:05"},
    {"id": 2, "file_id": "550e8400-e29b-41d4-a716-446655440000", "level": "INFO", "message": "开始说话人分离", "created_at": "2026-04-01T10:30:10"},
    {"id": 3, "file_id": "550e8400-e29b-41d4-a716-446655440000", "level": "WARNING", "message": "任务无效: 说话人分离结果为空，未识别到有效语音", "created_at": "2026-04-01T10:32:30"}
  ]
}
```

前端现已提供任务日志查看入口，可直接调用该接口展示调试日志。

---

## 健康检查

### `GET /health`

```json
{
  "status": "ok",
  "service": "simpledot-meeting-assistant"
}
```

### 独立说话人分离模型服务 `POST /api/v1/diarize`

该接口由 `simpledot-meeting-assistant-model` 提供，供业务服务内部调用，也可用于联调。

服务地址示例：`http://<MODEL_HOST>:8001`

说明：该模型服务部署在 `<MODEL_HOST>` 上，由模型机本地 `docker compose`
直接启动；`<BIZ_HOST>` 不使用 compose 承载业务服务。

请求格式：`multipart/form-data`

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | File | 是 | 音频文件 |
| `model_type` | string | 否 | `speechbrain` 或 `campplus` |
| `num_speakers` | int | 否 | 指定说话人数 |
| `min_speakers` | int | 否 | 最小说话人数 |
| `max_speakers` | int | 否 | 最大说话人数 |

响应示例：

```json
{
  "file_path": "/tmp/tmpabcd.wav",
  "duration": 123.45,
  "segments": [
    {"start": 0.0, "end": 4.2, "speaker": "SPEAKER_00"},
    {"start": 4.2, "end": 8.7, "speaker": "SPEAKER_01"}
  ],
  "speakers": ["SPEAKER_00", "SPEAKER_01"]
}
```

联调示例：

```bash
curl -X POST http://<MODEL_HOST>:8001/api/v1/diarize \
  -F "file=@meeting.wav" \
  -F "model_type=speechbrain" \
  -F "num_speakers=2"
```

---

## 错误响应

所有接口的错误响应格式：

```json
{
  "detail": "错误描述信息"
}
```

或更详细的结构：

```json
{
  "error": "error_code",
  "message": "错误描述",
  "supported_formats": ["wav", "mp3", ...]
}
```

---

## 典型工作流

### 1. 上传并自动处理

```bash
# 上传音频到业务机（自动入队列处理）
curl -X POST http://<BIZ_HOST>:8023/api/v1/upload \
  -F "file=@meeting.wav" \
  -F "num_speakers=3"

# 返回 file_id 后轮询状态
curl http://<BIZ_HOST>:8023/api/v1/task/{file_id}

# 查询任务日志
curl http://<BIZ_HOST>:8023/api/v1/task/{file_id}/logs

# 完成后下载结果
curl -O http://<BIZ_HOST>:8023/api/v1/result/{file_id}
```

### 2. 空语音 / 无有效语音

当上传的音频没有有效语音内容时，系统会在说话人分离或识别阶段直接标记为 `invalid`：

```bash
curl -X POST http://<BIZ_HOST>:8023/api/v1/upload \
  -F "file=@silence.wav"

curl http://<BIZ_HOST>:8023/api/v1/task/{file_id}
# 预期 status = invalid

curl -X POST http://<BIZ_HOST>:8023/api/v1/task/{file_id}/retry
# 预期返回 400: 无效任务不可重试
```

### 3. 批量查询

```bash
# 获取所有任务
curl http://<BIZ_HOST>:8023/api/v1/files

# 筛选特定状态的任务
curl http://<BIZ_HOST>:8023/api/v1/files | jq '.files[] | select(.status == "failed")'
```

---

## 前端接入

前端 Web 界面地址：`http://<BIZ_HOST>:8023`

API 地址：`/api/v1`（前端已配置 baseURL）

```javascript
const API_BASE = '/api/v1';

// 上传音频
const formData = new FormData();
formData.append('file', audioFile);
formData.append('num_speakers', 3);
formData.append('meeting_overview', '会议概述');

const response = await fetch(`${API_BASE}/upload`, {
  method: 'POST',
  body: formData
});
const { file_id } = await response.json();

// 轮询状态
const statusResponse = await fetch(`${API_BASE}/task/${file_id}`);
const status = await statusResponse.json();

// 查看任务日志
const logsResponse = await fetch(`${API_BASE}/task/${file_id}/logs`);
const logs = await logsResponse.json();
```
