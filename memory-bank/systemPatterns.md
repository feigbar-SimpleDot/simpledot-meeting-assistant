# System Patterns

## Task Processing Flow

```
上传文件 → 创建 task (status=new) → enqueue_recognize
                                         ↓
                              recognize_worker 拾取
                                         ↓
                              _do_recognize_task:
                                1. 说话人分离 (SpeechBrain/Cam++)
                                2. 语音识别 (SenseVoice API)
                                3. 生成 Markdown 结果
                                4. 更新 status=recognized
                                         ↓
                              enqueue_generate
                                         ↓
                              generate_worker 拾取
                                         ↓
                              _do_generate_task:
                                1. 调用 meeting-assistant API
                                2. 生成会议纪要
                                3. 更新 status=completed
```

## Heartbeat Mechanism

```
每 30 秒:
  SELECT file_id, status, last_heartbeat_at, created_at 
  FROM tasks WHERE status IN (new, recognizing, generating)
  
  For each row:
    - status=new: if created_at < (now - 10min) → mark_failed
    - status=recognizing/generating: if last_heartbeat_at < (now - 10min) → mark_failed
```

## Error Handling

- 识别失败 → status=failed，可手动 retry
- 纪要生成失败 → 可手动 retry
- 队列任务失败不自动重试，需用户触发

## API Design

- RESTful 风格，基础路径 /api/v1
- 所有写操作返回 file_id
- 状态轮询通过 GET /task/{file_id}
- 结果下载通过 GET /result/{file_id}

## Frontend-Backend Separation

- 前端: /app/static/index.html + /app/static/app.js
- 静态文件通过 FastAPI StaticFiles 服务
- 前端 JS 独立加载（解决大页面截断问题）
