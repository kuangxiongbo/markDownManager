#!/bin/bash
# 启动增强版文件管理系统

cd "$(dirname "$0")"

# 默认密码，可以通过环境变量修改
PASSWORD=${PASSWORD:-admin123}
PORT=${PORT:-8000}

echo "🚀 启动增强版文件管理系统..."
echo ""

python3 enhanced_file_manager.py $PORT . $PASSWORD

