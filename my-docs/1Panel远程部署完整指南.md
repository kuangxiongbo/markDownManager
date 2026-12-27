# 1Panel 远程部署完整指南

## 前提条件

✅ 本地 Docker 测试已通过  
✅ 镜像已推送到私有仓库 `192.168.210.90:6000/markdown-manager:latest`  
✅ 远程服务器已安装 1Panel  
✅ 可以访问私有镜像仓库

## 部署步骤

### 步骤 1：准备远程服务器数据目录

**通过 SSH 连接到远程服务器，执行以下命令：**

```bash
# 创建数据目录
mkdir -p /markdownMange/docs
mkdir -p /markdownMange/admin123

# 创建 users.json 文件（必须是文件，不能是目录！）
# 如果 users.json 是目录，先删除
[ -d "/markdownMange/users.json" ] && rm -rf /markdownMange/users.json

# 创建 users.json 文件
touch /markdownMange/users.json
chmod 644 /markdownMange/users.json

# 设置目录权限
chmod 755 /markdownMange/docs
chmod 755 /markdownMange/admin123

# 验证文件类型（应该显示 -rw-r--r--）
ls -lh /markdownMange/users.json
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

### 步骤 2：在 1Panel 中创建 Docker Compose 项目

1. **登录 1Panel 管理面板**
   - 打开浏览器访问 1Panel 管理地址
   - 使用管理员账号登录

2. **进入 Docker Compose**
   - 点击左侧菜单 **应用商店**
   - 选择 **Docker Compose**
   - 点击 **创建** 或 **新建项目** 按钮

3. **配置项目信息**
   - **项目名称**：`markdowncenter`（或您喜欢的名称）
   - **配置文件保存路径**：`/opt/1panel/docker/compose/markdowncenter`
   - 点击 **确认** 或 **创建**

### 步骤 3：配置 Docker Compose

**在 1Panel 的 Docker Compose 编辑器中，复制以下完整配置：**

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager
    ports:
      - "8002:8000"  # 宿主机端口:容器端口（应用监听 8000）
    volumes:
      # 使用绝对路径，确保这些目录和文件在宿主机上存在！
      - /markdownMange/docs:/app/docs
      # 注意：users.json 必须是文件，不能是目录！
      - /markdownMange/users.json:/app/users.json
      - /markdownMange/admin123:/app/admin123
    environment:
      - PYTHONUNBUFFERED=1
      - PYTHONIOENCODING=utf-8
      - TZ=Asia/Shanghai
    restart: unless-stopped
    # 如果遇到 OCI runtime create failed 错误，取消下面的注释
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
- ✅ **端口映射**：`8002:8000`（宿主机端口:容器端口）
- ✅ **数据卷路径**：使用绝对路径 `/markdownMange/...`
- ✅ **安全选项**：已添加 `security_opt`（解决 OCI runtime 错误）
- ✅ **镜像地址**：使用最新推送的镜像

### 步骤 4：检查端口占用

**在远程服务器上执行（可选，但推荐）：**

```bash
# 检查端口 8002 是否被占用
netstat -tlnp | grep 8002
docker ps | grep 8002

# 如果端口被占用，要么停止占用端口的容器，要么修改端口映射
```

### 步骤 5：启动容器

1. **在 1Panel 中**
   - 点击 **保存** 或 **应用** 按钮保存配置
   - 点击 **启动** 按钮启动容器
   - 等待容器启动（约 10-30 秒）

2. **查看启动日志**
   - 在 1Panel 中点击容器名称查看日志
   - 或通过 SSH 执行：`docker logs markdown-manager`

### 步骤 6：验证部署

#### 6.1 检查容器状态

**在 1Panel 中：**
- 进入 **容器** → **容器**
- 查看 `markdown-manager` 容器状态应为 **运行中**
- 健康检查状态应为 **健康**

**或通过 SSH：**
```bash
docker ps | grep markdown-manager
docker inspect markdown-manager | grep -A 5 Health
```

#### 6.2 访问应用

打开浏览器访问：
```
http://您的服务器IP:8002
```

或使用域名：
```
http://您的域名:8002
```

#### 6.3 登录测试

默认账号：
- **用户名**：`admin`
- **密码**：`admin123`

**重要**：首次登录后请立即修改密码！

#### 6.4 功能验证

- [ ] 能够访问首页
- [ ] 能够登录
- [ ] 能够浏览文档
- [ ] 能够编辑文档
- [ ] 能够上传文件

## 常见问题排查

### 问题 1：users.json 挂载失败

**错误信息：**
```
Are you trying to mount a directory onto a file (or vice-versa)?
```

**解决方案：**
```bash
# 在远程服务器上执行
cd /markdownMange
[ -d "users.json" ] && rm -rf users.json
touch users.json
chmod 644 users.json
ls -lh users.json  # 验证是文件
```

### 问题 2：端口已被占用

**错误信息：**
```
port is already allocated
```

**解决方案：**
```bash
# 查找占用端口的容器
docker ps | grep 8002

# 停止占用端口的容器
docker stop CONTAINER_NAME

# 或修改端口映射为其他端口（如 8003）
```

### 问题 3：OCI runtime create failed

**解决方案：**
- 确保数据目录存在
- 确保 `security_opt` 配置已添加
- 检查目录权限

### 问题 4：无法访问应用

**检查项：**
1. 容器状态是否为 **运行中**
2. 防火墙是否开放端口 8002
3. 服务器网络是否正常

**解决方案：**
```bash
# 检查防火墙（CentOS/RHEL）
firewall-cmd --list-ports
firewall-cmd --add-port=8002/tcp --permanent
firewall-cmd --reload

# 检查防火墙（Ubuntu/Debian）
ufw status
ufw allow 8002/tcp
```

### 问题 5：服务无法启动（绑定地址问题）

**如果遇到连接被重置或无法访问：**

确保使用的是最新镜像（已修复绑定地址问题）：
```bash
# 拉取最新镜像
docker pull 192.168.210.90:6000/markdown-manager:latest

# 在 1Panel 中重新启动容器
```

## 数据备份

### 备份数据

```bash
# 创建备份
tar -czf markdown-manager-backup-$(date +%Y%m%d).tar.gz \
  /markdownMange/docs \
  /markdownMange/users.json \
  /markdownMange/admin123
```

### 恢复数据

```bash
# 停止容器
docker stop markdown-manager

# 解压备份
tar -xzf markdown-manager-backup-YYYYMMDD.tar.gz -C /

# 重启容器
docker start markdown-manager
```

## 更新镜像

1. **拉取新镜像**
   ```bash
   docker pull 192.168.210.90:6000/markdown-manager:latest
   ```

2. **在 1Panel 中**
   - 停止容器
   - 重新启动容器（会自动使用新镜像）

## 监控和维护

### 查看日志

**在 1Panel 中：**
- 进入 **容器** → **容器**
- 点击 `markdown-manager` 容器
- 查看 **日志** 标签页

**或通过 SSH：**
```bash
# 查看日志
docker logs markdown-manager

# 实时跟踪日志
docker logs -f markdown-manager
```

### 重启服务

**在 1Panel 中：**
- 进入 **容器** → **容器**
- 找到 `markdown-manager` 容器
- 点击 **重启** 按钮

**或通过 SSH：**
```bash
docker restart markdown-manager
```

## 部署检查清单

### 部署前确认

- [ ] 远程服务器数据目录已创建
- [ ] `users.json` 是文件（不是目录）
- [ ] 端口 8002 未被占用
- [ ] 防火墙已开放端口 8002
- [ ] 1Panel Docker Compose 配置已正确填写
- [ ] 镜像已推送到私有仓库

### 部署后验证

- [ ] 容器状态为 **运行中**
- [ ] 健康检查状态为 **健康**
- [ ] 能够访问应用首页
- [ ] 能够登录系统
- [ ] 基本功能正常

## 本地与远程配置对比

| 配置项 | 本地测试 | 远程部署 |
|--------|---------|---------|
| 端口映射 | `8002:8000` | `8002:8000` |
| 数据目录 | `./docs` (相对路径) | `/markdownMange/docs` (绝对路径) |
| 容器名称 | `markdown-manager-local` | `markdown-manager` |
| 访问地址 | `http://localhost:8002` | `http://服务器IP:8002` |
| 镜像来源 | 本地构建 | 私有仓库 |

---

**最后更新**: 2026-01-08


