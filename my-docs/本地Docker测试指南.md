# 本地 Docker 测试指南

## 目的

在部署到远程服务器前，先在本地测试 Docker 容器，确保应用能正常运行。

## 前置要求

1. ✅ Docker Desktop 已安装并运行
2. ✅ 可以访问私有镜像仓库 `192.168.210.90:6000`
3. ✅ 本地端口 8001 可用（如果 8000 被占用，配置已使用 8001）

## 快速开始

### 步骤 1：准备本地数据目录

```bash
# 进入项目目录
cd /Users/kuangxb/Desktop/mkdocs/my-docs

# 确保数据目录存在
mkdir -p docs admin123

# 如果 users.json 不存在，创建它（必须是文件！）
if [ ! -f "users.json" ]; then
    touch users.json
    chmod 644 users.json
fi

# 验证 users.json 是文件（不是目录）
ls -lh users.json
# 应该显示：-rw-r--r--（文件）
```

### 步骤 2：拉取镜像（如果本地没有）

```bash
# 拉取镜像
docker pull 192.168.210.90:6000/markdown-manager:latest

# 验证镜像
docker images | grep markdown-manager
```

### 步骤 3：启动容器

```bash
# 使用 docker-compose 启动
docker-compose -f docker-compose-local.yml up -d

# 或者直接使用 docker run
docker run -d \
  --name markdown-manager-local \
  -p 8000:8000 \
  -v $(pwd)/docs:/app/docs \
  -v $(pwd)/users.json:/app/users.json \
  -v $(pwd)/admin123:/app/admin123 \
  -e PYTHONUNBUFFERED=1 \
  -e PYTHONIOENCODING=utf-8 \
  -e TZ=Asia/Shanghai \
  --restart unless-stopped \
  192.168.210.90:6000/markdown-manager:latest
```

### 步骤 4：验证容器运行

```bash
# 查看容器状态
docker ps | grep markdown-manager-local

# 查看容器日志
docker logs markdown-manager-local

# 检查健康状态
docker inspect markdown-manager-local | grep -A 5 Health
```

### 步骤 5：测试访问

打开浏览器访问：
```
http://localhost:8001
```

**注意**：如果端口 8000 被占用，配置已改为使用 8001 端口。

默认账号：
- 用户名：`admin`
- 密码：`admin123`

## 验证功能

### 1. 基本功能测试

- [ ] 能够访问首页
- [ ] 能够登录（admin/admin123）
- [ ] 能够浏览文档
- [ ] 能够编辑文档
- [ ] 能够上传文件

### 2. 数据持久化测试

```bash
# 在容器内创建测试文件
docker exec markdown-manager-local touch /app/docs/test.md

# 验证文件在宿主机上存在
ls -lh docs/test.md

# 删除测试文件
rm docs/test.md
```

### 3. 重启测试

```bash
# 停止容器
docker stop markdown-manager-local

# 启动容器
docker start markdown-manager-local

# 验证数据仍然存在
docker exec markdown-manager-local ls -lh /app/docs
```

## 常见问题

### Q: 端口 8000 已被占用

**解决方案：**
```bash
# 查找占用端口的进程
lsof -i :8000

# 或者修改端口映射
# 在 docker-compose-local.yml 中改为 "8001:8000"
```

### Q: 无法拉取镜像

**检查项：**
```bash
# 检查网络连接
ping 192.168.210.90

# 检查 Docker 配置
docker info | grep -i registry

# 尝试手动拉取
docker pull 192.168.210.90:6000/markdown-manager:latest
```

### Q: users.json 挂载失败

**解决方案：**
```bash
# 确保 users.json 是文件
cd /Users/kuangxb/Desktop/mkdocs/my-docs
[ -d "users.json" ] && rm -rf users.json
touch users.json
chmod 644 users.json
ls -lh users.json
```

### Q: 容器无法启动

**查看日志：**
```bash
docker logs markdown-manager-local
```

**检查配置：**
```bash
docker inspect markdown-manager-local
```

## 停止和清理

### 停止容器

```bash
# 停止容器
docker stop markdown-manager-local

# 或者使用 docker-compose
docker-compose -f docker-compose-local.yml down
```

### 删除容器

```bash
# 删除容器（数据卷会保留）
docker rm markdown-manager-local

# 或者使用 docker-compose
docker-compose -f docker-compose-local.yml down -v
```

**注意**：`-v` 参数会删除数据卷，但我们的数据在本地目录，不会被删除。

### 清理镜像（可选）

```bash
# 删除镜像
docker rmi 192.168.210.90:6000/markdown-manager:latest
```

## 本地测试通过后

确认本地测试通过后，可以部署到远程服务器：

1. ✅ 本地功能测试通过
2. ✅ 数据持久化正常
3. ✅ 容器重启后数据不丢失
4. ✅ 日志正常，无错误

然后按照 `部署指南_1Panel.md` 中的步骤部署到远程服务器。

## 本地开发建议

### 使用 docker-compose 管理

```bash
# 启动
docker-compose -f docker-compose-local.yml up -d

# 查看日志
docker-compose -f docker-compose-local.yml logs -f

# 停止
docker-compose -f docker-compose-local.yml down

# 重启
docker-compose -f docker-compose-local.yml restart
```

### 查看实时日志

```bash
# 跟踪日志
docker logs -f markdown-manager-local

# 或者使用 docker-compose
docker-compose -f docker-compose-local.yml logs -f
```

### 进入容器调试

```bash
# 进入容器
docker exec -it markdown-manager-local bash

# 在容器内执行命令
docker exec markdown-manager-local ls -lh /app
docker exec markdown-manager-local cat /app/users.json
```

---

**最后更新**: 2026-01-07

