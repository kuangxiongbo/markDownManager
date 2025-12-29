#!/bin/bash
# 启动统一文档服务器（同一端口提供文档和编辑功能）

cd "$(dirname "$0")"

echo "🚀 启动统一文档服务器..."
echo ""

# 启动统一服务器（同一端口）
echo "📚 启动统一服务器（文档 + 在线编辑）..."
./venv/bin/python unified_server.py

echo ""
echo "👋 服务器已停止"

