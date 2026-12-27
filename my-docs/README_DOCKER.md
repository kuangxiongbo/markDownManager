# Docker 镜像构建和部署指南

## 前置要求

1. 确保 Docker 已安装并运行
2. 确保可以访问私有仓库 `192.168.210.90:6000`
3. 如果无法访问 Docker Hub，需要配置镜像加速器或使用私有仓库中的基础镜像

## 快速开始

### 方法一：使用脚本（推荐）

```bash
cd my-docs
./build-and-push.sh
```

或者指定标签：

```bash
./build-and-push.sh v1.0.0
```

### 方法二：手动执行

```bash
# 1. 构建镜像
docker build -t markdown-manager:latest .

# 2. 标记镜像
docker tag markdown-manager:latest 192.168.210.90:6000/markdown-manager:latest

# 3. 推送镜像
docker push 192.168.210.90:6000/markdown-manager:latest
```

## 网络问题解决

如果遇到无法拉取基础镜像的问题，可以：

### 方案1：配置 Docker 镜像加速器

编辑 `/etc/docker/daemon.json`（Linux）或 Docker Desktop 设置（Mac/Windows）：

```json
{
  "registry-mirrors": [
    "https://docker.mirrors.ustc.edu.cn",
    "https://hub-mirror.c.163.com"
  ]
}
```

然后重启 Docker。

### 方案2：使用私有仓库中的基础镜像

如果私有仓库中已有 Python 基础镜像，修改 Dockerfile：

```dockerfile
FROM 192.168.210.90:6000/python:3.11-slim
```

### 方案3：离线构建

1. 在有网络的环境下载基础镜像：
   ```bash
   docker pull python:3.11-slim
   docker save python:3.11-slim -o python-3.11-slim.tar
   ```

2. 在目标机器加载镜像：
   ```bash
   docker load -i python-3.11-slim.tar
   ```

## 运行容器

```bash
# 基本运行
docker run -d -p 8000:8000 --name markdown-manager \
  192.168.210.90:6000/markdown-manager:latest

# 挂载数据卷（持久化数据）
docker run -d -p 8000:8000 --name markdown-manager \
  -v $(pwd)/docs:/app/docs \
  -v $(pwd)/users.json:/app/users.json \
  -v $(pwd)/admin123:/app/admin123 \
  192.168.210.90:6000/markdown-manager:latest

# 使用 docker-compose（推荐）
```

## Docker Compose 部署

项目已包含 `docker-compose.yml`，直接运行：

```bash
cd my-docs
docker-compose up -d
```

查看日志：

```bash
docker-compose logs -f
```

停止服务：

```bash
docker-compose down
```

## 镜像特性

- **基础镜像**: Python 3.11-slim
- **时区设置**: Asia/Shanghai
- **健康检查**: 自动检测服务状态
- **日志管理**: 自动轮转，最大10MB，保留3个文件
- **数据持久化**: 支持挂载 docs、users.json、admin123 目录

## 验证

访问 http://localhost:8000 查看应用是否正常运行。

检查容器健康状态：

```bash
docker ps
# 查看 HEALTHY 状态

docker inspect markdown-manager | grep -A 10 Health
```

