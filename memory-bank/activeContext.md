# Active Context

## Current Focus
- simpledot-meeting-assistant 功能完善，2026-04-01 部署上线
- 任务队列 + 心跳监控 + 手动重试 功能已上线测试

## Recent Changes (2026-04-01)
- feat: Cam++ 说话人分离模型支持（speechbrain/campplus 可选）
- feat: 任务队列管理（识别队列 + 纪要队列串行执行）
- feat: 心跳监控（10分钟无响应自动标记 failed）
- feat: 手动重试接口（POST /task/{id}/retry）
- feat: 会议概述参数（上传时传入 meeting_overview）
- feat: 自动格式转换（视频和其他音频格式自动转 WAV）
- fix: docker-compose 移除 --reload 避免调度器线程崩溃
- fix: 前端 JS 分离到独立文件解决大页面加载截断问题
- fix: 心跳监控检查 new 任务 created_at（之前 None 不触发）

## Architecture
- 上传即入队：upload 时自动 enqueue_recognize
- 队列：asyncio.Queue，串行执行
- 心跳：独立 daemon 线程，每 30 秒检查
- 失败判定：recognizing/generating 任务 last_heartbeat_at 超 10 分钟；new 任务 created_at 超 10 分钟

## Next Steps
- [ ] 测试 Cam++ 模型中文分离效果
- [ ] 优化 VAD 参数提升中文识别精度
- [ ] 评估队列积压超时机制

## Deployment
- 服务: http://<MODEL_HOST>:8023
- 代码: /opt/simpledot-meeting-assistant
- 容器: simpledot-meeting-assistant-app (docker compose)
- API 文档: docs/API.md
