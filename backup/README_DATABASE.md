# 数据库配置说明

## 配置步骤

1. **创建 `.env` 文件**（如果还没有）：
```bash
cp .env.example .env
```

2. **编辑 `.env` 文件**，设置数据库连接信息：
```bash
DB_HOST=192.168.210.90
DB_PORT=5433
DB_NAME=markdownFileManage
DB_USER=markdownFileManage
DB_PASSWORD=你的密码
```

3. **或者直接设置系统环境变量**：
```bash
export DB_HOST=192.168.210.90
export DB_PORT=5433
export DB_NAME=markdownFileManage
export DB_USER=markdownFileManage
export DB_PASSWORD=你的密码
```

## 安装依赖

确保已安装 PostgreSQL 客户端库：
```bash
pip install psycopg2-binary
```

## 默认账号

如果数据库中没有用户，系统会自动创建默认管理员账号：
- 用户名: `admin`
- 密码: `admin123`

**重要**：首次使用后请立即修改默认密码！

## 故障排查

如果遇到数据库连接问题：

1. **检查数据库服务是否运行**
2. **检查网络连接**（如果数据库在远程服务器）
3. **检查 `.env` 文件配置是否正确**
4. **查看服务器启动日志**，会显示数据库连接状态

如果数据库连接失败，系统会自动回退到 JSON 文件存储（`users.json`）。
