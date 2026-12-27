# 1Panel 部署问题排查 - OCI Runtime Create Failed

## 错误现象

```
Error response from daemon: failed to create task for container: 
failed to create shim task: OCI runtime create failed
```

## 问题分析

这个错误通常发生在容器启动时，可能的原因包括：

1. **数据卷路径不存在或权限问题**
2. **Docker 运行时配置问题**
3. **资源限制问题**
4. **安全模块限制（SELinux/AppArmor）**
5. **Docker 版本兼容性问题**

## 解决方案

### 方案 1：检查并创建数据目录（最常见）

**重要：** 必须确保 `users.json` 是一个文件，不能是目录！

在 1Panel 中或通过 SSH 执行：

```bash
# 创建必要的目录
mkdir -p /opt/1panel/docker/compose/markdowncenter/docs
mkdir -p /opt/1panel/docker/compose/markdowncenter/admin123

# 检查 users.json 是否存在，如果存在且是目录，先删除
if [ -d "/opt/1panel/docker/compose/markdowncenter/users.json" ]; then
    echo "警告：users.json 是一个目录，正在删除..."
    rm -rf /opt/1panel/docker/compose/markdowncenter/users.json
fi

# 创建 users.json 文件（确保是文件，不是目录）
touch /opt/1panel/docker/compose/markdowncenter/users.json

# 验证 users.json 是文件
if [ -f "/opt/1panel/docker/compose/markdowncenter/users.json" ]; then
    echo "✅ users.json 文件创建成功"
else
    echo "❌ users.json 创建失败"
    exit 1
fi

# 设置正确的权限
chmod 755 /opt/1panel/docker/compose/markdowncenter/docs
chmod 755 /opt/1panel/docker/compose/markdowncenter/admin123
chmod 644 /opt/1panel/docker/compose/markdowncenter/users.json

# 确保目录所有者正确（根据实际情况调整）
chown -R 1000:1000 /opt/1panel/docker/compose/markdowncenter/docs
chown -R 1000:1000 /opt/1panel/docker/compose/markdowncenter/admin123
chown 1000:1000 /opt/1panel/docker/compose/markdowncenter/users.json
```

### 方案 2：修改 Docker Compose 配置

在 1Panel 中编辑 Docker Compose 配置，使用绝对路径：

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager
    ports:
      - "8000:8000"
    volumes:
      # 使用绝对路径，确保目录存在
      - /opt/1panel/docker/compose/markdowncenter/docs:/app/docs
      - /opt/1panel/docker/compose/markdowncenter/users.json:/app/users.json
      - /opt/1panel/docker/compose/markdowncenter/admin123:/app/admin123
    environment:
      - PYTHONUNBUFFERED=1
      - PYTHONIOENCODING=utf-8
      - TZ=Asia/Shanghai
    restart: unless-stopped
    # 添加安全选项（如果遇到权限问题）
    security_opt:
      - seccomp:unconfined
    # 或者禁用只读根文件系统（如果需要）
    # read_only: false
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 40s
    logging:
      driver: "json-file"
      options:
        max-size: "10m"
        max-file: "3"
```

### 方案 3：检查 Docker 运行时

通过 SSH 检查 Docker 运行时配置：

```bash
# 检查 Docker 版本
docker --version

# 检查 Docker 信息
docker info | grep -i runtime

# 检查容器日志（如果容器已创建但未启动）
docker logs markdown-manager 2>&1 | tail -50
```

### 方案 4：简化配置测试

先使用最小配置测试容器是否能启动：

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager-test
    ports:
      - "8000:8000"
    # 暂时不挂载数据卷，测试容器是否能启动
    environment:
      - PYTHONUNBUFFERED=1
    restart: "no"
```

如果这个简化版本能启动，说明问题在数据卷配置。

### 方案 5：检查 SELinux/AppArmor（Linux 系统）

```bash
# 检查 SELinux 状态（CentOS/RHEL）
getenforce

# 如果启用了 SELinux，可以临时设置为 permissive 模式测试
sudo setenforce 0

# 或者添加 SELinux 标签
sudo chcon -Rt svirt_sandbox_file_t /opt/1panel/docker/compose/markdowncenter/

# 检查 AppArmor 状态（Ubuntu/Debian）
sudo aa-status
```

### 方案 6：检查系统资源

```bash
# 检查磁盘空间
df -h

# 检查内存
free -h

# 检查 inode 使用情况
df -i

# 检查 Docker 系统信息
docker system df
```

## 推荐操作步骤

### 步骤 1：创建数据目录

```bash
# 在 1Panel 文件管理中或通过 SSH 执行
mkdir -p /opt/1panel/docker/compose/markdowncenter/{docs,admin123}
touch /opt/1panel/docker/compose/markdowncenter/users.json
chmod -R 755 /opt/1panel/docker/compose/markdowncenter/
```

### 步骤 2：更新 Docker Compose 配置

在 1Panel 中编辑配置，使用绝对路径：

```yaml
volumes:
  - /opt/1panel/docker/compose/markdowncenter/docs:/app/docs
  - /opt/1panel/docker/compose/markdowncenter/users.json:/app/users.json
  - /opt/1panel/docker/compose/markdowncenter/admin123:/app/admin123
```

### 步骤 3：添加安全选项（如果需要）

```yaml
security_opt:
  - seccomp:unconfined
```

### 步骤 4：重新部署

1. 删除失败的容器（如果存在）
2. 重新启动 Docker Compose 服务

### 步骤 5：查看详细日志

如果仍然失败，查看详细错误信息：

```bash
# 查看容器日志
docker logs markdown-manager

# 查看 Docker 守护进程日志
journalctl -u docker.service -n 100

# 或者
tail -f /var/log/docker.log
```

## 常见问题

### Q: 如何确定正确的数据目录路径？

A: 在 1Panel 中：
1. 进入 Docker Compose 项目详情
2. 查看项目路径，通常在 `/opt/1panel/docker/compose/项目名称/`
3. 在该目录下创建 `docs`、`admin123` 目录和 `users.json` 文件

### Q: 权限应该设置为什么？

A: 
- 目录权限：`755` 或 `777`（如果仍有问题）
- 文件权限：`644`
- 所有者：根据实际情况，可以是 `root` 或 `1000:1000`

### Q: 如果简化配置能启动，但加上数据卷就失败？

A: 这通常说明是数据卷路径或权限问题：
1. 确认目录存在
2. 确认权限正确
3. 尝试使用 `:Z` 或 `:z` 标签（SELinux）
4. 检查目录是否被其他进程占用

## 联系支持

如果以上方案都无法解决，请提供：
1. Docker 版本：`docker --version`
2. 系统信息：`uname -a`
3. Docker 信息：`docker info`
4. 完整错误日志
5. Docker Compose 配置文件

