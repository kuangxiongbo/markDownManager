# 1Panel 部署完整检查清单

## 部署前必须完成的步骤

### ✅ 步骤 1：创建数据目录和文件

**在 1Panel 文件管理中或通过 SSH 执行：**

```bash
# 创建目录
mkdir -p /markdownMange/docs
mkdir -p /markdownMange/admin123

# 处理 users.json（重要！）
# 如果 users.json 是目录，先删除
[ -d "/markdownMange/users.json" ] && rm -rf /markdownMange/users.json

# 创建 users.json 文件（确保是文件，不是目录）
touch /markdownMange/users.json
chmod 644 /markdownMange/users.json

# 设置目录权限
chmod 755 /markdownMange/docs
chmod 755 /markdownMange/admin123

# 验证文件类型
ls -lh /markdownMange/users.json
# 应该显示：-rw-r--r--（文件，有 - 前缀）
```

**验证结果：**
```bash
ls -lah /markdownMange/
```

应该看到：
```
drwxr-xr-x  admin123/     # 目录
drwxr-xr-x  docs/         # 目录
-rw-r--r--  users.json    # 文件（注意有 - 前缀）
```

### ✅ 步骤 2：配置 Docker Compose

**在 1Panel 中编辑 Docker Compose 配置：**

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager
    ports:
      - "8002:8000"  # ⚠️ 注意：宿主机端口:容器端口（应用监听 8000）
    volumes:
      - /markdownMange/docs:/app/docs
      - /markdownMange/users.json:/app/users.json
      - /markdownMange/admin123:/app/admin123
    environment:
      - PYTHONUNBUFFERED=1
      - PYTHONIOENCODING=utf-8
      - TZ=Asia/Shanghai
    restart: unless-stopped
    security_opt:
      - seccomp:unconfined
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

**关键配置说明：**
- ✅ 端口映射：`8002:8000`（宿主机端口:容器端口）
- ✅ 数据卷路径：使用绝对路径 `/markdownMange/...`
- ✅ 安全选项：已添加 `security_opt`
- ✅ 健康检查：检查容器内的 8000 端口

### ✅ 步骤 3：检查端口占用

**确保端口 8002 未被占用：**

```bash
# 检查端口占用
netstat -tlnp | grep 8002
docker ps | grep 8002
```

如果端口被占用，要么停止占用端口的容器，要么修改端口映射。

### ✅ 步骤 4：启动容器

在 1Panel 中：
1. 点击 **保存** 配置
2. 点击 **启动** 按钮
3. 等待容器启动（约 10-30 秒）

### ✅ 步骤 5：验证部署

**检查容器状态：**
```bash
docker ps | grep markdown-manager
```

应该显示容器状态为 **运行中**。

**访问应用：**
```
http://您的服务器IP:8002
```

**默认账号：**
- 用户名：`admin`
- 密码：`admin123`

**首次登录后请立即修改密码！**

## 常见错误及解决方案

### ❌ 错误 1：users.json 挂载失败

**错误信息：**
```
Are you trying to mount a directory onto a file (or vice-versa)?
```

**解决方案：**
```bash
# 确保 users.json 是文件
[ -d "/markdownMange/users.json" ] && rm -rf /markdownMange/users.json
touch /markdownMange/users.json
chmod 644 /markdownMange/users.json
```

### ❌ 错误 2：端口已被占用

**错误信息：**
```
port is already allocated
```

**解决方案：**
- 查找占用端口的容器：`docker ps | grep 8002`
- 停止占用端口的容器：`docker stop CONTAINER_NAME`
- 或修改端口映射为其他端口

### ❌ 错误 3：OCI runtime create failed

**解决方案：**
- 确保数据目录存在
- 确保 `security_opt` 配置已添加
- 检查目录权限

## 一键部署脚本

使用提供的脚本快速创建数据目录：

```bash
# 下载并执行脚本
chmod +x 创建数据目录脚本.sh
sudo ./创建数据目录脚本.sh
```

## 部署后检查

### 1. 容器健康检查

在 1Panel 中查看容器健康状态，应该显示 **健康**。

### 2. 查看日志

```bash
docker logs markdown-manager
```

应该看到应用正常启动的日志，没有错误信息。

### 3. 测试访问

```bash
curl http://localhost:8002
```

应该返回 HTML 内容。

## 数据备份

定期备份数据目录：

```bash
# 创建备份
tar -czf markdown-manager-backup-$(date +%Y%m%d).tar.gz \
  /markdownMange/docs \
  /markdownMange/users.json \
  /markdownMange/admin123
```

## 更新镜像

1. 拉取新镜像：`docker pull 192.168.210.90:6000/markdown-manager:latest`
2. 停止容器
3. 重新启动容器（会自动使用新镜像）

---

**最后更新**: 2026-01-07


