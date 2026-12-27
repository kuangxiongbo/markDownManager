# 远程登录 Cookie 问题 - 关键检查步骤

## 问题确认

通过对比本地和远程的网络请求：

### 本地（正常）✅
- **URL**: `localhost:8002/files-manager`
- **Status Code**: `200 OK`
- **Cookie**: `locale=zh-Hans; session=2OBcbLUgimU97e0GZquxQlvQsVVBSEc` ✅
- **结果**: 页面正常显示

### 远程（异常）❌
- **URL**: `192.168.210.90:8002/files-manager`
- **Status Code**: `302 Found`（重定向到 `/login`）
- **Cookie**: `kodUserLanguage=zh-CN; authjs.csrf-token=...; authjs.callback-url=...; authjs.session-token=...`（**没有 `session=` Cookie**）❌
- **结果**: 被重定向到登录页

## 关键问题

**远程登录时，`session` Cookie 没有被正确设置或保存。**

## 必须检查的步骤

### 🔴 步骤 1：检查登录 API 的响应头（最关键）

**在远程服务器上执行：**

1. 打开浏览器开发者工具（F12）
2. 进入 **Network** 标签页
3. **清除所有 Cookie 和缓存**（重要！）
4. 访问 `http://192.168.210.90:8002/login`
5. 输入用户名和密码，点击登录
6. 在 Network 标签页中找到 `/api/login` 请求
7. 点击 `/api/login` 请求
8. 查看 **Response Headers** 部分

**关键检查：**
- ✅ **应该有**：`Set-Cookie: session=...; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly`
- ❌ **如果没有**：说明服务器没有正确设置 Cookie

**截图保存 Response Headers，特别是 `Set-Cookie` 部分。**

### 🟡 步骤 2：检查服务器日志

**在远程服务器上执行：**

```bash
docker logs markdown-manager | tail -100
```

**关键检查：**
- ✅ **应该有**：`[DEBUG] 登录成功，设置 Session: ...`
- ✅ **应该有**：`[DEBUG] Set-Cookie 头: ...`
- ❌ **如果没有**：说明登录逻辑可能有问题

**对比本地和远程的日志：**
- 本地：查看日志，应该有登录成功的日志
- 远程：查看日志，是否也有登录成功的日志

### 🟢 步骤 3：检查浏览器 Cookie 存储

**在远程服务器上执行：**

1. 打开浏览器开发者工具（F12）
2. 进入 **Application** → **Cookies** → `http://192.168.210.90:8002`
3. **清除所有 Cookie**（重要！）
4. 执行登录操作
5. 登录后，立即检查 Cookie 列表

**关键检查：**
- ✅ **应该有**：`session` Cookie
- ❌ **如果没有**：说明 Cookie 没有被正确保存

**对比本地和远程：**
- 本地：登录后应该有 `session` Cookie
- 远程：登录后是否也有 `session` Cookie

## 可能的原因和解决方案

### 原因 1：登录 API 响应中没有 Set-Cookie

**检查方法：**
- 查看 `/api/login` 的 Response Headers
- 查看服务器日志

**如果 Response Headers 中没有 `Set-Cookie`：**
- 检查服务器日志，看是否有 `[DEBUG] 登录成功，设置 Session: ...` 日志
- 如果没有日志，说明登录逻辑可能有问题
- 如果有日志但没有 `Set-Cookie`，说明响应头设置有问题

**解决方案：**
- 检查代码中的 `send_header('Set-Cookie', ...)` 是否正确执行
- 检查是否有其他代码覆盖了响应头

### 原因 2：Cookie 被浏览器过滤掉了

**检查方法：**
- 查看浏览器控制台（Console）是否有 Cookie 相关的警告
- 检查浏览器的 Cookie 设置

**可能的原因：**
- `SameSite` 属性问题
- `Secure` 属性问题（如果使用 HTTPS）
- Cookie 的域名或路径不匹配
- 浏览器的 Cookie 策略

**解决方案：**
- 检查 `SameSite` 属性是否合适（当前是 `Lax`）
- 如果使用 HTTPS，可能需要添加 `Secure` 属性
- 检查 Cookie 的域名和路径设置

### 原因 3：Cookie 被反向代理过滤掉了

**检查方法：**
- 检查 1Panel 的反向代理配置
- 检查是否有其他中间件在过滤响应头

**可能的原因：**
- 1Panel 的反向代理配置过滤了 `Set-Cookie` 头
- 其他中间件（如 Nginx）过滤了响应头

**解决方案：**
- 配置反向代理，允许 `Set-Cookie` 头通过
- 或者直接访问容器端口，绕过反向代理

### 原因 4：Cookie 被其他服务覆盖了

**检查方法：**
- 查看浏览器 Cookie 列表
- 检查是否有多个服务在设置 Cookie

**可能的原因：**
- 1Panel 的认证系统在设置 Cookie（`authjs.session-token` 等）
- Cookie 名称冲突
- Cookie 路径冲突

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

同时需要修改 `check_auth` 函数，查找 `markdown_session` 而不是 `session`。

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

## 下一步操作

**请先执行步骤 1（检查登录 API 的响应头），这是最关键的一步。**

1. 在远程服务器上打开浏览器开发者工具
2. 清除所有 Cookie 和缓存
3. 执行登录操作
4. 查看 `/api/login` 请求的 **Response Headers**
5. **截图保存 Response Headers**，特别是 `Set-Cookie` 部分
6. 将截图和日志信息反馈，以便进一步分析

---

**最后更新**: 2026-01-09
