# Tech Context

## 技术栈
- **后端**: Python 3.11 + FastAPI + uvicorn
- **数据库**: SQLite (simpledot_meeting_assistant.db)
- **说话人分离**: SpeechBrain ECAPA-TDNN / Cam++ ONNX
- **语音识别**: SenseVoice 远程 API (http://<MODEL_HOST>:50001)
- **会议纪要**: meeting-assistant API (http://<BIZ_HOST>:50010)
- **前端**: 原生 JavaScript (已分离为独立 app.js)
- **部署**: Docker + docker-compose (GPU 支持)

## 依赖
- speechbrain (说话人分离)
- faster-whisper (语音识别)
- sensevoice (ONNX 运行时)
- fastapi + uvicorn (Web 服务)
- aiofiles (异步文件操作)
- httpx (异步 HTTP 客户端)
- ffmpeg (音频格式转换)

## 环境变量
- CUDA_VISIBLE_DEVICES=0 (GPU)
- HF_ENDPOINT=https://hf-mirror.com (国内镜像)
- PYTHONPATH=/app

## 关键路径
- 代码: /opt/simpledot-meeting-assistant
- 音频: /app/app/audio (容器内)
- 结果: /app/app/output (容器内)
- 数据库: /app/app/simpledot_meeting_assistant.db (容器内)
