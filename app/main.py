"""
FastAPI 应用主入口
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
from pathlib import Path

from app import APP_DIR, AUDIO_DIR, OUTPUT_DIR
from app.api.routes import router
from app.database import init_db

STATIC_DIR = APP_DIR / "static"

# 确保目录存在
AUDIO_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    import threading

    print("🚀 SimpleDot Meeting Assistant 服务启动中...")
    print(f"📁 输出目录: {OUTPUT_DIR}")
    print(f"📁 音频目录: {AUDIO_DIR}")

    # 初始化数据库
    init_db()

    # 启动任务调度器（队列 + 心跳）
    from app.scheduler import start_scheduler
    scheduler_thread = threading.Thread(target=start_scheduler, daemon=True)
    scheduler_thread.start()
    print("✅ 任务调度器已启动")

    yield
    print("👋 服务已关闭")


app = FastAPI(
    title="SimpleDot Meeting Assistant API",
    description="多人语音分离与识别服务",
    version="1.0.0",
    lifespan=lifespan
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(router, prefix="/api/v1")

# 静态文件服务（Web 界面）
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def root():
    """根路径 - 返回 Web 界面"""
    from fastapi.responses import FileResponse
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/health")
async def health_check():
    """健康检查"""
    return {"status": "ok", "service": "simpledot-meeting-assistant"}
