# Deployment Notes

## Topology

- `<MODEL_HOST>`：仅部署说话人分离模型服务，保留 GPU / CUDA / 模型缓存
- `<BIZ_HOST>`：仅部署业务服务（FastAPI + scheduler），不用 `docker compose`
- 业务服务通过 `DIARIZATION_SERVICE_URL=http://<MODEL_HOST>:8001/api/v1/diarize` 调用模型机
- 两台机器不共享 `model_cache`、容器卷或本地模型目录

## Host Roles

### 模型机 `<MODEL_HOST>`

- Project path: `/opt/simpledot-meeting-assistant`
- Deploy mode: 使用仓库内唯一的 `docker-compose.yml` 启动 `simpledot-meeting-assistant-model`
- Exposed endpoint: `http://<MODEL_HOST>:8001`
- `docker-compose.yml` 已明确视为模型机专用部署文件，不再区分额外 profile

常用命令：

```bash
ssh <USER>@<MODEL_HOST>
cd /opt/simpledot-meeting-assistant
docker compose ps
docker compose logs --tail=200 simpledot-meeting-assistant-model
docker compose up -d --build simpledot-meeting-assistant-model
docker compose restart simpledot-meeting-assistant-model
```

模型机健康检查：

```bash
curl http://127.0.0.1:8001/health
curl -X POST http://127.0.0.1:8001/api/v1/diarize \
  -F "file=@meeting.wav" \
  -F "model_type=speechbrain"
```

验证 GPU：

```bash
docker compose exec simpledot-meeting-assistant-model \
  python -c "import torch; print(torch.cuda.is_available(), torch.cuda.device_count())"
```

### 业务机 `<BIZ_HOST>`

- Deploy mode: 常规 Python / FastAPI 服务
- Recommended bind: `0.0.0.0:8023`
- Public business endpoint: `http://<BIZ_HOST>:8023`
- 不部署本地 diarization 模型，不挂载 `model_cache`，仅通过远端 HTTP 访问 `<MODEL_HOST>:8001`

建议环境变量：

```env
SENSEVOICE_API_URL=http://<MODEL_HOST>:50001/api/v1/asr
DIARIZATION_SERVICE_URL=http://<MODEL_HOST>:8001/api/v1/diarize
DIARIZATION_REQUEST_TIMEOUT=600
FFMPEG_PATH=/opt/homebrew/bin/ffmpeg
```

推荐以 systemd 或直接 `uvicorn` 启动：

```bash
cd /path/to/simpledot-meeting-assistant
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8023
```

说明：

- 业务机只需安装 `requirements.txt`
- 业务机的 `requirements.txt` 不包含 `torch`、`torchaudio`、`SpeechBrain`
- 模型机需安装 `requirements-model.txt`

业务机健康检查：

```bash
curl http://127.0.0.1:8023/health
curl http://<MODEL_HOST>:8001/health
```

## Runtime Notes

- scheduler 仍在业务服务进程内后台线程运行
- FastAPI 请求处理和重试逻辑仍会向同一调度队列投递任务，线程安全要求不变
- 业务服务不再本地加载 SpeechBrain / Cam++，所有说话人分离均经 `app/services/diarization.py` 走远端 HTTP 调用
- `app/diarization_service.py` 与 `app/services/diarization_models.py` 仅供模型机上的独立推理服务使用

## Retry / Debugging

业务机排查任务异常：

```bash
curl http://127.0.0.1:8023/api/v1/files
curl -X POST http://127.0.0.1:8023/api/v1/task/<file_id>/retry
journalctl -u simpledot-meeting-assistant -n 200 --no-pager
```

模型机排查推理异常：

```bash
docker compose logs --tail=200 simpledot-meeting-assistant-model | rg "ERROR|Exception|Traceback|diar"
```

如果业务机调用 diarization 失败，优先检查：

- `<BIZ_HOST>` 到 `<MODEL_HOST>:8001` 网络是否可达
- 业务机 `.env` 中 `DIARIZATION_SERVICE_URL` 是否仍误指向 `127.0.0.1`、`localhost` 或其他本地地址
- 模型机容器内 GPU 是否可见、`HUGGINGFACE_TOKEN` 是否有效
