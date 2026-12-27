#!/bin/bash

# Docker 镜像构建和推送脚本
# 使用方法: ./build-and-push.sh [tag]

set -e

# 配置
REGISTRY="192.168.210.90:6000"
IMAGE_NAME="markdown-manager"
TAG="${1:-latest}"
FULL_IMAGE_NAME="${REGISTRY}/${IMAGE_NAME}:${TAG}"

echo "=========================================="
echo "构建 Docker 镜像"
echo "=========================================="
echo "镜像名称: ${FULL_IMAGE_NAME}"
echo ""

# 构建镜像
echo "开始构建镜像..."
docker build -t ${IMAGE_NAME}:${TAG} .

# 标记镜像
echo ""
echo "标记镜像为 ${FULL_IMAGE_NAME}..."
docker tag ${IMAGE_NAME}:${TAG} ${FULL_IMAGE_NAME}

# 推送镜像
echo ""
echo "推送镜像到 ${REGISTRY}..."
docker push ${FULL_IMAGE_NAME}

echo ""
echo "=========================================="
echo "✅ 构建和推送完成！"
echo "=========================================="
echo "镜像地址: ${FULL_IMAGE_NAME}"
echo ""
echo "使用以下命令拉取镜像:"
echo "  docker pull ${FULL_IMAGE_NAME}"
echo ""
echo "使用以下命令运行容器:"
echo "  docker run -d -p 8000:8000 --name markdown-manager ${FULL_IMAGE_NAME}"



