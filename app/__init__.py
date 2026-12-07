"""
应用模块
"""
from pathlib import Path

from dotenv import load_dotenv

# 统一的应用根目录路径（所有模块都应使用此路径）
APP_DIR = Path(__file__).parent.resolve()
AUDIO_DIR = APP_DIR / "audio"
OUTPUT_DIR = APP_DIR / "output"

# 尽早加载项目根目录下的 .env，确保各子模块都能读取环境变量。
load_dotenv(APP_DIR.parent / ".env")
