# 修复 users.json 挂载问题

## 错误信息

```
error mounting "/opt/1panel/docker/compose/markdowncenter/users.json" to rootfs at "/app/users.json": 
Are you trying to mount a directory onto a file (or vice-versa)? 
Check if the specified host path exists and is the expected type
```

## 问题原因

Docker 无法将宿主机路径挂载到容器中，因为：
1. **宿主机上的 `users.json` 不存在**，Docker 无法确定它是文件还是目录
2. **宿主机上的 `users.json` 是一个目录**，但容器中需要的是文件
3. **容器中的 `/app/users.json` 在镜像中已存在**，但类型不匹配

## 解决方案

### 步骤 1：检查并修复宿主机文件

在 1Panel 文件管理中或通过 SSH 执行：

```bash
# 进入项目目录
cd /opt/1panel/docker/compose/markdowncenter

# 检查 users.json 是否存在及其类型
if [ -f "users.json" ]; then
    echo "✅ users.json 是文件，正确"
elif [ -d "users.json" ]; then
    echo "❌ users.json 是目录，需要删除后重新创建"
    rm -rf users.json
    touch users.json
    chmod 644 users.json
else
    echo "⚠️  users.json 不存在，正在创建"
    touch users.json
    chmod 644 users.json
fi

# 验证文件类型
ls -lh users.json
file users.json
```

### 步骤 2：确保目录结构正确

```bash
# 创建必要的目录
mkdir -p /opt/1panel/docker/compose/markdowncenter/docs
mkdir -p /opt/1panel/docker/compose/markdowncenter/admin123

# 确保 users.json 是文件（不是目录）
touch /opt/1panel/docker/compose/markdowncenter/users.json
chmod 644 /opt/1panel/docker/compose/markdowncenter/users.json

# 验证所有路径
ls -lah /opt/1panel/docker/compose/markdowncenter/
```

输出应该类似：
```
drwxr-xr-x  admin123/
drwxr-xr-x  docs/
-rw-r--r--  users.json    # 注意：必须是文件，有 - 前缀
-rw-r--r--  docker-compose.yml
```

### 步骤 3：在 1Panel 中重新部署

1. 进入 Docker Compose 项目
2. 点击 **停止**（如果正在运行）
3. 点击 **启动**

## 一键修复脚本

将以下脚本保存为 `fix-markdowncenter.sh`，然后执行：

```bash
#!/bin/bash

PROJECT_DIR="/opt/1panel/docker/compose/markdowncenter"

echo "=========================================="
echo "修复 markdowncenter 数据目录"
echo "=========================================="

# 创建目录
echo "1. 创建目录..."
mkdir -p ${PROJECT_DIR}/docs
mkdir -p ${PROJECT_DIR}/admin123

# 处理 users.json
echo "2. 处理 users.json..."
if [ -d "${PROJECT_DIR}/users.json" ]; then
    echo "   发现 users.json 是目录，正在删除..."
    rm -rf "${PROJECT_DIR}/users.json"
fi

if [ ! -f "${PROJECT_DIR}/users.json" ]; then
    echo "   创建 users.json 文件..."
    touch "${PROJECT_DIR}/users.json"
fi

# 设置权限
echo "3. 设置权限..."
chmod 755 ${PROJECT_DIR}/docs
chmod 755 ${PROJECT_DIR}/admin123
chmod 644 ${PROJECT_DIR}/users.json

# 验证
echo "4. 验证文件类型..."
echo ""
echo "目录结构："
ls -lah ${PROJECT_DIR} | grep -E "docs|admin123|users.json"
echo ""
echo "users.json 类型："
file ${PROJECT_DIR}/users.json

echo ""
echo "=========================================="
echo "✅ 修复完成！"
echo "=========================================="
echo ""
echo "现在可以在 1Panel 中重新启动容器了。"
```

执行脚本：
```bash
chmod +x fix-markdowncenter.sh
sudo ./fix-markdowncenter.sh
```

## 替代方案：使用命名卷（可选）

如果绑定挂载一直有问题，可以使用命名卷：

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager
    ports:
      - "8000:8000"
    volumes:
      - ./docs:/app/docs
      - markdown_users:/app/users.json  # 使用命名卷
      - ./admin123:/app/admin123
    # ... 其他配置

volumes:
  markdown_users:
    driver: local
```

但这种方式在 1Panel 中管理数据不太方便，不推荐。

## 验证修复

修复后，在 1Panel 中：

1. **检查文件类型**：
   ```bash
   ls -lh /opt/1panel/docker/compose/markdowncenter/users.json
   ```
   应该显示：`-rw-r--r--`（文件）

2. **重新启动容器**：
   - 在 1Panel 中停止容器
   - 重新启动容器

3. **检查容器日志**：
   - 如果启动成功，应该没有挂载错误
   - 查看应用日志确认服务正常运行

## 常见问题

### Q: 为什么 users.json 会变成目录？

A: 可能的原因：
1. 手动创建时误用了 `mkdir` 而不是 `touch`
2. 1Panel 文件管理中创建时选择了"目录"而不是"文件"
3. 之前的配置错误导致 Docker 创建了目录

### Q: 修复后数据会丢失吗？

A: 
- 如果 `users.json` 是目录，删除它不会丢失数据（因为里面没有有效数据）
- 如果之前有用户数据，需要从备份恢复
- `docs` 和 `admin123` 目录不受影响

### Q: 如何备份 users.json？

A: 
```bash
# 备份
cp /opt/1panel/docker/compose/markdowncenter/users.json \
   /opt/1panel/docker/compose/markdowncenter/users.json.backup

# 恢复
cp /opt/1panel/docker/compose/markdowncenter/users.json.backup \
   /opt/1panel/docker/compose/markdowncenter/users.json
```


