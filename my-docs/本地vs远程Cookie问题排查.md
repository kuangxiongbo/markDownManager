# 本地 vs 远程 Cookie 问题排查

## 问题现象

- **本地 Docker**：登录正常，可以进入文件管理页面 ✅
- **远程 1Panel**：登录后无法进入，访问 `/files-manager` 时返回 302 重定向到 `/login` ❌
- **使用相同镜像**：`192.168.210.90:6000/markdown-manager:latest`
- **远程 Cookie 情况**：请求头中有很多 Cookie（`authjs.session-token`、`kodUserLanguage` 等），但**没有 `session=` Cookie**

## 问题分析

### 为什么本地 Docker 可以正常操作？

1. **环境干净**：本地 Docker 环境没有其他服务的 Cookie 干扰
2. **没有反向代理**：本地直接访问容器，没有经过 1Panel 的反向代理
3. **Cookie 设置简单**：没有其他服务的 Cookie 冲突

### 为什么远程 1Panel 不行？

1. **1Panel 的认证系统**：远程有 1Panel 的认证系统在设置 Cookie（`authjs.session-token` 等）
2. **Cookie 冲突**：可能有多个服务在设置 Cookie，导致冲突
3. **反向代理影响**：1Panel 可能使用了反向代理，可能影响 Cookie 的设置和传递
4. **Cookie 未被正确设置**：登录 API 的响应可能没有正确设置 Cookie

## 关键检查点

### 1. 检查登录 API 的响应头（最重要）

**在远程服务器上：**

1. 打开浏览器开发者工具（F12）
2. 进入 **Network** 标签页
3. **清除所有 Cookie 和缓存**
4. 执行登录操作
5. 查看 `/api/login` 请求的 **Response Headers**
6. **关键检查**：是否包含 `Set-Cookie: session=...; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly`

**如果 Response Headers 中没有 `Set-Cookie`，说明服务器没有正确设置 Cookie。**

**对比本地和远程：**
- 本地：检查 `/api/login` 的 Response Headers，应该有 `Set-Cookie: session=...`
- 远程：检查 `/api/login` 的 Response Headers，是否也有 `Set-Cookie: session=...`

### 2. 检查浏览器 Cookie 存储

**在远程服务器上：**

1. 打开浏览器开发者工具（F12）
2. 进入 **Application** → **Cookies** → `http://192.168.210.90:8002`
3. **关键检查**：登录后是否有 `session` Cookie

**对比本地和远程：**
- 本地：登录后应该有 `session` Cookie
- 远程：登录后是否也有 `session` Cookie

### 3. 检查服务器日志

**在远程服务器上执行：**

```bash
docker logs markdown-manager | tail -100
```

**关键检查：**
- 是否有 `[DEBUG] 登录成功，设置 Session: ...` 日志
- 是否有 `[DEBUG] Set-Cookie 头: ...` 日志
- 访问 `/files-manager` 时是否有 `[DEBUG] 未找到 session Cookie` 日志

**对比本地和远程：**
- 本地：查看日志，应该有登录成功的日志
- 远程：查看日志，是否也有登录成功的日志

### 4. 检查 Cookie 的域名和路径

**Cookie 设置：**
```python
cookie_value = f'session={session_id}; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly'
```

**注意：**
- 没有设置 `Domain`，让浏览器自动使用当前域名/IP
- `Path=/` 表示 Cookie 对所有路径有效
- `SameSite=Lax` 表示同站请求会发送 Cookie
- `HttpOnly` 表示 Cookie 只能通过 HTTP 请求访问，不能通过 JavaScript 访问

**可能的问题：**
- 如果使用 IP 地址访问，Cookie 的域名应该是 IP 地址
- 如果使用域名访问，Cookie 的域名应该是域名
- 如果 1Panel 使用了反向代理，可能需要设置 `Domain` 属性

## 排查步骤

### 步骤 1：检查登录 API 响应（最重要）

**在远程服务器上：**

1. 打开浏览器开发者工具（F12）
2. 进入 **Network** 标签页
3. **清除所有 Cookie 和缓存**
4. 执行登录操作
5. 查看 `/api/login` 请求：
   - **Status**: 应该是 `200`
   - **Response Headers**: **必须包含 `Set-Cookie: session=...; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly`**
   - **Response Body**: `{"success": true, "message": "登录成功", ...}`

**如果 Response Headers 中没有 `Set-Cookie`，说明服务器没有正确设置 Cookie。**

**可能的原因：**
- 服务器代码没有执行到设置 Cookie 的代码
- 响应头被其他服务（如反向代理）过滤掉了
- Cookie 设置代码有错误

### 步骤 2：对比本地和远程的登录响应

**本地 Docker：**
1. 访问 `http://localhost:8002/login`（或你的本地端口）
2. 打开浏览器开发者工具（F12）
3. 进入 **Network** 标签页
4. 执行登录操作
5. 查看 `/api/login` 的 **Response Headers**
6. 截图保存

**远程 1Panel：**
1. 访问 `http://192.168.210.90:8002/login`
2. 打开浏览器开发者工具（F12）
3. 进入 **Network** 标签页
4. 执行登录操作
5. 查看 `/api/login` 的 **Response Headers**
6. 截图保存

**对比：**
- 本地和远程的 Response Headers 是否一致？
- 是否都有 `Set-Cookie: session=...`？

### 步骤 3：检查服务器日志

**本地 Docker：**
```bash
docker logs <本地容器名> | tail -100
```

**远程 1Panel：**
```bash
docker logs markdown-manager | tail -100
```

**对比：**
- 本地和远程的日志是否一致？
- 是否都有 `[DEBUG] 登录成功，设置 Session: ...` 日志？

### 步骤 4：检查 Cookie 存储

**本地 Docker：**
1. 登录后，打开浏览器开发者工具（F12）
2. 进入 **Application** → **Cookies** → `http://localhost:8002`
3. 查看是否有 `session` Cookie

**远程 1Panel：**
1. 登录后，打开浏览器开发者工具（F12）
2. 进入 **Application** → **Cookies** → `http://192.168.210.90:8002`
3. 查看是否有 `session` Cookie

**对比：**
- 本地和远程是否都有 `session` Cookie？
- Cookie 的属性是否一致？

## 可能的原因和解决方案

### 原因 1：登录 API 响应中没有 Set-Cookie

**检查方法：**
- 查看 `/api/login` 的 Response Headers
- 查看服务器日志

**解决方案：**
- 如果服务器日志显示登录成功但没有设置 Cookie，检查代码
- 如果服务器日志没有显示登录成功，检查登录逻辑

### 原因 2：Cookie 被浏览器过滤掉了

**检查方法：**
- 查看浏览器控制台是否有 Cookie 相关的警告
- 检查浏览器的 Cookie 设置

**解决方案：**
- 检查 `SameSite` 属性是否合适
- 检查是否需要设置 `Secure` 属性（如果使用 HTTPS）
- 检查 Cookie 的域名和路径是否正确

### 原因 3：Cookie 被反向代理过滤掉了

**检查方法：**
- 检查 1Panel 的反向代理配置
- 检查是否有其他中间件在过滤响应头

**解决方案：**
- 配置反向代理，允许 `Set-Cookie` 头通过
- 或者直接访问容器端口，绕过反向代理

### 原因 4：Cookie 被其他服务覆盖了

**检查方法：**
- 查看浏览器 Cookie 列表
- 检查是否有多个服务在设置 Cookie

**解决方案：**
- 使用不同的 Cookie 名称（如 `markdown_session`）
- 或者使用不同的路径（如 `Path=/files-manager`）

## 临时解决方案

如果问题仍然存在，可以尝试：

### 方案 1：使用不同的 Cookie 名称

修改代码，使用不同的 Cookie 名称，避免与其他服务冲突：

```python
cookie_value = f'markdown_session={session_id}; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly'
```

### 方案 2：直接访问容器端口

如果 1Panel 使用了反向代理，尝试直接访问容器端口：

```bash
# 查看容器端口映射
docker ps | grep markdown-manager

# 直接访问容器端口（如果暴露了）
http://192.168.210.90:<容器端口>
```

### 方案 3：检查 1Panel 的反向代理配置

如果 1Panel 使用了反向代理，检查配置，确保：
- `Set-Cookie` 头没有被过滤
- Cookie 的域名和路径设置正确

## 验证修复

修复后，按以下步骤验证：

1. **清除浏览器 Cookie 和缓存**
2. **访问登录页面**：`http://192.168.210.90:8002/login`
3. **执行登录操作**
4. **检查登录 API 响应**：Response Headers 中应该有 `Set-Cookie: session=...`
5. **检查浏览器 Cookie**：应该有 `session` Cookie
6. **检查服务器日志**：应该有登录成功的日志
7. **访问文件管理页面**：应该能成功进入

---

**最后更新**: 2026-01-08
