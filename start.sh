#!/bin/bash

# SimpleDot Meeting Assistant 服务快速启动脚本

set -e

echo "============================================"
echo " SimpleDot Meeting Assistant 部署脚本"
echo "============================================"
echo ""
echo "启动本地 simpledot-meeting-assistant 服务"
echo ""

# 检查 docker compose
if ! command -v docker &> /dev/null; then
    echo "❌ 错误: Docker 未安装"
    exit 1
fi

if ! docker compose version &> /dev/null; then
    echo "❌ 错误: docker compose 未安装"
    exit 1
fi

# 检查 .env 文件
if [ ! -f ".env" ]; then
    echo "📝 创建 .env 文件..."
    cp .env.example .env
    echo "⚠️  请编辑 .env 文件，填入你的 HUGGINGFACE_TOKEN"
    exit 0
fi

# 检查 token 是否已修改
if grep -q "your_huggingface_token_here" .env; then
    echo "⚠️  请编辑 .env 文件，填入你的 HUGGINGFACE_TOKEN"
    echo "   编辑命令: nano .env"
    exit 0
fi

echo "🚀 构建并启动服务..."

# 构建并启动服务
docker compose up --build -d simpledot-meeting-assistant-model

echo ""
echo "✅ 服务已启动!"
echo ""
echo "🔧 健康检查: http://localhost:8001/health"
echo "📡 推理接口: http://localhost:8001/api/v1/diarize"
echo ""
echo "📌 使用方法:"
echo "   1. 确认 .env 中 OPENCLAW_AGENT_COMMAND 配置正确"
echo "   2. 确认容器或宿主机可直接执行 openclaw"
echo "   3. 如需查看日志，执行 docker compose logs -f simpledot-meeting-assistant-model"
echo ""
echo "🛑 停止服务: docker compose stop simpledot-meeting-assistant-model"
