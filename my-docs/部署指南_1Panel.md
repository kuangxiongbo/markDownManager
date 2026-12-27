# 1Panel 部署指南

## 概述

本指南将帮助您在 1Panel 中部署 Markdown 文档管理平台。

## 前置要求

1. 已安装并配置好 1Panel
2. 1Panel 中已安装 Docker 服务
3. 可以访问私有镜像仓库 `192.168.210.90:6000`
4. 确保服务器端口 8000 未被占用

## 部署方式

### 方式一：使用 1Panel 应用商店（推荐）

#### 步骤 1：创建应用

1. 登录 1Panel 管理面板
2. 进入 **应用商店** → **Docker Compose**
3. 点击 **创建** 或 **新建项目**

#### 步骤 2：配置 Docker Compose

在编辑器中输入以下配置：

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
      - ./users.json:/app/users.json
      - ./admin123:/app/admin123
    environment:
      - PYTHONUNBUFFERED=1
      - PYTHONIOENCODING=utf-8
      - TZ=Asia/Shanghai
    restart: unless-stopped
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

#### 步骤 3：配置数据目录

在 1Panel 中配置数据卷映射：

- **本地目录**: `/opt/1panel/apps/markdown-manager/docs` → **容器目录**: `/app/docs`
- **本地目录**: `/opt/1panel/apps/markdown-manager/users.json` → **容器目录**: `/app/users.json`
- **本地目录**: `/opt/1panel/apps/markdown-manager/admin123` → **容器目录**: `/app/admin123`

#### 步骤 4：启动服务

1. 点击 **保存** 或 **应用**
2. 点击 **启动** 按钮
3. 等待容器启动完成（约 10-30 秒）

---

### 方式二：使用 1Panel Docker 管理

#### 步骤 1：拉取镜像

1. 进入 **容器** → **镜像**
2. 点击 **拉取镜像**
3. 输入镜像地址：`192.168.210.90:6000/markdown-manager:latest`
4. 点击 **确定**，等待拉取完成

#### 步骤 2：创建容器

1. 进入 **容器** → **容器**
2. 点击 **创建容器**
3. 配置以下参数：

**基本信息：**
- **容器名称**: `markdown-manager`
- **镜像**: `192.168.210.90:6000/markdown-manager:latest`
- **重启策略**: `always`

**端口映射：**
- **容器端口**: `8000`
- **主机端口**: `8000`
- **协议**: `TCP`

**数据卷：**
- **类型**: `绑定挂载`
- **源路径**: `/opt/1panel/apps/markdown-manager/docs`
- **目标路径**: `/app/docs`
- **权限**: `读写`

添加以下数据卷：
1. `/opt/1panel/apps/markdown-manager/docs` → `/app/docs`
2. `/opt/1panel/apps/markdown-manager/users.json` → `/app/users.json`
3. `/opt/1panel/apps/markdown-manager/admin123` → `/app/admin123`

**环境变量：**
添加以下环境变量：
- `PYTHONUNBUFFERED=1`
- `PYTHONIOENCODING=utf-8`
- `TZ=Asia/Shanghai`

**健康检查：**
- **检查命令**: `curl -f http://localhost:8000/`
- **检查间隔**: `30秒`
- **超时时间**: `10秒`
- **重试次数**: `3`
- **启动等待**: `40秒`

#### 步骤 3：启动容器

1. 点击 **确认** 创建容器
2. 在容器列表中点击 **启动** 按钮
3. 等待容器状态变为 **运行中**

---

## 验证部署

### 1. 检查容器状态

在 1Panel 中：
- 进入 **容器** → **容器**
- 查看 `markdown-manager` 容器状态应为 **运行中**
- 点击容器名称查看详情，确认健康检查状态为 **健康**

### 2. 访问应用

打开浏览器访问：
```
http://您的服务器IP:8000
```

或使用域名：
```
http://您的域名:8000
```

### 3. 查看日志

在 1Panel 中：
- 进入 **容器** → **容器**
- 点击 `markdown-manager` 容器
- 点击 **日志** 标签页
- 查看应用日志，确认没有错误信息

---

## 配置说明

### 数据目录结构

**重要：** 在 1Panel 中使用 Docker Compose 时，数据目录路径通常在：
```
/opt/1panel/docker/compose/项目名称/
```

例如，如果项目名称是 `markdowncenter`，则路径为：
```bash
/opt/1panel/docker/compose/markdowncenter/
├── docs/              # Markdown 文档目录
│   ├── index.md
│   └── ...
├── users.json         # 用户配置文件
└── admin123/          # 管理员目录
```

### 初始化数据目录（必须！）

**在部署前必须先创建这些目录，否则会出现 OCI runtime create failed 错误！**

在 1Panel 文件管理中或通过 SSH 执行：

```bash
# 根据实际项目名称调整路径（例如：markdowncenter）
PROJECT_NAME="markdowncenter"  # 替换为您的实际项目名称
BASE_DIR="/opt/1panel/docker/compose/${PROJECT_NAME}"

# 创建目录
mkdir -p ${BASE_DIR}/docs
mkdir -p ${BASE_DIR}/admin123

# 创建用户配置文件（如果不存在）
touch ${BASE_DIR}/users.json

# 设置权限
chmod -R 755 ${BASE_DIR}/docs
chmod -R 755 ${BASE_DIR}/admin123
chmod 644 ${BASE_DIR}/users.json
```

**如何确定项目路径？**
1. 在 1Panel 中进入 Docker Compose 项目详情
2. 查看项目路径，通常在 `/opt/1panel/docker/compose/项目名称/`
3. 在该目录下创建 `docs`、`admin123` 目录和 `users.json` 文件

### 默认管理员账号

首次访问时，系统会自动创建默认管理员账号：
- **用户名**: `admin`
- **密码**: `admin123`

**重要**: 首次登录后请立即修改密码！

---

## 常用操作

### 停止服务

在 1Panel 中：
- 进入 **容器** → **容器**
- 找到 `markdown-manager` 容器
- 点击 **停止** 按钮

### 重启服务

在 1Panel 中：
- 进入 **容器** → **容器**
- 找到 `markdown-manager` 容器
- 点击 **重启** 按钮

### 更新镜像

1. **拉取新镜像**：
   - 进入 **容器** → **镜像**
   - 拉取最新镜像：`192.168.210.90:6000/markdown-manager:latest`

2. **停止旧容器**：
   - 停止 `markdown-manager` 容器

3. **删除旧容器**（可选）：
   - 删除旧容器（数据卷会保留）

4. **重新创建容器**：
   - 使用新镜像重新创建容器，配置与之前相同

### 备份数据

在 1Panel 中：
- 进入 **文件** 管理
- 备份以下目录：
  - `/opt/1panel/apps/markdown-manager/docs`
  - `/opt/1panel/apps/markdown-manager/users.json`
  - `/opt/1panel/apps/markdown-manager/admin123`

或使用命令行：

```bash
# 创建备份目录
mkdir -p /opt/backup/markdown-manager

# 备份数据
tar -czf /opt/backup/markdown-manager/backup-$(date +%Y%m%d-%H%M%S).tar.gz \
  /opt/1panel/apps/markdown-manager/docs \
  /opt/1panel/apps/markdown-manager/users.json \
  /opt/1panel/apps/markdown-manager/admin123
```

### 恢复数据

```bash
# 停止容器
# 解压备份文件
tar -xzf /opt/backup/markdown-manager/backup-YYYYMMDD-HHMMSS.tar.gz -C /

# 重启容器
```

---

## 故障排查

### 问题 1：OCI Runtime Create Failed（重要！）

**错误信息：**
```
Error response from daemon: failed to create task for container: 
failed to create shim task: OCI runtime create failed
```

**原因分析：**
这是最常见的部署问题，通常由以下原因引起：
1. 数据卷路径不存在
2. 目录权限问题
3. SELinux/AppArmor 安全模块限制
4. Docker 运行时配置问题

**解决方案：**

**步骤 1：创建数据目录**
```bash
# 在 1Panel 文件管理中或通过 SSH 执行
# 注意：路径根据实际项目名称调整（例如：markdowncenter）
mkdir -p /opt/1panel/docker/compose/markdowncenter/docs
mkdir -p /opt/1panel/docker/compose/markdowncenter/admin123
touch /opt/1panel/docker/compose/markdowncenter/users.json
chmod -R 755 /opt/1panel/docker/compose/markdowncenter/
```

**步骤 2：修改 Docker Compose 配置**
在 1Panel 中编辑配置，使用绝对路径并添加安全选项：

```yaml
version: '3.8'

services:
  markdown-manager:
    image: 192.168.210.90:6000/markdown-manager:latest
    container_name: markdown-manager
    ports:
      - "8000:8000"
    volumes:
      # 使用绝对路径
      - /opt/1panel/docker/compose/markdowncenter/docs:/app/docs
      - /opt/1panel/docker/compose/markdowncenter/users.json:/app/users.json
      - /opt/1panel/docker/compose/markdowncenter/admin123:/app/admin123
    environment:
      - PYTHONUNBUFFERED=1
      - PYTHONIOENCODING=utf-8
      - TZ=Asia/Shanghai
    restart: unless-stopped
    # 添加安全选项（解决 OCI runtime 错误）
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

**步骤 3：重新部署**
1. 删除失败的容器（如果存在）
2. 重新启动 Docker Compose 服务

**详细排查步骤请参考：`1Panel部署问题排查.md`**

---

### 问题 2：容器无法启动

**检查项：**
1. 查看容器日志，确认错误信息
2. 检查端口 8000 是否被占用
3. 检查数据目录权限是否正确
4. 确认镜像是否正确拉取

**解决方案：**
```bash
# 检查端口占用
netstat -tlnp | grep 8000

# 检查目录权限
ls -la /opt/1panel/docker/compose/markdowncenter/

# 查看容器日志
docker logs markdown-manager
```

### 问题 2：端口已被占用

**错误信息：**
```
Bind for 192.168.210.90:8000 failed: port is already allocated
```

**解决方案：**

**方法 1：查找并停止占用端口的容器（推荐）**
```bash
# 查找占用 8000 端口的容器
docker ps | grep 8000

# 停止占用端口的容器（替换 CONTAINER_NAME）
docker stop CONTAINER_NAME

# 然后重新启动 markdown-manager
```

**方法 2：修改端口映射**
在 1Panel 中编辑 Docker Compose 配置，将端口改为其他端口：
```yaml
ports:
  - "8001:8000"  # 改为 8001 或其他可用端口
```
然后访问：`http://服务器IP:8001`

**详细说明请参考：`修复端口占用问题.md`**

---

### 问题 3：无法访问应用

**检查项：**
1. 确认容器状态为 **运行中**
2. 检查防火墙规则，确保端口 8000 已开放
3. 检查服务器网络连接
4. 查看应用日志确认服务是否正常启动

**解决方案：**
```bash
# 检查容器状态
docker ps | grep markdown-manager

# 检查端口监听
netstat -tlnp | grep 8000

# 检查防火墙（CentOS/RHEL）
firewall-cmd --list-ports
firewall-cmd --add-port=8000/tcp --permanent
firewall-cmd --reload

# 检查防火墙（Ubuntu/Debian）
ufw status
ufw allow 8000/tcp
```

### 问题 3：健康检查失败

**检查项：**
1. 确认容器内 curl 命令可用
2. 检查应用是否正常响应 HTTP 请求
3. 查看应用日志确认是否有错误

**解决方案：**
```bash
# 进入容器检查
docker exec -it markdown-manager bash
curl -f http://localhost:8000/

# 查看健康检查日志
docker inspect markdown-manager | grep -A 10 Health
```

### 问题 4：数据丢失

**检查项：**
1. 确认数据卷映射是否正确
2. 检查宿主机目录是否存在
3. 检查文件权限

**解决方案：**
```bash
# 检查数据卷映射
docker inspect markdown-manager | grep -A 10 Mounts

# 检查目录内容
ls -la /opt/1panel/apps/markdown-manager/docs/

# 恢复备份（如果有）
```

---

## 性能优化

### 资源配置

如果服务器资源充足，可以在 1Panel 中配置资源限制：

**内存限制：**
- 建议最小：512MB
- 推荐：1GB
- 最大：2GB（根据实际使用情况）

**CPU 限制：**
- 建议最小：0.5 核
- 推荐：1 核
- 最大：2 核（根据实际使用情况）

### 日志管理

容器已配置日志轮转：
- 最大文件大小：10MB
- 保留文件数：3 个

如需调整，修改 docker-compose.yml 中的 logging 配置。

---

## 安全建议

1. **修改默认密码**：首次登录后立即修改管理员密码
2. **使用 HTTPS**：建议配置反向代理（如 Nginx）启用 HTTPS
3. **防火墙配置**：仅开放必要的端口
4. **定期备份**：定期备份数据目录和配置文件
5. **更新镜像**：定期更新到最新版本的镜像

---

## 反向代理配置（可选）

如果需要使用域名访问，可以配置 Nginx 反向代理：

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

---

## 联系支持

如遇到问题，请提供以下信息：
1. 1Panel 版本
2. Docker 版本
3. 容器日志
4. 错误截图或描述

---

**最后更新**: 2024年

