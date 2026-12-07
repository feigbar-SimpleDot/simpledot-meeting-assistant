FROM python:3.11-slim

# 安装系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends     ffmpeg     libavcodec-extra     libsndfile1-dev     sox     python3-pyaudio     portaudio19-dev     build-essential     curl     && rm -rf /var/lib/apt/lists/*

# 先安装兼容版 setuptools；部分旧依赖在隔离构建时仍依赖 pkg_resources
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple/ pip "setuptools<81" wheel

# 设置工作目录
WORKDIR /app

# 复制依赖文件和代码
COPY requirements.txt .
COPY app/ ./app/

# 安装 Python 依赖（使用清华镜像）
RUN PIP_NO_BUILD_ISOLATION=1 pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple/ -r requirements.txt

# 设置环境变量
ENV PYTHONUNBUFFERED=1     CUDA_VISIBLE_DEVICES=0     TRANSFORMERS_CACHE=/app/cache/huggingface     HF_HOME=/app/cache/huggingface     HF_ENDPOINT=https://hf-mirror.com     TORCH_HOME=/app/cache/torch     PYTHONPATH=/app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
