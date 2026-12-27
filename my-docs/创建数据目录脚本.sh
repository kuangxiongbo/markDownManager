#!/bin/bash

# Markdown Manager 数据目录创建脚本
# 用于 1Panel 部署前准备

echo "=========================================="
echo "创建 Markdown Manager 数据目录"
echo "=========================================="

# 数据目录路径（根据实际配置修改）
DATA_DIR="/markdownMange"

echo ""
echo "1. 创建目录结构..."
mkdir -p ${DATA_DIR}/docs
mkdir -p ${DATA_DIR}/admin123

echo ""
echo "2. 处理 users.json..."
# 如果 users.json 是目录，删除它
if [ -d "${DATA_DIR}/users.json" ]; then
    echo "   警告：发现 users.json 是目录，正在删除..."
    rm -rf "${DATA_DIR}/users.json"
fi

# 如果 users.json 不存在，创建它
if [ ! -f "${DATA_DIR}/users.json" ]; then
    echo "   创建 users.json 文件..."
    touch "${DATA_DIR}/users.json"
else
    echo "   users.json 已存在"
fi

echo ""
echo "3. 设置权限..."
chmod 755 ${DATA_DIR}/docs
chmod 755 ${DATA_DIR}/admin123
chmod 644 ${DATA_DIR}/users.json

echo ""
echo "4. 验证文件类型..."
echo ""
echo "目录结构："
ls -lah ${DATA_DIR} | grep -E "docs|admin123|users.json"
echo ""
echo "users.json 详细信息："
if [ -f "${DATA_DIR}/users.json" ]; then
    ls -lh ${DATA_DIR}/users.json
    file ${DATA_DIR}/users.json
    echo "   ✅ users.json 是文件，正确"
else
    echo "   ❌ users.json 不存在或不是文件"
    exit 1
fi

echo ""
echo "=========================================="
echo "✅ 数据目录创建完成！"
echo "=========================================="
echo ""
echo "现在可以在 1Panel 中启动容器了。"
echo ""
echo "访问地址：http://您的服务器IP:8002"
echo "默认账号：admin / admin123"
echo ""


