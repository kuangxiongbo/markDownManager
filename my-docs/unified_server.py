#!/usr/bin/env python3
"""
MarkDown 文档管理平台
提供完整的文件管理功能，包括：
- 多用户账号管理（管理员和个人账号）
- 密码管理（创建、修改、删除账号）
- 文件夹创建和管理
- Markdown 文件上传、编辑、删除
- 网页预览和Markdown格式编辑
- 文档内容搜索
- PostgreSQL数据库支持
"""
import os
import json
import time
import hashlib
import base64
import re
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime, timedelta
import mimetypes

# PostgreSQL数据库连接
try:
    import psycopg2
    from psycopg2 import pool
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False
    print("警告: psycopg2未安装，将使用文件存储。请运行: pip install psycopg2-binary")

# 数据库配置
DB_CONFIG = {
    'host': '192.168.210.90',
    'port': 5433,
    'database': 'markdownFileManage',  # 数据库名称
    'user': 'markdownFileManage',
    'password': 'J5BexeaMnMB8iAH8'
}

# 数据库连接池
db_pool = None

class UnifiedHandler(BaseHTTPRequestHandler):
    """统一处理器：同时提供文档服务和编辑功能"""
    
    # 类变量：所有实例共享
    sessions = {}
    users_file = 'users.json'
    users = {}
    use_database = False
    
    def __init__(self, *args, docs_dir=None, **kwargs):
        self.docs_dir = docs_dir or os.path.join(os.path.dirname(__file__), 'docs')
        
        # 初始化数据库连接
        self.init_database()
        
        # 加载用户数据
        self.load_users()
        
        # 启动回收站清理任务
        self.start_trash_cleanup_task()
        
        super().__init__(*args, **kwargs)
    
    def init_database(self):
        """初始化数据库连接和表结构"""
        global db_pool
        
        if not PSYCOPG2_AVAILABLE:
            UnifiedHandler.use_database = False
            return
        
        try:
            # 创建连接池
            try:
                db_pool = psycopg2.pool.SimpleConnectionPool(
                    1, 10,
                    host=DB_CONFIG['host'],
                    port=DB_CONFIG['port'],
                    database=DB_CONFIG['database'],
                    user=DB_CONFIG['user'],
                    password=DB_CONFIG['password']
                )
            except Exception as e:
                # 如果指定的数据库不存在，尝试使用postgres数据库
                print(f"连接数据库 {DB_CONFIG['database']} 失败: {e}")
                print("尝试使用postgres数据库...")
                try:
                    db_pool = psycopg2.pool.SimpleConnectionPool(
                        1, 10,
                        host=DB_CONFIG['host'],
                        port=DB_CONFIG['port'],
                        database='postgres',
                        user=DB_CONFIG['user'],
                        password=DB_CONFIG['password']
                    )
                    print("已连接到postgres数据库")
                except Exception as e2:
                    print(f"连接postgres数据库也失败: {e2}")
                    db_pool = None
            
            if db_pool:
                UnifiedHandler.use_database = True
                # 创建表结构
                self.create_tables()
                print("数据库连接成功，表结构已创建")
            else:
                UnifiedHandler.use_database = False
                print("数据库连接池创建失败，将使用文件存储")
        except Exception as e:
            UnifiedHandler.use_database = False
            print(f"数据库初始化失败: {e}，将使用文件存储")
    
    def get_db_connection(self):
        """获取数据库连接"""
        global db_pool
        if db_pool and UnifiedHandler.use_database:
            return db_pool.getconn()
        return None
    
    def return_db_connection(self, conn):
        """归还数据库连接到连接池"""
        global db_pool
        if db_pool and conn:
            db_pool.putconn(conn)
    
    def create_tables(self):
        """创建数据库表结构"""
        conn = self.get_db_connection()
        if not conn:
            return
        
        try:
            cursor = conn.cursor()
            # 创建用户表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS users (
                    username VARCHAR(50) PRIMARY KEY,
                    password_hash VARCHAR(255) NOT NULL,
                    role VARCHAR(20) NOT NULL DEFAULT 'user',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            # 创建索引
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_users_role ON users(role)
            ''')
            
            # 创建API密钥表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS api_keys (
                    id SERIAL PRIMARY KEY,
                    username VARCHAR(50) NOT NULL,
                    access_key VARCHAR(100) UNIQUE NOT NULL,
                    name VARCHAR(100),
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_used_at TIMESTAMP,
                    FOREIGN KEY (username) REFERENCES users(username) ON DELETE CASCADE
                )
            ''')
            
            # 创建索引
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_api_keys_username ON api_keys(username)
            ''')
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_api_keys_access_key ON api_keys(access_key)
            ''')
            
            # 创建分享链接表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS share_links (
                    id SERIAL PRIMARY KEY,
                    share_token VARCHAR(64) UNIQUE NOT NULL,
                    file_path VARCHAR(500) NOT NULL,
                    username VARCHAR(50) NOT NULL,
                    permission VARCHAR(20) NOT NULL DEFAULT 'view',
                    expires_at TIMESTAMP NOT NULL,
                    is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (username) REFERENCES users(username) ON DELETE CASCADE
                )
            ''')
            
            # 添加 is_enabled 字段（如果表已存在但字段不存在）
            try:
                cursor.execute('ALTER TABLE share_links ADD COLUMN IF NOT EXISTS is_enabled BOOLEAN NOT NULL DEFAULT TRUE')
            except:
                pass
            
            # 创建索引
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_share_links_token ON share_links(share_token)
            ''')
            cursor.execute('''
                CREATE INDEX IF NOT EXISTS idx_share_links_expires ON share_links(expires_at)
            ''')
            
            conn.commit()
            
            # 检查是否有默认管理员账号
            cursor.execute('SELECT COUNT(*) FROM users WHERE username = %s', ('admin',))
            if cursor.fetchone()[0] == 0:
                # 创建默认管理员账号
                admin_password_hash = self.hash_password('admin123')
                cursor.execute('''
                    INSERT INTO users (username, password_hash, role, created_at)
                    VALUES (%s, %s, %s, %s)
                ''', ('admin', admin_password_hash, 'admin', datetime.now()))
                conn.commit()
            
            cursor.close()
        except Exception as e:
            conn.rollback()
            print(f"创建表结构失败: {e}")
        finally:
            self.return_db_connection(conn)
    
    def load_users(self):
        """加载用户数据"""
        if UnifiedHandler.use_database:
            # 从数据库加载用户
            conn = self.get_db_connection()
            if conn:
                try:
                    cursor = conn.cursor()
                    cursor.execute('SELECT username, password_hash, role, created_at, updated_at FROM users')
                    rows = cursor.fetchall()
                    UnifiedHandler.users = {}
                    for row in rows:
                        UnifiedHandler.users[row[0]] = {
                            'password_hash': row[1],
                            'role': row[2],
                            'created_at': row[3].isoformat() if row[3] else '',
                            'updated_at': row[4].isoformat() if row[4] else ''
                        }
                    cursor.close()
                except Exception as e:
                    print(f"从数据库加载用户失败: {e}")
                    UnifiedHandler.users = {}
                finally:
                    self.return_db_connection(conn)
            else:
                UnifiedHandler.users = {}
        else:
            # 从文件加载用户
            users_file_path = os.path.join(os.path.dirname(__file__), self.users_file)
            if os.path.exists(users_file_path):
                try:
                    with open(users_file_path, 'r', encoding='utf-8') as f:
                        UnifiedHandler.users = json.load(f)
                except:
                    UnifiedHandler.users = {}
            else:
                # 创建默认管理员账号
                UnifiedHandler.users = {
                    'admin': {
                        'password_hash': self.hash_password('admin123'),
                        'role': 'admin',
                        'created_at': datetime.now().isoformat()
                    }
                }
                self.save_users()
    
    def save_users(self):
        """保存用户数据（仅文件模式使用）"""
        if UnifiedHandler.use_database:
            return  # 数据库模式不需要此方法
        
        users_file_path = os.path.join(os.path.dirname(__file__), self.users_file)
        try:
            with open(users_file_path, 'w', encoding='utf-8') as f:
                json.dump(UnifiedHandler.users, f, indent=2, ensure_ascii=False)
        except Exception as e:
            self.log_message(f"Error saving users: {e}")
    
    def hash_password(self, password):
        """密码哈希"""
        return hashlib.sha256(password.encode()).hexdigest()
    
    def check_auth(self):
        """检查用户是否已登录（通过Session Cookie）"""
        cookie_header = self.headers.get('Cookie', '')
        session_id = None
        
        # 改进 Cookie 解析逻辑，处理各种格式
        if cookie_header:
            # 先尝试直接查找 session=
            if 'session=' in cookie_header:
                # 处理可能的分号分隔
                for cookie in cookie_header.split(';'):
                    cookie = cookie.strip()
                    if cookie.startswith('session='):
                        session_id = cookie.split('session=', 1)[1].strip()
                        # 如果后面还有其他内容（如路径），只取第一部分
                        if ';' in session_id:
                            session_id = session_id.split(';')[0].strip()
                        break
        
        # 调试日志（仅在调试模式下输出）
        if not session_id:
            # 记录 Cookie 头信息用于调试（不包含敏感信息）
            cookie_debug = cookie_header[:200] if cookie_header else 'None'
            print(f"[DEBUG] 未找到 session Cookie. Cookie header 长度: {len(cookie_header)}")
            print(f"[DEBUG] Cookie header 内容: {cookie_debug}")
            print(f"[DEBUG] 当前 Sessions 数量: {len(UnifiedHandler.sessions)}")
            if UnifiedHandler.sessions:
                print(f"[DEBUG] 现有 Sessions: {list(UnifiedHandler.sessions.keys())[:3]}...")
        
        if session_id and session_id in UnifiedHandler.sessions:
            session = UnifiedHandler.sessions[session_id]
            now = datetime.now()
            expires = session['expires']
            if now < expires:
                return session
            else:
                print(f"[DEBUG] Session 已过期: {session_id[:8]}...")
                # 清理过期 Session
                del UnifiedHandler.sessions[session_id]
        elif session_id:
            print(f"[DEBUG] Session 不存在: {session_id[:8]}... 当前 Sessions 数量: {len(UnifiedHandler.sessions)}")
        
        return None
    
    def check_auth_or_api_key(self):
        """
        统一的认证检查函数：同时支持Session Cookie（用户名密码）和API-Key认证
        返回：(session, username) 元组，如果认证成功；否则返回 (None, None)
        - session: Session对象（如果通过Session认证）
        - username: 用户名（如果通过Session或API-Key认证）
        """
        # 优先检查Session Cookie（系统内使用）
        session = self.check_auth()
        if session:
            username = session.get('username', '')
            return (session, username)
        
        # 如果没有Session，尝试API-Key认证（第三方使用）
        api_key = self.headers.get('X-API-Key', '') or self.headers.get('Authorization', '').replace('Bearer ', '').replace('Token ', '')
        
        # 如果请求头没有，尝试从URL参数获取
        if not api_key:
            parsed_path = urlparse(self.path)
            query = parse_qs(parsed_path.query)
            api_key = query.get('api_key', [None])[0] or query.get('token', [None])[0]
        
        if api_key:
            username = self.verify_api_key(api_key)
            if username:
                return (None, username)  # 返回None作为session，但返回username
        
        return (None, None)
    
    def set_session(self, username, role):
        """设置会话"""
        session_id = base64.b64encode(os.urandom(32)).decode()[:32]
        expires = datetime.now() + timedelta(hours=24)
        UnifiedHandler.sessions[session_id] = {
            'username': username,
            'role': role,
            'expires': expires
        }
        return session_id
    
    def is_admin(self, session):
        """检查是否是管理员"""
        return session and session.get('role') == 'admin'
    
    def get_user_base_dir(self, session, username=None):
        """
        根据用户角色返回用户可访问的基础目录
        - admin: 返回整个docs_dir
        - 其他用户: 返回docs_dir/username/
        - API-Key认证: 返回docs_dir/username/
        """
        if session:
            # Session认证
            if self.is_admin(session):
                # admin可以访问整个目录
                return self.docs_dir
            else:
                # 其他用户只能访问自己的目录
                session_username = session.get('username', '')
                if session_username:
                    return os.path.join(self.docs_dir, session_username)
        elif username:
            # API-Key认证，使用各自的目录
            return os.path.join(self.docs_dir, username)
        
        # 默认返回docs_dir（向后兼容）
        return self.docs_dir
    
    def validate_path_access(self, file_path, session, username=None):
        """
        验证用户是否有权限访问指定路径
        返回：(is_valid, base_dir, full_path)
        """
        base_dir = self.get_user_base_dir(session, username)
        base_dir_abs = os.path.abspath(base_dir)
        
        # 特殊处理：回收站目录
        if file_path == '.trash' or file_path.startswith('.trash/'):
            # 回收站目录在 docs_dir/.trash/username/
            if session:
                session_username = session.get('username', '')
            elif username:
                session_username = username
            else:
                return (False, base_dir, None)
            
            trash_dir = os.path.join(self.docs_dir, '.trash', session_username)
            if file_path == '.trash':
                full_path = trash_dir
            else:
                # 移除 .trash/ 前缀，构建完整路径
                rel_path = file_path.replace('.trash/', '')
                full_path = os.path.join(trash_dir, rel_path)
            
            full_path_abs = os.path.abspath(full_path)
            trash_dir_abs = os.path.abspath(trash_dir)
            
            # 确保路径在回收站目录内
            if full_path_abs.startswith(trash_dir_abs):
                return (True, trash_dir, full_path)
            else:
                return (False, trash_dir, full_path)
        
        # 构建完整路径
        if file_path:
            full_path = os.path.join(base_dir, file_path)
        else:
            full_path = base_dir
        
        full_path_abs = os.path.abspath(full_path)
        
        # 检查路径是否在允许的目录内
        if not full_path_abs.startswith(base_dir_abs):
            return (False, base_dir, full_path)
        
        return (True, base_dir, full_path)
    
    def do_GET(self):
        """处理 GET 请求"""
        parsed_path = urlparse(self.path)
        path = unquote(parsed_path.path)
        
        # 分享链接访问页面（需要在路径处理之前检查）
        if path.startswith('/share/'):
            share_token = path.replace('/share/', '').rstrip('/')
            if share_token:
                self.send_share_page(share_token)
                return
        
        # 标准化路径（移除末尾斜杠）
        path = path.rstrip('/')
        
        # 登录页面和 API 不需要认证
        if path == '/login' or path == '/login.html':
            self.send_login_page()
            return
        
        if path == '/api/login':
            self.handle_login(parsed_path)
            return
        
        if path == '/api/logout':
            self.handle_logout()
            return
        
        # 检查认证（文件管理功能需要登录，但API指南页面不需要）
        session = None
        if path == '/files-manager' or path == '/files-manager.html':
            print(f"[DEBUG] 访问 /files-manager，检查认证...")
            session = self.check_auth()
            if not session:
                print(f"[DEBUG] 认证失败，重定向到登录页面")
                self.redirect_to_login()
                return
            else:
                print(f"[DEBUG] 认证成功，用户: {session.get('username', 'unknown')}")
        
        # API 路由（优先处理）
        if path.startswith('/api/'):
            # API-Key认证的接口（不需要Session，但支持Session）
            if path == '/api/push' or path == '/api/list' or path == '/api/file':
                # 这些接口在do_POST中处理，GET请求也支持
                if self.command == 'GET':
                    if path == '/api/list':
                        # 支持Session和API-Key两种认证方式，需要检查Session
                        if session is None:
                            session = self.check_auth()
                        self.handle_list_files(session)
                    elif path == '/api/file':
                        # 支持Session和API-Key两种认证方式，需要检查Session
                        if session is None:
                            session = self.check_auth()
                        self.handle_get_file(session)
                    else:
                        self.send_error(405, "Method not allowed")
                else:
                    self.handle_api(path, parsed_path, session)
            elif path == '/api/api-keys':
                # API-Key管理接口（需要Session认证，用于Web界面）
                session = self.check_auth()
                if session:
                    self.handle_list_api_keys(session)
                else:
                    self.send_error(401, "Unauthorized")
            elif path == '/api/share-status':
                # 获取文件分享状态接口（需要Session认证）
                session = self.check_auth()
                if session:
                    self.handle_get_share_status()
                else:
                    self.send_error(401, "Unauthorized")
            elif path == '/api/list-trash':
                # 获取回收站文件列表接口（需要Session认证）
                session = self.check_auth()
                if session:
                    self.handle_list_trash(session)
                else:
                    self.send_error(401, "Unauthorized")
            else:
                # 其他API需要Session认证（用于Web界面）
                self.handle_api(path, parsed_path, session)
        # 文件管理页面
        elif path == '/files-manager' or path == '/files-manager.html':
            self.send_files_manager_page(session)
        # 账号管理页面（仅admin超级管理员）
        elif path == '/user-management' or path == '/user-management.html':
            # 需要先检查Session
            if session is None:
                session = self.check_auth()
            if not session:
                self.redirect_to_login()
                return
            # 只有admin超级管理员可以访问
            if session.get('username') == 'admin' and session.get('role') == 'admin':
                self.send_user_management_page()
            else:
                self.send_error(403, "Access denied: Only admin super administrator can access this page")
        # 回收站管理页面
        elif path == '/trash-manager' or path == '/trash-manager.html':
            # 需要先检查Session
            if session is None:
                session = self.check_auth()
            if not session:
                self.redirect_to_login()
                return
            self.send_trash_manager_page(session)
        # AI接入指南页面（不需要Session认证）
        elif path == '/api-guide' or path == '/api-guide.html':
            # 尝试获取Session（如果有），但不强制要求
            session = self.check_auth()
            self.send_api_guide_page(session)
        # 静态文件处理（优先于其他路由）
        elif path.startswith('/static/'):
            self.send_static_file(path)
            return
        # Favicon 处理
        elif path == '/favicon.ico':
            self.send_favicon()
            return
        # 根路径：检查登录状态，已登录显示欢迎页，未登录显示登录页
        elif path == '/' or path == '':
            session = self.check_auth()
            if session:
                # 已登录，显示欢迎页
                self.send_welcome_page(session)
            else:
                # 未登录，显示登录页
                self.send_login_page()
        else:
            self.send_error(404, "Not found")
    
    def do_POST(self):
        """处理 POST 请求"""
        parsed_path = urlparse(self.path)
        path = unquote(parsed_path.path)
        
        # 登录 API 不需要认证
        if path == '/api/login':
            self.handle_login(parsed_path)
            return
        
        # API路由处理
        if path == '/api/push':
            # 文件推送接口（支持Session Cookie和API-Key认证）
            self.handle_push()
        elif path == '/api/list':
            # 获取目录文件列表（支持Session和API-Key认证）
            session, _ = self.check_auth_or_api_key()
            self.handle_list_files(session)
        elif path == '/api/file':
            # 获取文件内容（支持Session和API-Key认证）
            session, _ = self.check_auth_or_api_key()
            self.handle_get_file(session)
        elif path == '/api/api-keys':
            # API-Key管理接口（需要Session认证，用于Web界面）
            session = self.check_auth()
            if session:
                if self.command == 'GET':
                    self.handle_list_api_keys(session)
                elif self.command == 'POST':
                    self.handle_create_api_key(session)
            else:
                self.send_error(401, "Unauthorized")
        elif path == '/api/delete-api-key':
            # API-Key删除接口（需要Session认证，用于Web界面）
            session = self.check_auth()
            if session:
                self.handle_delete_api_key(session)
            else:
                self.send_error(401, "Unauthorized")
        elif path == '/api/upload':
            # 文件上传接口（支持Session Cookie和API-Key认证）
            self.handle_upload()
        elif path == '/api/save':
            # 文件保存接口（支持Session Cookie和API-Key认证）
            self.handle_save()
        elif path == '/api/delete':
            # 文件/文件夹删除接口（支持Session Cookie和API-Key认证）
            self.handle_delete()
        elif path == '/api/rename':
            # 文件/文件夹重命名接口（支持Session Cookie和API-Key认证）
            self.handle_rename()
        elif path == '/api/move':
            # 文件/文件夹移动接口（支持Session Cookie和API-Key认证）
            self.handle_move()
        elif path == '/api/create-folder':
            # 创建文件夹接口（支持Session Cookie和API-Key认证）
            self.handle_create_folder()
        elif path == '/api/search':
            # 搜索接口（支持Session Cookie和API-Key认证）
            self.handle_search()
        elif path == '/api/share':
            # 生成分享链接接口（需要Session认证）
            session = self.check_auth()
            if session:
                self.handle_create_share()
            else:
                self.send_error(401, "Unauthorized")
        elif path.startswith('/api/share/'):
            # 分享文件相关接口
            path_parts = path.replace('/api/share/', '').split('/')
            share_token = path_parts[0]
            if len(path_parts) > 1 and path_parts[1] == 'save':
                # 保存分享文件（需要编辑权限）
                if self.command == 'POST':
                    self.handle_save_share_file(share_token)
                else:
                    self.send_error(405, "Method not allowed")
            elif self.command == 'GET':
                # 获取分享文件内容
                self.handle_get_share_file(share_token)
            elif self.command == 'POST':
                # 保存分享文件（需要编辑权限）- 兼容旧格式
                self.handle_save_share_file(share_token)
        elif path == '/api/restore':
            # 恢复文件接口（需要Session认证）
            session = self.check_auth()
            if session:
                self.handle_restore()
            else:
                self.send_error(401, "Unauthorized")
        elif path == '/api/list-trash':
            # 获取回收站文件列表接口（需要Session认证）
            session = self.check_auth()
            if session:
                self.handle_list_trash(session)
            else:
                self.send_error(401, "Unauthorized")
        elif path == '/api/create-user':
            # 用户管理接口（仅支持Session Cookie认证，系统内部使用）
            session = self.check_auth()
            if session and self.is_admin(session):
                self.handle_create_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/update-user':
            # 用户管理接口（仅支持Session Cookie认证，系统内部使用）
            session = self.check_auth()
            if session and self.is_admin(session):
                self.handle_update_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/delete-user':
            # 用户管理接口（仅支持Session Cookie认证，系统内部使用）
            session = self.check_auth()
            if session and self.is_admin(session):
                self.handle_delete_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/change-password':
            # 修改密码接口（仅支持Session Cookie认证，系统内部使用）
            session = self.check_auth()
            if session:
                self.handle_change_password(session)
            else:
                self.send_error(401, "Unauthorized")
        elif path == '/api/list-users':
            # 用户管理接口（仅支持Session Cookie认证，系统内部使用）
            session = self.check_auth()
            if session and self.is_admin(session):
                self.handle_list_users()
            else:
                self.send_error(403, "Access denied")
        else:
            self.send_error(404)
    
    def do_OPTIONS(self):
        """处理 CORS 预检请求"""
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
    def redirect_to_login(self):
        """重定向到登录页面"""
        self.send_response(302)
        self.send_header('Location', '/login')
        self.end_headers()
    
    def handle_login(self, parsed_path):
        """处理登录请求"""
        if self.command == 'GET':
            query = parse_qs(parsed_path.query)
            username = query.get('username', [None])[0]
            password = query.get('password', [None])[0]
        else:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username')
            password = data.get('password')
        
        if username and password:
            # 从数据库或内存中获取用户信息
            user = None
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        cursor.execute('SELECT password_hash, role FROM users WHERE username = %s', (username,))
                        row = cursor.fetchone()
                        if row:
                            user = {
                                'password_hash': row[0],
                                'role': row[1]
                            }
                            # 同步到内存
                            UnifiedHandler.users[username] = user
                        cursor.close()
                    except Exception as e:
                        print(f"数据库查询用户失败: {e}")
                    finally:
                        self.return_db_connection(conn)
            else:
                user = UnifiedHandler.users.get(username)
            
            if user and self.hash_password(password) == user['password_hash']:
                # 确保用户有API-Key
                self.ensure_user_has_api_key(username)
                
                session_id = self.set_session(username, user['role'])
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                # 设置 Cookie，添加 SameSite=Lax 以支持同域访问
                # 确保 Cookie 能被正确设置和读取
                # 注意：不设置 Domain，让浏览器自动使用当前域名/IP
                cookie_value = f'session={session_id}; Path=/; Max-Age=86400; SameSite=Lax; HttpOnly'
                self.send_header('Set-Cookie', cookie_value)
                # 记录完整的 Cookie 设置信息和请求信息
                print(f"[DEBUG] ========== 登录成功 ==========")
                print(f"[DEBUG] 用户: {username}")
                print(f"[DEBUG] Session ID: {session_id[:8]}...")
                print(f"[DEBUG] Set-Cookie 头: {cookie_value}")
                print(f"[DEBUG] 请求 Host: {self.headers.get('Host', 'N/A')}")
                print(f"[DEBUG] 请求 Origin: {self.headers.get('Origin', 'N/A')}")
                print(f"[DEBUG] 请求 Referer: {self.headers.get('Referer', 'N/A')}")
                print(f"[DEBUG] 当前 Sessions 数量: {len(UnifiedHandler.sessions)}")
                print(f"[DEBUG] =============================")
                self.end_headers()
                self.wfile.write(json.dumps({
                    'success': True,
                    'message': '登录成功',
                    'username': username,
                    'role': user['role']
                }, ensure_ascii=False).encode('utf-8'))
                return
        
        self.send_response(401)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'success': False, 'message': '用户名或密码错误'}, ensure_ascii=False).encode('utf-8'))
    
    def handle_logout(self):
        """处理登出请求"""
        cookie_header = self.headers.get('Cookie', '')
        for cookie in cookie_header.split(';'):
            if 'session=' in cookie:
                session_id = cookie.split('session=')[1].strip()
                if session_id in UnifiedHandler.sessions:
                    del UnifiedHandler.sessions[session_id]
                break
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Set-Cookie', 'session=; Path=/; Max-Age=0; SameSite=Lax')
        self.end_headers()
        self.wfile.write(json.dumps({'success': True}, ensure_ascii=False).encode('utf-8'))
    
    def handle_create_user(self):
        """处理创建用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username', '').strip()
            password = data.get('password')
            role = data.get('role', 'user')
            
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': '用户名不能为空'
                })
                return
            
            if len(username) < 3 or len(username) > 20:
                self.send_json_response({
                    'success': False,
                    'message': '用户名长度应在3-20个字符之间'
                })
                return
            
            if not re.match(r'^[a-zA-Z0-9_]+$', username):
                self.send_json_response({
                    'success': False,
                    'message': '用户名只能包含字母、数字和下划线'
                })
                return
            
            if not password:
                self.send_json_response({
                    'success': False,
                    'message': '密码不能为空'
                })
                return
            
            if len(password) < 6:
                self.send_json_response({
                    'success': False,
                    'message': '密码至少需要6个字符'
                })
                return
            
            if UnifiedHandler.use_database:
                # 数据库模式
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    # 检查用户是否存在
                    cursor.execute('SELECT COUNT(*) FROM users WHERE username = %s', (username,))
                    if cursor.fetchone()[0] > 0:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '用户名已存在'
                        })
                        return
                    
                    # 创建用户
                    password_hash = self.hash_password(password)
                    if role not in ['admin', 'user']:
                        role = 'user'
                    cursor.execute('''
                        INSERT INTO users (username, password_hash, role, created_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s)
                    ''', (username, password_hash, role, datetime.now(), datetime.now()))
                    conn.commit()
                    cursor.close()
                    
                    # 更新内存中的用户数据
                    UnifiedHandler.users[username] = {
                        'password_hash': password_hash,
                        'role': role,
                        'created_at': datetime.now().isoformat(),
                        'updated_at': datetime.now().isoformat()
                    }
                    
                    # 为新用户创建默认API-Key
                    self.ensure_user_has_api_key(username)
                    
                    self.send_json_response({
                        'success': True,
                        'message': '用户创建成功'
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'创建用户失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                # 文件模式
                if username in UnifiedHandler.users:
                    self.send_json_response({
                        'success': False,
                        'message': '用户名已存在'
                    })
                    return
                
                if role not in ['admin', 'user']:
                    role = 'user'
                
                UnifiedHandler.users[username] = {
                    'password_hash': self.hash_password(password),
                    'role': role,
                    'created_at': datetime.now().isoformat(),
                    'updated_at': datetime.now().isoformat()
                }
                self.save_users()
                
                self.send_json_response({
                    'success': True,
                    'message': '用户创建成功'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'创建用户失败: {str(e)}'
            })
    
    def handle_update_user(self):
        """处理更新用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username', '').strip()
            password = data.get('password')
            role = data.get('role')
            
            if UnifiedHandler.use_database:
                # 数据库模式
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    # 检查用户是否存在
                    cursor.execute('SELECT COUNT(*) FROM users WHERE username = %s', (username,))
                    if cursor.fetchone()[0] == 0:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '用户不存在'
                        })
                        return
                    
                    if username == 'admin' and role and role != 'admin':
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '不能修改默认管理员角色'
                        })
                        return
                    
                    # 更新密码（如果提供）
                    if password:
                        if len(password) < 6:
                            cursor.close()
                            self.return_db_connection(conn)
                            self.send_json_response({
                                'success': False,
                                'message': '密码至少需要6个字符'
                            })
                            return
                        password_hash = self.hash_password(password)
                        cursor.execute('''
                            UPDATE users SET password_hash = %s, updated_at = %s WHERE username = %s
                        ''', (password_hash, datetime.now(), username))
                    
                    # 更新角色（如果提供）
                    if role:
                        if role not in ['admin', 'user']:
                            role = 'user'
                        cursor.execute('''
                            UPDATE users SET role = %s, updated_at = %s WHERE username = %s
                        ''', (role, datetime.now(), username))
                    
                    conn.commit()
                    cursor.close()
                    
                    # 更新内存中的用户数据
                    if username in UnifiedHandler.users:
                        if password:
                            UnifiedHandler.users[username]['password_hash'] = self.hash_password(password)
                        if role:
                            UnifiedHandler.users[username]['role'] = role
                        UnifiedHandler.users[username]['updated_at'] = datetime.now().isoformat()
                    
                    self.send_json_response({
                        'success': True,
                        'message': '用户更新成功'
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'更新用户失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                # 文件模式
                if not username or username not in UnifiedHandler.users:
                    self.send_json_response({
                        'success': False,
                        'message': '用户不存在'
                    })
                    return
                
                if username == 'admin' and role and role != 'admin':
                    self.send_json_response({
                        'success': False,
                        'message': '不能修改默认管理员角色'
                    })
                    return
                
                # 更新密码（如果提供）
                if password:
                    if len(password) < 6:
                        self.send_json_response({
                            'success': False,
                            'message': '密码至少需要6个字符'
                        })
                        return
                    UnifiedHandler.users[username]['password_hash'] = self.hash_password(password)
                
                # 更新角色（如果提供）
            if role and role in ['admin', 'user']:
                UnifiedHandler.users[username]['role'] = role
            
            # 更新修改时间
            UnifiedHandler.users[username]['updated_at'] = datetime.now().isoformat()
            
            self.save_users()
            
            self.send_json_response({
                'success': True,
                'message': '用户更新成功'
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'更新用户失败: {str(e)}'
            })
    
    def handle_delete_user(self):
        """处理删除用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username')
            
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': '用户名不能为空'
                })
                return
            
            if username == 'admin':
                self.send_json_response({
                    'success': False,
                    'message': '不能删除默认管理员账号'
                })
                return
            
            if UnifiedHandler.use_database:
                # 数据库模式
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    # 检查用户是否存在
                    cursor.execute('SELECT COUNT(*) FROM users WHERE username = %s', (username,))
                    if cursor.fetchone()[0] == 0:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '用户不存在'
                        })
                        return
                    
                    # 删除用户
                    cursor.execute('DELETE FROM users WHERE username = %s', (username,))
                    conn.commit()
                    cursor.close()
                    
                    # 更新内存中的用户数据
                    if username in UnifiedHandler.users:
                        del UnifiedHandler.users[username]
                    
                    self.send_json_response({
                        'success': True,
                        'message': '用户删除成功'
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'删除用户失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                # 文件模式
                if username not in UnifiedHandler.users:
                    self.send_json_response({
                        'success': False,
                        'message': '用户不存在'
                    })
                    return
                
                del UnifiedHandler.users[username]
                self.save_users()
                
                self.send_json_response({
                    'success': True,
                    'message': '用户删除成功'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'删除用户失败: {str(e)}'
            })
    
    def handle_change_password(self, session):
        """处理修改密码请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            old_password = data.get('old_password')
            new_password = data.get('new_password')
            username = session.get('username')
            
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': '用户未登录'
                })
                return
            
            if UnifiedHandler.use_database:
                # 数据库模式
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    # 获取用户信息
                    cursor.execute('SELECT password_hash FROM users WHERE username = %s', (username,))
                    row = cursor.fetchone()
                    if not row:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '用户不存在'
                        })
                        return
                    
                    # 验证旧密码
                    if self.hash_password(old_password) != row[0]:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '原密码错误'
                        })
                        return
                    
                    if not new_password or len(new_password) < 6:
                        cursor.close()
                        self.return_db_connection(conn)
                        self.send_json_response({
                            'success': False,
                            'message': '新密码至少需要6个字符'
                        })
                        return
                    
                    # 更新密码
                    new_password_hash = self.hash_password(new_password)
                    cursor.execute('''
                        UPDATE users SET password_hash = %s, updated_at = %s WHERE username = %s
                    ''', (new_password_hash, datetime.now(), username))
                    conn.commit()
                    cursor.close()
                    
                    # 更新内存中的用户数据
                    if username in UnifiedHandler.users:
                        UnifiedHandler.users[username]['password_hash'] = new_password_hash
                        UnifiedHandler.users[username]['updated_at'] = datetime.now().isoformat()
                    
                    self.send_json_response({
                        'success': True,
                        'message': '密码修改成功'
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'修改密码失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                # 文件模式
                if username not in UnifiedHandler.users:
                    self.send_json_response({
                        'success': False,
                        'message': '用户不存在'
                    })
                    return
                
                user = UnifiedHandler.users[username]
                
                if self.hash_password(old_password) != user['password_hash']:
                    self.send_json_response({
                        'success': False,
                        'message': '原密码错误'
                    })
                    return
                
                if not new_password or len(new_password) < 6:
                    self.send_json_response({
                        'success': False,
                        'message': '新密码至少需要6个字符'
                    })
                    return
                
                UnifiedHandler.users[username]['password_hash'] = self.hash_password(new_password)
                UnifiedHandler.users[username]['updated_at'] = datetime.now().isoformat()
                self.save_users()
                
                self.send_json_response({
                    'success': True,
                    'message': '密码修改成功'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'修改密码失败: {str(e)}'
            })
    
    def handle_list_users(self):
        """处理列出用户请求"""
        users_list = []
        
        if UnifiedHandler.use_database:
            # 数据库模式
            conn = self.get_db_connection()
            if not conn:
                self.send_json_response({
                    'success': False,
                    'message': '数据库连接失败',
                    'users': []
                })
                return
            
            try:
                cursor = conn.cursor()
                cursor.execute('SELECT username, role, created_at, updated_at FROM users ORDER BY created_at DESC')
                rows = cursor.fetchall()
                
                for row in rows:
                    created_at = ''
                    updated_at = ''
                    if row[2]:
                        created_at = row[2].strftime('%Y-%m-%d %H:%M:%S')
                    if row[3]:
                        updated_at = row[3].strftime('%Y-%m-%d %H:%M:%S')
                    
                    users_list.append({
                        'username': row[0],
                        'role': row[1],
                        'created_at': created_at,
                        'updated_at': updated_at
                    })
                
                cursor.close()
            except Exception as e:
                self.send_json_response({
                    'success': False,
                    'message': f'获取用户列表失败: {str(e)}',
                    'users': []
                })
                return
            finally:
                self.return_db_connection(conn)
        else:
            # 文件模式
            users_list = []
            for username, user_data in UnifiedHandler.users.items():
                users_list.append({
                    'username': username,
                    'role': user_data.get('role', 'user'),
                    'created_at': user_data.get('created_at', ''),
                    'updated_at': user_data.get('updated_at', '')
                })
        
        self.send_json_response({
            'success': True,
            'users': users_list
        })
    
    def handle_create_api_key(self, session):
        """处理创建API密钥请求"""
        if not session:
            self.send_error(401, "Unauthorized")
            return
        
        username = session.get('username', '')
        if not username:
            self.send_error(401, "Unauthorized")
            return
        
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            key_name = data.get('name', '')
            
            api_key = self.generate_api_key()
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    cursor.execute('''
                        INSERT INTO api_keys (username, access_key, name, created_at)
                        VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                        RETURNING id, access_key, name, created_at
                    ''', (username, api_key, key_name))
                    result = cursor.fetchone()
                    conn.commit()
                    cursor.close()
                    
                    self.send_json_response({
                        'success': True,
                        'message': 'API密钥创建成功',
                        'api_key': {
                            'id': result[0],
                            'access_key': result[1],
                            'name': result[2],
                            'created_at': result[3].strftime('%Y-%m-%d %H:%M:%S') if result[3] else ''
                        }
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'创建API密钥失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                self.send_json_response({
                    'success': False,
                    'message': '文件模式不支持API密钥管理'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'创建API密钥失败: {str(e)}'
            })
    
    def handle_list_api_keys(self, session):
        """处理列出API密钥请求"""
        if not session:
            self.send_error(401, "Unauthorized")
            return
        
        username = session.get('username', '')
        if not username:
            self.send_error(401, "Unauthorized")
            return
        
        api_keys_list = []
        
        if UnifiedHandler.use_database:
            conn = self.get_db_connection()
            if not conn:
                self.send_json_response({
                    'success': False,
                    'message': '数据库连接失败',
                    'api_keys': []
                })
                return
            
            try:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT id, access_key, name, created_at, last_used_at
                    FROM api_keys 
                    WHERE username = %s 
                    ORDER BY created_at DESC
                ''', (username,))
                rows = cursor.fetchall()
                
                for row in rows:
                    api_keys_list.append({
                        'id': row[0],
                        'access_key': row[1],
                        'name': row[2] or '',
                        'created_at': row[3].strftime('%Y-%m-%d %H:%M:%S') if row[3] else '',
                        'last_used_at': row[4].strftime('%Y-%m-%d %H:%M:%S') if row[4] else ''
                    })
                
                cursor.close()
            except Exception as e:
                self.send_json_response({
                    'success': False,
                    'message': f'获取API密钥列表失败: {str(e)}',
                    'api_keys': []
                })
                return
            finally:
                self.return_db_connection(conn)
        
        self.send_json_response({
            'success': True,
            'api_keys': api_keys_list
        })
    
    def handle_delete_api_key(self, session):
        """处理删除API密钥请求"""
        if not session:
            self.send_error(401, "Unauthorized")
            return
        
        username = session.get('username', '')
        if not username:
            self.send_error(401, "Unauthorized")
            return
        
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            key_id = data.get('id')
            
            if not key_id:
                self.send_json_response({
                    'success': False,
                    'message': '缺少API密钥ID'
                })
                return
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if not conn:
                    self.send_json_response({
                        'success': False,
                        'message': '数据库连接失败'
                    })
                    return
                
                try:
                    cursor = conn.cursor()
                    # 验证密钥属于当前用户
                    cursor.execute('''
                        SELECT username FROM api_keys WHERE id = %s
                    ''', (key_id,))
                    result = cursor.fetchone()
                    
                    if not result or result[0] != username:
                        self.send_json_response({
                            'success': False,
                            'message': '无权删除此API密钥'
                        })
                        return
                    
                    cursor.execute('DELETE FROM api_keys WHERE id = %s', (key_id,))
                    conn.commit()
                    cursor.close()
                    
                    self.send_json_response({
                        'success': True,
                        'message': 'API密钥删除成功'
                    })
                except Exception as e:
                    conn.rollback()
                    self.send_json_response({
                        'success': False,
                        'message': f'删除API密钥失败: {str(e)}'
                    })
                finally:
                    self.return_db_connection(conn)
            else:
                self.send_json_response({
                    'success': False,
                    'message': '文件模式不支持API密钥管理'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': f'删除API密钥失败: {str(e)}'
            })
    
    def ensure_user_default_api_key(self, username):
        """确保用户有默认API密钥"""
        if not UnifiedHandler.use_database:
            return
        
        conn = self.get_db_connection()
        if not conn:
            return
        
        try:
            cursor = conn.cursor()
            # 检查用户是否已有API密钥
            cursor.execute('''
                SELECT COUNT(*) FROM api_keys WHERE username = %s
            ''', (username,))
            count = cursor.fetchone()[0]
            
            if count == 0:
                # 创建默认API密钥
                api_key = self.generate_api_key()
                cursor.execute('''
                    INSERT INTO api_keys (username, access_key, name, created_at)
                    VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ''', (username, api_key, '默认密钥'))
                conn.commit()
            
            cursor.close()
        except Exception as e:
            conn.rollback()
            print(f"创建默认API密钥失败: {e}")
        finally:
            self.return_db_connection(conn)
    
    def handle_create_folder(self):
        """处理创建文件夹请求（支持Session Cookie和API-Key认证）"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            folder_path = data.get('path')
            
            if not folder_path:
                self.send_error(400, "Missing path parameter")
                return
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, full_path = self.validate_path_access(folder_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid path")
                return
            
            os.makedirs(full_path, exist_ok=True)
            
            self.send_json_response({
                'success': True,
                'message': '文件夹创建成功',
                'user': username
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_search(self):
        """处理搜索请求（支持Session Cookie和API-Key认证）"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            query = data.get('query', '').lower()
            
            if not query:
                self.send_json_response({'success': True, 'results': []})
                return
            
            # 使用辅助函数确定搜索范围
            search_dir = self.get_user_base_dir(session, username)
            if not os.path.exists(search_dir):
                self.send_json_response({'success': True, 'results': []})
                return
            
            results = []
            for root, dirs, filenames in os.walk(search_dir):
                for filename in filenames:
                    if filename.endswith('.md'):
                        file_path = os.path.join(root, filename)
                        rel_path = os.path.relpath(file_path, self.docs_dir).replace('\\', '/')
                        
                        try:
                            with open(file_path, 'r', encoding='utf-8') as f:
                                content = f.read()
                            
                            if query in content.lower():
                                lines = content.split('\n')
                                matches = []
                                for i, line in enumerate(lines, 1):
                                    if query in line.lower():
                                        matches.append({
                                            'line': i,
                                            'content': line.strip()[:100]
                                        })
                                
                                if matches:
                                    results.append({
                                        'file': rel_path,
                                        'matches': matches[:5]
                                    })
                        except Exception:
                            continue
            
            self.send_json_response({'success': True, 'results': results, 'user': username})
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_api(self, path, parsed_path, session):
        """处理 API 请求"""
        if path == '/api/file':
            # 读取文件
            query = parse_qs(parsed_path.query)
            file_path = query.get('path', [None])[0]
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            full_path = os.path.join(self.docs_dir, file_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            try:
                if os.path.isdir(full_path):
                    # 返回文件夹信息
                    files = []
                    dirs = []
                    for item in os.listdir(full_path):
                        item_path = os.path.join(full_path, item)
                        rel_path = os.path.relpath(item_path, self.docs_dir).replace('\\', '/')
                        if os.path.isdir(item_path):
                            dirs.append(rel_path)
                        elif item.endswith('.md'):
                            files.append(rel_path)
                    self.send_json_response({
                        'success': True,
                        'is_dir': True,
                        'dirs': dirs,
                        'files': files
                    })
                else:
                    with open(full_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                    self.send_json_response({'success': True, 'content': content, 'is_dir': False})
            except FileNotFoundError:
                self.send_error(404, "File not found")
            except Exception as e:
                self.send_error(500, str(e))
        
        elif path == '/api/list':
            # 列出当前目录下的文件和文件夹（仅直接子项）
            query = parse_qs(parsed_path.query)
            current_path = query.get('path', [''])[0] or ''
            
            items = []
            try:
                docs_dir_abs = os.path.abspath(self.docs_dir)
                if not os.path.exists(docs_dir_abs):
                    os.makedirs(docs_dir_abs, exist_ok=True)
                
                # 确定要列出的目录
                if current_path:
                    target_dir = os.path.join(docs_dir_abs, current_path)
                    # 安全检查
                    if not os.path.abspath(target_dir).startswith(docs_dir_abs):
                        self.send_error(403, "Access denied")
                        return
                else:
                    target_dir = docs_dir_abs
                
                if not os.path.exists(target_dir):
                    self.send_error(404, "Directory not found")
                    return
                
                if not os.path.isdir(target_dir):
                    self.send_error(400, "Not a directory")
                    return
                
                # 列出当前目录的直接子项
                try:
                    entries = sorted(os.listdir(target_dir), key=str.lower)
                except PermissionError:
                    self.send_error(403, "Permission denied")
                    return
                
                for entry in entries:
                    entry_path = os.path.join(target_dir, entry)
                    # 跳过隐藏文件
                    if entry.startswith('.'):
                        continue
                    
                    # 计算相对路径
                    rel_path = os.path.relpath(entry_path, docs_dir_abs)
                    rel_path_normalized = rel_path.replace('\\', '/')
                    
                    if os.path.isdir(entry_path):
                        # 文件夹：只显示文件夹名称，路径用于导航
                        items.append({
                            'name': entry,
                            'type': 'folder',
                            'path': rel_path_normalized
                        })
                    elif entry.endswith('.md'):
                        # 文件：只显示文件名，完整路径用于打开
                        items.append({
                            'name': entry,
                            'type': 'file',
                            'path': rel_path_normalized
                        })
                
            except Exception as e:
                self.send_error(500, f"Error listing files: {str(e)}")
                return
            
            # 返回当前路径和项目列表
            self.send_json_response({
                'success': True,
                'items': items,
                'current_path': current_path
            })
        
        elif path == '/api/list-users':
            self.handle_list_users()
            return
        
        else:
            self.send_error(404)
    
    def handle_save(self):
        """处理保存文件请求（支持Session Cookie和API-Key认证）"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            content = data.get('content', '')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, full_path = self.validate_path_access(file_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid path")
                return
            
            # 确保目录存在（如果文件在根目录，dirname可能返回空字符串）
            dir_path = os.path.dirname(full_path)
            if dir_path:
                os.makedirs(dir_path, exist_ok=True)
            
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            self.send_json_response({
                'success': True,
                'message': 'File saved successfully',
                'user': username
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_upload(self):
        """处理文件上传（支持Session Cookie和API-Key认证）"""
        try:
            # 检查认证（同时支持Session Cookie和API-Key）
            session, username = self.check_auth_or_api_key()
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required. Please login or provide API-Key.'
                }, status_code=401)
                return
            
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            content = data.get('content', '')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            # 确保是 .md 文件
            if not file_path.endswith('.md'):
                file_path += '.md'
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, full_path = self.validate_path_access(file_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid path")
                return
            
            # 确保目录存在
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            
            # 保存文件
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            self.send_json_response({
                'success': True,
                'message': 'File uploaded successfully',
                'path': file_path,
                'user': username
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def verify_api_key(self, api_key):
        """验证API-Key，返回用户名（类似Git token方式）"""
        if not api_key:
            return None
        
        if UnifiedHandler.use_database:
            conn = self.get_db_connection()
            if conn:
                try:
                    cursor = conn.cursor()
                    cursor.execute('''
                        SELECT username FROM api_keys 
                        WHERE access_key = %s
                    ''', (api_key,))
                    result = cursor.fetchone()
                    cursor.close()
                    
                    if result:
                        # 更新最后使用时间
                        cursor = conn.cursor()
                        cursor.execute('''
                            UPDATE api_keys 
                            SET last_used_at = CURRENT_TIMESTAMP 
                            WHERE access_key = %s
                        ''', (api_key,))
                        conn.commit()
                        cursor.close()
                        return result[0]  # 返回用户名
                except Exception as e:
                    conn.rollback()
                    print(f"验证API密钥失败: {e}")
                finally:
                    self.return_db_connection(conn)
        return None
    
    def handle_push(self):
        """处理文件自动推送（支持Session Cookie和API-Key认证，类似Git token方式）"""
        try:
            # 检查认证（同时支持Session Cookie和API-Key）
            session, username = self.check_auth_or_api_key()
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required. Please login or provide API-Key.'
                }, status_code=401)
                return
            
            # 读取请求体
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            file_name = data.get('filename') or data.get('file_name') or data.get('name')
            content = data.get('content', '')
            directory = data.get('directory') or data.get('dir', '')  # 可选的目录参数
            
            if not file_name:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing filename parameter'
                })
                return
            
            # 确保文件名以.md结尾
            if not file_name.endswith('.md'):
                file_name += '.md'
            
            # 确定基础目录
            # admin用户保存到docs_dir根目录，其他用户保存到docs_dir/username/
            if username == 'admin':
                base_dir = self.docs_dir
            else:
                base_dir = os.path.join(self.docs_dir, username)
                os.makedirs(base_dir, exist_ok=True)
            
            # 如果指定了目录，添加到路径中
            if directory:
                directory = directory.strip().strip('/').strip('\\')  # 清理目录名
                if directory:
                    base_dir = os.path.join(base_dir, directory)
                    os.makedirs(base_dir, exist_ok=True)
            
            # 构建完整路径
            full_path = os.path.join(base_dir, file_name)
            
            # 安全检查：确保文件在允许的目录内
            if username == 'admin':
                # admin用户：确保在docs_dir内
                if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                    self.send_json_response({
                        'success': False,
                        'message': 'Access denied: Invalid file path'
                    })
                    return
            else:
                # 其他用户：确保在用户目录内
                user_dir = os.path.join(self.docs_dir, username)
                if not os.path.abspath(full_path).startswith(os.path.abspath(user_dir)):
                    self.send_json_response({
                        'success': False,
                        'message': 'Access denied: Invalid file path'
                    })
                    return
            
            # 如果文件已存在，自动添加后缀
            original_full_path = full_path
            counter = 1
            while os.path.exists(full_path):
                # 分离文件名和扩展名
                name_without_ext = os.path.splitext(file_name)[0]
                ext = os.path.splitext(file_name)[1]
                new_file_name = f"{name_without_ext}_{counter}{ext}"
                full_path = os.path.join(base_dir, new_file_name)
                counter += 1
            
            # 保存文件
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            # 计算相对路径（用于返回）
            if username == 'admin':
                rel_path = os.path.relpath(full_path, self.docs_dir).replace('\\', '/')
            else:
                user_dir = os.path.join(self.docs_dir, username)
                rel_path = os.path.relpath(full_path, user_dir).replace('\\', '/')
            
            response_data = {
                'success': True,
                'message': 'File pushed successfully',
                'path': rel_path,
                'user': username
            }
            
            # 如果文件被重命名（添加了后缀），在响应中说明
            if full_path != original_full_path:
                response_data['message'] = f'File pushed successfully (renamed to avoid conflict)'
                response_data['original_filename'] = file_name
                response_data['saved_filename'] = os.path.basename(full_path)
            
            self.send_json_response(response_data)
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            })
    
    def handle_list_files(self, session=None):
        """获取目录文件列表（支持Session和API-Key认证）"""
        try:
            username = None
            
            # 优先使用Session认证（用于Web界面）
            if session:
                username = session.get('username', '')
            
            # 如果没有Session，尝试API-Key认证
            if not username:
                api_key = self.headers.get('X-API-Key', '') or self.headers.get('Authorization', '').replace('Bearer ', '').replace('Token ', '')
                if not api_key:
                    parsed_path = urlparse(self.path)
                    query = parse_qs(parsed_path.query)
                    api_key = query.get('api_key', [None])[0] or query.get('token', [None])[0]
                
                if api_key:
                    username = self.verify_api_key(api_key)
            
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            # 获取路径参数
            parsed_path = urlparse(self.path)
            query = parse_qs(parsed_path.query)
            path_param = query.get('path', [''])[0] or ''
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, target_path = self.validate_path_access(path_param, session, username)
            if not is_valid:
                self.send_json_response({
                    'success': False,
                    'message': 'Access denied: Invalid path'
                }, status_code=403)
                return
            
            # 如果是回收站目录且不存在，创建它
            if path_param == '.trash' or path_param.startswith('.trash/'):
                if not os.path.exists(target_path):
                    os.makedirs(target_path, exist_ok=True)
            
            if not os.path.exists(target_path):
                self.send_json_response({
                    'success': False,
                    'message': 'Path not found'
                }, status_code=404)
                return
            
            items = []
            # 查询已分享的文件（批量查询）
            shared_files = set()
            if UnifiedHandler.use_database and username:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        # 获取当前目录下所有已分享的文件
                        cursor.execute('''
                            SELECT file_path FROM share_links
                            WHERE username = %s AND is_enabled = TRUE
                        ''', (username,))
                        for row in cursor.fetchall():
                            shared_files.add(row[0])
                        cursor.close()
                    except Exception as e:
                        print(f"查询分享状态失败: {e}")
                    finally:
                        self.return_db_connection(conn)
            
            if os.path.isdir(target_path):
                # 列出目录内容
                for item_name in sorted(os.listdir(target_path)):
                    item_path = os.path.join(target_path, item_name)
                    # 跳过隐藏文件和元数据文件
                    if item_name.startswith('.') or item_name.endswith('.meta'):
                        continue
                    
                    rel_path = os.path.relpath(item_path, base_dir).replace('\\', '/')
                    
                    if os.path.isdir(item_path):
                        items.append({
                            'name': item_name,
                            'path': rel_path,
                            'type': 'folder'
                        })
                    elif item_name.endswith('.md'):
                        items.append({
                            'name': item_name,
                            'path': rel_path,
                            'type': 'file',
                            'size': os.path.getsize(item_path),
                            'is_shared': rel_path in shared_files
                        })
            else:
                # 单个文件
                rel_path = os.path.relpath(target_path, base_dir).replace('\\', '/')
                items.append({
                    'name': os.path.basename(target_path),
                    'path': rel_path,
                    'type': 'file',
                    'size': os.path.getsize(target_path),
                    'is_shared': rel_path in shared_files
                })
            
            self.send_json_response({
                'success': True,
                'items': items,
                'current_path': path_param
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            })
    
    def handle_get_file(self, session=None):
        """获取文件内容（支持Session和API-Key认证）"""
        try:
            username = None
            
            # 优先使用Session认证（用于Web界面）
            if session:
                username = session.get('username', '')
            
            # 如果没有Session，尝试API-Key认证
            if not username:
                api_key = self.headers.get('X-API-Key', '') or self.headers.get('Authorization', '').replace('Bearer ', '').replace('Token ', '')
                if not api_key:
                    parsed_path = urlparse(self.path)
                    query = parse_qs(parsed_path.query)
                    api_key = query.get('api_key', [None])[0] or query.get('token', [None])[0]
                
                if api_key:
                    username = self.verify_api_key(api_key)
            
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            # 获取路径参数
            parsed_path = urlparse(self.path)
            query = parse_qs(parsed_path.query)
            file_path = query.get('path', [None])[0]
            
            if not file_path:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing path parameter'
                }, status_code=400)
                return
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, full_path = self.validate_path_access(file_path, session, username)
            if not is_valid:
                self.send_json_response({
                    'success': False,
                    'message': 'Access denied: Invalid file path'
                }, status_code=403)
                return
            
            if not os.path.exists(full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found'
                }, status_code=404)
                return
            
            if os.path.isdir(full_path):
                rel_path = os.path.relpath(full_path, base_dir).replace('\\', '/')
                self.send_json_response({
                    'success': True,
                    'is_dir': True,
                    'path': rel_path
                })
                return
            
            # 读取文件内容
            with open(full_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            # 计算相对路径
            rel_path = os.path.relpath(full_path, base_dir).replace('\\', '/')
            
            self.send_json_response({
                'success': True,
                'content': content,
                'path': rel_path
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def generate_api_key(self):
        """生成API-Key（类似Git token）"""
        import secrets
        api_key = 'mk_' + secrets.token_hex(24)  # 生成48字符的token
        return api_key
    
    def handle_list_api_keys(self, session):
        """获取用户的API-Key列表"""
        try:
            username = session.get('username', '')
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Invalid session'
                })
                return
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        cursor.execute('''
                            SELECT id, access_key, name, created_at, last_used_at
                            FROM api_keys
                            WHERE username = %s
                            ORDER BY created_at DESC
                        ''', (username,))
                        rows = cursor.fetchall()
                        cursor.close()
                        
                        api_keys = []
                        for row in rows:
                            api_keys.append({
                                'id': row[0],
                                'access_key': row[1],
                                'name': row[2] or '未命名',
                                'created_at': row[3].isoformat() if row[3] else None,
                                'last_used_at': row[4].isoformat() if row[4] else None
                            })
                        
                        self.send_json_response({
                            'success': True,
                            'api_keys': api_keys
                        })
                    except Exception as e:
                        conn.rollback()
                        self.send_json_response({
                            'success': False,
                            'message': str(e)
                        })
                    finally:
                        self.return_db_connection(conn)
            else:
                self.send_json_response({
                    'success': False,
                    'message': 'Database not available'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            })
    
    def handle_create_api_key(self, session):
        """创建新的API-Key"""
        try:
            username = session.get('username', '')
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Invalid session'
                })
                return
            
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            name = data.get('name', '')
            
            api_key = self.generate_api_key()
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        cursor.execute('''
                            INSERT INTO api_keys (username, access_key, name)
                            VALUES (%s, %s, %s)
                            RETURNING id, created_at
                        ''', (username, api_key, name))
                        result = cursor.fetchone()
                        conn.commit()
                        cursor.close()
                        
                        self.send_json_response({
                            'success': True,
                            'message': 'API-Key创建成功',
                            'api_key': {
                                'id': result[0],
                                'access_key': api_key,
                                'name': name or '未命名',
                                'created_at': result[1].isoformat() if result[1] else None
                            }
                        })
                    except Exception as e:
                        conn.rollback()
                        self.send_json_response({
                            'success': False,
                            'message': f'创建API-Key失败: {str(e)}'
                        })
                    finally:
                        self.return_db_connection(conn)
            else:
                self.send_json_response({
                    'success': False,
                    'message': 'Database not available'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            })
    
    def handle_delete_api_key(self, session):
        """删除API-Key"""
        try:
            username = session.get('username', '')
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Invalid session'
                })
                return
            
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            api_key_id = data.get('id')
            
            if not api_key_id:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing id parameter'
                })
                return
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        # 验证API-Key属于当前用户
                        cursor.execute('''
                            SELECT username FROM api_keys WHERE id = %s
                        ''', (api_key_id,))
                        result = cursor.fetchone()
                        
                        if not result or result[0] != username:
                            self.send_json_response({
                                'success': False,
                                'message': 'API-Key not found or access denied'
                            })
                            return
                        
                        # 删除API-Key
                        cursor.execute('''
                            DELETE FROM api_keys WHERE id = %s AND username = %s
                        ''', (api_key_id, username))
                        conn.commit()
                        cursor.close()
                        
                        self.send_json_response({
                            'success': True,
                            'message': 'API-Key删除成功'
                        })
                    except Exception as e:
                        conn.rollback()
                        self.send_json_response({
                            'success': False,
                            'message': f'删除API-Key失败: {str(e)}'
                        })
                    finally:
                        self.return_db_connection(conn)
            else:
                self.send_json_response({
                    'success': False,
                    'message': 'Database not available'
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            })
    
    def ensure_user_has_api_key(self, username):
        """确保用户至少有一个API-Key，如果没有则创建一个默认的"""
        if not UnifiedHandler.use_database:
            return
        
        conn = self.get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                # 检查用户是否已有API-Key
                cursor.execute('''
                    SELECT COUNT(*) FROM api_keys WHERE username = %s
                ''', (username,))
                count = cursor.fetchone()[0]
                
                if count == 0:
                    # 创建默认API-Key
                    access_key, secret_key = self.generate_api_key()
                    cursor.execute('''
                        INSERT INTO api_keys (username, access_key, secret_key, name)
                        VALUES (%s, %s, %s, %s)
                    ''', (username, access_key, secret_key, '默认API-Key'))
                    conn.commit()
                    print(f"为用户 {username} 创建了默认API-Key: {access_key}")
                
                cursor.close()
            except Exception as e:
                conn.rollback()
                print(f"确保用户API-Key失败: {e}")
            finally:
                self.return_db_connection(conn)
    
    def start_trash_cleanup_task(self):
        """启动回收站清理任务（后台线程）"""
        import threading
        def cleanup_trash():
            while True:
                try:
                    time.sleep(3600)  # 每小时检查一次
                    self.cleanup_expired_trash()
                except Exception as e:
                    print(f"回收站清理任务错误: {e}")
        
        cleanup_thread = threading.Thread(target=cleanup_trash, daemon=True)
        cleanup_thread.start()
    
    def cleanup_expired_trash(self):
        """清理过期的回收站文件（超过7天）"""
        try:
            trash_base = os.path.join(self.docs_dir, '.trash')
            if not os.path.exists(trash_base):
                return
            
            now = datetime.now()
            for username in os.listdir(trash_base):
                user_trash_dir = os.path.join(trash_base, username)
                if not os.path.isdir(user_trash_dir):
                    continue
                
                for item_name in os.listdir(user_trash_dir):
                    item_path = os.path.join(user_trash_dir, item_name)
                    metadata_file = item_path + '.meta'
                    
                    if os.path.exists(metadata_file):
                        try:
                            with open(metadata_file, 'r', encoding='utf-8') as f:
                                metadata = json.load(f)
                            expires_at = datetime.fromisoformat(metadata['expires_at'])
                            
                            if now > expires_at:
                                # 删除过期文件
                                if os.path.isdir(item_path):
                                    import shutil
                                    shutil.rmtree(item_path)
                                else:
                                    os.remove(item_path)
                                os.remove(metadata_file)
                        except Exception as e:
                            print(f"清理回收站文件 {item_path} 时出错: {e}")
        except Exception as e:
            print(f"回收站清理任务出错: {e}")
    
    def handle_delete(self):
        """处理文件/文件夹删除（支持Session Cookie和API-Key认证），移动到回收站"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, full_path = self.validate_path_access(file_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid path")
                return
            
            if os.path.exists(full_path):
                # 创建回收站目录
                trash_dir = os.path.join(self.docs_dir, '.trash', username)
                os.makedirs(trash_dir, exist_ok=True)
                
                # 生成回收站中的路径（添加时间戳避免冲突）
                import time
                from datetime import datetime, timedelta
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                base_name = os.path.basename(full_path)
                trash_path = os.path.join(trash_dir, f"{timestamp}_{base_name}")
                
                # 如果目标已存在，添加序号
                counter = 1
                while os.path.exists(trash_path):
                    name_parts = os.path.splitext(base_name)
                    if not name_parts[1]:  # 没有扩展名（文件夹）
                        trash_path = os.path.join(trash_dir, f"{timestamp}_{base_name}_{counter}")
                    else:
                        trash_path = os.path.join(trash_dir, f"{timestamp}_{name_parts[0]}_{counter}{name_parts[1]}")
                    counter += 1
                
                # 移动到回收站
                import shutil
                shutil.move(full_path, trash_path)
                
                # 记录删除时间（7天后自动清理）
                metadata_file = trash_path + '.meta'
                delete_time = datetime.now()
                expire_time = delete_time + timedelta(days=7)
                with open(metadata_file, 'w', encoding='utf-8') as f:
                    json.dump({
                        'original_path': file_path,
                        'deleted_at': delete_time.isoformat(),
                        'expires_at': expire_time.isoformat()
                    }, f, ensure_ascii=False)
                
                self.send_json_response({
                    'success': True,
                    'message': 'Deleted successfully',
                    'user': username
                })
            else:
                self.send_error(404, "Not found")
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_rename(self):
        """处理文件/文件夹重命名（支持Session Cookie和API-Key认证）"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            old_path = data.get('old_path')
            new_name = data.get('new_name')
            
            if not old_path or not new_name:
                self.send_error(400, "Missing parameters")
                return
            
            # 使用辅助函数确定基础目录和验证路径
            is_valid, base_dir, old_full_path = self.validate_path_access(old_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid path")
                return
            
            if not os.path.exists(old_full_path):
                self.send_error(404, "Not found")
                return
            
            # 计算新路径
            old_dir = os.path.dirname(old_full_path)
            new_full_path = os.path.join(old_dir, new_name)
            
            # 检查新路径是否已存在
            if os.path.exists(new_full_path):
                self.send_error(400, "Target already exists")
                return
            
            # 重命名
            os.rename(old_full_path, new_full_path)
            
            # 计算新的相对路径（相对于用户基础目录）
            new_rel_path = os.path.relpath(new_full_path, base_dir).replace('\\', '/')
            
            self.send_json_response({
                'success': True,
                'message': 'Renamed successfully',
                'new_path': new_rel_path,
                'user': username
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_move(self):
        """处理文件/文件夹移动（支持Session Cookie和API-Key认证）"""
        # 检查认证（同时支持Session Cookie和API-Key）
        session, username = self.check_auth_or_api_key()
        if not username:
            self.send_json_response({
                'success': False,
                'message': 'Authentication required. Please login or provide API-Key.'
            }, status_code=401)
            return
        
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            source_path = data.get('source_path')
            target_dir = data.get('target_dir', '')  # 目标目录，空字符串表示根目录
            
            if not source_path:
                self.send_error(400, "Missing source_path parameter")
                return
            
            # 使用辅助函数确定基础目录和验证源路径
            is_valid, base_dir, source_full_path = self.validate_path_access(source_path, session, username)
            if not is_valid:
                self.send_error(403, "Access denied: Invalid source path")
                return
            
            if not os.path.exists(source_full_path):
                self.send_error(404, "Source not found")
                return
            
            # 计算目标路径
            if target_dir:
                # 使用辅助函数验证目标目录
                is_valid_target, base_dir_target, target_full_dir = self.validate_path_access(target_dir, session, username)
                if not is_valid_target:
                    self.send_error(403, "Access denied: Invalid target directory")
                    return
                
                if not os.path.isdir(target_full_dir):
                    self.send_error(400, "Target directory does not exist")
                    return
            else:
                # 根目录（使用用户的基础目录）
                target_full_dir = base_dir
            
            # 获取源文件名或文件夹名
            source_name = os.path.basename(source_full_path)
            target_full_path = os.path.join(target_full_dir, source_name)
            
            # 检查目标路径是否已存在
            if os.path.exists(target_full_path):
                self.send_error(400, "Target already exists")
                return
            
            # 不能移动到自己的子目录
            if os.path.isdir(source_full_path):
                if os.path.abspath(target_full_dir).startswith(os.path.abspath(source_full_path)):
                    self.send_error(400, "Cannot move folder into itself or its subfolder")
                    return
            
            # 执行移动操作
            import shutil
            shutil.move(source_full_path, target_full_path)
            
            # 计算新的相对路径（相对于用户基础目录）
            new_rel_path = os.path.relpath(target_full_path, base_dir).replace('\\', '/')
            
            self.send_json_response({
                'success': True,
                'message': 'Moved successfully',
                'new_path': new_rel_path,
                'user': username
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_create_share(self):
        """处理创建/更新分享链接请求"""
        try:
            session = self.check_auth()
            if not session:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            username = session.get('username')
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            file_path = data.get('path')
            is_enabled = data.get('enabled', True)  # 是否开启分享
            permission = data.get('permission', 'view')  # 'view' or 'edit'
            expires_hours = int(data.get('expires', 24))  # 默认24小时
            
            if not file_path:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing path parameter'
                }, status_code=400)
                return
            
            # 验证文件路径
            is_valid, base_dir, full_path = self.validate_path_access(file_path, session, username)
            if not is_valid or not os.path.exists(full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found or access denied'
                }, status_code=404)
                return
            
            # 保存到数据库
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        
                        # 检查是否已存在分享链接
                        cursor.execute('''
                            SELECT id, share_token FROM share_links
                            WHERE file_path = %s AND username = %s
                        ''', (file_path, username))
                        existing = cursor.fetchone()
                        
                        if existing:
                            # 更新现有分享链接
                            share_id, share_token = existing
                            if is_enabled:
                                expires_at = datetime.now() + timedelta(hours=expires_hours)
                                cursor.execute('''
                                    UPDATE share_links
                                    SET permission = %s, expires_at = %s, is_enabled = %s
                                    WHERE id = %s
                                ''', (permission, expires_at, is_enabled, share_id))
                            else:
                                # 关闭分享
                                cursor.execute('''
                                    UPDATE share_links
                                    SET is_enabled = %s
                                    WHERE id = %s
                                ''', (False, share_id))
                        else:
                            # 创建新的分享链接
                            if is_enabled:
                                import secrets
                                share_token = secrets.token_urlsafe(32)
                                expires_at = datetime.now() + timedelta(hours=expires_hours)
                                cursor.execute('''
                                    INSERT INTO share_links (share_token, file_path, username, permission, expires_at, is_enabled)
                                    VALUES (%s, %s, %s, %s, %s, %s)
                                ''', (share_token, file_path, username, permission, expires_at, True))
                            else:
                                # 如果关闭分享但不存在记录，直接返回成功
                                conn.commit()
                                cursor.close()
                                self.send_json_response({
                                    'success': True,
                                    'enabled': False,
                                    'message': 'Share disabled'
                                })
                                return
                        
                        conn.commit()
                        cursor.close()
                        
                        if is_enabled:
                            # 生成分享链接
                            base_url = f"http://{self.headers.get('Host', '127.0.0.1:8000')}"
                            share_url = f"{base_url}/share/{share_token}"
                            
                            self.send_json_response({
                                'success': True,
                                'enabled': True,
                                'share_url': share_url,
                                'share_token': share_token,
                                'permission': permission,
                                'expires_at': expires_at.isoformat()
                            })
                        else:
                            self.send_json_response({
                                'success': True,
                                'enabled': False,
                                'message': 'Share disabled'
                            })
                    except Exception as e:
                        conn.rollback()
                        self.send_json_response({
                            'success': False,
                            'message': f'Failed to update share link: {str(e)}'
                        }, status_code=500)
                        return
                    finally:
                        self.return_db_connection(conn)
                else:
                    self.send_json_response({
                        'success': False,
                        'message': 'Database not available'
                    }, status_code=500)
                    return
            else:
                self.send_json_response({
                    'success': False,
                    'message': 'Database not available'
                }, status_code=500)
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def handle_get_share_status(self):
        """获取文件分享状态"""
        try:
            session = self.check_auth()
            if not session:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            username = session.get('username')
            parsed_path = urlparse(self.path)
            query = parse_qs(parsed_path.query)
            file_path = query.get('path', [None])[0]
            
            if not file_path:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing path parameter'
                }, status_code=400)
                return
            
            if UnifiedHandler.use_database:
                conn = self.get_db_connection()
                if conn:
                    try:
                        cursor = conn.cursor()
                        cursor.execute('''
                            SELECT share_token, permission, expires_at, is_enabled
                            FROM share_links
                            WHERE file_path = %s AND username = %s
                        ''', (file_path, username))
                        row = cursor.fetchone()
                        cursor.close()
                        
                        if row:
                            share_token, permission, expires_at, is_enabled = row
                            base_url = f"http://{self.headers.get('Host', '127.0.0.1:8000')}"
                            share_url = f"{base_url}/share/{share_token}" if is_enabled else None
                            
                            self.send_json_response({
                                'success': True,
                                'enabled': is_enabled,
                                'share_url': share_url,
                                'share_token': share_token if is_enabled else None,
                                'permission': permission,
                                'expires_at': expires_at.isoformat() if expires_at else None
                            })
                        else:
                            self.send_json_response({
                                'success': True,
                                'enabled': False,
                                'share_url': None
                            })
                    except Exception as e:
                        self.send_json_response({
                            'success': False,
                            'message': str(e)
                        }, status_code=500)
                    finally:
                        self.return_db_connection(conn)
                else:
                    self.send_json_response({
                        'success': False,
                        'message': 'Database not available'
                    }, status_code=500)
            else:
                self.send_json_response({
                    'success': True,
                    'enabled': False,
                    'share_url': None
                })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def handle_list_trash(self, session):
        """获取回收站文件列表"""
        try:
            username = session.get('username', '')
            if not username:
                self.send_json_response({
                    'success': False,
                    'message': 'Invalid session'
                }, status_code=401)
                return
            
            trash_dir = os.path.join(self.docs_dir, '.trash', username)
            items = []
            
            if os.path.exists(trash_dir):
                for item_name in sorted(os.listdir(trash_dir)):
                    item_path = os.path.join(trash_dir, item_name)
                    
                    # 跳过元数据文件
                    if item_name.endswith('.meta'):
                        continue
                    
                    metadata_file = item_path + '.meta'
                    original_path = item_name
                    deleted_at = ''
                    
                    # 读取元数据
                    if os.path.exists(metadata_file):
                        try:
                            with open(metadata_file, 'r', encoding='utf-8') as f:
                                metadata = json.load(f)
                                original_path = metadata.get('original_path', item_name)
                                deleted_at = metadata.get('deleted_at', '')
                        except:
                            pass
                    
                    # 移除时间戳前缀获取显示名称
                    display_name = item_name
                    if '_' in item_name:
                        parts = item_name.split('_', 2)
                        if len(parts) >= 3 and len(parts[0]) == 8 and len(parts[1]) == 6:
                            display_name = '_'.join(parts[2:])
                    
                    items.append({
                        'name': display_name,
                        'trash_path': os.path.relpath(item_path, self.docs_dir).replace('\\', '/'),
                        'original_path': original_path,
                        'type': 'folder' if os.path.isdir(item_path) else 'file',
                        'deleted_at': deleted_at
                    })
            
            self.send_json_response({
                'success': True,
                'items': items
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def handle_restore(self):
        """恢复文件/文件夹"""
        try:
            session = self.check_auth()
            if not session:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            username = session.get('username', '')
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            trash_path = data.get('trash_path')
            original_path = data.get('original_path')
            
            if not trash_path or not original_path:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing parameters'
                }, status_code=400)
                return
            
            # 构建完整路径
            trash_full_path = os.path.join(self.docs_dir, trash_path)
            if not os.path.exists(trash_full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found in trash'
                }, status_code=404)
                return
            
            # 确定恢复目标目录
            base_dir = self.get_user_base_dir(session, username)
            restore_full_path = os.path.join(base_dir, original_path)
            
            # 如果目标已存在，添加后缀
            counter = 1
            while os.path.exists(restore_full_path):
                name_parts = os.path.splitext(original_path)
                if not name_parts[1]:  # 文件夹
                    restore_full_path = os.path.join(base_dir, f"{name_parts[0]}_restored_{counter}")
                else:
                    restore_full_path = os.path.join(base_dir, f"{name_parts[0]}_restored_{counter}{name_parts[1]}")
                counter += 1
            
            # 确保目标目录存在
            restore_dir = os.path.dirname(restore_full_path)
            if restore_dir != base_dir:
                os.makedirs(restore_dir, exist_ok=True)
            
            # 移动文件
            import shutil
            shutil.move(trash_full_path, restore_full_path)
            
            # 删除元数据文件
            metadata_file = trash_full_path + '.meta'
            if os.path.exists(metadata_file):
                os.remove(metadata_file)
            
            self.send_json_response({
                'success': True,
                'message': 'Restored successfully',
                'restored_path': os.path.relpath(restore_full_path, base_dir).replace('\\', '/')
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def handle_delete_permanently(self):
        """永久删除文件/文件夹"""
        try:
            session = self.check_auth()
            if not session:
                self.send_json_response({
                    'success': False,
                    'message': 'Authentication required'
                }, status_code=401)
                return
            
            username = session.get('username', '')
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            trash_path = data.get('trash_path')
            if not trash_path:
                self.send_json_response({
                    'success': False,
                    'message': 'Missing trash_path parameter'
                }, status_code=400)
                return
            
            # 构建完整路径
            trash_full_path = os.path.join(self.docs_dir, trash_path)
            if not os.path.exists(trash_full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found in trash'
                }, status_code=404)
                return
            
            # 删除文件和元数据
            import shutil
            if os.path.isdir(trash_full_path):
                shutil.rmtree(trash_full_path)
            else:
                os.remove(trash_full_path)
            
            metadata_file = trash_full_path + '.meta'
            if os.path.exists(metadata_file):
                os.remove(metadata_file)
            
            self.send_json_response({
                'success': True,
                'message': 'Permanently deleted'
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def verify_share_token(self, share_token):
        """验证分享token并返回分享信息，包含详细错误信息"""
        if not UnifiedHandler.use_database:
            return {'error': 'database_not_available', 'message': '数据库不可用'}
        
        conn = self.get_db_connection()
        if not conn:
            return {'error': 'database_not_available', 'message': '数据库连接失败'}
        
        try:
            cursor = conn.cursor()
            # 先查询是否存在该token
            cursor.execute('''
                SELECT file_path, username, permission, expires_at, is_enabled
                FROM share_links
                WHERE share_token = %s
            ''', (share_token,))
            row = cursor.fetchone()
            cursor.close()
            
            if not row:
                return {'error': 'token_not_found', 'message': '分享链接不存在'}
            
            file_path, username, permission, expires_at, is_enabled = row
            
            # 检查是否已关闭分享
            if not is_enabled:
                return {'error': 'share_disabled', 'message': '该文件已停止分享'}
            
            # 检查是否过期
            if expires_at and expires_at < datetime.now():
                expires_str = expires_at.strftime("%Y-%m-%d %H:%M:%S")
                return {'error': 'expired', 'message': f'分享链接已过期（过期时间：{expires_str}）'}
            
            return {
                'file_path': file_path,
                'username': username,
                'permission': permission,
                'expires_at': expires_at
            }
        except Exception as e:
            print(f"验证分享token失败: {e}")
            return {'error': 'internal_error', 'message': f'验证失败：{str(e)}'}
        finally:
            self.return_db_connection(conn)
    
    def handle_get_share_file(self, share_token):
        """处理获取分享文件内容请求"""
        try:
            # 验证分享token
            share_info = self.verify_share_token(share_token)
            if 'error' in share_info:
                error_type = share_info.get('error')
                error_message = share_info.get('message', 'Invalid share link')
                status_code = 404 if error_type in ['token_not_found', 'expired', 'share_disabled'] else 500
                self.send_json_response({
                    'success': False,
                    'error': error_type,
                    'message': error_message
                }, status_code=status_code)
                return
            
            file_path = share_info['file_path']
            username = share_info['username']
            permission = share_info['permission']
            
            # 获取文件内容
            is_valid, base_dir, full_path = self.validate_path_access(file_path, None, username)
            if not is_valid or not os.path.exists(full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found'
                }, status_code=404)
                return
            
            with open(full_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            self.send_json_response({
                'success': True,
                'content': content,
                'path': file_path,
                'permission': permission
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def handle_save_share_file(self, share_token):
        """处理保存分享文件请求（需要编辑权限）"""
        try:
            # 验证分享token
            share_info = self.verify_share_token(share_token)
            if 'error' in share_info:
                error_type = share_info.get('error')
                error_message = share_info.get('message', 'Invalid share link')
                status_code = 404 if error_type in ['token_not_found', 'expired', 'share_disabled'] else 500
                self.send_json_response({
                    'success': False,
                    'error': error_type,
                    'message': error_message
                }, status_code=status_code)
                return
            
            # 检查是否有编辑权限
            if share_info['permission'] != 'edit':
                self.send_json_response({
                    'success': False,
                    'error': 'no_edit_permission',
                    'message': '该分享链接仅支持查看，不支持编辑'
                }, status_code=403)
                return
            
            file_path = share_info['file_path']
            username = share_info['username']
            
            # 读取请求体
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            content = data.get('content', '')
            
            # 对于分享链接，需要根据用户名确定基础目录
            # admin用户的基础目录是整个docs_dir，其他用户是docs_dir/username/
            if username == 'admin':
                base_dir = self.docs_dir
            else:
                base_dir = os.path.join(self.docs_dir, username)
            
            # 构建完整路径
            if file_path:
                full_path = os.path.join(base_dir, file_path)
            else:
                full_path = base_dir
            
            # 验证路径安全性
            base_dir_abs = os.path.abspath(base_dir)
            full_path_abs = os.path.abspath(full_path)
            is_valid = full_path_abs.startswith(base_dir_abs)
            
            if not is_valid or not os.path.exists(full_path):
                self.send_json_response({
                    'success': False,
                    'message': 'File not found'
                }, status_code=404)
                return
            
            # 保存文件
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            self.send_json_response({
                'success': True,
                'message': 'File saved successfully'
            })
        except Exception as e:
            self.send_json_response({
                'success': False,
                'message': str(e)
            }, status_code=500)
    
    def send_share_page(self, share_token):
        """发送分享链接访问页面"""
        share_info = self.verify_share_token(share_token)
        if 'error' in share_info:
            error_type = share_info.get('error')
            error_message = share_info.get('message', 'Invalid share link')
            
            # 根据错误类型设置不同的标题和图标
            if error_type == 'share_disabled':
                error_title = '分享已停止'
                error_icon = '🚫'
            elif error_type == 'expired':
                error_title = '分享链接已过期'
                error_icon = '⏰'
            elif error_type == 'token_not_found':
                error_title = '分享链接不存在'
                error_icon = '❌'
            else:
                error_title = '分享链接不可用'
                error_icon = '⚠️'
            
            # 生成错误页面HTML
            error_html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{error_title}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            padding: 20px;
        }}
        .error-container {{
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 8px;
            padding: 40px;
            max-width: 500px;
            text-align: center;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .error-icon {{
            font-size: 64px;
            margin-bottom: 20px;
        }}
        h1 {{
            font-size: 24px;
            font-weight: 600;
            margin-bottom: 12px;
            color: #24292e;
        }}
        p {{
            font-size: 16px;
            color: #586069;
            line-height: 1.6;
        }}
    </style>
</head>
<body>
    <div class="error-container">
        <div class="error-icon">{error_icon}</div>
        <h1>{error_title}</h1>
        <p>{error_message}</p>
    </div>
</body>
</html>'''
            self.send_response(404)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(error_html.encode('utf-8'))))
            self.end_headers()
            self.wfile.write(error_html.encode('utf-8'))
            return
        
        file_path = share_info['file_path']
        permission = share_info['permission']
        username = share_info['username']
        
        # 对于分享链接，需要根据用户名确定基础目录
        # admin用户的基础目录是整个docs_dir，其他用户是docs_dir/username/
        if username == 'admin':
            base_dir = self.docs_dir
        else:
            base_dir = os.path.join(self.docs_dir, username)
        
        # 构建完整路径
        if file_path:
            full_path = os.path.join(base_dir, file_path)
        else:
            full_path = base_dir
        
        # 验证路径安全性
        base_dir_abs = os.path.abspath(base_dir)
        full_path_abs = os.path.abspath(full_path)
        is_valid = full_path_abs.startswith(base_dir_abs)
        
        if not is_valid or not os.path.exists(full_path):
            self.send_error(404, "File not found")
            return
        
        with open(full_path, 'r', encoding='utf-8') as f:
            file_content = f.read()
        
        base_url = f"http://{self.headers.get('Host', '127.0.0.1:8000')}"
        file_content_escaped = json.dumps(file_content)
        share_token_escaped = json.dumps(share_token)
        permission_escaped = json.dumps(permission)
        
        html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>分享文件 - {os.path.basename(file_path)}</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            line-height: 1.6;
        }}
        .header {{
            background: #fff;
            border-bottom: 1px solid #e1e4e8;
            padding: 16px 32px;
        }}
        .header h1 {{
            font-size: 18px;
            font-weight: 600;
            color: #24292e;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            padding: 32px;
        }}
        .view-toggle {{
            display: flex;
            gap: 8px;
            margin-bottom: 16px;
            border-bottom: 1px solid #e1e4e8;
        }}
        .view-toggle-btn {{
            padding: 8px 16px;
            border: none;
            background: none;
            cursor: pointer;
            font-size: 14px;
            color: #586069;
            border-bottom: 2px solid transparent;
            margin-bottom: -1px;
        }}
        .view-toggle-btn.active {{
            color: #0366d6;
            border-bottom-color: #0366d6;
            font-weight: 500;
        }}
        .preview-wrapper {{
            display: flex;
            gap: 24px;
            align-items: flex-start;
        }}
        .preview-content {{
            flex: 1;
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 32px 40px;
            min-height: 400px;
            max-width: 100%;
            overflow-x: auto;
        }}
        .preview-toc {{
            width: 240px;
            flex-shrink: 0;
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 20px;
            position: sticky;
            top: 32px;
            max-height: calc(100vh - 200px);
            overflow-y: auto;
            box-shadow: 0 1px 3px rgba(0,0,0,0.06);
        }}
        .preview-toc.hidden {{
            display: none;
        }}
        .toc-title {{
            font-size: 14px;
            font-weight: 600;
            color: #24292e;
            margin-bottom: 16px;
            padding-bottom: 12px;
            border-bottom: 1px solid #e1e4e8;
        }}
        .toc-list {{
            list-style: none;
            padding: 0;
            margin: 0;
        }}
        .toc-item {{
            margin-bottom: 4px;
        }}
        .toc-link {{
            display: block;
            padding: 4px 8px;
            color: #586069;
            text-decoration: none;
            font-size: 13px;
            line-height: 1.5;
            border-radius: 3px;
            transition: all 0.15s;
        }}
        .toc-link:hover {{
            background: #f6f8fa;
            color: #0366d6;
        }}
        .toc-link.active {{
            background: #0366d6;
            color: #fff;
        }}
        .toc-item.toc-h1 .toc-link {{
            font-weight: 600;
            padding-left: 8px;
        }}
        .toc-item.toc-h2 .toc-link {{
            padding-left: 16px;
        }}
        .toc-item.toc-h3 .toc-link {{
            padding-left: 24px;
            font-size: 12px;
        }}
        .toc-item.toc-h4 .toc-link {{
            padding-left: 32px;
            font-size: 12px;
        }}
        .toc-item.toc-h5 .toc-link {{
            padding-left: 40px;
            font-size: 12px;
        }}
        .toc-item.toc-h6 .toc-link {{
            padding-left: 48px;
            font-size: 12px;
        }}
        .status {{
            position: fixed;
            top: 20px;
            right: 20px;
            padding: 12px 20px;
            border-radius: 6px;
            font-size: 14px;
            font-weight: 500;
            z-index: 10000;
            opacity: 0;
            transform: translateY(-20px);
            transition: all 0.3s ease;
            pointer-events: none;
            box-shadow: 0 4px 12px rgba(0,0,0,0.15);
        }}
        .status.active {{
            opacity: 1;
            transform: translateY(0);
        }}
        .status.success {{
            background: #28a745;
            color: #fff;
        }}
        .status.error {{
            background: #dc3545;
            color: #fff;
        }}
        .status.info {{
            background: #0366d6;
            color: #fff;
        }}
        .preview-content.rendered {{
            font-size: 16px;
            line-height: 1.8;
            color: #24292e;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Helvetica', 'Arial', sans-serif;
        }}
        .preview-content.rendered h1,
        .preview-content.rendered h2,
        .preview-content.rendered h3,
        .preview-content.rendered h4,
        .preview-content.rendered h5,
        .preview-content.rendered h6,
        .preview-content.rendered p,
        .preview-content.rendered li,
        .preview-content.rendered blockquote,
        .preview-content.rendered td {{
            position: relative;
            cursor: text;
            transition: background-color 0.2s;
        }}
        .preview-content.rendered h1:hover,
        .preview-content.rendered h2:hover,
        .preview-content.rendered h3:hover,
        .preview-content.rendered h4:hover,
        .preview-content.rendered h5:hover,
        .preview-content.rendered h6:hover,
        .preview-content.rendered p:hover,
        .preview-content.rendered li:hover,
        .preview-content.rendered blockquote:hover,
        .preview-content.rendered td:hover {{
            background-color: #f6f8fa;
            border-radius: 3px;
        }}
        .preview-content.rendered h1 {{
            font-size: 2em;
            margin-top: 0;
            margin-bottom: 24px;
            padding-bottom: 12px;
            border-bottom: 2px solid #eaecef;
            font-weight: 600;
            color: #24292e;
        }}
        .preview-content.rendered h2 {{
            font-size: 1.5em;
            margin-top: 32px;
            margin-bottom: 20px;
            padding-bottom: 10px;
            border-bottom: 1px solid #eaecef;
            font-weight: 600;
            color: #24292e;
        }}
        .preview-content.rendered h3 {{
            font-size: 1.25em;
            margin-top: 24px;
            margin-bottom: 16px;
            font-weight: 600;
            color: #24292e;
        }}
        .preview-content.rendered h4 {{
            font-size: 1em;
            margin-top: 20px;
            margin-bottom: 12px;
            font-weight: 600;
            color: #24292e;
        }}
        .preview-content.rendered h5 {{
            font-size: 0.875em;
            margin-top: 16px;
            margin-bottom: 10px;
            font-weight: 600;
            color: #24292e;
        }}
        .preview-content.rendered h6 {{
            font-size: 0.85em;
            margin-top: 16px;
            margin-bottom: 10px;
            font-weight: 600;
            color: #586069;
        }}
        .preview-content.rendered code {{
            background: #f6f8fa;
            padding: 2px 6px;
            border-radius: 3px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 85%;
        }}
        .preview-content.rendered pre {{
            background: #f6f8fa;
            padding: 16px;
            border-radius: 6px;
            overflow-x: auto;
        }}
        .preview-content.rendered pre code {{
            background: transparent;
            padding: 0;
        }}
        .preview-content.rendered table {{
            border-collapse: collapse;
            width: 100%;
            margin: 16px 0;
        }}
        .preview-content.rendered table th,
        .preview-content.rendered table td {{
            border: 1px solid #e1e4e8;
            padding: 8px 12px;
            text-align: left;
        }}
        .preview-content.rendered table th {{
            background: #f6f8fa;
            font-weight: 600;
        }}
        .preview-content.rendered blockquote {{
            border-left: 4px solid #dfe2e5;
            padding-left: 16px;
            margin: 16px 0;
            color: #6a737d;
        }}
        .preview-content.rendered ul, .preview-content.rendered ol {{
            margin: 16px 0;
            padding-left: 30px;
        }}
        .preview-content.rendered ul {{
            list-style-type: disc;
        }}
        .preview-content.rendered ol {{
            list-style-type: decimal;
        }}
        .preview-content.rendered li {{
            margin: 6px 0;
            line-height: 1.6;
        }}
        .preview-content.rendered ul ul, .preview-content.rendered ol ol,
        .preview-content.rendered ul ol, .preview-content.rendered ol ul {{
            margin-top: 4px;
            margin-bottom: 4px;
        }}
        .preview-content.rendered img {{
            max-width: 100%;
            height: auto;
            border-radius: 6px;
        }}
        .preview-content.rendered hr {{
            border: none;
            border-top: 1px solid #e1e4e8;
            margin: 24px 0;
        }}
        .preview-content.rendered a {{
            color: #0366d6;
            text-decoration: none;
        }}
        .preview-content.rendered a:hover {{
            text-decoration: underline;
        }}
        .preview-content.rendered a.internal-link {{
            color: #0969da;
            font-weight: 500;
            border-bottom: 1px solid #d1d9e0;
            transition: all 0.2s;
        }}
        .preview-content.rendered a.internal-link:hover {{
            color: #0550ae;
            border-bottom-color: #0969da;
            background-color: #f6f8fa;
            padding: 2px 4px;
            margin: -2px -4px;
            border-radius: 3px;
        }}
        .preview-content.rendered a.wiki-link {{
            color: #8250df;
            font-weight: 500;
        }}
        .preview-content.rendered a.wiki-link:hover {{
            color: #6639ba;
            background-color: #f6f8fa;
            padding: 2px 4px;
            margin: -2px -4px;
            border-radius: 3px;
        }}
        .preview-content.rendered strong {{
            font-weight: 600;
        }}
        .preview-content.rendered em {{
            font-style: italic;
        }}
        .preview-content.rendered del {{
            text-decoration: line-through;
        }}
        .preview-content.rendered input[type="checkbox"] {{
            margin-right: 8px;
        }}
        .preview-content.raw {{
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            white-space: pre-wrap;
            word-wrap: break-word;
        }}
        textarea {{
            width: 100%;
            min-height: 400px;
            padding: 16px;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            resize: vertical;
        }}
        .btn {{
            padding: 8px 16px;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 14px;
            font-weight: 500;
            margin-top: 16px;
        }}
        .btn-primary {{
            background: #0366d6;
            color: white;
        }}
        .btn-primary:hover {{
            background: #0256c2;
        }}
        .inline-edit-input {{
            width: 100%;
            padding: 8px;
            border: 2px solid #0366d6;
            border-radius: 4px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            resize: vertical;
            outline: none;
        }}
        /* Markdown编辑器容器 */
        .markdown-editor-wrapper {{
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            overflow: hidden;
            background: #1e1e1e;
            margin-top: 16px;
        }}
    </style>
    <!-- Marked.js for Markdown parsing (优先使用本地版本) -->
    <script src="/static/js/marked.min.js" onerror="this.onerror=null;this.src='https://cdn.jsdelivr.net/npm/marked@11.1.1/marked.min.js';"></script>
    <script>
        // 标记 marked.js 是否已加载
        window.markedLoaded = false;
        
        // 配置 marked.js 的函数（全局作用域）
        function initMarked() {{
            if (typeof marked !== 'undefined') {{
                marked.setOptions({{
                    breaks: true,  // 支持换行
                    gfm: true,      // GitHub Flavored Markdown
                    tables: true,   // 支持表格
                    pedantic: false,
                    sanitize: false,
                    smartLists: true,
                    smartypants: false
                }});
                window.markedLoaded = true;
                console.log('marked.js 已加载并配置完成，markedLoaded =', window.markedLoaded);
            }} else {{
                // 如果 marked.js 还没加载，等待一下再试
                setTimeout(initMarked, 100);
            }}
        }}
        
        // 等待 marked.js 加载完成（因为已经在 HTML 中使用 script 标签加载）
        (function() {{
            function checkMarkedLoaded() {{
                const markedObj = typeof marked !== 'undefined' ? marked : 
                                 (typeof window.marked !== 'undefined' ? window.marked : 
                                 (typeof globalThis.marked !== 'undefined' ? globalThis.marked : null));
                
                if (markedObj) {{
                    initMarked();
                }} else if (document.readyState === 'complete') {{
                    // 如果文档已加载完成但 marked 仍未定义，等待一下再试
                    setTimeout(checkMarkedLoaded, 100);
                }} else {{
                    // 文档还在加载中，等待 DOMContentLoaded
                    if (document.addEventListener) {{
                        document.addEventListener('DOMContentLoaded', checkMarkedLoaded);
                    }} else {{
                        window.addEventListener('load', checkMarkedLoaded);
                    }}
                }}
            }}
            // 立即检查一次
            checkMarkedLoaded();
        }})();
    </script>
    <!-- Monaco Editor -->
    <script src="https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs/loader.js"></script>
</head>
<body>
    <div class="header">
        <h1>📄 {os.path.basename(file_path)}</h1>
    </div>
    <div class="container">
        <div class="view-toggle">
            <button class="view-toggle-btn active" id="renderedViewBtn" onclick="switchView('rendered')">预览</button>
            <button class="view-toggle-btn" id="markdownViewBtn" onclick="switchView('markdown')" {'style="display:none;"' if permission == 'view' else ''}>Markdown</button>
        </div>
        <!-- 预览模式 -->
        <div class="preview-wrapper" id="previewWrapper">
            <div class="preview-content rendered" id="previewContent"></div>
            <div class="preview-toc" id="previewToc"></div>
        </div>
        <!-- Markdown编辑模式：Monaco Editor -->
        <div class="markdown-editor-wrapper" id="markdownEditorWrapper" style="display: none;">
            <div id="monacoEditor" style="height: calc(100vh - 250px);"></div>
        </div>
        <div class="status" id="status"></div>
    </div>
    <script>
        const shareToken = {share_token_escaped};
        const permission = {permission_escaped};
        let fileContent = {file_content_escaped};
        let saveTimeout = null;
        
        // Monaco Editor 实例
        let monacoEditor = null;
        
        // 初始化预览内容
        updatePreviewContent('rendered');
        
        function removeFrontMatter(content) {{
            // 移除YAML front matter (以---开头和结尾的块)
            if (content.startsWith('---')) {{
                const endIndex = content.indexOf('---', 3);
                if (endIndex !== -1) {{
                    return content.substring(endIndex + 3).trim();
                }}
            }}
            return content;
        }}
        
        function switchView(viewType) {{
            const renderedBtn = document.getElementById('renderedViewBtn');
            const markdownBtn = document.getElementById('markdownViewBtn');
            const previewWrapper = document.getElementById('previewWrapper');
            const markdownEditorWrapper = document.getElementById('markdownEditorWrapper');
            
            // 检查元素是否存在
            if (!renderedBtn || !previewWrapper) {{
                console.error('Required elements not found for switchView');
                return;
            }}
            
            if (viewType === 'rendered') {{
                renderedBtn.classList.add('active');
                if (markdownBtn) {{
                    markdownBtn.classList.remove('active');
                }}
                previewWrapper.style.display = 'flex';
                if (markdownEditorWrapper) {{
                    markdownEditorWrapper.style.display = 'none';
                }}
                // 更新预览内容
                updatePreviewContent('rendered');
            }} else if (viewType === 'markdown') {{
                if (!markdownBtn || !markdownEditorWrapper) {{
                    console.error('Markdown view not available (no edit permission)');
                    return;
                }}
                markdownBtn.classList.add('active');
                renderedBtn.classList.remove('active');
                previewWrapper.style.display = 'none';
                markdownEditorWrapper.style.display = 'block';
                // 初始化或更新 Monaco Editor
                if (!monacoEditor) {{
                    initMonacoEditor(fileContent);
                }} else {{
                    monacoEditor.setValue(fileContent);
                }}
            }}
        }}
        
        function updatePreviewContent(viewType) {{
            const previewContent = document.getElementById('previewContent');
            const previewToc = document.getElementById('previewToc');
            if (!previewContent) {{
                console.error('previewContent element not found');
                return;
            }}
            previewContent.className = 'preview-content ' + viewType;
            
            if (viewType === 'rendered') {{
                // 等待 marked.js 加载完成
                const markedExists = typeof marked !== 'undefined' || typeof window.marked !== 'undefined';
                if (!markedExists || (typeof window.markedLoaded !== 'undefined' && !window.markedLoaded)) {{
                    console.warn('marked.js 尚未加载，等待加载...', {{
                        marked: typeof marked,
                        windowMarked: typeof window.marked,
                        markedLoaded: window.markedLoaded
                    }});
                    // 等待最多 5 秒
                    let waitCount = 0;
                    const maxWait = 50; // 50 * 100ms = 5秒
                    const checkMarked = setInterval(() => {{
                        waitCount++;
                        const markedAvailable = typeof marked !== 'undefined' || typeof window.marked !== 'undefined';
                        if (markedAvailable && (typeof window.markedLoaded === 'undefined' || window.markedLoaded)) {{
                            clearInterval(checkMarked);
                            // marked.js 已加载，继续渲染
                            updatePreviewContent('rendered');
                        }} else if (waitCount >= maxWait) {{
                            clearInterval(checkMarked);
                            console.error('marked.js 加载超时', {{
                                marked: typeof marked,
                                windowMarked: typeof window.marked,
                                markedLoaded: window.markedLoaded
                            }});
                            previewContent.innerHTML = '<div style="padding: 20px; color: #d73a49;">错误：Markdown 解析库未加载，请刷新页面重试。</div>';
                            if (previewToc) previewToc.classList.add('hidden');
                        }}
                    }}, 100);
                    return;
                }}
                
                try {{
                    // 移除front matter后再渲染
                    const contentToRender = removeFrontMatter(fileContent);
                    const frontMatterInfo = getFrontMatterInfo(fileContent);
                    // 使用新的解析函数，在解析时直接标记行号（传入 front matter 偏移量）
                    const htmlContent = parseMarkdownWithLineNumbers(contentToRender, frontMatterInfo.contentStart);
                    previewContent.innerHTML = htmlContent;
                    
                    // 等待DOM更新完成
                    setTimeout(() => {{
                        try {{
                            // 识别并美化链接
                            enhanceLinks(previewContent);
                            
                            // 生成目录导航（优先）
                            if (previewToc) {{
                                generateTOC(previewContent, previewToc);
                            }}
                            
                            // 为预览元素添加双击编辑功能
                            if (permission === 'edit') {{
                                setupInlineEditing(previewContent);
                            }}
                            
                            // 为预览元素添加点击事件，跳转到编辑器对应位置（如果有 Monaco Editor）
                            if (permission === 'edit') {{
                                setupPreviewClickToEditor(previewContent);
                            }}
                        }} catch (error) {{
                            console.error('Error in post-render processing:', error);
                        }}
                    }}, 10);
                }} catch (error) {{
                    console.error('Error parsing markdown:', error);
                    previewContent.innerHTML = '<div style="padding: 20px; color: #d73a49;">解析 Markdown 时出错：' + error.message + '</div>';
                    if (previewToc) previewToc.classList.add('hidden');
                }}
            }}
        }}
        
        // 初始化 Monaco Editor
        function initMonacoEditor(content) {{
            require.config({{ paths: {{ vs: 'https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs' }} }});
            require(['vs/editor/editor.main'], function() {{
                const editorContainer = document.getElementById('monacoEditor');
                if (!editorContainer) return;
                
                // 如果编辑器已存在，更新内容
                if (monacoEditor) {{
                    monacoEditor.setValue(content || '');
                    return;
                }}
                
                // 创建 Monaco Editor 实例
                monacoEditor = monaco.editor.create(editorContainer, {{
                    value: content || '',
                    language: 'markdown',
                    theme: 'vs-dark',
                    automaticLayout: true,
                    minimap: {{ enabled: true }},
                    lineNumbers: 'on',
                    scrollBeyondLastLine: false,
                    wordWrap: 'on',
                    fontSize: 14,
                    fontFamily: "'Monaco', 'Menlo', 'Courier New', monospace",
                    lineHeight: 1.6,
                    padding: {{ top: 16, bottom: 16 }},
                    renderWhitespace: 'selection',
                    tabSize: 2,
                    insertSpaces: true
                }});
                
                // 监听内容变化，自动保存
                if (permission === 'edit') {{
                    monacoEditor.onDidChangeModelContent(function() {{
                        const newContent = monacoEditor.getValue();
                        fileContent = newContent;
                        
                        // 更新预览（实时）
                        updatePreviewFromEditor(newContent);
                        
                        // 自动保存（延迟保存，避免频繁请求）
                        if (saveTimeout) {{
                            clearTimeout(saveTimeout);
                        }}
                        saveTimeout = setTimeout(() => {{
                            autoSaveFile();
                        }}, 1500);
                    }});
                    
                    // 监听编辑器失去焦点，立即保存
                    editorContainer.addEventListener('blur', function(e) {{
                        setTimeout(function() {{
                            if (document.activeElement !== editorContainer && !editorContainer.contains(document.activeElement)) {{
                                if (saveTimeout) {{
                                    clearTimeout(saveTimeout);
                                    saveTimeout = null;
                                }}
                                autoSaveFile();
                            }}
                        }}, 100);
                    }}, true);
                }}
            }});
        }}
        
        // 从编辑器更新预览
        function updatePreviewFromEditor(content) {{
            const previewContent = document.getElementById('previewContent');
            const previewToc = document.getElementById('previewToc');
            if (!previewContent) return;
            
            // 移除front matter后再渲染
            const contentToRender = removeFrontMatter(content);
            const frontMatterInfo = getFrontMatterInfo(content);
            
            // 使用新的解析函数，在解析时直接标记行号
            previewContent.innerHTML = parseMarkdownWithLineNumbers(contentToRender, frontMatterInfo.contentStart);
            
            // 等待DOM更新完成
            setTimeout(() => {{
                try {{
                    // 识别并美化链接
                    enhanceLinks(previewContent);
                    
                    // 生成目录导航（优先）
                    if (previewToc) {{
                        generateTOC(previewContent, previewToc);
                    }}
                    
                    // 为预览元素添加双击编辑功能
                    if (permission === 'edit') {{
                        setupInlineEditing(previewContent);
                    }}
                    
                    // 为预览元素添加点击事件，跳转到编辑器对应位置（如果有 Monaco Editor）
                    if (permission === 'edit') {{
                        setupPreviewClickToEditor(previewContent);
                    }}
                }} catch (error) {{
                    console.error('Error in post-render processing:', error);
                }}
            }}, 10);
        }}
        
        // 设置预览点击跳转到编辑器
        function setupPreviewClickToEditor(container) {{
            // 为所有有行号标记的元素添加点击事件
            const elements = container.querySelectorAll('[data-line-start]');
            elements.forEach(element => {{
                element.style.cursor = 'pointer';
                element.style.transition = 'background-color 0.2s';
                element.addEventListener('click', function(e) {{
                    e.stopPropagation();
                    const lineNumber = parseInt(this.getAttribute('data-line-start'));
                    if (lineNumber > 0) {{
                        // 切换到Markdown tab
                        switchView('markdown');
                        
                        // 等待编辑器初始化后跳转
                        setTimeout(() => {{
                            if (monacoEditor) {{
                                // 跳转到编辑器对应行
                                monacoEditor.setPosition({{ lineNumber: lineNumber, column: 1 }});
                                monacoEditor.revealLineInCenter(lineNumber);
                                monacoEditor.focus();
                                
                                // 高亮当前行（使用 Monaco Editor 的装饰 API）
                                if (typeof monaco !== 'undefined' && monaco.Range) {{
                                    const decorations = monacoEditor.deltaDecorations([], [{{
                                        range: new monaco.Range(lineNumber, 1, lineNumber, 1),
                                        options: {{
                                            isWholeLine: true,
                                            className: 'monaco-line-highlight',
                                            glyphMarginClassName: 'monaco-line-highlight-glyph'
                                        }}
                                    }}]);
                                    
                                    // 3秒后清除高亮
                                    setTimeout(() => {{
                                        monacoEditor.deltaDecorations(decorations, []);
                                    }}, 3000);
                                }}
                            }}
                        }}, 100);
                    }}
                }});
            }});
        }}
        
        function generateTOC(contentElement, tocElement) {{
            // 获取所有标题
            const headings = contentElement.querySelectorAll('h1, h2, h3, h4, h5, h6');
            
            if (headings.length === 0) {{
                tocElement.classList.add('hidden');
                return;
            }}
            
            tocElement.classList.remove('hidden');
            tocElement.innerHTML = '<div class="toc-title">📑 目录</div><ul class="toc-list"></ul>';
            const tocList = tocElement.querySelector('.toc-list');
            
            // 找到可滚动的容器
            function findScrollContainer(element) {{
                let parent = element.parentElement;
                while (parent) {{
                    const style = window.getComputedStyle(parent);
                    const overflowY = style.overflowY || style.overflow;
                    if (overflowY === 'auto' || overflowY === 'scroll') {{
                        return parent;
                    }}
                    if (parent === document.body || parent === document.documentElement) {{
                        return window;
                    }}
                    parent = parent.parentElement;
                }}
                return window;
            }}
            
            const scrollContainer = findScrollContainer(contentElement);
            
            headings.forEach((heading, index) => {{
                // 如果标题已经有 ID（由 renderer 生成），直接使用它
                let id = heading.id;
                if (!id) {{
                    // 基于标题文本生成 ID（与 renderer 完全一致的逻辑）
                    let plainText = heading.textContent.trim();
                    id = plainText.toLowerCase().replace(/[^\\w\\u4e00-\\u9fa5]+/g, '-');
                    // 移除首尾的连字符
                    id = id.replace(/^-+|-+$/g, '');
                    
                    // 确保 ID 唯一
                    let uniqueId = id;
                    let counter = 0;
                    while (document.getElementById(uniqueId)) {{
                        uniqueId = id + '-' + counter;
                        counter++;
                    }}
                    id = uniqueId;
                    heading.id = id;
                }}
                
                // 创建目录项
                const li = document.createElement('li');
                const level = parseInt(heading.tagName.charAt(1));
                li.className = 'toc-item toc-h' + level;
                
                const link = document.createElement('a');
                link.href = '#' + id;
                link.className = 'toc-link';
                link.textContent = heading.textContent.trim();
                link.onclick = function(e) {{
                    e.preventDefault();
                    
                    // 等待一小段时间确保 DOM 完全渲染
                    setTimeout(() => {{
                        // 重新查找标题元素（确保获取最新的 DOM 元素）
                        const targetHeading = document.getElementById(id);
                        if (!targetHeading) {{
                            console.error('无法找到标题元素，ID:', id);
                            return;
                        }}
                        
                        // 获取标题相对于文档的位置（使用 offsetTop 累加）
                        function getElementTop(element) {{
                            let top = 0;
                            let current = element;
                            while (current) {{
                                top += current.offsetTop;
                                current = current.offsetParent;
                            }}
                            return top;
                        }}
                        
                        // 如果滚动容器是 window，计算相对于文档的位置
                        if (scrollContainer === window) {{
                            // 计算目标滚动位置：标题相对于文档的位置 - 偏移量
                            const headerHeight = 0; // 可以根据实际固定头部高度调整
                            const offset = 80; // 偏移量，确保标题不会被遮挡
                            const targetScrollTop = getElementTop(targetHeading) - headerHeight - offset;
                            
                            // 平滑滚动到目标位置
                            window.scrollTo({{
                                top: Math.max(0, targetScrollTop),
                                behavior: 'smooth'
                            }});
                        }} else {{
                            // 计算标题相对于滚动容器的位置
                            const containerTop = getElementTop(scrollContainer);
                            const headingTop = getElementTop(targetHeading);
                            const scrollTop = scrollContainer.scrollTop || 0;
                            
                            // 计算目标滚动位置（标题相对于容器的位置，减去偏移量）
                            const offset = 20; // 偏移量
                            const targetScrollTop = headingTop - containerTop - offset;
                            
                            // 平滑滚动到目标位置
                            scrollContainer.scrollTo({{
                                top: Math.max(0, targetScrollTop),
                                behavior: 'smooth'
                            }});
                        }}
                        
                        // 更新活动状态
                        document.querySelectorAll('.toc-link').forEach(l => l.classList.remove('active'));
                        link.classList.add('active');
                    }}, 50);
                }};
                
                li.appendChild(link);
                tocList.appendChild(li);
            }});
            
            // 监听滚动，更新活动状态
            let ticking = false;
            const scrollTarget = scrollContainer === window ? window : scrollContainer;
            if (scrollTarget) {{
                scrollTarget.addEventListener('scroll', function() {{
                    if (!ticking) {{
                        window.requestAnimationFrame(function() {{
                            updateActiveTOCItem(headings);
                            ticking = false;
                        }});
                        ticking = true;
                    }}
                }});
            }}
        }}
        
        function updateActiveTOCItem(headings) {{
            const tocLinks = document.querySelectorAll('.toc-link');
            let activeIndex = -1;
            
            // 找到当前可见的第一个标题
            for (let i = 0; i < headings.length; i++) {{
                const rect = headings[i].getBoundingClientRect();
                if (rect.top >= 0 && rect.top < 200) {{
                    activeIndex = i;
                    break;
                }}
            }}
            
            // 如果没有找到，使用最后一个标题
            if (activeIndex === -1 && headings.length > 0) {{
                const lastRect = headings[headings.length - 1].getBoundingClientRect();
                if (lastRect.top < window.innerHeight) {{
                    activeIndex = headings.length - 1;
                }}
            }}
            
            // 更新活动状态
            tocLinks.forEach((link, index) => {{
                if (index === activeIndex) {{
                    link.classList.add('active');
                    // 自动滚动到可见区域（确保选中的目录项可见）
                    const tocElement = link.closest('.preview-toc');
                    if (tocElement) {{
                        const linkRect = link.getBoundingClientRect();
                        const tocRect = tocElement.getBoundingClientRect();
                        // 如果链接不在可见区域，滚动到可见
                        if (linkRect.top < tocRect.top || linkRect.bottom > tocRect.bottom) {{
                            link.scrollIntoView({{ behavior: 'smooth', block: 'nearest' }});
                        }}
                    }}
                }} else {{
                    link.classList.remove('active');
                }}
            }});
        }}
        
        function escapeHtml(text) {{
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }}
        
        // ========== 渲染后处理相关函数（必须在 parseMarkdownWithLineNumbers 之前定义）==========
        
        // 查找标题位置
        function findHeadingPosition(element, markdownLines, level) {{
            const headingText = element.textContent.trim();
            if (!headingText) return null;
            
            // 创建标题模式（支持 # 后面有空格或没有空格）
            const headingPattern = new RegExp(`^#{{${{level}}}}\\s*(.+)$`);
            
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                const match = line.match(headingPattern);
                if (match) {{
                    const markdownText = match[1].trim();
                    if (!markdownText) continue;
                    
                    // 去除 markdown 格式后比较（保留 emoji 和其他 Unicode 字符）
                    const normalizedMarkdown = markdownText.replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                                           .replace(/\\*([^*]+)\\*/g, '$1')
                                                           .replace(/`([^`]+)`/g, '$1')
                                                           .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                                           .replace(/\\s+/g, ' ')
                                                           .trim();
                    const normalizedElement = headingText.replace(/\\s+/g, ' ').trim();
                    
                    // 更宽松的匹配：检查是否完全匹配，或者互相包含（处理 emoji 等特殊字符）
                    if (normalizedMarkdown === normalizedElement || 
                        normalizedMarkdown.includes(normalizedElement) ||
                        normalizedElement.includes(normalizedMarkdown) ||
                        // 如果文本长度足够，检查前20个字符是否匹配（处理 emoji 位置差异）
                        (normalizedMarkdown.length > 10 && normalizedElement.length > 10 &&
                         (normalizedMarkdown.substring(0, Math.min(20, normalizedMarkdown.length)) === normalizedElement.substring(0, Math.min(20, normalizedElement.length)) ||
                          normalizedMarkdown.substring(Math.max(0, normalizedMarkdown.length - 20)) === normalizedElement.substring(Math.max(0, normalizedElement.length - 20))))) {{
                        return {{ start: i, end: i }};
                    }}
                }}
            }}
            return null;
        }}
        
        // 查找段落位置
        function findParagraphPosition(element, markdownLines, paragraphIndex) {{
            const paragraphText = element.textContent.trim();
            if (!paragraphText) return null;
            
            // 查找非空行，且不是标题、列表、代码块等
            let foundCount = 0;
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                
                // 跳过空行、标题、列表、代码块等
                if (!line || 
                    line.startsWith('#') || 
                    line.startsWith('- ') || 
                    line.startsWith('* ') || 
                    line.startsWith('+ ') || 
                    /^\\d+\\.\\s+/.test(line) ||
                    line.startsWith('>') ||
                    line.startsWith('```') ||
                    line.includes('|')) {{
                    continue;
                }}
                
                // 检查是否匹配
                const normalizedLine = line.replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                           .replace(/\\*([^*]+)\\*/g, '$1')
                                           .replace(/`([^`]+)`/g, '$1')
                                           .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                           .trim();
                const normalizedElement = paragraphText.replace(/\\s+/g, ' ').trim();
                
                if (normalizedLine === normalizedElement || 
                    normalizedLine.includes(normalizedElement.substring(0, 20)) ||
                    normalizedElement.includes(normalizedLine.substring(0, 20))) {{
                    if (foundCount === paragraphIndex) {{
                        return {{ start: i, end: i }};
                    }}
                    foundCount++;
                }}
            }}
            return null;
        }}
        
        // 查找列表位置（渲染后处理版本，改进匹配逻辑）
        function findListPositionPostRender(element, markdownLines, isOrdered) {{
            const firstLi = element.querySelector('li');
            if (!firstLi) return null;
            
            // 获取第一个列表项的文本（去除所有格式）
            const firstLiText = firstLi.textContent.trim();
            if (!firstLiText) return null;
            
            // 获取所有列表项的文本（用于更准确的匹配）
            const allListItems = Array.from(element.querySelectorAll('li')).map(li => li.textContent.trim());
            
            // 查找第一个列表项
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                const listPattern = isOrdered ? /^(\\d+)\\.\\s+(.+)$/ : /^[-*+]\\s+(.+)$/;
                const match = line.match(listPattern);
                
                if (match) {{
                    // 对于有序列表：match[1] 是数字，match[2] 是文本
                    // 对于无序列表：match[1] 是文本
                    const listItemText = isOrdered ? match[2] : match[1];
                    if (!listItemText) continue;
                    
                    // 规范化文本（去除 markdown 格式）
                    const normalizedListItem = listItemText.trim()
                        .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                        .replace(/\\*([^*]+)\\*/g, '$1')
                        .replace(/`([^`]+)`/g, '$1')
                        .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                        .replace(/\\s+/g, ' ');
                    const normalizedFirstLi = firstLiText.replace(/\\s+/g, ' ').trim();
                    
                    // 更宽松的匹配：检查前20个字符是否匹配，或者检查是否包含关键文本
                    const matchLength = Math.min(20, Math.min(normalizedListItem.length, normalizedFirstLi.length));
                    if (matchLength > 0 && (
                        normalizedListItem.substring(0, matchLength) === normalizedFirstLi.substring(0, matchLength) ||
                        normalizedListItem.includes(normalizedFirstLi.substring(0, Math.min(15, normalizedFirstLi.length))) ||
                        normalizedFirstLi.includes(normalizedListItem.substring(0, Math.min(15, normalizedListItem.length)))
                    )) {{
                        // 找到列表开始，向后扩展找到列表结束
                        let listStart = i;
                        let listEnd = i;
                        
                        // 向前查找：可能列表前面有空行
                        while (listStart > 0 && markdownLines[listStart - 1].trim() === '') {{
                            listStart--;
                        }}
                        
                        // 向后查找：找到所有列表行
                        while (listEnd < markdownLines.length - 1) {{
                            const nextLine = markdownLines[listEnd + 1];
                            const nextLineTrimmed = nextLine.trim();
                            
                            const isNextListLine = isOrdered ? /^\\d+\\.\\s+/.test(nextLineTrimmed) :
                                                             /^[-*+]\\s+/.test(nextLineTrimmed);
                            const isIndented = nextLineTrimmed === '' || 
                                              nextLine.startsWith('  ') || 
                                              nextLine.startsWith('\\t');
                            
                            if (isNextListLine || isIndented) {{
                                listEnd++;
                            }} else {{
                                break;
                            }}
                        }}
                        
                        // 验证：检查找到的列表区域是否包含多个列表项（提高准确性）
                        const listContent = markdownLines.slice(listStart, listEnd + 1).join('\\n');
                        let listItemCount = 0;
                        for (let j = listStart; j <= listEnd; j++) {{
                            const line = markdownLines[j].trim();
                            if ((isOrdered && /^\\d+\\.\\s+/.test(line)) || (!isOrdered && /^[-*+]\\s+/.test(line))) {{
                                listItemCount++;
                            }}
                        }}
                        
                        // 如果找到的列表项数量与 DOM 中的列表项数量匹配（或接近），认为匹配成功
                        if (listItemCount >= Math.min(allListItems.length, 2)) {{
                            return {{ start: listStart, end: listEnd }};
                        }}
                    }}
                }}
            }}
            
            // 如果精确匹配失败，尝试更宽松的匹配：只匹配第一个列表项的前10个字符
            if (firstLiText.length > 10) {{
                const searchText = firstLiText.substring(0, 10);
                for (let i = 0; i < markdownLines.length; i++) {{
                    const line = markdownLines[i].trim();
                    const listPattern = isOrdered ? /^\\d+\\.\\s+(.+)$/ : /^[-*+]\\s+(.+)$/;
                    const match = line.match(listPattern);
                    
                    if (match) {{
                        const listItemText = isOrdered ? match[2] : match[1];
                        if (listItemText && listItemText.includes(searchText)) {{
                            let listStart = i;
                            let listEnd = i;
                            
                            while (listEnd < markdownLines.length - 1) {{
                                const nextLine = markdownLines[listEnd + 1].trim();
                                const isNextListLine = isOrdered ? /^\\d+\\.\\s+/.test(nextLine) :
                                                             /^[-*+]\\s+/.test(nextLine);
                                if (isNextListLine || nextLine === '') {{
                                    listEnd++;
                                }} else {{
                                    break;
                                }}
                            }}
                            
                            return {{ start: listStart, end: listEnd }};
                        }}
                    }}
                }}
            }}
            
            return null;
        }}
        
        // 查找表格位置（渲染后处理版本，改进匹配逻辑）
        function findTablePositionPostRender(element, markdownLines) {{
            // 获取表格的所有单元格文本
            const allCells = element.querySelectorAll('th, td');
            if (allCells.length === 0) return null;
            
            // 提取所有单元格的文本（去除空白和换行）
            const cellTexts = Array.from(allCells).map(cell => {{
                return cell.textContent.trim().replace(/\\s+/g, ' ');
            }}).filter(text => text.length > 0);
            
            if (cellTexts.length === 0) return null;
            
            // 使用前几个单元格的文本进行匹配（更可靠）
            const searchTexts = cellTexts.slice(0, Math.min(3, cellTexts.length));
            
            // 查找包含 | 的行
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                if (!line.includes('|')) continue;
                
                // 检查这一行是否包含表格的单元格文本
                let matches = false;
                for (const searchText of searchTexts) {{
                    if (searchText.length > 0 && line.includes(searchText.substring(0, Math.min(15, searchText.length)))) {{
                        matches = true;
                        break;
                    }}
                }}
                
                if (matches) {{
                    // 找到表格开始，向后扩展找到表格结束
                    let tableStart = i;
                    let tableEnd = i;
                    
                    // 向前查找空行（最多向前3行）
                    let forwardCount = 0;
                    while (tableStart > 0 && forwardCount < 3 && markdownLines[tableStart - 1].trim() === '') {{
                        tableStart--;
                        forwardCount++;
                    }}
                    
                    // 向后查找所有表格行（包括分隔行和空行）
                    while (tableEnd < markdownLines.length - 1) {{
                        const nextLine = markdownLines[tableEnd + 1];
                        const nextLineTrimmed = nextLine.trim();
                        
                        // 如果是表格行（包含 |）或者是空行，继续
                        if (nextLineTrimmed.includes('|') || nextLineTrimmed === '') {{
                            tableEnd++;
                        }} else {{
                            // 如果下一行不是表格行，检查是否是表格内的空行（最多允许1个空行）
                            if (tableEnd + 2 < markdownLines.length) {{
                                const nextNextLine = markdownLines[tableEnd + 2].trim();
                                if (nextNextLine.includes('|')) {{
                                    tableEnd++;
                                }} else {{
                                    break;
                                }}
                            }} else {{
                                break;
                            }}
                        }}
                    }}
                    
                    // 验证：检查找到的表格区域是否真的包含我们查找的文本
                    const tableContent = markdownLines.slice(tableStart, tableEnd + 1).join('\\n');
                    let foundMatch = false;
                    for (const searchText of searchTexts) {{
                        if (tableContent.includes(searchText.substring(0, Math.min(10, searchText.length)))) {{
                            foundMatch = true;
                            break;
                        }}
                    }}
                    
                    if (foundMatch) {{
                        return {{ start: tableStart, end: tableEnd }};
                    }}
                }}
            }}
            
            // 如果精确匹配失败，尝试更宽松的匹配
            // 只使用第一个单元格的文本
            if (cellTexts.length > 0) {{
                const firstCellText = cellTexts[0];
                for (let i = 0; i < markdownLines.length; i++) {{
                    const line = markdownLines[i].trim();
                    if (line.includes('|') && firstCellText.length > 0 && line.includes(firstCellText.substring(0, Math.min(10, firstCellText.length)))) {{
                        let tableStart = i;
                        let tableEnd = i;
                        
                        // 向后查找所有表格行
                        while (tableEnd < markdownLines.length - 1) {{
                            const nextLine = markdownLines[tableEnd + 1].trim();
                            if (nextLine.includes('|') || nextLine === '') {{
                                tableEnd++;
                            }} else {{
                                break;
                            }}
                        }}
                        
                        return {{ start: tableStart, end: tableEnd }};
                    }}
                }}
            }}
            
            return null;
        }}
        
        // 查找代码块位置（渲染后处理版本）
        function findCodePositionPostRender(element, markdownLines) {{
            const codeText = element.textContent.trim();
            if (!codeText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {{
                if (markdownLines[i].includes('```')) {{
                    let codeStart = i;
                    let codeEnd = i;
                    
                    // 查找代码块结束
                    for (let j = i + 1; j < markdownLines.length; j++) {{
                        if (markdownLines[j].includes('```')) {{
                            codeEnd = j;
                            break;
                        }}
                    }}
                    
                    // 检查代码块内容是否匹配
                    const codeBlockContent = markdownLines.slice(codeStart, codeEnd + 1).join('\\n');
                    if (codeBlockContent.includes(codeText.substring(0, 50))) {{
                        return {{ start: codeStart, end: codeEnd }};
                    }}
                }}
            }}
            return null;
        }}
        
        // 查找引用位置（渲染后处理版本）
        function findBlockquotePositionPostRender(element, markdownLines) {{
            const quoteText = element.textContent.trim();
            if (!quoteText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                if (line.startsWith('>')) {{
                    const quoteContent = line.substring(1).trim();
                    if (quoteContent.includes(quoteText.substring(0, 20))) {{
                        let quoteStart = i;
                        let quoteEnd = i;
                        
                        // 向后扩展找到引用结束
                        while (quoteEnd < markdownLines.length - 1) {{
                            const nextLine = markdownLines[quoteEnd + 1].trim();
                            if (nextLine.startsWith('>') || (nextLine === '' && quoteEnd + 2 < markdownLines.length)) {{
                                quoteEnd++;
                            }} else {{
                                break;
                            }}
                        }}
                        
                        return {{ start: quoteStart, end: quoteEnd }};
                    }}
                }}
            }}
            return null;
        }}
        
        // 查找列表项位置（渲染后处理版本）
        function findListItemPositionPostRender(element, markdownLines) {{
            const liText = element.textContent.trim();
            if (!liText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                const listPattern = /^[-*+]\\s+(.+)$|^(\\d+)\\.\\s+(.+)$/;
                const match = line.match(listPattern);
                
                if (match) {{
                    const listItemText = match[1] || match[3];
                    const normalizedListItem = listItemText.trim()
                        .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                        .replace(/\\*([^*]+)\\*/g, '$1')
                        .replace(/`([^`]+)`/g, '$1')
                        .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1');
                    const normalizedLi = liText.replace(/\\s+/g, ' ').trim();
                    
                    if (normalizedListItem.includes(normalizedLi.substring(0, 20)) ||
                        normalizedLi.includes(normalizedListItem.substring(0, 20))) {{
                        return {{ start: i, end: i }};
                    }}
                }}
            }}
            return null;
        }}
        
        // 通用查找（用于其他元素）
        function findGenericPositionPostRender(element, markdownLines) {{
            const elementText = element.textContent.trim();
            if (!elementText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                if (line && line.includes(elementText.substring(0, 30))) {{
                    return {{ start: i, end: i }};
                }}
            }}
            return null;
        }}
        
        // 查找元素在 markdown 中的位置（根据元素类型使用不同策略）
        function findElementPositionInMarkdown(element, markdownLines, tagName, elementIndex) {{
            const elementText = element.textContent.trim();
            if (!elementText) return null;
            
            // 根据元素类型使用不同的匹配策略
            switch (tagName) {{
                case 'h1':
                case 'h2':
                case 'h3':
                case 'h4':
                case 'h5':
                case 'h6':
                    return findHeadingPosition(element, markdownLines, parseInt(tagName.charAt(1)));
                    
                case 'p':
                    return findParagraphPosition(element, markdownLines, elementIndex);
                    
                case 'ul':
                case 'ol':
                    return findListPositionPostRender(element, markdownLines, tagName === 'ol');
                    
                case 'li':
                    return findListItemPositionPostRender(element, markdownLines);
                    
                case 'table':
                    return findTablePositionPostRender(element, markdownLines);
                    
                case 'blockquote':
                    return findBlockquotePositionPostRender(element, markdownLines);
                    
                case 'pre':
                case 'code':
                    return findCodePositionPostRender(element, markdownLines);
                    
                default:
                    return findGenericPositionPostRender(element, markdownLines);
            }}
        }}
        
        // 核心函数：为 DOM 元素添加行号（渲染后处理）
        function markElementsWithLineNumbers(container, markdownContent, frontMatterOffset) {{
            try {{
                const markdownLines = markdownContent.split('\\n');
                
                // 定义需要标记的元素类型（优先处理表格和列表，因为它们更容易出错）
                const elementTypes = ['table', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li', 'blockquote', 'pre', 'code'];
                
                elementTypes.forEach(tagName => {{
                    const elements = container.querySelectorAll(tagName);
                    elements.forEach((element, index) => {{
                        // 如果已经有行号，跳过
                        if (element.hasAttribute('data-line-start')) return;
                        
                        // 通过元素内容在 markdown 中查找位置
                        const position = findElementPositionInMarkdown(element, markdownLines, tagName, index);
                        
                        if (position) {{
                            element.setAttribute('data-line-start', position.start + 1 + frontMatterOffset);
                            element.setAttribute('data-line-end', position.end + 1 + frontMatterOffset);
                            element.setAttribute('data-line-method', 'post-render');
                        }} else {{
                            // 如果找不到位置，记录警告（用于调试）
                            if (tagName === 'table' || tagName === 'ul' || tagName === 'ol') {{
                                console.warn(`[markElementsWithLineNumbers] 无法定位 ${{tagName}} 元素位置:`, {{
                                    tag: tagName,
                                    text: element.textContent.substring(0, 50),
                                    index: index
                                }});
                            }}
                        }}
                    }});
                }});
            }} catch (error) {{
                console.error('[markElementsWithLineNumbers] 错误:', error);
                // 不抛出错误，让调用者处理
            }}
        }}
        
        // ========== 渲染后处理相关函数定义结束 ==========
        
        // 专业方案：渲染后处理（参考 Typora）
        // 第一步：正常渲染 Markdown（只保留标题 ID 生成）
        function parseMarkdownWithLineNumbers(markdownContent, frontMatterOffset = 0) {{
            if (typeof marked === 'undefined') {{
                console.error('marked.js is not loaded');
                return '<div style="padding: 20px; color: #d73a49;">错误：Markdown 解析库未加载。</div>';
            }}
            
            try {{
                // 重置标题 ID 跟踪器（用于 generateTOC）
                if (!window._headingIds) window._headingIds = new Map();
                window._headingIds.clear();
                
                // 预处理：将 wiki-style 链接 [[文本]] 转换为 markdown 链接格式
                markdownContent = markdownContent.replace(/\\[\\[([^\\]]+)\\]\\]/g, function(match, linkText) {{
                    const normalizedText = linkText.trim().toLowerCase().replace(/\\s+/g, '-');
                    return `[${{linkText}}](#${{normalizedText}})`;
                }});
                
                // 创建自定义 renderer（只用于标题 ID 生成，保持与 generateTOC 一致）
                const renderer = new marked.Renderer();
                const originalHeading = renderer.heading.bind(renderer);
                
                // 只自定义 heading renderer（用于生成 ID，不影响其他功能）
                renderer.heading = function(text, level) {{
                    // 从 HTML 文本中提取纯文本
                    const tempDiv = document.createElement('div');
                    tempDiv.innerHTML = text;
                    const plainText = tempDiv.textContent || tempDiv.innerText || '';
                    
                    // 生成 ID：与 generateTOC 中的逻辑完全一致
                    let id = plainText.trim().toLowerCase().replace(/[^\\w\\u4e00-\\u9fa5]+/g, '-');
                    id = id.replace(/^-+|-+$/g, '');
                    
                    // 确保 ID 唯一
                    let uniqueId = id;
                    let idCounter = 0;
                    if (!window._headingIds) window._headingIds = new Map();
                    while (window._headingIds.has(uniqueId)) {{
                        uniqueId = id + '-' + idCounter;
                        idCounter++;
                    }}
                    window._headingIds.set(uniqueId, true);
                    
                    return `<h${{level}} id="${{uniqueId}}">${{text}}</h${{level}}>`;
                }};
                
                // 使用标准 marked.parse 渲染（不添加行号）
                marked.setOptions({{
                    renderer: renderer,
                    breaks: true,
                    gfm: true,
                    tables: true,
                    smartLists: true
                }});
                
                const htmlContent = marked.parse(markdownContent);
                
                // 第二步：创建临时 DOM 容器进行渲染后处理
                const tempContainer = document.createElement('div');
                tempContainer.innerHTML = htmlContent;
                
                // 第三步：为所有元素添加行号（渲染后处理）
                markElementsWithLineNumbers(tempContainer, markdownContent, frontMatterOffset);
                
                return tempContainer.innerHTML;
            }} catch (error) {{
                console.error('[parseMarkdownWithLineNumbers] 严重错误:', error);
                console.error('[parseMarkdownWithLineNumbers] 错误堆栈:', error.stack);
                // 尝试返回带错误提示的 HTML，而不是静默失败
                const errorMsg = error.message || '未知错误';
                return '<div style="padding: 20px; color: #d73a49; border: 2px solid #d73a49; border-radius: 4px; background: #fff5f5;">' +
                       '<strong>⚠️ Markdown 解析错误</strong><br>' +
                       '错误信息: ' + escapeHtml(errorMsg) + '<br>' +
                       '<small>请检查控制台获取详细信息，或刷新页面重试。</small>' +
                       '</div>';
            }}
        }}
        
        function enhanceLinks(container) {{
            // 识别并美化链接
            const links = container.querySelectorAll('a');
            links.forEach(link => {{
                const href = link.getAttribute('href');
                if (href) {{
                    // 外部链接：添加外部链接图标
                    if (href.startsWith('http://') || href.startsWith('https://')) {{
                        link.setAttribute('target', '_blank');
                        link.setAttribute('rel', 'noopener noreferrer');
                        // 添加外部链接图标
                        if (!link.querySelector('.external-link-icon')) {{
                            const icon = document.createElement('span');
                            icon.className = 'external-link-icon';
                            icon.innerHTML = ' ↗';
                            icon.style.fontSize = '0.85em';
                            icon.style.opacity = '0.6';
                            link.appendChild(icon);
                        }}
                    }}
                    // 内部链接（包括 wiki-style 链接 [[文本]] 和普通内部链接）
                    if (href.startsWith('#') || href.startsWith('/')) {{
                        link.classList.add('internal-link');
                        // 为 wiki-style 链接添加特殊样式和图标
                        const linkText = link.textContent.trim();
                        // 检查是否是 wiki-style 链接（通过检查原始 markdown 中是否有 [[...]]）
                        if (linkText && !link.querySelector('.wiki-link-icon')) {{
                            const icon = document.createElement('span');
                            icon.className = 'wiki-link-icon';
                            icon.innerHTML = ' 🔗';
                            icon.style.fontSize = '0.85em';
                            icon.style.opacity = '0.6';
                            icon.style.marginLeft = '4px';
                            link.appendChild(icon);
                        }}
                    }}
                }}
            }});
            
            // 处理未识别为链接的 wiki-style 文本（如果 marked.js 没有识别）
            // 查找所有包含 [[...]] 格式的文本节点
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null, false);
            const textNodes = [];
            let node;
            while (node = walker.nextNode()) {{
                if (node.textContent.includes('[[') && node.textContent.includes(']]')) {{
                    textNodes.push(node);
                }}
            }}
            
            textNodes.forEach(textNode => {{
                const parent = textNode.parentNode;
                if (parent.tagName === 'A' || parent.tagName === 'CODE' || parent.tagName === 'PRE') {{
                    return; // 跳过已经是链接或代码块的内容
                }}
                const text = textNode.textContent;
                const wikiLinkRegex = /\\[\\[([^\\]]+)\\]\\]/g;
                if (wikiLinkRegex.test(text)) {{
                    const newHTML = text.replace(/\\[\\[([^\\]]+)\\]\\]/g, '<a href="#$1" class="internal-link wiki-link">$1 🔗</a>');
                    const wrapper = document.createElement('span');
                    wrapper.innerHTML = newHTML;
                    parent.replaceChild(wrapper, textNode);
                }}
            }});
        }}
        
        function showStatus(message, type) {{
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type + ' active';
            setTimeout(() => {{
                status.classList.remove('active');
            }}, 3000);
        }}
        
        async function autoSaveFile() {{
            if (!shareToken || permission !== 'edit') return;
            // 直接使用 fileContent（Monaco Editor 已经更新了它）
            let content = fileContent;
            
            // 如果 Monaco Editor 存在，从编辑器获取最新内容
            if (monacoEditor) {{
                content = monacoEditor.getValue();
                fileContent = content;
            }}
            
            try {{
                const response = await fetch(`/api/share/${{shareToken}}/save`, {{
                    method: 'POST',
                    headers: {{'Content-Type': 'application/json'}},
                    body: JSON.stringify({{content: content}})
                }});
                const data = await response.json();
                if (data.success) {{
                    fileContent = content;
                    showStatus('自动保存成功！', 'success');
                    // 如果当前是预览模式，更新预览内容
                    const renderedBtn = document.getElementById('renderedViewBtn');
                    if (renderedBtn && renderedBtn.classList.contains('active')) {{
                        updatePreviewContent('rendered');
                    }}
                }} else {{
                    showStatus('自动保存失败: ' + (data.message || ''), 'error');
                }}
            }} catch (error) {{
                showStatus('自动保存失败: ' + error.message, 'error');
            }}
        }}
        
        function getFrontMatterInfo(content) {{
            // 获取front matter信息：起始行、结束行、内容
            let frontMatterStart = -1;
            let frontMatterEnd = -1;
            let frontMatterContent = '';
            let contentStart = 0;
            
            if (content.startsWith('---')) {{
                frontMatterStart = 0;
                const endIndex = content.indexOf('---', 3);
                if (endIndex !== -1) {{
                    frontMatterEnd = content.substring(0, endIndex + 3).split('\\n').length - 1;
                    frontMatterContent = content.substring(0, endIndex + 3);
                    // 计算内容开始位置（跳过front matter和可能的空行）
                    const lines = content.split('\\n');
                    contentStart = frontMatterEnd + 1;
                    while (contentStart < lines.length && lines[contentStart].trim() === '') {{
                        contentStart++;
                    }}
                }}
            }}
            
            return {{
                start: frontMatterStart,
                end: frontMatterEnd,
                content: frontMatterContent,
                contentStart: contentStart
            }};
        }}
        
        function markElementLineNumbers(container) {{
            // 为每个HTML元素标记对应的markdown行号
            // 这样双击时可以直接使用行号，而不需要文本匹配
            const markdownLines = fileContent.split('\\n');
            const frontMatterInfo = getFrontMatterInfo(fileContent);
            const contentToRender = removeFrontMatter(fileContent);
            const contentLines = contentToRender.split('\\n');
            
            // 获取所有可编辑元素（包含所有 Markdown 元素）
            const editableElements = container.querySelectorAll(
                'h1, h2, h3, h4, h5, h6, ' +  // 标题
                'p, ' +                        // 段落
                'ul, ol, li, ' +               // 列表
                'blockquote, ' +               // 引用
                'pre, code, ' +                // 代码
                'table, thead, tbody, tr, th, td' // 表格
            );
            
            // 统计标记结果
            let markedCount = 0;
            let failedCount = 0;
            
            editableElements.forEach((element, elementIndex) => {{
                // 如果已经有行号标记，跳过
                if (element.hasAttribute('data-line-start')) {{
                    markedCount++;
                    return;
                }}
                
                const htmlText = element.textContent.trim();
                const tagName = element.tagName.toLowerCase();
                let startIndex = -1;
                let endIndex = -1;
                
                // 辅助函数：文本相似度匹配（用于回退方案）
                function findSimilarLine(searchText, startFrom = 0) {{
                    if (!searchText) return -1;
                    const normalizedSearch = searchText.toLowerCase().replace(/\\s+/g, ' ').substring(0, 50);
                    let bestMatch = -1;
                    let bestScore = 0;
                    
                    for (let i = startFrom; i < contentLines.length; i++) {{
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        const normalizedLine = line.toLowerCase().replace(/\\s+/g, ' ').substring(0, 50);
                        // 计算相似度（简单方法：共同字符数）
                        let commonChars = 0;
                        const minLen = Math.min(normalizedSearch.length, normalizedLine.length);
                        for (let j = 0; j < minLen; j++) {{
                            if (normalizedSearch[j] === normalizedLine[j]) commonChars++;
                        }}
                        const score = commonChars / Math.max(normalizedSearch.length, normalizedLine.length);
                        if (score > bestScore && score > 0.3) {{
                            bestScore = score;
                            bestMatch = i;
                        }}
                    }}
                    return bestMatch >= 0 ? frontMatterInfo.contentStart + bestMatch : -1;
                }}
                
                // 根据元素类型查找对应的markdown行
                if (tagName.startsWith('h')) {{
                    // 标题：查找以对应数量#开头的行
                    const level = parseInt(tagName.charAt(1));
                    const headerPattern = new RegExp('^#{{' + level + '}}\\s+(.+)$');
                    for (let i = 0; i < contentLines.length; i++) {{
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        const matchResult = line.match(headerPattern);
                        if (matchResult) {{
                            const headerText = matchResult[1].trim();
                            // 移除markdown格式后比较纯文本
                            const normalizedHeader = headerText.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                .replace(/\\*([^*]+)\\*/g, '$1')
                                .replace(/`([^`]+)`/g, '$1');
                            const normalizedHtml = htmlText;
                            if (normalizedHeader === normalizedHtml || normalizedHeader.includes(normalizedHtml) || normalizedHtml.includes(normalizedHeader)) {{
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                break;
                            }}
                        }}
                    }}
                }} else if (tagName === 'p') {{
                    // 段落：查找普通文本行
                    for (let i = 0; i < contentLines.length; i++) {{
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        // 跳过特殊格式的行
                        if (line.match(/^[#*>\\-\\d+\\.\\s]/)) continue;
                        // 移除markdown格式后比较
                        const normalizedLine = line.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                            .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                            .replace(/\\*([^*]+)\\*/g, '$1')
                            .replace(/`([^`]+)`/g, '$1');
                        const normalizedHtml = htmlText;
                        if (normalizedLine === normalizedHtml || normalizedLine.includes(normalizedHtml) || normalizedHtml.includes(normalizedLine)) {{
                            startIndex = frontMatterInfo.contentStart + i;
                            endIndex = startIndex;
                            // 查找连续的段落行
                            for (let j = i + 1; j < contentLines.length; j++) {{
                                const nextLine = contentLines[j].trim();
                                if (nextLine === '' || nextLine.match(/^[#*>\\-\\d+\\.\\s]/)) break;
                                endIndex = frontMatterInfo.contentStart + j;
                            }}
                            break;
                        }}
                    }}
                }} else if (tagName === 'li') {{
                    // 列表项：查找以-、*或数字开头的行
                    const listPattern = /^[\\-*]\\s+(.+)$|^\\d+\\.\\s+(.+)$/;
                    for (let i = 0; i < contentLines.length; i++) {{
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        const matchResult = line.match(listPattern);
                        if (matchResult) {{
                            const content = (matchResult[1] || matchResult[2]).trim();
                            const normalizedContent = content.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                .replace(/\\*([^*]+)\\*/g, '$1')
                                .replace(/`([^`]+)`/g, '$1');
                            const normalizedHtml = htmlText;
                            if (normalizedContent === normalizedHtml || normalizedContent.includes(normalizedHtml) || normalizedHtml.includes(normalizedContent)) {{
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                break;
                            }}
                        }}
                    }}
                }} else if (tagName === 'blockquote') {{
                    // 引用：查找以>开头的行
                    for (let i = 0; i < contentLines.length; i++) {{
                        const line = contentLines[i].trim();
                        if (line.startsWith('>')) {{
                            startIndex = frontMatterInfo.contentStart + i;
                            endIndex = startIndex;
                            // 查找连续的引用行
                            for (let j = i + 1; j < contentLines.length; j++) {{
                                const nextLine = contentLines[j].trim();
                                if (nextLine.startsWith('>') || (nextLine === '' && j < contentLines.length - 1 && contentLines[j + 1].trim().startsWith('>'))) {{
                                    endIndex = frontMatterInfo.contentStart + j;
                                }} else {{
                                    break;
                                }}
                            }}
                            break;
                        }}
                    }}
                }} else if (tagName === 'ul' || tagName === 'ol') {{
                    // 列表：查找整个列表块
                    const listItems = element.querySelectorAll('li');
                    if (listItems.length > 0) {{
                        const firstItem = listItems[0];
                        const firstItemText = firstItem.textContent.trim();
                        for (let i = 0; i < contentLines.length; i++) {{
                            const line = contentLines[i].trim();
                            if (line.match(/^[\\-*]\\s+|^\\d+\\.\\s+/) && line.includes(firstItemText)) {{
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                // 找到列表结束位置
                                for (let j = i + 1; j < contentLines.length; j++) {{
                                    const nextLine = contentLines[j].trim();
                                    if (nextLine === '' || (!nextLine.match(/^[\\-*]\\s+|^\\d+\\.\\s+|^\\s+/) && !nextLine.startsWith('  '))) {{
                                        endIndex = frontMatterInfo.contentStart + j - 1;
                                        break;
                                    }}
                                    endIndex = frontMatterInfo.contentStart + j;
                                }}
                                break;
                            }}
                        }}
                    }}
                }} else if (tagName === 'pre' || tagName === 'code') {{
                    // 代码块：查找整个代码块
                    const codeText = element.textContent;
                    for (let i = 0; i < contentLines.length; i++) {{
                        if (contentLines[i].includes('```')) {{
                            let codeStart = i;
                            let codeEnd = i;
                            for (let j = i + 1; j < contentLines.length; j++) {{
                                if (contentLines[j].includes('```')) {{
                                    codeEnd = j;
                                    break;
                                }}
                            }}
                            if (codeEnd > codeStart) {{
                                const codeBlockContent = contentLines.slice(codeStart, codeEnd + 1).join('\\n');
                                if (codeBlockContent.includes(codeText)) {{
                                    startIndex = frontMatterInfo.contentStart + codeStart;
                                    endIndex = frontMatterInfo.contentStart + codeEnd;
                                    break;
                                }}
                            }}
                        }}
                    }}
                }}
                
                // 如果精确匹配失败，使用模糊匹配作为回退
                if (startIndex < 0 && htmlText) {{
                    // 尝试模糊匹配：查找包含相似文本的行
                    const fuzzyMatch = findSimilarLine(htmlText);
                    if (fuzzyMatch >= 0) {{
                        startIndex = fuzzyMatch;
                        endIndex = startIndex;
                    }}
                }}
                
                // 如果仍然找不到，使用位置估算（基于元素在DOM中的位置）
                if (startIndex < 0) {{
                    // 计算元素在容器中的相对位置
                    const allElements = Array.from(container.querySelectorAll('h1, h2, h3, h4, h5, h6, p, li, blockquote, td, pre, code, ul, ol'));
                    const elementPosition = allElements.indexOf(element);
                    const totalElements = allElements.length;
                    
                    if (totalElements > 0 && elementPosition >= 0) {{
                        // 根据元素位置估算行号（假设元素大致均匀分布）
                        const estimatedLine = Math.floor((elementPosition / totalElements) * contentLines.length);
                        startIndex = frontMatterInfo.contentStart + Math.max(0, Math.min(estimatedLine, contentLines.length - 1));
                        endIndex = startIndex;
                    }}
                }}
                
                // 标记行号（即使是通过估算得到的）
                if (startIndex >= 0) {{
                    element.setAttribute('data-line-start', startIndex);
                    element.setAttribute('data-line-end', endIndex >= startIndex ? endIndex : startIndex);
                    // 判断标记方法：如果是在精确匹配后通过模糊匹配或估算得到的，标记为相应方法
                    let method = 'matched';
                    if (startIndex >= 0) {{
                        // 检查是否是通过估算得到的（通过检查是否在估算逻辑中设置）
                        const allElements = Array.from(container.querySelectorAll('h1, h2, h3, h4, h5, h6, p, li, blockquote, td, pre, code, ul, ol'));
                        const elementPosition = allElements.indexOf(element);
                        if (elementPosition >= 0 && allElements.length > 0) {{
                            const estimatedLine = Math.floor((elementPosition / allElements.length) * contentLines.length);
                            const estimatedIndex = frontMatterInfo.contentStart + Math.max(0, Math.min(estimatedLine, contentLines.length - 1));
                            if (Math.abs(startIndex - estimatedIndex) < 3) {{
                                method = 'estimated';
                            }}
                        }}
                    }}
                    element.setAttribute('data-line-method', method);
                    markedCount++;
                }} else {{
                    failedCount++;
                    // 即使失败也标记一个默认值，避免双击时报错
                    const defaultLine = frontMatterInfo.contentStart + Math.floor(contentLines.length / 2);
                    element.setAttribute('data-line-start', defaultLine);
                    element.setAttribute('data-line-end', defaultLine);
                    element.setAttribute('data-line-method', 'fallback');
                }}
            }});
            
            // 调试信息（开发环境）
            if (failedCount > 0) {{
                console.log(`[行号标记] 成功: ${{markedCount}}, 失败: ${{failedCount}}, 总计: ${{editableElements.length}}`);
            }}
        }}
        
        // 统一的跳转到编辑器函数
        function jumpToEditorAtLine(element) {{
            // 获取行号（优先从当前元素，否则从父元素）
            let lineNumber = null;
            
            // 策略1：从当前元素获取行号
            if (element.hasAttribute('data-line-start')) {{
                lineNumber = parseInt(element.getAttribute('data-line-start'));
            }}
            // 策略2：从父元素获取行号
            else {{
                let parent = element.parentElement;
                let depth = 0;
                const maxDepth = 5;
                
                while (parent && parent !== document.body && depth < maxDepth) {{
                    if (parent.hasAttribute('data-line-start')) {{
                        lineNumber = parseInt(parent.getAttribute('data-line-start'));
                        break;
                    }}
                    parent = parent.parentElement;
                    depth++;
                }}
            }}
            
            // 策略3：通过内容查找位置
            if (!lineNumber || lineNumber <= 0) {{
                const markdownLines = fileContent.split('\\n');
                const position = findMarkdownPositionByElement(element, markdownLines);
                if (position) {{
                    lineNumber = position.start + 1; // 转换为1-based行号
                }}
            }}
            
            if (lineNumber && lineNumber > 0) {{
                // 切换到Markdown tab
                switchView('markdown');
                
                // 等待编辑器初始化后跳转
                setTimeout(() => {{
                    if (monacoEditor) {{
                        // 跳转到编辑器对应行
                        monacoEditor.setPosition({{ lineNumber: lineNumber, column: 1 }});
                        monacoEditor.revealLineInCenter(lineNumber);
                        monacoEditor.focus();
                        
                        // 高亮当前行（使用 Monaco Editor 的装饰 API）
                        if (typeof monaco !== 'undefined' && monaco.Range) {{
                            const decorations = monacoEditor.deltaDecorations([], [{{
                                range: new monaco.Range(lineNumber, 1, lineNumber, 1),
                                options: {{
                                    isWholeLine: true,
                                    className: 'monaco-line-highlight',
                                    glyphMarginClassName: 'monaco-line-highlight-glyph'
                                }}
                            }}]);
                            
                            // 3秒后清除高亮
                            setTimeout(() => {{
                                monacoEditor.deltaDecorations(decorations, []);
                            }}, 3000);
                        }}
                    }} else {{
                        // 如果编辑器还没初始化，等待一下再试
                        setTimeout(() => {{
                            if (monacoEditor) {{
                                monacoEditor.setPosition({{ lineNumber: lineNumber, column: 1 }});
                                monacoEditor.revealLineInCenter(lineNumber);
                                monacoEditor.focus();
                            }}
                        }}, 500);
                    }}
                }}, 100);
            }} else {{
                // 如果无法定位，至少切换到 Markdown 视图
                switchView('markdown');
                showStatus('无法定位内容位置，已切换到 Markdown 模式', 'info');
            }}
        }}
        
        function setupInlineEditing(container) {{
            if (permission !== 'edit') return;
            
            // 为每个可编辑元素添加双击事件（包含所有 Markdown 元素）
            const editableElements = container.querySelectorAll(
                'h1, h2, h3, h4, h5, h6, ' +  // 标题
                'p, ' +                        // 段落
                'ul, ol, li, ' +               // 列表
                'blockquote, ' +               // 引用
                'pre, code, ' +                // 代码
                'table, thead, tbody, tr, th, td' // 表格
            );
            
            editableElements.forEach((element) => {{
                // 添加双击事件和视觉提示
                element.style.cursor = 'pointer';
                element.title = '双击跳转到 Markdown 编辑器';
                
                // 添加鼠标悬停效果（让用户知道可编辑区域）
                element.style.transition = 'background-color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease';
                element.style.borderRadius = '3px';
                
                // 鼠标进入：高亮显示
                element.addEventListener('mouseenter', function(e) {{
                    e.stopPropagation();
                    // 根据元素类型设置不同的悬停效果
                    const tagName = this.tagName.toLowerCase();
                    if (tagName === 'table') {{
                        this.style.backgroundColor = '#f0f8ff';
                        this.style.border = '2px solid #4a90e2';
                        this.style.boxShadow = '0 2px 8px rgba(74, 144, 226, 0.3)';
                    }} else if (tagName === 'ul' || tagName === 'ol') {{
                        this.style.backgroundColor = '#fff9e6';
                        this.style.border = '2px solid #ffc107';
                        this.style.boxShadow = '0 2px 8px rgba(255, 193, 7, 0.3)';
                    }} else if (tagName === 'th' || tagName === 'td') {{
                        this.style.backgroundColor = '#e3f2fd';
                        this.style.border = '1px solid #2196f3';
                    }} else {{
                        this.style.backgroundColor = '#f5f5f5';
                        this.style.border = '2px dashed #999';
                        this.style.boxShadow = '0 2px 4px rgba(0, 0, 0, 0.1)';
                    }}
                }});
                
                // 鼠标离开：恢复原样
                element.addEventListener('mouseleave', function(e) {{
                    e.stopPropagation();
                    this.style.backgroundColor = '';
                    this.style.border = '';
                    this.style.boxShadow = '';
                }});
                
                // 双击事件：跳转到 Markdown 编辑器
                element.addEventListener('dblclick', function(e) {{
                    e.stopPropagation();
                    e.preventDefault();
                    jumpToEditorAtLine(this);
                }});
            }});
        }}
        
        // 渲染后反向查找：通过元素内容在 markdown 中定位位置（统一使用 PostRender 版本）
        function findMarkdownPositionByElement(element, markdownLines) {{
            const tagName = element.tagName.toLowerCase();
            const elementText = element.textContent.trim();
            
            if (!elementText) return null;
            
            // 表格：智能查找表格位置（使用 PostRender 版本）
            if (tagName === 'table') {{
                return findTablePositionPostRender(element, markdownLines);
            }}
            
            // 表格相关元素（thead, tbody, tr, th, td）：查找表格位置（通过父表格）
            if (tagName === 'thead' || tagName === 'tbody' || tagName === 'tr' || tagName === 'td' || tagName === 'th') {{
                let tableElement = element;
                while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {{
                    tableElement = tableElement.parentElement;
                }}
                if (tableElement) {{
                    return findTablePositionPostRender(tableElement, markdownLines);
                }}
            }}
            
            // 列表：智能查找列表位置（使用 PostRender 版本）
            if (tagName === 'ul' || tagName === 'ol') {{
                return findListPositionPostRender(element, markdownLines, tagName === 'ol');
            }}
            
            // 列表项：查找单个列表项（使用 PostRender 版本）
            if (tagName === 'li') {{
                return findListItemPositionPostRender(element, markdownLines);
            }}
            
            // 代码块：使用 PostRender 版本
            if (tagName === 'pre' || tagName === 'code') {{
                return findCodePositionPostRender(element, markdownLines);
            }}
            
            // 引用：使用 PostRender 版本
            if (tagName === 'blockquote') {{
                return findBlockquotePositionPostRender(element, markdownLines);
            }}
            
            // 标题：使用 findHeadingPosition
            if (tagName.match(/^h[1-6]$/)) {{
                const level = parseInt(tagName.charAt(1));
                return findHeadingPosition(element, markdownLines, level);
            }}
            
            // 段落：使用 findParagraphPosition（需要索引，这里使用 0）
            if (tagName === 'p') {{
                return findParagraphPosition(element, markdownLines, 0);
            }}
            
            // 其他元素：使用通用查找
            return findGenericPositionPostRender(element, markdownLines);
        }}
        
        // 查找表格在 markdown 中的位置
        function findTablePosition(tableElement, markdownLines) {{
            // 获取表格的所有文本内容（用于验证）
            const tableText = tableElement.textContent.trim();
            const tableRows = tableElement.querySelectorAll('tr');
            
            if (tableRows.length === 0) return null;
            
            // 获取表头文本（用于更精确的匹配）
            const headerRow = tableElement.querySelector('thead tr');
            const headerText = headerRow ? headerRow.textContent.trim() : '';
            
            // 获取第一行数据文本
            const firstDataRow = tableElement.querySelector('tbody tr');
            const firstDataText = firstDataRow ? firstDataRow.textContent.trim() : '';
            
            // 查找包含 | 的行
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                if (!line.includes('|')) continue;
                
                // 验证：检查这一行是否包含表头或第一行数据的内容
                const lineMatches = (headerText && line.includes(headerText.substring(0, 20))) ||
                                   (firstDataText && line.includes(firstDataText.substring(0, 20))) ||
                                   (tableText && line.includes(tableText.substring(0, 30)));
                
                if (lineMatches) {{
                    // 找到表格开始，向后扩展找到表格结束
                    let tableStart = i;
                    let tableEnd = i;
                    
                    // 向前查找：可能表格前面有空行
                    while (tableStart > 0 && markdownLines[tableStart - 1].trim() === '') {{
                        tableStart--;
                    }}
                    
                    // 向后查找：找到所有表格行（包括空行分隔）
                    while (tableEnd < markdownLines.length - 1) {{
                        const nextLine = markdownLines[tableEnd + 1].trim();
                        // 如果下一行包含 | 或者是空行，继续扩展
                        if (nextLine.includes('|') || nextLine === '') {{
                            tableEnd++;
                        }} else {{
                            break;
                        }}
                    }}
                    
                    // 验证：提取表格内容并检查是否匹配
                    const tableContent = markdownLines.slice(tableStart, tableEnd + 1).join('\\n');
                    if (tableContent.includes(headerText.substring(0, 15)) || 
                        tableContent.includes(firstDataText.substring(0, 15)) ||
                        tableContent.includes(tableText.substring(0, 30))) {{
                        return {{ start: tableStart, end: tableEnd }};
                    }}
                }}
            }}
            
            return null;
        }}
        
        // 查找列表在 markdown 中的位置
        function findListPosition(listElement, markdownLines) {{
            // 获取第一个列表项
            const firstLi = listElement.querySelector('li');
            if (!firstLi) return null;
            
            const firstLiText = firstLi.textContent.trim();
            if (!firstLiText) return null;
            
            // 获取所有列表项的文本（用于验证）
            const allListItems = Array.from(listElement.querySelectorAll('li')).map(li => li.textContent.trim());
            
            // 查找以列表标记开头的行
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                const isListLine = line.startsWith('- ') || line.startsWith('* ') || line.startsWith('+ ') || /^\\d+\\.\\s+/.test(line);
                
                if (isListLine) {{
                    // 检查这一行是否包含第一个列表项的内容
                    const lineMatches = line.includes(firstLiText.substring(0, 20)) || 
                                       firstLiText.includes(line.replace(/^[-*+]\\s+|^\\d+\\.\\s+/, '').substring(0, 20));
                    
                    if (lineMatches) {{
                        // 找到列表开始，向后扩展找到列表结束
                        let listStart = i;
                        let listEnd = i;
                        
                        // 向后查找：找到所有列表项（包括缩进的子项）
                        while (listEnd < markdownLines.length - 1) {{
                            const nextLine = markdownLines[listEnd + 1];
                            const nextLineTrimmed = nextLine.trim();
                            
                            // 如果下一行是列表项、空行、或者是缩进的内容，继续扩展
                            const isNextListLine = nextLineTrimmed.startsWith('- ') || 
                                                  nextLineTrimmed.startsWith('* ') || 
                                                  nextLineTrimmed.startsWith('+ ') || 
                                                  /^\\d+\\.\\s+/.test(nextLineTrimmed);
                            const isIndented = nextLineTrimmed === '' || nextLine.startsWith('  ') || nextLine.startsWith('\\t');
                            
                            if (isNextListLine || isIndented) {{
                                listEnd++;
                            }} else {{
                                break;
                            }}
                        }}
                        
                        // 验证：检查找到的列表是否包含所有列表项
                        const listContent = markdownLines.slice(listStart, listEnd + 1).join('\\n');
                        let matchCount = 0;
                        for (const itemText of allListItems.slice(0, 3)) {{ // 只检查前3项，避免过长
                            if (listContent.includes(itemText.substring(0, 15))) {{
                                matchCount++;
                            }}
                        }}
                        
                        // 如果至少匹配了第一个列表项，认为找到了
                        if (matchCount > 0) {{
                            return {{ start: listStart, end: listEnd }};
                        }}
                    }}
                }}
            }}
            
            return null;
        }}
        
        // 查找单个列表项在 markdown 中的位置
        function findListItemPosition(liElement, markdownLines) {{
            const liText = liElement.textContent.trim();
            if (!liText) return null;
            
            // 查找包含该文本的列表行
            for (let i = 0; i < markdownLines.length; i++) {{
                const line = markdownLines[i].trim();
                const isListLine = line.startsWith('- ') || line.startsWith('* ') || line.startsWith('+ ') || /^\\d+\\.\\s+/.test(line);
                
                if (isListLine) {{
                    const lineContent = line.replace(/^[-*+]\\s+|^\\d+\\.\\s+/, '').trim();
                    if (lineContent.includes(liText.substring(0, 20)) || liText.includes(lineContent.substring(0, 20))) {{
                        return {{ start: i, end: i }};
                    }}
                }}
            }}
            
            return null;
        }}
        
        function editElementInline(element) {{
            // 防止重复编辑
            if (element.classList.contains('editing')) return;
            
            // 获取当前内容
            const content = fileContent;
            if (!content) {{
                showStatus('无法获取文件内容', 'error');
                return;
            }}
            
            const markdownLines = content.split('\\n');
            let startIndex = -1;
            let endIndex = -1;
            let targetElement = element;
            
            // 策略1：从当前元素获取行号
            if (element.hasAttribute('data-line-start')) {{
                startIndex = parseInt(element.getAttribute('data-line-start'));
                endIndex = parseInt(element.getAttribute('data-line-end'));
                targetElement = element;
            }}
            // 策略2：从父元素获取行号（增加深度限制到10层，并优化查找逻辑）
            else {{
                let parent = element.parentElement;
                let depth = 0;
                const maxDepth = 10; // 增加到10层
                
                // 优先查找块级元素（包括表格相关元素）
                const blockElements = ['ul', 'ol', 'table', 'thead', 'tbody', 'tr', 'blockquote', 'pre'];
                const tagName = element.tagName.toLowerCase();
                
                // 根据当前元素类型，确定应该查找的父元素类型
                let targetParentTypes = [];
                if (tagName === 'thead' || tagName === 'tbody' || tagName === 'tr' || tagName === 'th' || tagName === 'td') {{
                    // 表格相关元素：优先查找 table, thead, tbody, tr
                    targetParentTypes = ['table', 'thead', 'tbody', 'tr'];
                }} else if (tagName === 'li') {{
                    // 列表项：优先查找 ul, ol
                    targetParentTypes = ['ul', 'ol'];
                }} else if (tagName === 'code') {{
                    // 代码：优先查找 pre
                    targetParentTypes = ['pre'];
                }} else {{
                    // 其他元素：查找所有块级元素
                    targetParentTypes = blockElements;
                }}
                
                while (parent && parent !== document.body && depth < maxDepth) {{
                    const parentTagName = parent.tagName.toLowerCase();
                    
                    // 如果是目标父元素类型且有行号，优先使用
                    if (targetParentTypes.includes(parentTagName) && parent.hasAttribute('data-line-start')) {{
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }}
                    
                    // 如果是其他块级元素且有行号，也使用（作为备选）
                    if (blockElements.includes(parentTagName) && parent.hasAttribute('data-line-start')) {{
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }}
                    
                    // 其他元素也检查
                    if (parent.hasAttribute('data-line-start')) {{
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }}
                    
                    parent = parent.parentElement;
                    depth++;
                }}
            }}
            
            // 策略3：渲染后反向查找（智能文本匹配）
            // 注意：这里 markdownLines 是完整文件内容，position 返回的行号也是基于完整文件的
            if (startIndex < 0) {{
                const position = findMarkdownPositionByElement(element, markdownLines);
                if (position) {{
                    startIndex = position.start;
                    endIndex = position.end;
                }}
            }}
            
            // 如果仍然无法定位，显示错误
            if (startIndex < 0) {{
                console.error('[editElementInline] 无法定位内容位置:', {{
                    tag: element.tagName,
                    text: element.textContent.substring(0, 30),
                    hasDataLineStart: element.hasAttribute('data-line-start'),
                    parentHasDataLineStart: element.parentElement ? element.parentElement.hasAttribute('data-line-start') : false,
                    dataLineStart: element.getAttribute('data-line-start'),
                    dataLineEnd: element.getAttribute('data-line-end')
                }});
                showStatus('无法定位内容位置，请使用 Markdown 模式编辑', 'error');
                return;
            }}
            
            // 获取front matter信息
            const frontMatterInfo = getFrontMatterInfo(content);
            
            // 确保不会编辑front matter部分
            // startIndex 是基于完整文件的行号（从0开始），frontMatterInfo.end 也是基于完整文件的
            if (startIndex <= frontMatterInfo.end) {{
                showStatus('无法编辑front matter部分，请使用markdown模式编辑', 'error');
                return;
            }}
            
            // 验证索引有效性
            if (startIndex < 0 || startIndex >= markdownLines.length) {{
                showStatus('行号超出范围，请刷新页面后重试', 'error');
                return;
            }}
            
            // 智能区块检测（精简版）
            const tagName = element.tagName.toLowerCase();
            let finalStartIndex = startIndex;
            let finalEndIndex = endIndex;
            
            // 表格相关元素：总是编辑整个表格
            // 包括 table, thead, tbody, tr, th, td
            if (tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                tagName === 'tr' || tagName === 'td' || tagName === 'th') {{
                // 如果是表格子元素，先找到表格元素
                let tableElement = element;
                if (tagName !== 'table') {{
                    while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {{
                        tableElement = tableElement.parentElement;
                    }}
                }}
                
                // 如果找到了表格元素且有行号，使用表格的行号
                if (tableElement && tableElement.hasAttribute('data-line-start')) {{
                    finalStartIndex = parseInt(tableElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(tableElement.getAttribute('data-line-end'));
                }} else {{
                    // 否则通过内容查找表格边界
                    // 向前找到表格开始
                    while (finalStartIndex > 0 && markdownLines[finalStartIndex - 1].includes('|')) {{
                        finalStartIndex--;
                    }}
                    // 向后找到表格结束
                    while (finalEndIndex < markdownLines.length - 1 && markdownLines[finalEndIndex + 1].includes('|')) {{
                        finalEndIndex++;
                    }}
                }}
            }}
            // 列表相关元素：编辑整个列表块
            // 包括 ul, ol, li
            else if (tagName === 'li' || tagName === 'ul' || tagName === 'ol') {{
                // 如果是列表项，先找到列表元素
                let listElement = element;
                if (tagName === 'li') {{
                    while (listElement && listElement.tagName.toLowerCase() !== 'ul' && listElement.tagName.toLowerCase() !== 'ol') {{
                        listElement = listElement.parentElement;
                    }}
                }}
                
                // 如果找到了列表元素且有行号，使用列表的行号
                if (listElement && listElement.hasAttribute('data-line-start')) {{
                    finalStartIndex = parseInt(listElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(listElement.getAttribute('data-line-end'));
                }} else {{
                    // 否则通过内容查找列表边界
                    const isListLine = (line) => /^[\\s]*[-*+]\\s+|^[\\s]*\\d+\\.\\s+/.test(line);
                    // 向前扩展
                    while (finalStartIndex > 0 && isListLine(markdownLines[finalStartIndex - 1])) {{
                        finalStartIndex--;
                    }}
                    // 向后扩展
                    while (finalEndIndex < markdownLines.length - 1 && isListLine(markdownLines[finalEndIndex + 1])) {{
                        finalEndIndex++;
                    }}
                }}
            }}
            // 代码块：编辑整个代码块
            else if (tagName === 'pre' || tagName === 'code') {{
                // 如果是 code 元素，先找到 pre 元素
                let codeElement = element;
                if (tagName === 'code') {{
                    while (codeElement && codeElement.tagName.toLowerCase() !== 'pre') {{
                        codeElement = codeElement.parentElement;
                    }}
                }}
                
                // 如果找到了 pre 元素且有行号，使用 pre 的行号
                if (codeElement && codeElement.hasAttribute('data-line-start')) {{
                    finalStartIndex = parseInt(codeElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(codeElement.getAttribute('data-line-end'));
                }} else {{
                    // 否则通过内容查找代码块边界
                    // 查找 ``` 标记
                    for (let i = finalStartIndex; i >= 0; i--) {{
                        if (markdownLines[i].includes('```')) {{
                            finalStartIndex = i;
                            break;
                        }}
                    }}
                    for (let i = finalEndIndex; i < markdownLines.length; i++) {{
                        if (markdownLines[i].includes('```')) {{
                            finalEndIndex = i;
                            break;
                        }}
                    }}
                }}
            }}
            // 其他情况：单行编辑（不扩展）
            
            // 获取要编辑的内容
            let markdownContent = '';
            if (finalStartIndex >= 0 && finalEndIndex >= finalStartIndex && finalEndIndex < markdownLines.length) {{
                markdownContent = markdownLines.slice(finalStartIndex, finalEndIndex + 1).join('\\n');
            }} else if (finalStartIndex >= 0 && finalStartIndex < markdownLines.length) {{
                markdownContent = markdownLines[finalStartIndex];
                finalEndIndex = finalStartIndex;
            }} else {{
                showStatus('无法获取内容，请切换到 Markdown 模式编辑', 'error');
                return;
            }}
            
            // 更新索引
            startIndex = finalStartIndex;
            endIndex = finalEndIndex;
            
            // 确保编辑框显示原始markdown内容（去除前后空白，但保留内部格式）
            markdownContent = markdownContent.trim();
            
            // 创建编辑输入框（使用textarea以支持多行）
            const input = document.createElement('textarea');
            input.className = 'inline-edit-input';
            // 确保显示原始markdown内容
            input.value = markdownContent;
            const lineCount = markdownContent.split('\\n').length;
            // 根据内容行数调整输入框大小
            // 表格需要更大的编辑区域，至少显示所有行
            const isTable = tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                           tagName === 'tr' || tagName === 'td' || tagName === 'th' || 
                           (markdownContent.includes('|') && lineCount > 1);
            const minRows = isTable ? Math.max(lineCount, 8) : Math.max(lineCount, 3);  // 表格至少8行高度
            input.rows = minRows;
            input.style.minHeight = Math.max(lineCount * 24, isTable ? 200 : 80) + 'px';
            input.style.resize = 'vertical';
            input.style.fontFamily = 'monospace';
            input.style.fontSize = '14px';
            input.style.lineHeight = '1.6';
            input.style.padding = '12px';
            input.style.border = '2px solid #0366d6';
            input.style.borderRadius = '4px';
            input.style.width = '100%';
            input.style.boxSizing = 'border-box';
            input.style.backgroundColor = '#fafbfc';
            
            // 保存原始内容和行号
            const originalHTML = element.innerHTML;
            element.setAttribute('data-original-html', originalHTML);
            element.setAttribute('data-start-index', startIndex);
            element.setAttribute('data-end-index', endIndex);
            
            // 如果是表格编辑，需要隐藏整个表格，在表格位置显示编辑区域
            // 包括 table, thead, tbody, tr, th, td
            if (isTable && (tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                           tagName === 'tr' || tagName === 'td' || tagName === 'th')) {{
                // 找到表格的父元素（table）
                let tableElement = element;
                while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {{
                    tableElement = tableElement.parentElement;
                }}
                
                if (tableElement && tableElement.tagName.toLowerCase() === 'table') {{
                    // 保存表格的原始HTML和显示状态
                    const tableOriginalHTML = tableElement.innerHTML;
                    tableElement.setAttribute('data-original-table-html', tableOriginalHTML);
                    tableElement.setAttribute('data-table-editing', 'true');
                    
                    // 创建编辑容器
                    const editContainer = document.createElement('div');
                    editContainer.className = 'table-edit-container';
                    editContainer.style.width = '100%';
                    editContainer.style.margin = '16px 0';
                    editContainer.appendChild(input);
                    
                    // 隐藏表格，显示编辑容器
                    tableElement.style.display = 'none';
                    tableElement.parentElement.insertBefore(editContainer, tableElement);
                    tableElement.setAttribute('data-edit-container', '');
                    editContainer.setAttribute('data-table-element', '');
                    
                    // 保存编辑容器引用，用于后续恢复
                    element.setAttribute('data-edit-container-element', '');
                    editContainer.setAttribute('data-edit-element', '');
                }} else {{
                    // 如果找不到表格元素，使用原来的逻辑
                    element.innerHTML = '';
                    element.appendChild(input);
                }}
            }} else {{
                // 非表格编辑，使用原来的逻辑
                element.innerHTML = '';
                element.appendChild(input);
            }}
            
            // 聚焦输入框
            input.focus();
            input.select();
            
            // 防抖保存函数
            let saveTimeout = null;
            const debouncedSave = function() {{
                clearTimeout(saveTimeout);
                saveTimeout = setTimeout(function() {{
                    // 从元素属性中获取行号，确保使用最新的
                    const savedStartIndex = parseInt(element.getAttribute('data-start-index'));
                    const savedEndIndex = parseInt(element.getAttribute('data-end-index'));
                    saveInlineEditAuto(element, input.value, savedStartIndex, savedEndIndex);
                }}, 500); // 500ms 延迟保存
            }};
            
            // 失焦时立即保存
            input.addEventListener('blur', function() {{
                clearTimeout(saveTimeout);
                // 从元素属性中获取行号，确保使用最新的
                const savedStartIndex = parseInt(element.getAttribute('data-start-index'));
                const savedEndIndex = parseInt(element.getAttribute('data-end-index'));
                saveInlineEditAuto(element, input.value, savedStartIndex, savedEndIndex);
            }});
            
            // ESC 取消编辑
            input.addEventListener('keydown', function(e) {{
                if (e.key === 'Escape') {{
                    e.preventDefault();
                    cancelInlineEdit(element);
                }}
            }});
        }}
        
        async function saveInlineEditAuto(element, newMarkdownContent, startIndex, endIndex) {{
            // 使用当前的fileContent重新构建markdownLines，确保使用最新内容
            const currentMarkdownLines = fileContent.split('\\n');
            
            // 获取front matter信息，确保不会修改front matter
            const frontMatterInfo = getFrontMatterInfo(fileContent);
            
            // 确保不会修改front matter部分
            if (startIndex >= 0 && startIndex <= frontMatterInfo.end) {{
                showStatus('无法编辑front matter部分，请使用markdown模式编辑', 'error');
                cancelInlineEdit(element);
                return;
            }}
            
            // 验证索引有效性
            if (startIndex < 0 || startIndex >= currentMarkdownLines.length) {{
                showStatus('无法找到对应的内容位置，请使用markdown模式编辑', 'error');
                cancelInlineEdit(element);
                return;
            }}
            
            // 确保endIndex有效
            if (endIndex < startIndex) {{
                endIndex = startIndex;
            }}
            if (endIndex >= currentMarkdownLines.length) {{
                endIndex = currentMarkdownLines.length - 1;
            }}
            
            // 更新markdown区域（在原位置精确替换）
            const newLines = newMarkdownContent.split('\\n');
            // 计算需要删除的行数
            const deleteCount = endIndex - startIndex + 1;
            // 在原位置替换
            currentMarkdownLines.splice(startIndex, deleteCount, ...newLines);
            
            // 更新fileContent（保持front matter不变）
            fileContent = currentMarkdownLines.join('\\n');
            
            // 保存到服务器
            try {{
                const response = await fetch(`/api/share/${{shareToken}}/save`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ content: fileContent }})
                }});
                
                const data = await response.json();
                if (data.success) {{
                    // 如果是表格编辑，需要恢复表格显示
                    const editContainer = element.closest('.table-edit-container');
                    if (!editContainer) {{
                        // 尝试通过input找到编辑容器
                        const input = element.querySelector('textarea.inline-edit-input');
                        if (input && input.parentElement && input.parentElement.classList.contains('table-edit-container')) {{
                            const container = input.parentElement;
                            // 找到对应的表格元素（在编辑容器之前）
                            let prevSibling = container.previousElementSibling;
                            while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {{
                                prevSibling = prevSibling.previousElementSibling;
                            }}
                            if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {{
                                // 恢复表格显示
                                prevSibling.style.display = '';
                                prevSibling.removeAttribute('data-table-editing');
                                prevSibling.removeAttribute('data-edit-container');
                                // 移除编辑容器
                                container.remove();
                            }}
                        }}
                    }} else {{
                        // 找到对应的表格元素（在编辑容器之前）
                        let prevSibling = editContainer.previousElementSibling;
                        while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {{
                            prevSibling = prevSibling.previousElementSibling;
                        }}
                        if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {{
                            // 恢复表格显示
                            prevSibling.style.display = '';
                            prevSibling.removeAttribute('data-table-editing');
                            prevSibling.removeAttribute('data-edit-container');
                            // 移除编辑容器
                            editContainer.remove();
                        }}
                    }}
                    
                    // 显示保存成功提示
                    showStatus('自动保存成功！', 'success');
                    // 重新渲染预览
                    updatePreviewContent('rendered');
                }} else {{
                    showStatus('保存失败: ' + (data.message || ''), 'error');
                    // 恢复原始内容
                    cancelInlineEdit(element);
                }}
            }} catch (error) {{
                showStatus('保存失败: ' + error.message, 'error');
                // 恢复原始内容
                cancelInlineEdit(element);
            }}
        }}
        
        function cancelInlineEdit(element) {{
            const originalHTML = element.getAttribute('data-original-html');
            if (originalHTML) {{
                element.innerHTML = originalHTML;
                element.removeAttribute('data-original-html');
            }}
        }}
    </script>
</body>
</html>'''
        
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_file(self, file_path):
        """发送文件"""
        try:
            with open(file_path, 'rb') as f:
                content = f.read()
            
            content_type, _ = mimetypes.guess_type(file_path)
            if content_type is None:
                content_type = 'application/octet-stream'
            
            self.send_response(200)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self.send_error(500, str(e))
    
    def send_static_file(self, path):
        """发送静态文件（如 marked.js）"""
        try:
            # 移除 /static/ 前缀，获取相对路径
            relative_path = path.replace('/static/', '')
            # 构建完整路径
            base_dir = os.path.dirname(__file__)
            static_file_path = os.path.join(base_dir, 'static', relative_path)
            
            # 安全检查：确保文件在 static 目录内
            static_dir = os.path.join(base_dir, 'static')
            static_dir = os.path.abspath(static_dir)
            static_file_path = os.path.abspath(static_file_path)
            
            if not static_file_path.startswith(static_dir):
                self.send_error(403, "Access denied")
                return
            
            # 检查文件是否存在
            if not os.path.exists(static_file_path) or not os.path.isfile(static_file_path):
                self.send_error(404, "File not found")
                return
            
            # 发送文件
            self.send_file(static_file_path)
        except Exception as e:
            self.send_error(500, str(e))
    
    def send_favicon(self):
        """发送 favicon"""
        # 创建一个简单的 SVG favicon
        favicon_svg = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">
            <rect width="100" height="100" fill="#0366d6"/>
            <text x="50" y="75" font-size="60" text-anchor="middle" fill="white">📁</text>
        </svg>'''
        self.send_response(200)
        self.send_header('Content-Type', 'image/svg+xml')
        self.send_header('Cache-Control', 'public, max-age=86400')
        self.send_header('Content-Length', str(len(favicon_svg.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(favicon_svg.encode('utf-8'))
    
    def send_json_response(self, data, status_code=200):
        """发送 JSON 响应"""
        json_data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Length', str(len(json_data)))
        self.end_headers()
        self.wfile.write(json_data)
    
    def send_login_page(self):
        """发送登录页面"""
        html = self.get_login_html()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def get_login_html(self):
        """返回登录页面 HTML"""
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>登录 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            padding: 20px;
        }
        .login-container {
            background: white;
            border-radius: 12px;
            box-shadow: 0 10px 40px rgba(0,0,0,0.2);
            padding: 40px;
            width: 100%;
            max-width: 400px;
        }
        .login-header {
            text-align: center;
            margin-bottom: 30px;
        }
        .login-header h1 {
            color: #333;
            font-size: 28px;
            margin-bottom: 0;
            white-space: nowrap;
        }
        .login-header p {
            color: #666;
            font-size: 14px;
            margin-top: 10px;
        }
        .form-group {
            margin-bottom: 20px;
        }
        .form-group label {
            display: block;
            margin-bottom: 8px;
            color: #333;
            font-weight: 500;
            font-size: 14px;
        }
        .form-group input,
        .form-group select,
        .form-control {
            width: 100%;
            padding: 8px 12px;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            font-size: 14px;
            color: #24292e;
            background: #fff;
            transition: all 0.2s;
        }
        .form-group input:focus,
        .form-group select:focus,
        .form-control:focus {
            outline: none;
            border-color: #0366d6;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.1);
        }
        .form-group input:disabled,
        .form-group select:disabled,
        .form-control:disabled {
            background: #f6f8fa;
            color: #586069;
            cursor: not-allowed;
        }
        .btn-login {
            width: 100%;
            padding: 12px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            border-radius: 6px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: transform 0.2s;
        }
        .btn-login:hover {
            transform: translateY(-2px);
        }
        .error-message {
            color: #e74c3c;
            font-size: 14px;
            margin-top: 10px;
            display: none;
        }
        .error-message.show {
            display: block;
        }
    </style>
</head>
<body>
    <div class="login-container">
        <div class="login-header">
            <h1>🔐 MarkDown 文档管理平台</h1>
            <p>体验账号：test/123456</p>
        </div>
        <form id="loginForm" onsubmit="login(event)">
            <div class="form-group">
                <label for="username">用户名</label>
                <input type="text" id="username" name="username" required autofocus>
            </div>
            <div class="form-group">
                <label for="password">密码</label>
                <input type="password" id="password" name="password" required>
            </div>
            <button type="submit" class="btn-login">登录</button>
            <div id="errorMessage" class="error-message"></div>
        </form>
    </div>
    
    <script>
        async function login(event) {
            event.preventDefault();
            const username = document.getElementById('username').value;
            const password = document.getElementById('password').value;
            const errorDiv = document.getElementById('errorMessage');
            const loginBtn = event.target.querySelector('button[type="submit"]');
            
            loginBtn.disabled = true;
            loginBtn.textContent = '登录中...';
            errorDiv.classList.remove('show');
            
            try {
                const response = await fetch('/api/login', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    credentials: 'include',
                    body: JSON.stringify({ username: username, password: password })
                });
                
                const data = await response.json();
                if (data.success) {
                    window.location.href = '/files-manager';
                } else {
                    errorDiv.textContent = data.message || '用户名或密码错误';
                    errorDiv.classList.add('show');
                    loginBtn.disabled = false;
                    loginBtn.textContent = '登录';
                }
            } catch (error) {
                errorDiv.textContent = '登录失败: ' + error.message;
                errorDiv.classList.add('show');
                loginBtn.disabled = false;
                loginBtn.textContent = '登录';
            }
        }
    </script>
</body>
</html>'''
    
    def send_files_manager_page(self, session):
        """发送文件管理页面"""
        html = self.get_files_manager_html(session)
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_welcome_page(self, session):
        """发送欢迎页面"""
        html = self.get_welcome_html(session)
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_user_management_page(self):
        """发送账号管理页面"""
        html = self.get_user_management_html()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_trash_manager_page(self, session):
        """发送回收站管理页面"""
        html = self.get_trash_manager_html(session)
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_api_guide_page(self, session):
        """发送AI接入指南页面"""
        # 确保用户有默认API密钥
        if session:
            username = session.get('username', '')
            if username:
                self.ensure_user_default_api_key(username)
        
        html = self.get_api_guide_html(session)
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Permissions-Policy', 'unload=*, geolocation=*, microphone=*, camera=*')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def get_welcome_html(self, session):
        """返回欢迎页面 HTML"""
        username = session.get('username', '') if session else ''
        role = session.get('role', 'user') if session else 'user'
        is_admin = role == 'admin'
        
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>欢迎 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            display: flex;
            justify-content: center;
            align-items: center;
            min-height: 100vh;
            padding: 20px;
        }
        .welcome-container {
            background: white;
            border-radius: 16px;
            box-shadow: 0 20px 60px rgba(0,0,0,0.3);
            padding: 60px 40px;
            width: 100%;
            max-width: 600px;
            text-align: center;
        }
        .welcome-icon {
            width: 80px;
            height: 80px;
            margin: 0 auto 30px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            border-radius: 50%;
            display: flex;
            align-items: center;
            justify-content: center;
            color: white;
            font-size: 40px;
        }
        .welcome-title {
            font-size: 32px;
            font-weight: 600;
            color: #24292e;
            margin-bottom: 16px;
        }
        .welcome-subtitle {
            font-size: 18px;
            color: #586069;
            margin-bottom: 40px;
        }
        .user-info {
            background: #f5f7fa;
            border-radius: 12px;
            padding: 20px;
            margin-bottom: 40px;
        }
        .user-info-item {
            display: flex;
            align-items: center;
            justify-content: center;
            gap: 8px;
            margin-bottom: 12px;
            font-size: 16px;
            color: #24292e;
        }
        .user-info-item:last-child {
            margin-bottom: 0;
        }
        .icon {
            width: 18px;
            height: 18px;
            color: #586069;
        }
        .action-buttons {
            display: flex;
            gap: 16px;
            justify-content: center;
            flex-wrap: wrap;
        }
        .btn {
            padding: 14px 32px;
            border: none;
            border-radius: 8px;
            font-size: 16px;
            font-weight: 500;
            cursor: pointer;
            transition: all 0.2s;
            text-decoration: none;
            display: inline-flex;
            align-items: center;
            gap: 8px;
        }
        .btn-primary {
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
        }
        .btn-primary:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 20px rgba(102, 126, 234, 0.4);
        }
        .btn-secondary {
            background: #f5f7fa;
            color: #24292e;
        }
        .btn-secondary:hover {
            background: #e8ecf0;
        }
        .features {
            margin-top: 40px;
            padding-top: 40px;
            border-top: 1px solid #e1e4e8;
        }
        .features-title {
            font-size: 18px;
            font-weight: 600;
            color: #24292e;
            margin-bottom: 24px;
        }
        .features-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
            gap: 20px;
        }
        .feature-item {
            padding: 20px;
            background: #f5f7fa;
            border-radius: 8px;
        }
        .feature-icon {
            font-size: 32px;
            margin-bottom: 12px;
        }
        .feature-name {
            font-size: 14px;
            color: #586069;
            font-weight: 500;
        }
    </style>
</head>
<body>
    <div class="welcome-container">
        <div class="welcome-icon">
            <svg width="40" height="40" viewBox="0 0 40 40" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path d="M8 10h8l2 3h12v14H8V10z" stroke="white" stroke-width="2" fill="none"/>
                <path d="M20 8v6M17 11h6" stroke="white" stroke-width="2" stroke-linecap="round"/>
            </svg>
        </div>
        <h1 class="welcome-title">欢迎回来！</h1>
        <p class="welcome-subtitle">MarkDown 文档管理平台</p>
        
        <div class="user-info">
            <div class="user-info-item">
                <svg class="icon" width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <circle cx="9" cy="6" r="3" fill="currentColor"/>
                    <path d="M3 15c0-3 2-5 5-5s5 2 5 5" stroke="currentColor" stroke-width="1.5" fill="none"/>
                </svg>
                <span>用户：''' + username + '''</span>
            </div>
            <div class="user-info-item">
                <svg class="icon" width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <rect x="4" y="6" width="10" height="8" rx="1" stroke="currentColor" stroke-width="1.5" fill="none"/>
                    <path d="M7 6V4a2 2 0 0 1 2-2h0a2 2 0 0 1 2 2v2" stroke="currentColor" stroke-width="1.5" fill="none"/>
                </svg>
                <span>角色：''' + ('管理员' if is_admin else '普通用户') + '''</span>
            </div>
        </div>
        
        <div class="action-buttons">
            <a href="/files-manager" class="btn btn-primary">
                <svg width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M3 5h4l1 2h7v8H3V5z" stroke="currentColor" stroke-width="1.5" fill="none"/>
                </svg>
                进入文档管理
            </a>
            ''' + ('<a href="/user-management" class="btn btn-secondary"><svg width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="9" cy="5" r="3" fill="currentColor"/><circle cx="4" cy="13" r="2" fill="currentColor"/><circle cx="14" cy="13" r="2" fill="currentColor"/></svg>账号管理</a>' if is_admin else '') + '''
        </div>
        
        <div class="features">
            <h2 class="features-title">功能特性</h2>
            <div class="features-grid">
                <div class="feature-item">
                    <div class="feature-icon">📁</div>
                    <div class="feature-name">文档管理</div>
                </div>
                <div class="feature-item">
                    <div class="feature-icon">📝</div>
                    <div class="feature-name">在线编辑</div>
                </div>
                <div class="feature-item">
                    <div class="feature-icon">🔍</div>
                    <div class="feature-name">全文搜索</div>
                </div>
                <div class="feature-item">
                    <div class="feature-icon">👥</div>
                    <div class="feature-name">多用户</div>
                </div>
            </div>
        </div>
    </div>
</body>
</html>'''
    
    def get_files_manager_html(self, session):
        """返回文件管理页面 HTML（现代化控制台风格）"""
        username = session.get('username', '') if session else ''
        role = session.get('role', 'user') if session else 'user'
        is_admin = role == 'admin'
        is_super_admin = username == 'admin' and role == 'admin'  # 只有admin超级管理员可以访问账号管理
        
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>MarkDown 文档管理平台</title>
    <!-- Marked.js for Markdown parsing (优先使用本地版本) -->
    <script src="/static/js/marked.min.js" onerror="this.onerror=null;this.src='https://cdn.jsdelivr.net/npm/marked@11.1.1/marked.min.js';"></script>
    <script>
        // 配置 marked.js 的函数（全局作用域）
        function initMarked() {
            // #region agent log
            fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:initMarked:entry',message:'initMarked called',data:{markedType:typeof marked,markedExists:typeof marked!=='undefined',windowMarked:typeof window.marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'C'})}).catch(()=>{});
            // #endregion
            if (typeof marked !== 'undefined') {
                marked.setOptions({
                    breaks: true,  // 支持换行
                    gfm: true,      // GitHub Flavored Markdown
                    tables: true,   // 支持表格
                    pedantic: false,
                    sanitize: false,
                    smartLists: true,
                    smartypants: false
                });
                window.markedLoaded = true;
                // #region agent log
                fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:initMarked:success',message:'marked configured successfully',data:{markedType:typeof marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'C'})}).catch(()=>{});
                // #endregion
                console.log('marked.js 已加载并配置完成，markedLoaded =', window.markedLoaded);
            } else {
                // #region agent log
                fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:initMarked:retry',message:'marked undefined, will retry',data:{markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'A'})}).catch(()=>{});
                // #endregion
                // 如果 marked.js 还没加载，等待一下再试
                setTimeout(initMarked, 100);
            }
        }
        
        // 标记 marked.js 是否已加载
        window.markedLoaded = false;
        
        // 等待 marked.js 加载完成（因为已经在 HTML 中使用 script 标签加载）
        (function() {
            function checkMarkedLoaded() {
                // #region agent log
                fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:checkMarkedLoaded',message:'checking if marked is loaded',data:{markedType:typeof marked,windowMarked:typeof window.marked,globalThisMarked:typeof globalThis.marked,selfMarked:typeof self.marked,documentReadyState:document.readyState},timestamp:Date.now(),sessionId:'debug-session',runId:'run3',hypothesisId:'D'})}).catch(()=>{});
                // #endregion
                const markedObj = typeof marked !== 'undefined' ? marked : 
                                 (typeof window.marked !== 'undefined' ? window.marked : 
                                 (typeof globalThis.marked !== 'undefined' ? globalThis.marked : 
                                 (typeof self.marked !== 'undefined' ? self.marked : null)));
                if (markedObj) {
                    // #region agent log
                    fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:checkMarkedLoaded:success',message:'marked object found',data:{markedType:typeof marked,source:markedObj===marked?'marked':markedObj===window.marked?'window.marked':markedObj===globalThis.marked?'globalThis.marked':'self.marked'},timestamp:Date.now(),sessionId:'debug-session',runId:'run3',hypothesisId:'D'})}).catch(()=>{});
                    // #endregion
                    // 确保 marked 在全局作用域可用
                    if (typeof marked === 'undefined') {
                        window.marked = markedObj;
                    }
                    window.markedLoaded = true;
                    initMarked();
                } else if (document.readyState === 'loading') {
                    // 如果文档还在加载，等待 DOMContentLoaded
                    document.addEventListener('DOMContentLoaded', checkMarkedLoaded);
                } else {
                    // 文档已加载，但 marked 还未创建，等待一下再试（最多等待2秒）
                    let retryCount = 0;
                    const maxRetries = 20; // 20 * 100ms = 2秒
                    const retryInterval = setInterval(function() {
                        retryCount++;
                        const markedObj = typeof marked !== 'undefined' ? marked : 
                                         (typeof window.marked !== 'undefined' ? window.marked : 
                                         (typeof globalThis.marked !== 'undefined' ? globalThis.marked : 
                                         (typeof self.marked !== 'undefined' ? self.marked : null)));
                        if (markedObj) {
                            clearInterval(retryInterval);
                            if (typeof marked === 'undefined') {
                                window.marked = markedObj;
                            }
                            window.markedLoaded = true;
                            initMarked();
                        } else if (retryCount >= maxRetries) {
                            clearInterval(retryInterval);
                            console.error('marked.js 加载超时：脚本已加载但 marked 对象未创建');
                            // #region agent log
                            fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:checkMarkedLoaded:timeout',message:'marked object never created after retries',data:{retryCount},timestamp:Date.now(),sessionId:'debug-session',runId:'run3',hypothesisId:'D'})}).catch(()=>{});
                            // #endregion
                        }
                    }, 100);
                }
            }
            // 立即检查一次
            checkMarkedLoaded();
        })();
    </script>
    <!-- Monaco Editor -->
    <script src="https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs/loader.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            height: 100vh;
            overflow: hidden;
        }
        
        /* 顶部导航栏 */
        .top-nav {
            height: 64px;
            background: #fff;
            display: flex;
            align-items: center;
            padding: 0 32px;
            justify-content: space-between;
            position: relative;
            z-index: 100;
            box-shadow: 0 1px 0 rgba(0,0,0,0.04);
        }
        .top-nav-left {
            display: flex;
            align-items: center;
            gap: 24px;
        }
        .logo {
            font-size: 18px;
            font-weight: 600;
            color: #24292e;
            display: flex;
            align-items: center;
            gap: 8px;
            cursor: pointer;
            transition: color 0.2s;
            text-decoration: none;
        }
        .logo:hover {
            color: #0366d6;
        }
        .search-container {
            position: relative;
        }
        .search-container {
            position: relative;
        }
        .search-input {
            width: 320px;
            padding: 10px 36px 10px 16px;
            border: none;
            border-radius: 8px;
            font-size: 14px;
            background: #f5f7fa;
            transition: all 0.2s;
            /* 防止浏览器自动填充样式 */
            -webkit-autofill: none;
            -webkit-box-shadow: 0 0 0 1000px #f5f7fa inset !important;
        }
        .search-input:focus {
            outline: none;
            background: #fff;
            width: 400px;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.1);
            -webkit-box-shadow: 0 0 0 1000px #fff inset, 0 0 0 3px rgba(3, 102, 214, 0.1) !important;
        }
        .search-input:-webkit-autofill {
            -webkit-box-shadow: 0 0 0 1000px #fafbfc inset !important;
            -webkit-text-fill-color: #24292e !important;
        }
        .search-input:-webkit-autofill:focus {
            -webkit-box-shadow: 0 0 0 1000px #fff inset !important;
        }
        .search-icon {
            position: absolute;
            right: 10px;
            top: 50%;
            transform: translateY(-50%);
            color: #6a737d;
            pointer-events: none;
        }
        .search-history {
            position: absolute;
            top: 100%;
            left: 0;
            right: 0;
            background: white;
            border: none;
            border-radius: 8px;
            margin-top: 8px;
            max-height: 200px;
            overflow-y: auto;
            box-shadow: 0 4px 16px rgba(0,0,0,0.12);
            display: none;
            z-index: 1000;
        }
        .search-history.active {
            display: block;
        }
        .search-history-item {
            padding: 10px 16px;
            cursor: pointer;
            border-bottom: none;
            font-size: 14px;
            color: #24292e;
        }
        .search-history-item:hover {
            background: #f5f7fa;
        }
        .search-history-item:last-child {
            border-bottom: none;
        }
        .search-history-header {
            padding: 10px 16px;
            font-size: 12px;
            color: #6a737d;
            border-bottom: none;
            display: flex;
            justify-content: space-between;
            align-items: center;
            background: #fafbfc;
        }
        .clear-history-btn {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            font-size: 12px;
            padding: 0;
        }
        .clear-history-btn:hover {
            text-decoration: underline;
        }
        .top-nav-right {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .user-menu {
            position: relative;
        }
        .user-menu-btn {
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 8px 16px;
            border: none;
            border-radius: 8px;
            background: #f5f7fa;
            cursor: pointer;
            font-size: 14px;
            transition: all 0.2s;
        }
        .user-menu-btn:hover {
            background: #e8ecf0;
        }
        .user-menu-dropdown {
            display: none;
            position: absolute;
            top: calc(100% + 8px);
            right: 0;
            background: #fff;
            border: none;
            border-radius: 8px;
            box-shadow: 0 8px 24px rgba(0,0,0,0.12);
            min-width: 200px;
            padding: 8px 0;
            z-index: 1000;
        }
        .user-menu-dropdown.active {
            display: block;
        }
        .user-menu-item {
            padding: 8px 16px;
            cursor: pointer;
            font-size: 14px;
            color: #24292e;
            display: flex;
            align-items: center;
            gap: 8px;
            transition: background 0.1s;
        }
        .user-menu-item:hover {
            background: #f5f7fa;
        }
        .user-menu-divider {
            height: 1px;
            background: #f0f2f5;
            margin: 8px 0;
        }
        
        /* 主布局 */
        .main-layout {
            display: flex;
            height: calc(100vh - 56px);
            overflow: hidden;
        }
        
        /* 左侧边栏 - 文件树 */
        .sidebar {
            width: 280px;
            background: #f8f9fa;
            border-right: 1px solid #e1e4e8;
            display: flex;
            flex-direction: column;
            overflow: hidden;
            box-shadow: 2px 0 4px rgba(0,0,0,0.04);
        }
        .sidebar-header {
            padding: 20px 20px 16px;
            border-bottom: none;
            font-weight: 600;
            font-size: 14px;
            color: #24292e;
        }
        .sidebar-actions {
            padding: 12px 20px;
            border-bottom: none;
            display: flex;
            flex-direction: row;
            gap: 8px;
            margin-bottom: 0;
        }
        .sidebar-action-btn {
            flex: 1;
            padding: 12px 8px;
            border: none;
            border-radius: 8px;
            background: #f5f7fa;
            cursor: pointer;
            font-size: 18px;
            color: #24292e;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: all 0.2s;
            position: relative;
            min-width: 0;
        }
        .sidebar-action-btn:hover {
            background: #e8ecf0;
        }
        .sidebar-action-btn.primary {
            background: #28a745;
            color: #fff;
            border: none;
        }
        .sidebar-action-btn.primary:hover {
            background: #22863a;
        }
        .sidebar-action-btn span:not(:first-child) {
            display: none;  /* 隐藏文字，只显示图标 */
        }
        .sidebar-action-btn[title] {
            cursor: help;
        }
        .file-tree-container {
            flex: 1;
            overflow-y: auto;
            padding: 12px 8px;
            display: flex;
            flex-direction: column;
            background: #f8f9fa;
        }
        .file-tree-header {
            padding: 12px 20px;
            border-bottom: 1px solid #e1e4e8;
            margin-bottom: 12px;
            background: #fff;
            border-radius: 0;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .back-button {
            background: none;
            border: none;
            cursor: pointer;
            padding: 4px;
            color: #586069;
            display: flex;
            align-items: center;
            justify-content: center;
            border-radius: 4px;
            transition: all 0.2s;
            flex-shrink: 0;
        }
        .back-button:hover {
            background: #f5f7fa;
            color: #24292e;
        }
        .back-button:disabled {
            opacity: 0.3;
            cursor: not-allowed;
        }
        .current-path {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 4px;
            font-size: 13px;
            flex: 1;
        }
        .path-segment {
            color: #0366d6;
            cursor: pointer;
            padding: 2px 6px;
            border-radius: 3px;
            transition: background 0.1s;
        }
        .path-segment:hover {
            background: #e7f3ff;
        }
        .path-separator {
            color: #959da5;
            margin: 0 2px;
        }
        .file-tree {
            list-style: none;
            flex: 1;
            overflow-y: auto;
        }
        .file-tree-item {
            padding: 8px 20px;
            cursor: pointer;
            border-radius: 6px;
            display: flex;
            align-items: center;
            gap: 10px;
            font-size: 14px;
            color: #586069;
            transition: all 0.15s;
            margin-bottom: 2px;
            position: relative;
            margin-left: 8px;
            margin-right: 8px;
        }
        .file-tree-item:hover {
            background: #fff;
            color: #24292e;
        }
        .file-tree-item:hover .file-item-actions {
            opacity: 1;
        }
        .file-tree-item.active {
            background: #0366d6;
            color: #fff;
            font-weight: 500;
            box-shadow: 0 2px 4px rgba(3, 102, 214, 0.2);
        }
        .file-tree-item.folder {
            font-weight: 500;
            color: #24292e;
        }
        .file-icon {
            width: 16px;
            text-align: center;
            font-size: 16px;
            flex-shrink: 0;
        }
        .file-item-name {
            flex: 1;
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .file-item-actions {
            display: flex;
            gap: 4px;
            opacity: 0;
            transition: opacity 0.15s ease;
            margin-left: auto;
            flex-shrink: 0;
        }
        .file-item-action-btn {
            width: 20px;
            height: 20px;
            padding: 0;
            border: none;
            background: transparent;
            cursor: pointer;
            font-size: 12px;
            color: #586069;
            display: flex;
            align-items: center;
            justify-content: center;
            border-radius: 3px;
            transition: all 0.1s;
        }
        .file-item-action-btn:hover {
            background: rgba(0, 0, 0, 0.1);
            color: #24292e;
        }
        .file-tree-item.active .file-item-action-btn {
            color: #fff;
        }
        .file-tree-item.active .file-item-action-btn:hover {
            background: rgba(255, 255, 255, 0.2);
        }
        
        /* 主内容区 */
        .main-content {
            flex: 1;
            display: flex;
            flex-direction: column;
            overflow: hidden;
            background: #ffffff;
            position: relative;
        }
        .main-content::before {
            content: '';
            position: absolute;
            left: 0;
            top: 0;
            bottom: 0;
            width: 1px;
            background: #e1e4e8;
            z-index: 1;
        }
        
        /* 工具栏 */
        .toolbar {
            padding: 12px 24px;
            border-bottom: 1px solid #e1e4e8;
            display: flex;
            align-items: center;
            gap: 8px;
            background: #fafbfc;
            flex-wrap: wrap;
        }
        .toolbar-btn {
            padding: 6px 12px;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            background: #fff;
            cursor: pointer;
            font-size: 13px;
            color: #24292e;
            display: flex;
            align-items: center;
            gap: 6px;
            transition: all 0.1s;
        }
        .toolbar-btn:hover {
            border-color: #d1d5da;
            background: #f6f8fa;
        }
        .toolbar-btn.primary {
            background: #28a745;
            color: #fff;
            border-color: #28a745;
        }
        .toolbar-btn.primary:hover {
            background: #22863a;
            border-color: #22863a;
        }
        .toolbar-btn.danger {
            color: #d73a49;
        }
        .toolbar-btn.danger:hover {
            background: #ffeef0;
            border-color: #d73a49;
        }
        .toolbar-divider {
            width: 1px;
            height: 20px;
            background: #e1e4e8;
            margin: 0 8px;
        }
        
        /* 内容区域 */
        .content-area {
            flex: 1;
            overflow-y: auto;
            padding: 32px;
            background: #ffffff;
        }
        .content-section {
            display: none;
        }
        .content-section.active {
            display: block;
        }
        
        /* 预览区域 */
        .preview-header {
            display: flex;
            align-items: center;
            justify-content: space-between;
            margin-bottom: 24px;
            padding-bottom: 20px;
            border-bottom: none;
        }
        .preview-title {
            font-size: 20px;
            font-weight: 600;
            color: #24292e;
            display: flex;
            align-items: center;
            gap: 8px;
            flex: 1;
        }
        .preview-title-text {
            flex: 1;
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
        }
        .preview-title-actions {
            display: flex;
            gap: 6px;
            opacity: 0;
            transition: opacity 0.2s;
        }
        .preview-header:hover .preview-title-actions {
            opacity: 1;
        }
        .title-action-btn {
            width: 28px;
            height: 28px;
            padding: 0;
            border: none;
            border-radius: 6px;
            background: #f5f7fa;
            cursor: pointer;
            font-size: 12px;
            display: flex;
            align-items: center;
            justify-content: center;
            transition: all 0.2s;
            color: #586069;
        }
        .title-action-btn:hover {
            background: #e8ecf0;
            color: #24292e;
        }
        .title-action-btn.delete:hover {
            background: #d73a49;
            border-color: #d73a49;
            color: #fff;
        }
        .view-toggle {
            display: inline-flex;
            border: none;
            border-radius: 8px;
            overflow: hidden;
            margin-bottom: 24px;
            background: #f5f7fa;
            padding: 4px;
        }
        .view-toggle-btn {
            padding: 8px 16px;
            border: none;
            background: transparent;
            cursor: pointer;
            font-size: 13px;
            color: #586069;
            transition: all 0.2s;
            border-radius: 6px;
        }
        .view-toggle-btn:hover {
            background: rgba(255, 255, 255, 0.6);
        }
        .view-toggle-btn.active {
            background: #fff;
            color: #0366d6;
            box-shadow: 0 1px 3px rgba(0,0,0,0.08);
        }
        /* 专业编辑器方案：Monaco Editor + 预览 */
        .editor-preview-wrapper {
            display: flex;
            height: calc(100vh - 200px);
            gap: 0;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            overflow: hidden;
            background: #fff;
        }
        .editor-container {
            flex: 1;
            display: flex;
            flex-direction: column;
            border-right: 1px solid #e1e4e8;
            background: #1e1e1e;
        }
        .editor-toolbar {
            height: 40px;
            background: #252526;
            border-bottom: 1px solid #3e3e42;
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 0 12px;
        }
        .editor-title {
            color: #cccccc;
            font-size: 13px;
            font-weight: 500;
        }
        .editor-actions {
            display: flex;
            gap: 8px;
        }
        .editor-btn {
            background: transparent;
            border: none;
            color: #cccccc;
            cursor: pointer;
            padding: 4px 8px;
            border-radius: 3px;
            display: flex;
            align-items: center;
            transition: background 0.2s;
        }
        .editor-btn:hover {
            background: #2a2d2e;
        }
        .preview-container {
            flex: 1;
            display: flex;
            flex-direction: column;
            background: #fff;
            overflow: hidden;
        }
        .preview-toolbar {
            height: 40px;
            background: #f6f8fa;
            border-bottom: 1px solid #e1e4e8;
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 0 12px;
        }
        .preview-title {
            color: #24292e;
            font-size: 13px;
            font-weight: 500;
        }
        .preview-actions {
            display: flex;
            gap: 8px;
        }
        .preview-content-wrapper {
            flex: 1;
            display: flex;
            gap: 24px;
            overflow-y: auto;
            padding: 24px;
        }
        /* Markdown编辑器容器 */
        .markdown-editor-wrapper {
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            overflow: hidden;
            background: #1e1e1e;
            margin-top: 16px;
        }
        .preview-wrapper {
            display: flex;
            gap: 24px;
            align-items: flex-start;
        }
        .preview-content {
            flex: 1;
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 32px 40px;
            min-height: 400px;
            max-width: 100%;
            overflow-x: auto;
        }
        .preview-content.rendered {
            color: #24292e;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Helvetica', 'Arial', sans-serif;
        }
        .preview-toc {
            width: 240px;
            flex-shrink: 0;
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 20px;
            position: sticky;
            top: 32px;
            max-height: calc(100vh - 200px);
            overflow-y: auto;
            box-shadow: 0 1px 3px rgba(0,0,0,0.06);
        }
        .preview-toc.hidden {
            display: none;
        }
        /* Monaco Editor 行高亮样式 */
        .monaco-line-highlight {
            background-color: rgba(255, 235, 59, 0.2) !important;
        }
        .monaco-line-highlight-glyph {
            background-color: rgba(255, 235, 59, 0.3) !important;
        }
        /* 预览元素点击样式 */
        .preview-content [data-line-start] {
            transition: background-color 0.2s;
        }
        .preview-content [data-line-start]:hover {
            background-color: rgba(3, 102, 214, 0.05);
        }
        .toc-title {
            font-size: 14px;
            font-weight: 600;
            color: #24292e;
            margin-bottom: 16px;
            padding-bottom: 12px;
            border-bottom: 1px solid #e1e4e8;
        }
        .toc-list {
            list-style: none;
            padding: 0;
            margin: 0;
        }
        .toc-item {
            margin-bottom: 4px;
        }
        .toc-link {
            display: block;
            padding: 4px 8px;
            color: #586069;
            text-decoration: none;
            font-size: 13px;
            line-height: 1.5;
            border-radius: 3px;
            transition: all 0.15s;
        }
        .toc-link:hover {
            background: #f6f8fa;
            color: #0366d6;
        }
        .toc-link.active {
            background: #0366d6;
            color: #fff;
        }
        .toc-item.toc-h1 .toc-link {
            font-weight: 600;
            padding-left: 8px;
        }
        .toc-item.toc-h2 .toc-link {
            padding-left: 16px;
        }
        .toc-item.toc-h3 .toc-link {
            padding-left: 24px;
            font-size: 12px;
        }
        .toc-item.toc-h4 .toc-link {
            padding-left: 32px;
            font-size: 12px;
        }
        .toc-item.toc-h5 .toc-link {
            padding-left: 40px;
            font-size: 12px;
        }
        .toc-item.toc-h6 .toc-link {
            padding-left: 48px;
            font-size: 12px;
        }
        .preview-content.rendered {
            font-size: 16px;
            line-height: 1.8;
        }
        .preview-content.rendered h1,
        .preview-content.rendered h2,
        .preview-content.rendered h3,
        .preview-content.rendered h4,
        .preview-content.rendered h5,
        .preview-content.rendered h6,
        .preview-content.rendered p,
        .preview-content.rendered li,
        .preview-content.rendered blockquote,
        .preview-content.rendered td {
            position: relative;
            cursor: text;
            transition: background-color 0.2s;
        }
        .preview-content.rendered h1:hover,
        .preview-content.rendered h2:hover,
        .preview-content.rendered h3:hover,
        .preview-content.rendered h4:hover,
        .preview-content.rendered h5:hover,
        .preview-content.rendered h6:hover,
        .preview-content.rendered p:hover,
        .preview-content.rendered li:hover,
        .preview-content.rendered blockquote:hover,
        .preview-content.rendered td:hover {
            background-color: #f6f8fa;
            border-radius: 3px;
        }
        .preview-content.rendered h1 {
            font-size: 2em;
            margin-top: 0;
            margin-bottom: 24px;
            padding-bottom: 12px;
            border-bottom: 2px solid #eaecef;
            font-weight: 600;
            color: #24292e;
        }
        .preview-content.rendered h2 {
            font-size: 1.5em;
            margin-top: 32px;
            margin-bottom: 20px;
            padding-bottom: 10px;
            border-bottom: 1px solid #eaecef;
            font-weight: 600;
            color: #24292e;
        }
        .preview-content.rendered h3 {
            font-size: 1.25em;
            margin-top: 24px;
            margin-bottom: 16px;
            font-weight: 600;
            color: #24292e;
        }
        .preview-content.rendered h4 {
            font-size: 1em;
            margin-top: 20px;
            margin-bottom: 12px;
            font-weight: 600;
            color: #24292e;
        }
        .preview-content.rendered h5 {
            font-size: 0.875em;
            margin-top: 16px;
            margin-bottom: 10px;
            font-weight: 600;
            color: #24292e;
        }
        .preview-content.rendered h6 {
            font-size: 0.85em;
            margin-top: 16px;
            margin-bottom: 10px;
            font-weight: 600;
            color: #586069;
        }
        .inline-edit-input {
            width: 100%;
            padding: 12px;
            border: none;
            border-radius: 8px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.5;
            background: #fff;
            outline: none;
            margin: 2px 0;
            resize: vertical;
            min-height: 60px;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.15);
        }
        .inline-edit-actions {
            display: flex;
            gap: 8px;
            margin-top: 8px;
        }
        .inline-edit-btn {
            padding: 4px 12px;
            border: 1px solid #e1e4e8;
            border-radius: 4px;
            background: #fff;
            cursor: pointer;
            font-size: 12px;
            transition: all 0.1s;
        }
        .inline-edit-btn.save {
            background: #28a745;
            color: #fff;
            border-color: #28a745;
        }
        .inline-edit-btn.save:hover {
            background: #22863a;
        }
        .inline-edit-btn.cancel {
            background: #fff;
            color: #586069;
        }
        .inline-edit-btn.cancel:hover {
            background: #f6f8fa;
        }
        .preview-content.rendered code {
            background: #f6f8fa;
            padding: 2px 6px;
            border-radius: 3px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 85%;
        }
        .preview-content.rendered pre {
            background: #f6f8fa;
            padding: 16px;
            border-radius: 6px;
            overflow-x: auto;
        }
        .preview-content.rendered pre code {
            background: transparent;
            padding: 0;
        }
        .preview-content.rendered table {
            border-collapse: collapse;
            width: 100%;
            margin: 16px 0;
        }
        .preview-content.rendered table th,
        .preview-content.rendered table td {
            border: 1px solid #e1e4e8;
            padding: 8px 12px;
            text-align: left;
        }
        .preview-content.rendered table th {
            background: #f6f8fa;
            font-weight: 600;
        }
        .preview-content.rendered blockquote {
            border-left: 4px solid #dfe2e5;
            padding-left: 16px;
            margin: 16px 0;
            color: #6a737d;
        }
        .preview-content.rendered ul, .preview-content.rendered ol {
            margin: 16px 0;
            padding-left: 30px;
        }
        .preview-content.rendered ul {
            list-style-type: disc;
        }
        .preview-content.rendered ol {
            list-style-type: decimal;
        }
        .preview-content.rendered li {
            margin: 6px 0;
            line-height: 1.6;
        }
        .preview-content.rendered ul ul, .preview-content.rendered ol ol,
        .preview-content.rendered ul ol, .preview-content.rendered ol ul {
            margin-top: 4px;
            margin-bottom: 4px;
        }
        .preview-content.rendered img {
            max-width: 100%;
            height: auto;
            border-radius: 6px;
        }
        .preview-content.rendered hr {
            border: none;
            border-top: 1px solid #e1e4e8;
            margin: 24px 0;
        }
        .preview-content.rendered a {
            color: #0366d6;
            text-decoration: none;
        }
        .preview-content.rendered a:hover {
            text-decoration: underline;
        }
        .preview-content.rendered a.internal-link {
            color: #0969da;
            font-weight: 500;
            border-bottom: 1px solid #d1d9e0;
            transition: all 0.2s;
        }
        .preview-content.rendered a.internal-link:hover {
            color: #0550ae;
            border-bottom-color: #0969da;
            background-color: #f6f8fa;
            padding: 2px 4px;
            margin: -2px -4px;
            border-radius: 3px;
        }
        .preview-content.rendered a.wiki-link {
            color: #8250df;
            font-weight: 500;
        }
        .preview-content.rendered a.wiki-link:hover {
            color: #6639ba;
            background-color: #f6f8fa;
            padding: 2px 4px;
            margin: -2px -4px;
            border-radius: 3px;
        }
        .preview-content.rendered strong {
            font-weight: 600;
        }
        .preview-content.rendered em {
            font-style: italic;
        }
        .preview-content.rendered del {
            text-decoration: line-through;
        }
        .preview-content.rendered input[type="checkbox"] {
            margin-right: 8px;
        }
        .preview-content.raw {
            white-space: pre-wrap;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
            background: #f6f8fa;
            padding: 0;
        }
        .preview-content.raw textarea {
            width: 100%;
            min-height: 400px;
            padding: 16px;
            border: none;
            background: transparent;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
            resize: vertical;
            outline: none;
        }
        }
        
        /* 编辑区域 */
        #editContent {
            width: 100%;
            min-height: calc(100vh - 300px);
            padding: 24px;
            border: none;
            border-radius: 8px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
            resize: vertical;
            background: #f5f7fa;
        }
        #editContent:focus {
            outline: none;
            background: #fff;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.1);
        }
        
        /* 搜索结果显示 */
        .search-results {
            display: none;
        }
        .search-results.active {
            display: block;
        }
        .search-result-item {
            padding: 20px;
            border-bottom: none;
            cursor: pointer;
            transition: background 0.2s;
            border-radius: 8px;
            margin-bottom: 8px;
        }
        .search-result-item:hover {
            background: #f5f7fa;
        }
        .search-result-item h3 {
            color: #0366d6;
            margin-bottom: 8px;
            font-size: 16px;
        }
        .match-line {
            color: #586069;
            font-size: 13px;
            margin-left: 20px;
            padding: 6px 12px;
            border-radius: 6px;
            transition: background 0.2s;
        }
        .match-line:hover {
            background: #e8ecf0;
        }
        .match-line-number {
            color: #0366d6;
            font-weight: 500;
            margin-right: 8px;
        }
        .match-line-content {
            color: #24292e;
        }
        .search-highlight {
            background: #fff3cd;
            padding: 2px 4px;
            border-radius: 3px;
            font-weight: 500;
        }
        
        /* 状态提示 */
        .status {
            position: fixed;
            top: 70px;
            right: 24px;
            padding: 12px 16px;
            border-radius: 6px;
            font-size: 14px;
            display: none;
            z-index: 1000;
            box-shadow: 0 8px 24px rgba(0,0,0,0.12);
        }
        .status.active {
            display: block;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
            border: none;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
            border: none;
        }
        
        /* 模态框 */
        .modal {
            display: none;
            position: fixed;
            z-index: 2000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background: rgba(0,0,0,0.5);
            align-items: center;
            justify-content: center;
        }
        .modal.active {
            display: flex;
        }
        .modal-content {
            background: #fff;
            padding: 32px;
            border-radius: 12px;
            width: 90%;
            max-width: 500px;
            max-height: 90vh;
            overflow-y: auto;
            box-shadow: 0 12px 48px rgba(0,0,0,0.15);
            border: none;
        }
        .modal-header {
            margin-bottom: 20px;
        }
        .modal-header h2 {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 8px;
        }
        .form-group {
            margin-bottom: 20px;
        }
        .form-group label {
            display: block;
            margin-bottom: 8px;
            font-weight: 600;
            font-size: 14px;
            color: #24292e;
        }
        .form-group input, .form-group textarea, .form-group select {
            width: 100%;
            padding: 12px 16px;
            border: 1.5px solid #d1d5da;
            border-radius: 8px;
            font-size: 14px;
            background: #fff;
            color: #24292e;
            transition: all 0.2s ease;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
        }
        .form-group input:hover, .form-group textarea:hover, .form-group select:hover {
            border-color: #959da5;
        }
        .form-group input:focus, .form-group textarea:focus, .form-group select:focus {
            outline: none;
            border-color: #0366d6;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.1);
            background: #fff;
        }
        .form-group input::placeholder, .form-group textarea::placeholder {
            color: #959da5;
        }
        .form-group textarea {
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            resize: vertical;
            min-height: 100px;
        }
        /* 下拉框美化 */
        .form-group select {
            appearance: none;
            -webkit-appearance: none;
            -moz-appearance: none;
            background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%236a737d' d='M6 9L1 4h10z'/%3E%3C/svg%3E");
            background-repeat: no-repeat;
            background-position: right 12px center;
            background-size: 12px;
            padding-right: 40px;
            cursor: pointer;
        }
        .form-group select:focus {
            background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 12 12'%3E%3Cpath fill='%230366d6' d='M6 9L1 4h10z'/%3E%3C/svg%3E");
        }
        .form-group select option {
            padding: 10px 16px;
            background: #fff;
            color: #24292e;
        }
        .form-group select option:hover {
            background: #f5f7fa;
        }
        .form-group select option:checked {
            background: #0366d6;
            color: #fff;
        }
        /* 只读输入框样式 */
        .form-group input[readonly] {
            background: #f6f8fa;
            border-color: #e1e4e8;
            cursor: text;
        }
        .form-group input[readonly]:focus {
            border-color: #0366d6;
            background: #fff;
        }
        .modal-actions {
            display: flex;
            gap: 8px;
            justify-content: flex-end;
            margin-top: 24px;
        }
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 8px;
            cursor: pointer;
            font-size: 14px;
            transition: all 0.2s;
            font-weight: 500;
        }
        .btn-primary {
            background: #0366d6;
            color: #fff;
            border: none;
        }
        .btn-primary:hover {
            background: #0256cc;
        }
        .btn-secondary {
            background: #f5f7fa;
            color: #24292e;
            border: none;
        }
        .btn-secondary:hover {
            background: #e8ecf0;
        }
        
        /* 专业的树形组件样式 */
        .folder-selector {
            max-height: 350px;
            overflow-y: auto;
            overflow-x: hidden;
            border: none;
            background: #f5f7fa;
            border-radius: 8px;
            padding: 8px;
            border-radius: 6px;
            padding: 8px;
            background: #fff;
            margin-top: 8px;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
        }
        .folder-selector::-webkit-scrollbar {
            width: 8px;
        }
        .folder-selector::-webkit-scrollbar-track {
            background: #f1f3f5;
            border-radius: 4px;
        }
        .folder-selector::-webkit-scrollbar-thumb {
            background: #d1d5da;
            border-radius: 4px;
        }
        .folder-selector::-webkit-scrollbar-thumb:hover {
            background: #adb5bd;
        }
        
        /* 树形结构 */
        .tree-view {
            list-style: none;
            padding: 0;
            margin: 0;
        }
        .tree-node {
            list-style: none;
            margin: 0;
            padding: 0;
            user-select: none;
        }
        .tree-node-content {
            display: flex;
            align-items: center;
            padding: 4px 0;
            cursor: pointer;
            border-radius: 3px;
            transition: background 0.15s ease;
            min-height: 24px;
        }
        .tree-node-content:hover {
            background: #f6f8fa;
        }
        .tree-node-content.selected {
            background: #0366d6;
            color: #fff;
        }
        .tree-node-content.selected:hover {
            background: #0256cc;
        }
        
        /* 展开/折叠图标 */
        .tree-toggle {
            width: 18px;
            height: 18px;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            font-size: 10px;
            color: #586069;
            cursor: pointer;
            flex-shrink: 0;
            margin-right: 4px;
            transition: transform 0.2s ease;
            line-height: 1;
        }
        .tree-node-content.selected .tree-toggle {
            color: #fff;
        }
        .tree-toggle:hover {
            color: #24292e;
        }
        .tree-node-content.selected .tree-toggle:hover {
            color: #fff;
        }
        .tree-toggle.expanded {
            transform: rotate(0deg);
        }
        .tree-toggle.empty {
            opacity: 0;
            cursor: default;
            width: 18px;
        }
        
        /* 节点文本 */
        .tree-node-label {
            flex: 1;
            font-size: 13px;
            color: #24292e;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .tree-node-content.selected .tree-node-label {
            color: #fff;
        }
        
        /* 子节点容器 */
        .tree-children {
            list-style: none;
            padding: 0;
            margin: 0;
            margin-left: 18px;
            overflow: hidden;
            max-height: 0;
            opacity: 0;
            transition: max-height 0.25s ease, opacity 0.2s ease;
        }
        .tree-node.expanded > .tree-children {
            max-height: 2000px;
            opacity: 1;
            margin-top: 2px;
            margin-bottom: 2px;
        }
        
        /* 根节点特殊样式 */
        .tree-node.root > .tree-node-content {
            font-weight: 600;
        }
        
        /* 文件拖放区域 */
        .file-drop-zone {
            border: 2px dashed #d1d5da;
            border-radius: 6px;
            padding: 40px 20px;
            text-align: center;
            background: #fafbfc;
            transition: all 0.2s ease;
            cursor: pointer;
            margin-bottom: 16px;
        }
        .file-drop-zone:hover {
            border-color: #0366d6;
            background: #f0f7ff;
        }
        .file-drop-zone.dragover {
            border-color: #0366d6;
            background: #e7f3ff;
            box-shadow: 0 0 0 3px rgba(3, 102, 214, 0.1);
        }
        .file-drop-zone-icon {
            font-size: 48px;
            margin-bottom: 12px;
            opacity: 0.6;
        }
        .file-drop-zone-text {
            font-size: 14px;
            color: #586069;
            margin-bottom: 8px;
        }
        .file-drop-zone-hint {
            font-size: 12px;
            color: #959da5;
        }
        .file-input-wrapper {
            position: relative;
            display: inline-block;
        }
        .file-input-wrapper input[type="file"] {
            position: absolute;
            opacity: 0;
            width: 100%;
            height: 100%;
            cursor: pointer;
        }
        .file-selected-info {
            margin-top: 12px;
            padding: 12px;
            background: #f5f7fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            display: none;
        }
        .file-selected-list {
            display: flex;
            flex-direction: column;
            gap: 8px;
        }
        .file-selected-item {
            display: flex;
            align-items: center;
            justify-content: space-between;
            padding: 8px;
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 4px;
        }
        .file-selected-item-info {
            flex: 1;
        }
        .file-selected-name {
            font-weight: 500;
            color: #24292e;
            margin-bottom: 2px;
            font-size: 13px;
        }
        .file-selected-size {
            font-size: 11px;
            color: #586069;
        }
        .file-selected-remove {
            background: none;
            border: none;
            cursor: pointer;
            padding: 4px;
            color: #586069;
            display: flex;
            align-items: center;
            justify-content: center;
            border-radius: 3px;
            transition: all 0.2s;
        }
        .file-selected-remove:hover {
            background: #f5f7fa;
            color: #d73a49;
        }
        .folder-tree-toggle {
            width: 16px;
            height: 16px;
            cursor: pointer;
            text-align: center;
            font-size: 10px;
            color: #586069;
            display: inline-flex;
            align-items: center;
            justify-content: center;
            transition: transform 0.2s ease;
            flex-shrink: 0;
            user-select: none;
            margin-right: 4px;
            line-height: 1;
        }
        .folder-tree-toggle:hover {
            color: #24292e;
        }
        .folder-tree-item.selected .folder-tree-toggle {
            color: #fff;
        }
        .folder-tree-item.expanded .folder-tree-toggle {
            transform: rotate(90deg);
        }
        /* 空文件夹不显示展开图标 */
        .folder-tree-item:not(.has-children) .folder-tree-toggle {
            opacity: 0;
            cursor: default;
            width: 16px;
        }
        .folder-tree-icon {
            display: none;  /* 隐藏文件夹图标 */
        }
        .folder-tree-item-name {
            flex: 1;
            min-width: 0;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            margin-left: 0;
        }
        .selected-folder-display {
            margin-top: 12px;
            padding: 10px 12px;
            background: linear-gradient(135deg, #f6f8fa 0%, #e9ecef 100%);
            border: 1px solid #d1d5da;
            border-radius: 6px;
            font-size: 13px;
            color: #586069;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .selected-folder-display::before {
            content: '📍';
            font-size: 14px;
        }
        .selected-folder-display strong {
            color: #0366d6;
            font-weight: 600;
        }
        .folder-tree-item.selected .folder-tree-children {
            border-left-color: rgba(255, 255, 255, 0.3);
        }
        .folder-tree-item.selected .folder-tree-children .folder-tree-item {
            color: rgba(255, 255, 255, 0.9);
        }
        .folder-tree-item.selected .folder-tree-children .folder-tree-item:hover {
            background: rgba(255, 255, 255, 0.15);
        }
    </style>
</head>
<body>
    <!-- 顶部导航栏 -->
    <div class="top-nav">
        <div class="top-nav-left">
            <a href="/files-manager" class="logo" style="text-decoration: none;">
                <svg class="icon" width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M3 3h14v14H3V3zm1 1v12h12V4H4z" fill="currentColor"/>
                    <path d="M6 6h8v1H6V6zm0 3h8v1H6V9zm0 3h5v1H6v-1z" fill="currentColor"/>
                </svg>
                MarkDown 文档管理平台
            </a>
            <div class="search-container">
                <input type="search" class="search-input" id="searchInput" placeholder="搜索文档..." autocomplete="off" data-lpignore="true" data-form-type="other" name="search" onkeyup="handleSearchKeyup(event)" onfocus="showSearchHistory()" onblur="hideSearchHistory()" oninput="handleSearchInput(event)">
                <span class="search-icon">
                    <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <circle cx="7" cy="7" r="4.5" stroke="currentColor" stroke-width="1.5" fill="none"/>
                        <path d="m10 10 4 4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
                    </svg>
                </span>
                <div class="search-history" id="searchHistory">
                    <div class="search-history-header">
                        <span>搜索历史</span>
                        <button class="clear-history-btn" onclick="clearSearchHistory(event)">清除</button>
                    </div>
                    <div id="searchHistoryList"></div>
                </div>
            </div>
        </div>
        <div class="top-nav-right">
            <div class="user-menu">
                <div class="user-menu-btn" onclick="toggleUserMenu()">
                    <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <circle cx="8" cy="5" r="3" fill="currentColor"/>
                        <path d="M3 14c0-3 2-5 5-5s5 2 5 5" stroke="currentColor" stroke-width="1.5" fill="none"/>
                    </svg>
                    <span>''' + username + '''</span>
                    <svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M3 4.5l3 3 3-3" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
                    </svg>
                </div>
                <div class="user-menu-dropdown" id="userMenuDropdown">
                    <div class="user-menu-item">
                        <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <circle cx="8" cy="5" r="3" fill="currentColor"/>
                            <path d="M3 14c0-3 2-5 5-5s5 2 5 5" stroke="currentColor" stroke-width="1.5" fill="none"/>
                        </svg>
                        <span>''' + username + ''' (''' + ('管理员' if is_admin else '用户') + ''')</span>
                    </div>
                    ''' + ('<div class="user-menu-item" onclick="window.location.href=\'/user-management\'"><svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><circle cx="8" cy="5" r="3" fill="currentColor"/><circle cx="4" cy="12" r="2" fill="currentColor"/><circle cx="12" cy="12" r="2" fill="currentColor"/></svg><span>账号管理</span></div>' if is_super_admin else '') + '''
                    <div class="user-menu-item" onclick="window.location.href=\'/api-guide\'">
                        <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M8 2L2 6v8h12V6L8 2z" stroke="currentColor" stroke-width="1.5" fill="none"/>
                            <path d="M8 6v6M5 9h6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
                        </svg>
                        <span>AI接入指南</span>
                    </div>
                    <div class="user-menu-item" onclick="showChangePasswordModal()">
                        <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <rect x="4" y="7" width="8" height="6" rx="1" stroke="currentColor" stroke-width="1.5" fill="none"/>
                            <path d="M6 7V5a2 2 0 0 1 2-2h0a2 2 0 0 1 2 2v2" stroke="currentColor" stroke-width="1.5" fill="none"/>
                        </svg>
                        <span>修改密码</span>
                    </div>
                    <div class="user-menu-divider"></div>
                    <div class="user-menu-item" onclick="logout()">
                        <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M6 14H3a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1h3M10 12l4-4-4-4M14 8H6" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
                        </svg>
                        <span>退出登录</span>
                    </div>
                </div>
            </div>
        </div>
    </div>
    
    <!-- 主布局 -->
    <div class="main-layout">
        <!-- 左侧文件树 -->
        <div class="sidebar">
            <div class="sidebar-header">文件</div>
            <div class="sidebar-actions">
                <button class="sidebar-action-btn primary" onclick="showCreateFileModal()" title="新建文件">
                    <svg class="icon" width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M9 3v12M3 9h12" stroke="currentColor" stroke-width="2" stroke-linecap="round"/>
                    </svg>
                    <span>新建文件</span>
                </button>
                <button class="sidebar-action-btn" onclick="showUploadFileModal()" title="上传文件">
                    <svg class="icon" width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M6 9l3-3 3 3M9 6v9M3 15h12" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                    </svg>
                    <span>上传文件</span>
                </button>
                <button class="sidebar-action-btn" onclick="showCreateFolderModal()" title="新建文件夹">
                    <svg class="icon" width="18" height="18" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M3 5h3l1 2h8v8H3V5z" stroke="currentColor" stroke-width="1.5" fill="none"/>
                        <path d="M9 3v4M7 5h4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
                    </svg>
                    <span>新建文件夹</span>
                </button>
            </div>
            <div class="file-tree-container">
                <div class="file-tree-header" id="fileTreeHeader">
                    <button class="back-button" id="backButton" onclick="navigateToParent()" title="返回上一级" disabled>
                        <svg class="icon" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M10 12L6 8l4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                        </svg>
                    </button>
                    <div class="current-path" id="currentPathDisplay">
                        <span class="path-segment">
                            <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg" style="display: inline-block; vertical-align: middle; margin-right: 4px;">
                                <path d="M2 4h3l1 1.5h6v6H2V4z" stroke="currentColor" stroke-width="1.2" fill="none"/>
                            </svg>
                            根目录
                        </span>
                    </div>
                </div>
                <ul class="file-tree" id="fileTree"></ul>
            </div>
        </div>
        
        <!-- 主内容区 -->
        <div class="main-content">
            <!-- 内容区域 -->
            <div class="content-area">
                <!-- 搜索结果 -->
                <div id="searchResults" class="content-section search-results">
                    <h2 style="margin-bottom: 16px; display: flex; align-items: center; gap: 8px;">
                        <svg class="icon" width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <circle cx="9" cy="9" r="5.5" stroke="currentColor" stroke-width="1.5" fill="none"/>
                            <path d="m13 13 4 4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
                        </svg>
                        搜索结果
                    </h2>
                    <div id="searchResultsContent"></div>
                </div>
                
                <!-- 首页/欢迎页面 -->
                <div id="welcomeSection" class="content-section active">
                    <div style="max-width: 800px; margin: 0 auto; padding: 60px 32px; text-align: center;">
                        <div style="margin-bottom: 40px;">
                            <h1 style="font-size: 32px; font-weight: 600; color: #24292e; margin-bottom: 12px;">欢迎使用 MarkDown 文档管理平台</h1>
                            <p style="font-size: 16px; color: #586069; margin-bottom: 40px;">管理您的 Markdown 文档，轻松编辑和预览</p>
                        </div>
                        
                        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 20px;">
                            <div style="padding: 24px; background: #f6f8fa; border-radius: 8px; border: 1px solid #e1e4e8;">
                                <svg width="32" height="32" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg" style="margin: 0 auto 12px; display: block;">
                                    <path d="M9 3v12M3 9h12" stroke="#0366d6" stroke-width="2" stroke-linecap="round"/>
                                </svg>
                                <h3 style="font-size: 16px; font-weight: 600; color: #24292e; margin-bottom: 8px;">创建文件</h3>
                                <p style="font-size: 13px; color: #586069; margin-bottom: 16px;">创建新的 Markdown 文档</p>
                                <button onclick="showCreateFileModal()" style="padding: 8px 16px; background: #0366d6; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;">新建文件</button>
                            </div>
                            
                            <div style="padding: 24px; background: #f6f8fa; border-radius: 8px; border: 1px solid #e1e4e8;">
                                <svg width="32" height="32" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg" style="margin: 0 auto 12px; display: block;">
                                    <path d="M6 9l3-3 3 3M9 6v9M3 15h12" stroke="#28a745" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                                </svg>
                                <h3 style="font-size: 16px; font-weight: 600; color: #24292e; margin-bottom: 8px;">上传文件</h3>
                                <p style="font-size: 13px; color: #586069; margin-bottom: 16px;">上传现有的 Markdown 文件</p>
                                <button onclick="showUploadFileModal()" style="padding: 8px 16px; background: #28a745; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;">上传文件</button>
                            </div>
                            
                            <div style="padding: 24px; background: #f6f8fa; border-radius: 8px; border: 1px solid #e1e4e8;">
                                <svg width="32" height="32" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg" style="margin: 0 auto 12px; display: block;">
                                    <path d="M3 5h3l1 2h8v8H3V5z" stroke="#6f42c1" stroke-width="1.5" fill="none"/>
                                    <path d="M9 3v4M7 5h4" stroke="#6f42c1" stroke-width="1.5" stroke-linecap="round"/>
                                </svg>
                                <h3 style="font-size: 16px; font-weight: 600; color: #24292e; margin-bottom: 8px;">创建文件夹</h3>
                                <p style="font-size: 13px; color: #586069; margin-bottom: 16px;">组织您的文档结构</p>
                                <button onclick="showCreateFolderModal()" style="padding: 8px 16px; background: #6f42c1; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;">新建文件夹</button>
                            </div>
                            
                            <div style="padding: 24px; background: #f6f8fa; border-radius: 8px; border: 1px solid #e1e4e8;">
                                <svg width="32" height="32" viewBox="0 0 18 18" fill="none" xmlns="http://www.w3.org/2000/svg" style="margin: 0 auto 12px; display: block;">
                                    <path d="M3 4h12v10H3V4z" stroke="#dc3545" stroke-width="1.5" fill="none"/>
                                    <path d="M6 4V2a1 1 0 0 1 1-1h4a1 1 0 0 1 1v2M7 8v4M11 8v4" stroke="#dc3545" stroke-width="1.5" stroke-linecap="round"/>
                                </svg>
                                <h3 style="font-size: 16px; font-weight: 600; color: #24292e; margin-bottom: 8px;">回收站</h3>
                                <p style="font-size: 13px; color: #586069; margin-bottom: 16px;">查看已删除的文件和文件夹</p>
                                <button onclick="openTrash()" style="padding: 8px 16px; background: #dc3545; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 13px; font-weight: 500;">打开回收站</button>
                            </div>
                        </div>
                    </div>
                </div>
                
                <!-- 预览区域 -->
                <div id="previewSection" class="content-section">
                    <div class="preview-header">
                        <div class="preview-title" id="previewTitle">
                            <span class="preview-title-text" id="previewTitleText">选择一个文件开始</span>
                            <div class="preview-title-actions" id="previewTitleActions" style="display: none;">
                                <button class="title-action-btn" onclick="showMoveFileModal()" title="移动">
                                    <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M7 1v12M4 4l3-3 3 3M10 10l-3 3-3-3" stroke="currentColor" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
                                    </svg>
                                </button>
                                <button class="title-action-btn" onclick="editFileName()" title="重命名">
                                    <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M8 2l4 4-6 6H2V8l6-6z" stroke="currentColor" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
                                    </svg>
                                </button>
                                <button class="title-action-btn" onclick="showShareFileModal(previewFileData.path, previewFileData.name)" title="分享">
                                    <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M10 9.5C10.83 9.5 11.5 8.83 11.5 8C11.5 7.17 10.83 6.5 10 6.5C9.17 6.5 8.5 7.17 8.5 8C8.5 8.83 9.17 9.5 10 9.5Z" stroke="currentColor" stroke-width="1.2" fill="none"/>
                                        <path d="M4 7.5C4.83 7.5 5.5 6.83 5.5 6C5.5 5.17 4.83 4.5 4 4.5C3.17 4.5 2.5 5.17 2.5 6C2.5 6.83 3.17 7.5 4 7.5Z" stroke="currentColor" stroke-width="1.2" fill="none"/>
                                        <path d="M4 6L10 8" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
                                    </svg>
                                </button>
                                <button class="title-action-btn delete" onclick="showDeleteFileModal(previewFileData.path, previewFileData.name)" title="删除">
                                    <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M3 4h8M5 4V3a1 1 0 0 1 1-1h2a1 1 0 0 1 1v1m2 0v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4h6z" stroke="currentColor" stroke-width="1.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
                                        <path d="M6 7v3M8 7v3" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
                                    </svg>
                                </button>
                            </div>
                        </div>
                    </div>
                    <div class="view-toggle" id="viewToggle" style="display: none;">
                        <button class="view-toggle-btn active" id="renderedViewBtn" onclick="switchView('rendered')">预览</button>
                        <button class="view-toggle-btn" id="markdownViewBtn" onclick="switchView('markdown')">Markdown</button>
                    </div>
                    <!-- 预览模式 -->
                    <div class="preview-wrapper" id="previewWrapper" style="display: none;">
                        <div class="preview-content rendered" id="previewContent"></div>
                        <div class="preview-toc" id="previewToc"></div>
                    </div>
                    <!-- Markdown编辑模式：Monaco Editor -->
                    <div class="markdown-editor-wrapper" id="markdownEditorWrapper" style="display: none;">
                        <div id="monacoEditor" style="height: calc(100vh - 250px);"></div>
                    </div>
                </div>
                
                <!-- 编辑区域 -->
                <div id="editSection" class="content-section">
                    <div class="preview-header">
                        <div class="preview-title" id="editTitle">编辑文件</div>
                    </div>
                    <textarea id="editContent"></textarea>
                </div>
            </div>
        </div>
    </div>
    
    <!-- 状态提示 -->
    <div id="status" class="status"></div>
    
    <!-- 新建文件模态框 -->
    <div id="createFileModal" class="modal">
        <div class="modal-content" style="max-width: 700px;">
            <div class="modal-header">
                <h2>新建文件</h2>
            </div>
            <div class="form-group">
                <label>选择位置</label>
                <div class="folder-selector" id="createFileFolderSelector">
                    <ul class="tree-view" id="createFileFolderTree"></ul>
                </div>
                <div class="selected-folder-display" id="createFileSelectedFolderDisplay" style="display: none;">
                    已选择: <strong id="createFileSelectedFolderPath">根目录</strong>
                </div>
            </div>
            <div class="form-group">
                <label for="newFileName">文件名称</label>
                <input type="text" id="newFileName" placeholder="例如: new-file（自动添加 .md 扩展名）">
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeCreateFileModal()">取消</button>
                <button class="btn btn-primary" onclick="uploadFile()">创建</button>
            </div>
        </div>
    </div>
    
    <!-- 新建文件夹模态框 -->
    <div id="createFolderModal" class="modal">
        <div class="modal-content" style="max-width: 600px;">
            <div class="modal-header">
                <h2>新建文件夹</h2>
            </div>
            <div class="form-group">
                <label>选择位置</label>
                <div class="folder-selector" id="folderSelector">
                    <ul class="tree-view" id="folderTree"></ul>
                </div>
                <div class="selected-folder-display" id="selectedFolderDisplay" style="display: none;">
                    已选择: <strong id="selectedFolderPath">根目录</strong>
                </div>
            </div>
            <div class="form-group">
                <label for="newFolderName">文件夹名称</label>
                <input type="text" id="newFolderName" placeholder="例如: new-folder">
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeCreateFolderModal()">取消</button>
                <button class="btn btn-primary" onclick="createFolder()">创建</button>
            </div>
        </div>
    </div>
    
    <!-- 分享文件模态框 -->
    <div id="shareFileModal" class="modal" onclick="if(event.target === this) closeShareFileModal()">
        <div class="modal-content" style="max-width: 500px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>分享文件</h2>
            </div>
            <div class="form-group">
                <label style="display: flex; align-items: center; gap: 8px;">
                    <input type="checkbox" id="shareEnabled" onchange="toggleShareSettings()" style="width: 18px; height: 18px;">
                    <span>开启分享</span>
                </label>
            </div>
            <div id="shareSettings" style="display: none;">
                <div class="form-group">
                    <label for="sharePermission">权限</label>
                    <select id="sharePermission" class="form-control">
                        <option value="view">仅查看</option>
                        <option value="edit">可编辑</option>
                    </select>
                </div>
                <div class="form-group">
                    <label for="shareExpires">有效期</label>
                    <select id="shareExpires" class="form-control" onchange="updateExpiresDisplay()">
                        <option value="24">24小时</option>
                        <option value="168" selected>7天</option>
                        <option value="720">30天</option>
                    </select>
                    <div id="expiresDisplay" style="margin-top: 8px; font-size: 13px; color: #586069; padding: 8px; background: #f6f8fa; border-radius: 4px;">
                        <span id="expiresText">有效期至：计算中...</span>
                    </div>
                </div>
            </div>
            <div class="form-group" id="shareLinkGroup" style="display: none;">
                <label>分享链接</label>
                <div style="display: flex; gap: 8px;">
                    <input type="text" id="shareLinkInput" readonly style="flex: 1; padding: 8px; border: 1px solid #e1e4e8; border-radius: 4px;">
                    <button class="btn btn-primary" onclick="copyShareLink()" style="padding: 8px 16px;">复制</button>
                </div>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeShareFileModal()">取消</button>
                <button class="btn btn-primary" id="shareSaveBtn" onclick="saveShareSettings()">保存</button>
            </div>
        </div>
    </div>
    
    <!-- 删除文件确认模态框 -->
    <div id="deleteFileModal" class="modal" onclick="if(event.target === this) closeDeleteFileModal()">
        <div class="modal-content" style="max-width: 500px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>删除文件</h2>
            </div>
            <div class="form-group">
                <p id="deleteFileMessage">确定要删除此文件吗？</p>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeDeleteFileModal()">取消</button>
                <button class="btn btn-danger" onclick="confirmDeleteFile()">删除</button>
            </div>
        </div>
    </div>
    
    <!-- 删除文件夹确认模态框 -->
    <div id="deleteFolderModal" class="modal" onclick="if(event.target === this) closeDeleteFolderModal()">
        <div class="modal-content" style="max-width: 500px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>删除文件夹</h2>
            </div>
            <div class="form-group">
                <p id="deleteFolderMessage">确定要删除此文件夹及其所有内容吗？</p>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeDeleteFolderModal()">取消</button>
                <button class="btn btn-danger" onclick="confirmDeleteFolder()">删除</button>
            </div>
        </div>
    </div>
    
    <!-- 移动文件/文件夹模态框 -->
    <div id="moveFileModal" class="modal" onclick="if(event.target === this) closeMoveFileModal()">
        <div class="modal-content" style="max-width: 700px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>移动文件/文件夹</h2>
            </div>
            <div class="form-group">
                <label>选择目标位置</label>
                <div class="folder-selector" id="moveFileFolderSelector">
                    <ul class="tree-view" id="moveFileFolderTree"></ul>
                </div>
                <div class="selected-folder-display" id="moveSelectedFolderDisplay" style="display: none;">
                    已选择: <strong id="moveSelectedFolderPath">根目录</strong>
                </div>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeMoveFileModal()">取消</button>
                <button class="btn btn-primary" onclick="confirmMoveFile()">移动</button>
            </div>
        </div>
    </div>
    
    <!-- 删除用户确认模态框 -->
    <div id="deleteUserModal" class="modal" onclick="if(event.target === this) closeDeleteUserModal()">
        <div class="modal-content" style="max-width: 500px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>删除用户</h2>
            </div>
            <div class="form-group">
                <p id="deleteUserMessage">确定要删除此用户吗？</p>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeDeleteUserModal()">取消</button>
                <button class="btn btn-danger" onclick="confirmDeleteUser()">删除</button>
            </div>
        </div>
    </div>
    
    <!-- 重命名文件夹模态框 -->
    <div id="renameFolderModal" class="modal" onclick="if(event.target === this) closeRenameFolderModal()">
        <div class="modal-content" style="max-width: 500px;" onclick="event.stopPropagation()">
            <div class="modal-header">
                <h2>重命名文件夹</h2>
            </div>
            <div class="form-group">
                <label for="renameFolderName">文件夹名称</label>
                <input type="text" id="renameFolderName" placeholder="请输入新名称">
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeRenameFolderModal()">取消</button>
                <button class="btn btn-primary" onclick="confirmRenameFolder()">确定</button>
            </div>
        </div>
    </div>
    
    <!-- 上传文件模态框 -->
    <div id="uploadFileModal" class="modal">
        <div class="modal-content" style="max-width: 700px;">
            <div class="modal-header">
                <h2>上传文件</h2>
            </div>
            
            <div class="form-group">
                <label>选择位置</label>
                <div class="folder-selector" id="uploadFolderSelector">
                    <ul class="tree-view" id="uploadFolderTree"></ul>
                </div>
                <div class="selected-folder-display" id="uploadSelectedFolderDisplay" style="display: none;">
                    已选择: <strong id="uploadSelectedFolderPath">根目录</strong>
                </div>
            </div>
            
            <!-- 文件拖放区域 -->
            <div class="file-drop-zone" id="fileDropZone" onclick="document.getElementById('fileInput').click()">
                <div class="file-drop-zone-icon">📄</div>
                <div class="file-drop-zone-text">拖放 Markdown 文件到此处，或点击选择文件</div>
                <div class="file-drop-zone-hint">仅支持 .md 格式文件</div>
                <div class="file-input-wrapper">
                    <input type="file" id="fileInput" accept=".md" multiple onchange="handleFileSelect(event)">
                </div>
            </div>
            
            <!-- 已选择文件信息 -->
            <div class="file-selected-info" id="fileSelectedInfo" style="display: none;">
                <div class="file-selected-list" id="fileSelectedList"></div>
            </div>
            
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeUploadFileModal()">取消</button>
                <button class="btn btn-primary" onclick="uploadFileFromModal()">上传</button>
            </div>
        </div>
    </div>
    
    <!-- 修改密码模态框 -->
    <div id="changePasswordModal" class="modal">
        <div class="modal-content">
            <div class="modal-header">
                <h2>修改密码</h2>
            </div>
            <div class="form-group">
                <label for="oldPassword">当前密码</label>
                <input type="password" id="oldPassword" required>
            </div>
            <div class="form-group">
                <label for="newPassword">新密码</label>
                <input type="password" id="newPassword" required>
            </div>
            <div class="form-group">
                <label for="confirmPassword">确认新密码</label>
                <input type="password" id="confirmPassword" required>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeChangePasswordModal()">取消</button>
                <button class="btn btn-primary" onclick="changePassword()">保存</button>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        let currentFile = '';
        let rawContent = '';
        let searchTimeout = null;
        let saveTimeout = null;  // Monaco Editor 自动保存定时器
        let permission = 'edit';  // 文件管理页面总是允许编辑
        let previewFileData = {
            path: '',
            name: ''
        };
        
        // 用户菜单切换
        function toggleUserMenu() {
            const dropdown = document.getElementById('userMenuDropdown');
            dropdown.classList.toggle('active');
        }
        
        // 点击外部关闭菜单
        document.addEventListener('click', function(e) {
            const menu = document.getElementById('userMenuDropdown');
            const btn = document.querySelector('.user-menu-btn');
            if (!menu.contains(e.target) && !btn.contains(e.target)) {
                menu.classList.remove('active');
            }
        });
        
        async function checkAuth() {
            try {
                const response = await fetch('/api/list');
                if (response.status === 401 || response.status === 302) {
                    window.location.href = '/login';
                    return false;
                }
                return true;
            } catch (error) {
                window.location.href = '/login';
                return false;
            }
        }
        
        async function logout() {
            try {
                await fetch('/api/logout');
                window.location.href = '/login';
            } catch (error) {
                window.location.href = '/login';
            }
        }
        
        function showChangePasswordModal() {
            document.getElementById('changePasswordModal').classList.add('active');
            document.getElementById('userMenuDropdown').classList.remove('active');
        }
        
        function closeChangePasswordModal() {
            document.getElementById('changePasswordModal').classList.remove('active');
            document.getElementById('oldPassword').value = '';
            document.getElementById('newPassword').value = '';
            document.getElementById('confirmPassword').value = '';
        }
        
        function showCreateFileModal() {
            document.getElementById('createFileModal').classList.add('active');
        }
        
        function closeCreateFileModal() {
            document.getElementById('createFileModal').classList.remove('active');
            document.getElementById('newFileName').value = '';
        }
        
        // 统一的文件夹选择器变量
        let selectedParentFolder = '';  // 新建文件夹使用
        let selectedCreateFileFolder = '';  // 新建文件使用
        let selectedUploadFolder = '';  // 上传文件使用
        let folderTreeData = [];
        
        // 按需加载文件夹（类似文件管理器的逐层展开方式）
        async function loadFolderChildren(parentPath = '') {
            try {
                const url = parentPath 
                    ? `${API_BASE}/list?path=${encodeURIComponent(parentPath)}`
                    : `${API_BASE}/list`;
                const response = await fetch(url);
                const data = await response.json();
                if (data.success) {
                    return data.items.filter(item => item.type === 'folder');
                }
                return [];
            } catch (error) {
                showStatus('加载文件夹列表失败: ' + error.message, 'error');
                return [];
            }
        }
        
        // 专业的树形组件实现
        async function buildFolderTree(treeContainerId, onSelect, excludePaths = []) {
            const treeContainer = document.getElementById(treeContainerId);
            if (!treeContainer) return;
            
            // 清空容器并设置为树形结构
            treeContainer.innerHTML = '';
            treeContainer.className = 'tree-view';
            
            // 创建根节点
            const rootNode = createTreeNode('', '根目录', true, treeContainerId, onSelect, excludePaths);
            // 保存excludePaths到根节点，供子节点使用
            if (excludePaths.length > 0) {
                rootNode.setAttribute('data-exclude-paths', excludePaths.join(','));
            }
            treeContainer.appendChild(rootNode);
            
            // 获取根节点的子节点容器
            const rootChildren = rootNode.querySelector('.tree-children');
            
            // 加载根目录下的文件夹，作为根节点的子节点
            const rootFolders = await loadFolderChildren('');
            // 排除指定的路径
            const filteredFolders = rootFolders.filter(folder => {
                return !excludePaths.some(excludePath => 
                    folder.path === excludePath || folder.path.startsWith(excludePath + '/')
                );
            });
            filteredFolders.sort((a, b) => a.name.localeCompare(b.name));
            
            // 将根目录下的文件夹添加到根节点的子节点容器中
            for (const folder of filteredFolders) {
                const node = createTreeNode(folder.path, folder.name, false, treeContainerId, onSelect, excludePaths);
                rootChildren.appendChild(node);
            }
            
            // 如果有子文件夹，自动展开根节点
            if (filteredFolders.length > 0) {
                rootNode.classList.add('expanded');
                const rootToggle = rootNode.querySelector('.tree-toggle');
                if (rootToggle) {
                    rootToggle.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 4l3 3 3-3" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';  // 下箭头表示展开
                    rootToggle.classList.add('expanded');
                }
                rootChildren.setAttribute('data-loaded', 'true');
            } else {
                // 没有子文件夹，隐藏根节点的展开按钮
                const rootToggle = rootNode.querySelector('.tree-toggle');
                if (rootToggle) {
                    rootToggle.classList.add('empty');
                    rootToggle.innerHTML = '';
                }
            }
        }
        
        // 创建树节点
        function createTreeNode(folderPath, folderName, isRoot, containerId, onSelect, excludePaths = []) {
            const node = document.createElement('li');
            node.className = 'tree-node';
            if (isRoot) {
                node.classList.add('root');
            }
            node.setAttribute('data-folder-path', folderPath);
            
            // 节点内容
            const content = document.createElement('div');
            content.className = 'tree-node-content';
            
            // 展开/折叠按钮（使用箭头图标）
            const toggle = document.createElement('span');
            toggle.className = 'tree-toggle';
            toggle.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M4 3l4 3-4 3" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';  // 右箭头表示折叠
            toggle.setAttribute('data-folder-path', folderPath);
            toggle.onclick = async function(e) {
                e.stopPropagation();
                await toggleTreeNode(toggle, containerId, onSelect);
            };
            content.appendChild(toggle);
            
            // 节点标签
            const label = document.createElement('span');
            label.className = 'tree-node-label';
            label.textContent = folderName;
            content.appendChild(label);
            
            // 点击整个内容区域选择（展开按钮除外）
            content.onclick = async function(e) {
                if (e.target.classList.contains('tree-toggle')) {
                    return;  // 点击展开按钮不选择
                }
                e.stopPropagation();
                await selectTreeNode(node, folderPath, containerId, onSelect);
            };
            
            node.appendChild(content);
            
            // 子节点容器
            const children = document.createElement('ul');
            children.className = 'tree-children';
            children.setAttribute('data-loaded', 'false');
            node.appendChild(children);
            
            return node;
        }
        
        // 展开/折叠树节点
        async function toggleTreeNode(toggle, containerId, onSelect) {
            const node = toggle.closest('.tree-node');
            const children = node.querySelector('.tree-children');
            const isExpanded = node.classList.contains('expanded');
            const isLoaded = children.getAttribute('data-loaded') === 'true';
            const folderPath = toggle.getAttribute('data-folder-path');
            
            if (isExpanded) {
                // 折叠
                node.classList.remove('expanded');
                toggle.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M4 3l4 3-4 3" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';  // 右箭头表示折叠
                toggle.classList.remove('expanded');
            } else {
                // 展开
                node.classList.add('expanded');
                toggle.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 4l3 3 3-3" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';  // 下箭头表示展开
                toggle.classList.add('expanded');
                
                // 如果还未加载，则加载子文件夹
                if (!isLoaded) {
                    try {
                        const childFolders = await loadFolderChildren(folderPath);
                        // 获取excludePaths（从根节点传递下来）
                        const treeContainer = document.getElementById(containerId);
                        const rootNode = treeContainer ? treeContainer.querySelector('.tree-node.root') : null;
                        const rootExcludePaths = rootNode ? rootNode.getAttribute('data-exclude-paths') : '';
                        const excludePathsArray = rootExcludePaths ? rootExcludePaths.split(',') : [];
                        
                        // 排除指定的路径
                        const filteredFolders = childFolders.filter(folder => {
                            return !excludePathsArray.some(excludePath => 
                                folder.path === excludePath || folder.path.startsWith(excludePath + '/')
                            );
                        });
                        
                        if (filteredFolders.length === 0) {
                            // 没有子文件夹，标记为空
                            toggle.classList.add('empty');
                            toggle.innerHTML = '';
                        } else {
                            // 清空容器，防止重复添加
                            children.innerHTML = '';
                            filteredFolders.sort((a, b) => a.name.localeCompare(b.name));
                            
                            for (const folder of filteredFolders) {
                                const childNode = createTreeNode(folder.path, folder.name, false, containerId, onSelect, excludePathsArray);
                                children.appendChild(childNode);
                            }
                        }
                        
                        children.setAttribute('data-loaded', 'true');
                    } catch (error) {
                        console.error('加载子文件夹失败:', error);
                        toggle.classList.add('empty');
                        toggle.innerHTML = '';
                    }
                }
            }
        }
        
        // 选择树节点
        async function selectTreeNode(node, folderPath, containerId, onSelect) {
            // 移除同一容器中其他节点的选中状态
            const container = document.getElementById(containerId);
            if (container) {
                container.querySelectorAll('.tree-node-content.selected').forEach(item => {
                    item.classList.remove('selected');
                });
            }
            
            // 添加选中状态
            const content = node.querySelector('.tree-node-content');
            if (content) {
                content.classList.add('selected');
            }
            
            // 调用选择回调
            await onSelect(folderPath, node, containerId);
        }
        
        // 根据路径选择文件夹（自动展开路径）
        async function selectFolderByPath(targetPath, containerId, onSelect) {
            if (!targetPath) {
                // 选择根目录
                const container = document.getElementById(containerId);
                if (container) {
                    const rootNode = container.querySelector('.tree-node.root');
                    if (rootNode) {
                        await selectTreeNode(rootNode, '', containerId, onSelect);
                    }
                }
                return;
            }
            
            const pathSegments = targetPath.split('/').filter(s => s);
            const container = document.getElementById(containerId);
            if (!container) return;
            
            let currentNode = container.querySelector('.tree-node.root');
            if (!currentNode) return;
            
            // 逐级展开路径
            for (let i = 0; i < pathSegments.length; i++) {
                const segment = pathSegments[i];
                const currentPath = pathSegments.slice(0, i + 1).join('/');
                
                // 确保当前节点已展开
                if (!currentNode.classList.contains('expanded')) {
                    const toggle = currentNode.querySelector('.tree-toggle');
                    if (toggle) {
                        await toggleTreeNode(toggle, containerId, onSelect);
                    }
                }
                
                // 等待子节点加载
                await new Promise(resolve => setTimeout(resolve, 100));
                
                // 查找匹配的子节点
                const children = currentNode.querySelector('.tree-children');
                if (!children) break;
                
                const childNodes = children.querySelectorAll('.tree-node');
                let found = false;
                
                for (const childNode of childNodes) {
                    const childPath = childNode.getAttribute('data-folder-path');
                    if (childPath === currentPath) {
                        currentNode = childNode;
                        found = true;
                        break;
                    }
                }
                
                if (!found) break;
            }
            
            // 选中最终节点
            if (currentNode) {
                await selectTreeNode(currentNode, targetPath, containerId, onSelect);
            }
        }
        
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        // 新建文件夹的选择处理
        async function selectFolder(folderPath, node, containerId) {
            selectedParentFolder = folderPath;
            
            // 如果选中的文件夹有子文件夹，自动展开
            if (!node.classList.contains('expanded')) {
                const toggle = node.querySelector('.tree-toggle');
                if (toggle && toggle.querySelector('svg')) {
                    await toggleTreeNode(toggle, containerId, selectFolder);
                }
            }
            
            // 更新显示
            const display = document.getElementById('selectedFolderDisplay');
            const pathDisplay = document.getElementById('selectedFolderPath');
            if (display && pathDisplay) {
                if (folderPath) {
                    pathDisplay.textContent = folderPath;
                } else {
                    pathDisplay.textContent = '根目录';
                }
                display.style.display = 'block';
            }
        }
        
        // 新建文件的选择处理
        async function selectCreateFileFolder(folderPath, node, containerId) {
            selectedCreateFileFolder = folderPath;
            
            if (!node.classList.contains('expanded')) {
                const toggle = node.querySelector('.tree-toggle');
                if (toggle && toggle.querySelector('svg')) {
                    await toggleTreeNode(toggle, containerId, selectCreateFileFolder);
                }
            }
            
            const display = document.getElementById('createFileSelectedFolderDisplay');
            const pathDisplay = document.getElementById('createFileSelectedFolderPath');
            if (display && pathDisplay) {
                if (folderPath) {
                    pathDisplay.textContent = folderPath;
                } else {
                    pathDisplay.textContent = '根目录';
                }
                display.style.display = 'block';
            }
        }
        
        // 上传文件的选择处理
        async function selectUploadFolder(folderPath, node, containerId) {
            selectedUploadFolder = folderPath;
            
            if (!node.classList.contains('expanded')) {
                const toggle = node.querySelector('.tree-toggle');
                if (toggle && toggle.querySelector('svg')) {
                    await toggleTreeNode(toggle, containerId, selectUploadFolder);
                }
            }
            
            const display = document.getElementById('uploadSelectedFolderDisplay');
            const pathDisplay = document.getElementById('uploadSelectedFolderPath');
            if (display && pathDisplay) {
                if (folderPath) {
                    pathDisplay.textContent = folderPath;
                } else {
                    pathDisplay.textContent = '根目录';
                }
                display.style.display = 'block';
            }
        }
        
        async function showCreateFolderModal() {
            // 自动定位到当前目录
            selectedParentFolder = currentDirectory || '';
            document.getElementById('newFolderName').value = '';
            document.getElementById('selectedFolderDisplay').style.display = 'none';
            document.getElementById('createFolderModal').classList.add('active');
            await buildFolderTree('folderTree', selectFolder);
            
            // 定位到当前目录并选中
            if (selectedParentFolder) {
                await selectFolderByPath(selectedParentFolder, 'folderTree', selectFolder);
            } else {
                // 选中根目录
                const rootNode = document.querySelector('#folderTree .tree-node.root');
                if (rootNode) {
                    await selectTreeNode(rootNode, '', 'folderTree', selectFolder);
                }
            }
        }
        
        function closeCreateFolderModal() {
            document.getElementById('createFolderModal').classList.remove('active');
            document.getElementById('newFolderName').value = '';
            selectedParentFolder = '';
            document.getElementById('selectedFolderDisplay').style.display = 'none';
        }
        
        async function showCreateFileModal() {
            // 自动定位到当前目录
            selectedCreateFileFolder = currentDirectory || '';
            document.getElementById('newFileName').value = '';
            document.getElementById('createFileSelectedFolderDisplay').style.display = 'none';
            document.getElementById('createFileModal').classList.add('active');
            await buildFolderTree('createFileFolderTree', selectCreateFileFolder);
            
            // 定位到当前目录并选中
            if (selectedCreateFileFolder) {
                await selectFolderByPath(selectedCreateFileFolder, 'createFileFolderTree', selectCreateFileFolder);
            } else {
                // 选中根目录
                const rootNode = document.querySelector('#createFileFolderTree .tree-node.root');
                if (rootNode) {
                    await selectTreeNode(rootNode, '', 'createFileFolderTree', selectCreateFileFolder);
                }
            }
        }
        
        function closeCreateFileModal() {
            document.getElementById('createFileModal').classList.remove('active');
            document.getElementById('newFileName').value = '';
            selectedCreateFileFolder = '';
            document.getElementById('createFileSelectedFolderDisplay').style.display = 'none';
        }
        
        let uploadedFiles = [];
        
        async function showUploadFileModal() {
            // 自动定位到当前目录
            selectedUploadFolder = currentDirectory || '';
            uploadedFiles = [];
            document.getElementById('fileInput').value = '';
            const fileSelectedInfo = document.getElementById('fileSelectedInfo');
            if (fileSelectedInfo) {
                fileSelectedInfo.style.display = 'none';
            }
            const fileSelectedList = document.getElementById('fileSelectedList');
            if (fileSelectedList) {
                fileSelectedList.innerHTML = '';
            }
            document.getElementById('uploadSelectedFolderDisplay').style.display = 'none';
            document.getElementById('uploadFileModal').classList.add('active');
            await buildFolderTree('uploadFolderTree', selectUploadFolder);
            
            // 定位到当前目录并选中
            if (selectedUploadFolder) {
                await selectFolderByPath(selectedUploadFolder, 'uploadFolderTree', selectUploadFolder);
            } else {
                // 选中根目录
                const rootNode = document.querySelector('#uploadFolderTree .tree-node.root');
                if (rootNode) {
                    await selectTreeNode(rootNode, '', 'uploadFolderTree', selectUploadFolder);
                }
            }
        }
        
        function closeUploadFileModal() {
            document.getElementById('uploadFileModal').classList.remove('active');
            document.getElementById('fileInput').value = '';
            const fileSelectedInfo = document.getElementById('fileSelectedInfo');
            if (fileSelectedInfo) {
                fileSelectedInfo.style.display = 'none';
            }
            const fileSelectedList = document.getElementById('fileSelectedList');
            if (fileSelectedList) {
                fileSelectedList.innerHTML = '';
            }
            selectedUploadFolder = '';
            uploadedFiles = [];
        }
        
        function handleFileSelect(event) {
            const files = Array.from(event.target.files);
            if (files.length === 0) return;
            
            // 过滤出 .md 文件
            const mdFiles = files.filter(file => file.name.endsWith('.md'));
            if (mdFiles.length === 0) {
                showStatus('仅支持 Markdown (.md) 格式文件', 'error');
                return;
            }
            
            if (mdFiles.length < files.length) {
                showStatus(`已过滤 ${files.length - mdFiles.length} 个非 .md 文件`, 'error');
            }
            
            uploadedFiles = mdFiles;
            
            // 显示文件列表
            const infoDiv = document.getElementById('fileSelectedInfo');
            const listDiv = document.getElementById('fileSelectedList');
            if (!infoDiv || !listDiv) return;
            
            listDiv.innerHTML = '';
            
            mdFiles.forEach((file, index) => {
                const fileItem = document.createElement('div');
                fileItem.className = 'file-selected-item';
                fileItem.innerHTML = `
                    <div class="file-selected-item-info">
                        <div class="file-selected-name">${file.name}</div>
                        <div class="file-selected-size">${formatFileSize(file.size)}</div>
                    </div>
                    <button class="file-selected-remove" onclick="removeSelectedFile(${index})" title="移除">
                        <svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg">
                            <path d="M3.5 3.5l7 7M10.5 3.5l-7 7" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/>
                        </svg>
                    </button>
                `;
                listDiv.appendChild(fileItem);
            });
            
            infoDiv.style.display = 'block';
        }
        
        function removeSelectedFile(index) {
            uploadedFiles.splice(index, 1);
            const fileInput = document.getElementById('fileInput');
            const dataTransfer = new DataTransfer();
            uploadedFiles.forEach(file => dataTransfer.items.add(file));
            fileInput.files = dataTransfer.files;
            handleFileSelect({ target: fileInput });
        }
        
        function formatFileSize(bytes) {
            if (bytes === 0) return '0 B';
            const k = 1024;
            const sizes = ['B', 'KB', 'MB', 'GB'];
            const i = Math.floor(Math.log(bytes) / Math.log(k));
            return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
        }
        
        // 拖放事件处理
        document.addEventListener('DOMContentLoaded', function() {
            const dropZone = document.getElementById('fileDropZone');
            if (dropZone) {
                dropZone.addEventListener('dragover', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.add('dragover');
                });
                
                dropZone.addEventListener('dragleave', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.remove('dragover');
                });
                
                dropZone.addEventListener('drop', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.remove('dragover');
                    
                    const files = Array.from(e.dataTransfer.files);
                    if (files.length > 0) {
                        // 过滤出 .md 文件
                        const mdFiles = files.filter(file => file.name.endsWith('.md'));
                        if (mdFiles.length === 0) {
                            showStatus('仅支持 Markdown (.md) 格式文件', 'error');
                            return;
                        }
                        
                        if (mdFiles.length < files.length) {
                            showStatus(`已过滤 ${files.length - mdFiles.length} 个非 .md 文件`, 'error');
                        }
                        
                        // 模拟文件选择
                        const dataTransfer = new DataTransfer();
                        mdFiles.forEach(file => dataTransfer.items.add(file));
                        const fileInput = document.getElementById('fileInput');
                        fileInput.files = dataTransfer.files;
                        handleFileSelect({ target: fileInput });
                    }
                });
            }
        });
        
        async function uploadFileFromModal() {
            if (uploadedFiles.length === 0) {
                showStatus('请选择要上传的文件', 'error');
                return;
            }
            
            let successCount = 0;
            let failCount = 0;
            const errors = [];
            
            // 批量上传文件
            for (const file of uploadedFiles) {
                try {
                    // 使用原文件名
                    let filePath = file.name;
                    
                    // 组合完整路径
                    if (selectedUploadFolder) {
                        filePath = selectedUploadFolder + '/' + filePath;
                    }
                    
                    // 读取文件内容
                    const fileContent = await new Promise((resolve, reject) => {
                        const reader = new FileReader();
                        reader.onload = function(e) {
                            resolve(e.target.result);
                        };
                        reader.onerror = function(e) {
                            reject(new Error('读取文件失败'));
                        };
                        reader.readAsText(file, 'UTF-8');
                    });
                    
                    const response = await fetch(`${API_BASE}/upload`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'include',  // 包含 Session Cookie（系统内使用）
                        body: JSON.stringify({ path: filePath, content: fileContent })
                    });
                    const data = await response.json();
                    if (data.success) {
                        successCount++;
                    } else {
                        failCount++;
                        errors.push(file.name + ': ' + (data.message || '上传失败'));
                    }
                } catch (error) {
                    failCount++;
                    errors.push(file.name + ': ' + error.message);
                }
            }
            
            // 显示上传结果
            if (successCount > 0 && failCount === 0) {
                showStatus(`成功上传 ${successCount} 个文件！`, 'success');
                closeUploadFileModal();
                
                // 刷新文件树，如果上传到指定目录，则导航到该目录
                if (selectedUploadFolder) {
                    await navigateToPath(selectedUploadFolder);
                } else {
                    await loadFileTree(currentDirectory);
                }
                
                // 如果只上传了一个文件，自动预览
                if (uploadedFiles.length === 1) {
                    let filePath = uploadedFiles[0].name;
                    if (selectedUploadFolder) {
                        filePath = selectedUploadFolder + '/' + filePath;
                    }
                    await previewFile(filePath);
                }
            } else if (successCount > 0 && failCount > 0) {
                showStatus(`成功上传 ${successCount} 个文件，失败 ${failCount} 个`, 'error');
                console.error('上传错误:', errors);
                
                // 即使有部分失败，也刷新文件树显示成功的文件
                if (selectedUploadFolder) {
                    await navigateToPath(selectedUploadFolder);
                } else {
                    await loadFileTree(currentDirectory);
                }
            } else {
                showStatus(`上传失败: ${errors.join('; ')}`, 'error');
            }
        }
        
        async function changePassword() {
            const oldPassword = document.getElementById('oldPassword').value;
            const newPassword = document.getElementById('newPassword').value;
            const confirmPassword = document.getElementById('confirmPassword').value;
            
            if (!oldPassword || !newPassword || !confirmPassword) {
                showStatus('请填写所有字段', 'error');
                return;
            }
            
            if (newPassword !== confirmPassword) {
                showStatus('新密码和确认密码不一致', 'error');
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/change-password`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        old_password: oldPassword,
                        new_password: newPassword
                    })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('密码修改成功！', 'success');
                    closeChangePasswordModal();
                } else {
                    showStatus(data.message || '密码修改失败', 'error');
                }
            } catch (error) {
                showStatus('密码修改失败: ' + error.message, 'error');
            }
        }
        
        let currentDirectory = '';
        
        function navigateToParent() {
            if (!currentDirectory || currentDirectory === '') return;
            const segments = currentDirectory.split('/').filter(s => s);
            if (segments.length > 0) {
                segments.pop();
                const parentPath = segments.join('/');
                navigateToPath(parentPath);
            } else {
                navigateToPath('');
            }
        }
        
        function updatePathDisplay(path) {
            const pathDisplay = document.getElementById('currentPathDisplay');
            const backButton = document.getElementById('backButton');
            
            // 更新返回按钮状态
            if (backButton) {
                backButton.disabled = !path || path === '';
            }
            
            if (!path || path === '') {
                const rootSpan = document.createElement('span');
                rootSpan.className = 'path-segment';
                rootSpan.innerHTML = '<svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg" style="display: inline-block; vertical-align: middle; margin-right: 4px;"><path d="M2 4h3l1 1.5h6v6H2V4z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg> 根目录';
                rootSpan.onclick = function() { navigateToPath(''); };
                pathDisplay.innerHTML = '';
                pathDisplay.appendChild(rootSpan);
                return;
            }
            
            const segments = path.split('/').filter(s => s);
            pathDisplay.innerHTML = '';
            
            // 根目录
            const rootSpan = document.createElement('span');
            rootSpan.className = 'path-segment';
            rootSpan.innerHTML = '<svg class="icon" width="14" height="14" viewBox="0 0 14 14" fill="none" xmlns="http://www.w3.org/2000/svg" style="display: inline-block; vertical-align: middle; margin-right: 4px;"><path d="M2 4h3l1 1.5h6v6H2V4z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg> 根目录';
            rootSpan.onclick = function() { navigateToPath(''); };
            pathDisplay.appendChild(rootSpan);
            
            let currentPath = '';
            segments.forEach((segment, index) => {
                currentPath += (currentPath ? '/' : '') + segment;
                
                // 分隔符
                const separator = document.createElement('span');
                separator.className = 'path-separator';
                separator.textContent = '/';
                pathDisplay.appendChild(separator);
                
                // 路径段
                const segmentSpan = document.createElement('span');
                segmentSpan.className = 'path-segment';
                segmentSpan.textContent = segment;
                segmentSpan.onclick = (function(p) {
                    return function() { navigateToPath(p); };
                })(currentPath);
                pathDisplay.appendChild(segmentSpan);
            });
        }
        
        async function navigateToPath(path) {
            currentDirectory = path || '';
            await loadFileTree();
        }
        
        async function loadFileTree(path) {
            if (path !== undefined) {
                currentDirectory = path || '';
            }
            
            try {
                const url = currentDirectory 
                    ? `${API_BASE}/list?path=${encodeURIComponent(currentDirectory)}`
                    : `${API_BASE}/list`;
                const response = await fetch(url, { credentials: 'include' });
                if (!response.ok) {
                    if (response.status === 401 || response.status === 403) {
                        window.location.href = '/login';
                        return;
                    }
                }
                const data = await response.json();
                if (data.success) {
                    // 更新路径显示
                    updatePathDisplay(data.current_path || currentDirectory);
                    
                    const fileTree = document.getElementById('fileTree');
                    fileTree.innerHTML = '';
                    
                    // 如果不是根目录，显示返回上级按钮
                    if (currentDirectory) {
                        const backLi = document.createElement('li');
                        backLi.className = 'file-tree-item back';
                        backLi.innerHTML = '<span class="file-icon"><svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M8 12L4 8l4-4M4 8h8" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg></span><span>返回上级</span>';
                        backLi.onclick = () => {
                            const parentPath = currentDirectory.split('/').slice(0, -1).join('/');
                            navigateToPath(parentPath);
                        };
                        fileTree.appendChild(backLi);
                    }
                    
                    // 排序：文件夹在前，文件在后，各自按名称排序
                    data.items.sort((a, b) => {
                        if (a.type !== b.type) {
                            return a.type === 'folder' ? -1 : 1;
                        }
                        return a.name.localeCompare(b.name);
                    });
                    
                    data.items.forEach(item => {
                        const li = document.createElement('li');
                        li.className = 'file-tree-item ' + item.type;
                        
                        // 图标
                        const icon = document.createElement('span');
                        icon.className = 'file-icon';
                        const iconSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
                        iconSvg.setAttribute('class', 'icon');
                        iconSvg.setAttribute('width', '16');
                        iconSvg.setAttribute('height', '16');
                        iconSvg.setAttribute('viewBox', '0 0 16 16');
                        iconSvg.setAttribute('fill', 'none');
                        iconSvg.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
                        
                        if (item.type === 'folder') {
                            const path1 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
                            path1.setAttribute('d', 'M2 4h3l1 1.5h8v8H2V4z');
                            path1.setAttribute('stroke', 'currentColor');
                            path1.setAttribute('stroke-width', '1.2');
                            iconSvg.appendChild(path1);
                        } else {
                            const path1 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
                            path1.setAttribute('d', 'M4 2h8v12H4V2z');
                            path1.setAttribute('stroke', 'currentColor');
                            path1.setAttribute('stroke-width', '1.2');
                            iconSvg.appendChild(path1);
                            const path2 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
                            path2.setAttribute('d', 'M6 5h4M6 8h4M6 11h2');
                            path2.setAttribute('stroke', 'currentColor');
                            path2.setAttribute('stroke-width', '1');
                            path2.setAttribute('stroke-linecap', 'round');
                            iconSvg.appendChild(path2);
                        }
                        icon.appendChild(iconSvg);
                        li.appendChild(icon);
                        
                        // 名称
                        const name = document.createElement('span');
                        name.className = 'file-item-name';
                        name.textContent = item.name;
                        name.setAttribute('data-path', item.path);
                        li.appendChild(name);
                        
                        // 如果是文件且已分享，添加分享标记
                        if (item.type === 'file' && item.is_shared) {
                            const shareIcon = document.createElement('span');
                            shareIcon.className = 'share-indicator';
                            shareIcon.title = '已分享';
                            shareIcon.innerHTML = '🔗';
                            shareIcon.style.cssText = 'margin-left: 6px; font-size: 12px; opacity: 0.7; vertical-align: middle;';
                            name.appendChild(shareIcon);
                        }
                        
                        // 操作按钮（仅文件夹显示）
                        if (item.type === 'folder') {
                            const actions = document.createElement('div');
                            actions.className = 'file-item-actions';
                            
                            // 移动按钮
                            const moveBtn = document.createElement('button');
                            moveBtn.className = 'file-item-action-btn';
                            moveBtn.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M6 1v10M3 4l3-3 3 3M9 8l-3 3-3-3" stroke="currentColor" stroke-width="1" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';
                            moveBtn.title = '移动';
                            moveBtn.onclick = (e) => {
                                e.stopPropagation();
                                showMoveFolderModal(item.path, item.name);
                            };
                            actions.appendChild(moveBtn);
                            
                            // 重命名按钮
                            const renameBtn = document.createElement('button');
                            renameBtn.className = 'file-item-action-btn';
                            renameBtn.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M6 1l4 4-5 5H1V6l5-5z" stroke="currentColor" stroke-width="1" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>';
                            renameBtn.title = '重命名';
                            renameBtn.onclick = (e) => {
                                e.stopPropagation();
                                renameFolder(item.path, item.name, li);
                            };
                            actions.appendChild(renameBtn);
                            
                            // 删除按钮
                            const deleteBtn = document.createElement('button');
                            deleteBtn.className = 'file-item-action-btn';
                            deleteBtn.innerHTML = '<svg class="icon" width="12" height="12" viewBox="0 0 12 12" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 3h8M4 3V2a1 1 0 0 1 1-1h2a1 1 0 0 1 1v1m1 0v7a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V3h6z" stroke="currentColor" stroke-width="1" fill="none" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 5.5v3M7 5.5v3" stroke="currentColor" stroke-width="1" stroke-linecap="round"/></svg>';
                            deleteBtn.title = '删除';
                            deleteBtn.onclick = (e) => {
                                e.stopPropagation();
                                deleteFolder(item.path, item.name);
                            };
                            actions.appendChild(deleteBtn);
                            
                            li.appendChild(actions);
                        }
                        
                        // 点击项本身
                        li.onclick = () => {
                            if (item.type === 'folder') {
                                // 进入文件夹
                                navigateToPath(item.path);
                            } else {
                                // 预览文件
                                previewFile(item.path);
                            }
                        };
                        
                        fileTree.appendChild(li);
                    });
                }
            } catch (error) {
                if (error.message.includes('401') || error.message.includes('302')) {
                    window.location.href = '/login';
                } else {
                    showStatus('加载文件列表失败: ' + error.message, 'error');
                }
            }
        }
        
        async function previewFile(filePath) {
            currentFile = filePath;
            
            // 更新 previewFileData
            previewFileData.path = filePath;
            previewFileData.name = filePath.split('/').pop();
            
            // 隐藏首页和搜索结果，显示预览区域
            document.getElementById('welcomeSection').classList.remove('active');
            document.getElementById('searchResults').classList.remove('active');
            document.getElementById('previewSection').classList.add('active');
            document.getElementById('editSection').classList.remove('active');
            
            // 更新文件树选中状态
            document.querySelectorAll('.file-tree-item').forEach(item => {
                item.classList.remove('active');
                if (item.textContent.includes(filePath)) {
                    item.classList.add('active');
                }
            });
            
            // 显示标题操作按钮
            document.getElementById('previewTitleActions').style.display = 'flex';
            
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(filePath)}`);
                const data = await response.json();
                if (data.success && !data.is_dir) {
                    rawContent = data.content;
                    document.getElementById('previewTitleText').textContent = filePath;
                    document.getElementById('viewToggle').style.display = 'flex'; // 显示tab切换按钮
                    document.getElementById('previewWrapper').style.display = 'flex'; // 显示预览区域
                    document.getElementById('markdownEditorWrapper').style.display = 'none'; // 隐藏编辑器
                    
                    // 默认显示预览模式
                    switchView('rendered');
                }
            } catch (error) {
                showStatus('加载文件失败: ' + error.message, 'error');
            }
        }
        
        function openTrash() {
            // 打开回收站管理页面
            window.location.href = '/trash-manager';
        }
        
        function showWelcomePage() {
            // 显示首页，隐藏其他区域
            currentFile = '';
            document.getElementById('welcomeSection').classList.add('active');
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.remove('active');
            document.getElementById('searchResults').classList.remove('active');
            document.getElementById('previewTitleActions').style.display = 'none';
            document.getElementById('viewToggle').style.display = 'none';
            document.getElementById('previewWrapper').style.display = 'none';
            document.getElementById('markdownEditorWrapper').style.display = 'none';
            
            // 清除文件树选中状态
            document.querySelectorAll('.file-tree-item').forEach(item => {
                item.classList.remove('active');
            });
        }
        
        function switchView(viewType) {
            const renderedBtn = document.getElementById('renderedViewBtn');
            const markdownBtn = document.getElementById('markdownViewBtn');
            const previewWrapper = document.getElementById('previewWrapper');
            const markdownEditorWrapper = document.getElementById('markdownEditorWrapper');
            
            if (viewType === 'rendered') {
                renderedBtn.classList.add('active');
                markdownBtn.classList.remove('active');
                previewWrapper.style.display = 'flex';
                markdownEditorWrapper.style.display = 'none';
                // 更新预览内容
                updatePreviewContent('rendered');
            } else if (viewType === 'markdown') {
                markdownBtn.classList.add('active');
                renderedBtn.classList.remove('active');
                previewWrapper.style.display = 'none';
                markdownEditorWrapper.style.display = 'block';
                // 初始化或更新 Monaco Editor
                if (!monacoEditor) {
                    initMonacoEditor(rawContent);
                } else {
                    monacoEditor.setValue(rawContent);
                }
            }
        }
        
        function removeFrontMatter(content) {
            // 移除YAML front matter (以---开头和结尾的块)
            if (content.startsWith('---')) {
                const endIndex = content.indexOf('---', 3);
                if (endIndex !== -1) {
                    return content.substring(endIndex + 3).trim();
                }
            }
            return content;
        }
        
        function getFrontMatterInfo(content) {
            // 获取front matter信息：起始行、结束行、内容
            let frontMatterStart = -1;
            let frontMatterEnd = -1;
            let frontMatterContent = '';
            let contentStart = 0;
            
            if (content.startsWith('---')) {
                frontMatterStart = 0;
                const endIndex = content.indexOf('---', 3);
                if (endIndex !== -1) {
                    frontMatterEnd = content.substring(0, endIndex + 3).split('\\n').length - 1;
                    frontMatterContent = content.substring(0, endIndex + 3);
                    // 计算内容开始位置（跳过front matter和可能的空行）
                    const lines = content.split('\\n');
                    contentStart = frontMatterEnd + 1;
                    while (contentStart < lines.length && lines[contentStart].trim() === '') {
                        contentStart++;
                    }
                }
            }
            
            return {
                start: frontMatterStart,
                end: frontMatterEnd,
                content: frontMatterContent,
                contentStart: contentStart
            };
        }
        
        // Monaco Editor 实例
        let monacoEditor = null;
        let editorPreviewLayout = 'split'; // 'split', 'editor', 'preview'
        
        // 初始化 Monaco Editor
        function initMonacoEditor(content) {
            require.config({ paths: { vs: 'https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs' } });
            require(['vs/editor/editor.main'], function() {
                const editorContainer = document.getElementById('monacoEditor');
                if (!editorContainer) return;
                
                // 如果编辑器已存在，更新内容
                if (monacoEditor) {
                    monacoEditor.setValue(content || '');
                    return;
                }
                
                // 创建 Monaco Editor 实例
                monacoEditor = monaco.editor.create(editorContainer, {
                    value: content || '',
                    language: 'markdown',
                    theme: 'vs-dark',
                    automaticLayout: true,
                    minimap: { enabled: true },
                    lineNumbers: 'on',
                    scrollBeyondLastLine: false,
                    wordWrap: 'on',
                    fontSize: 14,
                    fontFamily: "'Monaco', 'Menlo', 'Courier New', monospace",
                    lineHeight: 1.6,
                    padding: { top: 16, bottom: 16 },
                    renderWhitespace: 'selection',
                    tabSize: 2,
                    insertSpaces: true
                });
                
                // 监听内容变化，自动保存
                monacoEditor.onDidChangeModelContent(function() {
                    const newContent = monacoEditor.getValue();
                    rawContent = newContent;
                    
                    // 更新预览（实时）
                    updatePreviewFromEditor(newContent);
                    
                    // 自动保存（延迟保存，避免频繁请求）
                    if (saveTimeout) {
                        clearTimeout(saveTimeout);
                    }
                    saveTimeout = setTimeout(() => {
                        saveFileContent();
                    }, 1500); // 缩短到1.5秒，更及时保存
                });
                
                // 监听编辑器失去焦点，立即保存
                window.addEventListener('beforeunload', function() {
                    if (saveTimeout) {
                        clearTimeout(saveTimeout);
                    }
                    if (monacoEditor && currentFile) {
                        saveFileContent();
                    }
                });
                
                // 监听光标位置变化，同步预览滚动
                monacoEditor.onDidChangeCursorPosition(function(e) {
                    syncPreviewScroll(e.position.lineNumber);
                });
                
                // 监听编辑器失去焦点，立即保存（使用DOM事件）
                editorContainer.addEventListener('blur', function(e) {
                    // 检查是否真的失去了焦点（不是点击了其他编辑器元素）
                    setTimeout(function() {
                        if (document.activeElement !== editorContainer && !editorContainer.contains(document.activeElement)) {
                            if (saveTimeout) {
                                clearTimeout(saveTimeout);
                                saveTimeout = null;
                            }
                            if (currentFile && rawContent) {
                                saveFileContent();
                            }
                        }
                    }, 100);
                }, true);
            });
        }
        
        // 从编辑器更新预览
        function updatePreviewFromEditor(content) {
            const previewContent = document.getElementById('previewContent');
            const previewToc = document.getElementById('previewToc');
            if (!previewContent) return;
            
            // 移除front matter后再渲染
            const contentToRender = removeFrontMatter(content);
            const frontMatterInfo = getFrontMatterInfo(content);
            
            // 使用新的解析函数，在解析时直接标记行号
            previewContent.innerHTML = parseMarkdownWithLineNumbers(contentToRender, frontMatterInfo.contentStart);
            
            // 等待DOM更新完成
            setTimeout(() => {
                // 识别并美化链接
                enhanceLinks(previewContent);
                
                // 为预览元素添加点击事件，跳转到编辑器对应位置
                setupPreviewClickToEditor(previewContent);
                
                // 生成目录导航
                generateTOC(previewContent, previewToc);
            }, 10);
        }
        
        // 设置预览点击跳转到编辑器
        function setupPreviewClickToEditor(container) {
            // 为所有有行号标记的元素添加点击事件
            const elements = container.querySelectorAll('[data-line-start]');
            elements.forEach(element => {
                element.style.cursor = 'pointer';
                element.style.transition = 'background-color 0.2s';
                element.addEventListener('click', function(e) {
                    e.stopPropagation();
                    const lineNumber = parseInt(this.getAttribute('data-line-start'));
                    if (lineNumber > 0) {
                        // 切换到Markdown tab
                        switchView('markdown');
                        
                        // 等待编辑器初始化后跳转
                        setTimeout(() => {
                            if (monacoEditor) {
                                // 跳转到编辑器对应行
                                monacoEditor.setPosition({ lineNumber: lineNumber, column: 1 });
                                monacoEditor.revealLineInCenter(lineNumber);
                                monacoEditor.focus();
                                
                                // 高亮当前行（使用 Monaco Editor 的装饰 API）
                                if (typeof monaco !== 'undefined' && monaco.Range) {
                                    const decorations = monacoEditor.deltaDecorations([], [{
                                        range: new monaco.Range(lineNumber, 1, lineNumber, 1),
                                        options: {
                                            isWholeLine: true,
                                            className: 'monaco-line-highlight',
                                            glyphMarginClassName: 'monaco-line-highlight-glyph'
                                        }
                                    }]);
                                    
                                    // 3秒后清除高亮
                                    setTimeout(() => {
                                        monacoEditor.deltaDecorations(decorations, []);
                                    }, 3000);
                                }
                            }
                        }, 100);
                    }
                });
            });
        }
        
        // 同步预览滚动到编辑器对应行
        function syncPreviewScroll(lineNumber) {
            const previewContent = document.getElementById('previewContent');
            if (!previewContent) return;
            
            // 查找对应行的元素
            const elements = previewContent.querySelectorAll('[data-line-start]');
            for (let elem of elements) {
                const startLine = parseInt(elem.getAttribute('data-line-start'));
                if (startLine >= lineNumber) {
                    elem.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    // 高亮当前行
                    elements.forEach(e => e.style.backgroundColor = '');
                    elem.style.backgroundColor = '#fff3cd';
                    setTimeout(() => {
                        elem.style.backgroundColor = '';
                    }, 2000);
                    break;
                }
            }
        }
        
        // 切换编辑器/预览布局
        function toggleEditorPreview() {
            const editorContainer = document.getElementById('editorContainer');
            const previewContainer = document.getElementById('previewContainer');
            
            if (editorPreviewLayout === 'split') {
                editorPreviewLayout = 'editor';
                editorContainer.style.flex = '1';
                previewContainer.style.display = 'none';
            } else if (editorPreviewLayout === 'editor') {
                editorPreviewLayout = 'preview';
                editorContainer.style.display = 'none';
                previewContainer.style.flex = '1';
                previewContainer.style.display = 'flex';
            } else {
                editorPreviewLayout = 'split';
                editorContainer.style.flex = '1';
                editorContainer.style.display = 'flex';
                previewContainer.style.flex = '1';
                previewContainer.style.display = 'flex';
            }
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        // ========== 渲染后处理相关函数（必须在 parseMarkdownWithLineNumbers 之前定义）==========
        
        // 查找标题位置
        function findHeadingPosition(element, markdownLines, level) {
            const headingText = element.textContent.trim();
            if (!headingText) return null;
            
            // 创建标题模式（支持 # 后面有空格或没有空格）
            const headingPattern = new RegExp(`^#{${level}}\\s*(.+)$`);
            
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                const match = line.match(headingPattern);
                if (match) {
                    const markdownText = match[1].trim();
                    if (!markdownText) continue;
                    
                    // 去除 markdown 格式后比较（保留 emoji 和其他 Unicode 字符）
                    const normalizedMarkdown = markdownText.replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                                           .replace(/\\*([^*]+)\\*/g, '$1')
                                                           .replace(/`([^`]+)`/g, '$1')
                                                           .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                                           .replace(/\\s+/g, ' ')
                                                           .trim();
                    const normalizedElement = headingText.replace(/\\s+/g, ' ').trim();
                    
                    // 更宽松的匹配：检查是否完全匹配，或者互相包含（处理 emoji 等特殊字符）
                    if (normalizedMarkdown === normalizedElement || 
                        normalizedMarkdown.includes(normalizedElement) ||
                        normalizedElement.includes(normalizedMarkdown) ||
                        // 如果文本长度足够，检查前20个字符是否匹配（处理 emoji 位置差异）
                        (normalizedMarkdown.length > 10 && normalizedElement.length > 10 &&
                         (normalizedMarkdown.substring(0, Math.min(20, normalizedMarkdown.length)) === normalizedElement.substring(0, Math.min(20, normalizedElement.length)) ||
                          normalizedMarkdown.substring(Math.max(0, normalizedMarkdown.length - 20)) === normalizedElement.substring(Math.max(0, normalizedElement.length - 20))))) {
                        return { start: i, end: i };
                    }
                }
            }
            return null;
        }
        
        // 查找段落位置
        function findParagraphPosition(element, markdownLines, paragraphIndex) {
            const paragraphText = element.textContent.trim();
            if (!paragraphText) return null;
            
            // 查找非空行，且不是标题、列表、代码块等
            let foundCount = 0;
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                
                // 跳过空行、标题、列表、代码块等
                if (!line || 
                    line.startsWith('#') || 
                    line.startsWith('- ') || 
                    line.startsWith('* ') || 
                    line.startsWith('+ ') || 
                    /^\\d+\\.\\s+/.test(line) ||
                    line.startsWith('>') ||
                    line.startsWith('```') ||
                    line.includes('|')) {
                    continue;
                }
                
                // 检查是否匹配
                const normalizedLine = line.replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                           .replace(/\\*([^*]+)\\*/g, '$1')
                                           .replace(/`([^`]+)`/g, '$1')
                                           .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                           .trim();
                const normalizedElement = paragraphText.replace(/\\s+/g, ' ').trim();
                
                if (normalizedLine === normalizedElement || 
                    normalizedLine.includes(normalizedElement.substring(0, 20)) ||
                    normalizedElement.includes(normalizedLine.substring(0, 20))) {
                    if (foundCount === paragraphIndex) {
                        return { start: i, end: i };
                    }
                    foundCount++;
                }
            }
            return null;
        }
        
        // 查找列表位置（渲染后处理版本，改进匹配逻辑）
        function findListPositionPostRender(element, markdownLines, isOrdered) {
            const firstLi = element.querySelector('li');
            if (!firstLi) return null;
            
            // 获取第一个列表项的文本（去除所有格式）
            const firstLiText = firstLi.textContent.trim();
            if (!firstLiText) return null;
            
            // 获取所有列表项的文本（用于更准确的匹配）
            const allListItems = Array.from(element.querySelectorAll('li')).map(li => li.textContent.trim());
            
            // 查找第一个列表项
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                const listPattern = isOrdered ? /^(\\d+)\\.\\s+(.+)$/ : /^[-*+]\\s+(.+)$/;
                const match = line.match(listPattern);
                
                if (match) {
                    // 对于有序列表：match[1] 是数字，match[2] 是文本
                    // 对于无序列表：match[1] 是文本
                    const listItemText = isOrdered ? match[2] : match[1];
                    if (!listItemText) continue;
                    
                    // 规范化文本（去除 markdown 格式）
                    const normalizedListItem = listItemText.trim()
                        .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                        .replace(/\\*([^*]+)\\*/g, '$1')
                        .replace(/`([^`]+)`/g, '$1')
                        .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                        .replace(/\\s+/g, ' ');
                    const normalizedFirstLi = firstLiText.replace(/\\s+/g, ' ').trim();
                    
                    // 更宽松的匹配：检查前20个字符是否匹配，或者检查是否包含关键文本
                    const matchLength = Math.min(20, Math.min(normalizedListItem.length, normalizedFirstLi.length));
                    if (matchLength > 0 && (
                        normalizedListItem.substring(0, matchLength) === normalizedFirstLi.substring(0, matchLength) ||
                        normalizedListItem.includes(normalizedFirstLi.substring(0, Math.min(15, normalizedFirstLi.length))) ||
                        normalizedFirstLi.includes(normalizedListItem.substring(0, Math.min(15, normalizedListItem.length)))
                    )) {
                        // 找到列表开始，向后扩展找到列表结束
                        let listStart = i;
                        let listEnd = i;
                        
                        // 向前查找：可能列表前面有空行
                        while (listStart > 0 && markdownLines[listStart - 1].trim() === '') {
                            listStart--;
                        }
                        
                        // 向后查找：找到所有列表行
                        while (listEnd < markdownLines.length - 1) {
                            const nextLine = markdownLines[listEnd + 1];
                            const nextLineTrimmed = nextLine.trim();
                            
                            const isNextListLine = isOrdered ? /^\\d+\\.\\s+/.test(nextLineTrimmed) :
                                                             /^[-*+]\\s+/.test(nextLineTrimmed);
                            const isIndented = nextLineTrimmed === '' || 
                                              nextLine.startsWith('  ') || 
                                              nextLine.startsWith('\\t');
                            
                            if (isNextListLine || isIndented) {
                                listEnd++;
                            } else {
                                break;
                            }
                        }
                        
                        // 验证：检查找到的列表区域是否包含多个列表项（提高准确性）
                        const listContent = markdownLines.slice(listStart, listEnd + 1).join('\\n');
                        let listItemCount = 0;
                        for (let j = listStart; j <= listEnd; j++) {
                            const line = markdownLines[j].trim();
                            if ((isOrdered && /^\\d+\\.\\s+/.test(line)) || (!isOrdered && /^[-*+]\\s+/.test(line))) {
                                listItemCount++;
                            }
                        }
                        
                        // 如果找到的列表项数量与 DOM 中的列表项数量匹配（或接近），认为匹配成功
                        if (listItemCount >= Math.min(allListItems.length, 2)) {
                            return { start: listStart, end: listEnd };
                        }
                    }
                }
            }
            
            // 如果精确匹配失败，尝试更宽松的匹配：只匹配第一个列表项的前10个字符
            if (firstLiText.length > 10) {
                const searchText = firstLiText.substring(0, 10);
                for (let i = 0; i < markdownLines.length; i++) {
                    const line = markdownLines[i].trim();
                    const listPattern = isOrdered ? /^\\d+\\.\\s+(.+)$/ : /^[-*+]\\s+(.+)$/;
                    const match = line.match(listPattern);
                    
                    if (match) {
                        const listItemText = isOrdered ? match[2] : match[1];
                        if (listItemText && listItemText.includes(searchText)) {
                            let listStart = i;
                            let listEnd = i;
                            
                            while (listEnd < markdownLines.length - 1) {
                                const nextLine = markdownLines[listEnd + 1].trim();
                                const isNextListLine = isOrdered ? /^\\d+\\.\\s+/.test(nextLine) :
                                                             /^[-*+]\\s+/.test(nextLine);
                                if (isNextListLine || nextLine === '') {
                                    listEnd++;
                                } else {
                                    break;
                                }
                            }
                            
                            return { start: listStart, end: listEnd };
                        }
                    }
                }
            }
            
            return null;
        }
        
        // 查找表格位置（渲染后处理版本，改进匹配逻辑）
        function findTablePositionPostRender(element, markdownLines) {
            // 获取表格的所有单元格文本
            const allCells = element.querySelectorAll('th, td');
            if (allCells.length === 0) return null;
            
            // 提取所有单元格的文本（去除空白和换行）
            const cellTexts = Array.from(allCells).map(cell => {
                return cell.textContent.trim().replace(/\\s+/g, ' ');
            }).filter(text => text.length > 0);
            
            if (cellTexts.length === 0) return null;
            
            // 使用前几个单元格的文本进行匹配（更可靠）
            const searchTexts = cellTexts.slice(0, Math.min(3, cellTexts.length));
            
            // 查找包含 | 的行
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                if (!line.includes('|')) continue;
                
                // 检查这一行是否包含表格的单元格文本
                let matches = false;
                for (const searchText of searchTexts) {
                    if (searchText.length > 0 && line.includes(searchText.substring(0, Math.min(15, searchText.length)))) {
                        matches = true;
                        break;
                    }
                }
                
                if (matches) {
                    // 找到表格开始，向后扩展找到表格结束
                    let tableStart = i;
                    let tableEnd = i;
                    
                    // 向前查找空行（最多向前3行）
                    let forwardCount = 0;
                    while (tableStart > 0 && forwardCount < 3 && markdownLines[tableStart - 1].trim() === '') {
                        tableStart--;
                        forwardCount++;
                    }
                    
                    // 向后查找所有表格行（包括分隔行和空行）
                    while (tableEnd < markdownLines.length - 1) {
                        const nextLine = markdownLines[tableEnd + 1];
                        const nextLineTrimmed = nextLine.trim();
                        
                        // 如果是表格行（包含 |）或者是空行，继续
                        if (nextLineTrimmed.includes('|') || nextLineTrimmed === '') {
                            tableEnd++;
                        } else {
                            // 如果下一行不是表格行，检查是否是表格内的空行（最多允许1个空行）
                            if (tableEnd + 2 < markdownLines.length) {
                                const nextNextLine = markdownLines[tableEnd + 2].trim();
                                if (nextNextLine.includes('|')) {
                                    tableEnd++;
                                } else {
                                    break;
                                }
                            } else {
                                break;
                            }
                        }
                    }
                    
                    // 验证：检查找到的表格区域是否真的包含我们查找的文本
                    const tableContent = markdownLines.slice(tableStart, tableEnd + 1).join('\\n');
                    let foundMatch = false;
                    for (const searchText of searchTexts) {
                        if (tableContent.includes(searchText.substring(0, Math.min(10, searchText.length)))) {
                            foundMatch = true;
                            break;
                        }
                    }
                    
                    if (foundMatch) {
                        return { start: tableStart, end: tableEnd };
                    }
                }
            }
            
            // 如果精确匹配失败，尝试更宽松的匹配
            // 只使用第一个单元格的文本
            if (cellTexts.length > 0) {
                const firstCellText = cellTexts[0];
                for (let i = 0; i < markdownLines.length; i++) {
                    const line = markdownLines[i].trim();
                    if (line.includes('|') && firstCellText.length > 0 && line.includes(firstCellText.substring(0, Math.min(10, firstCellText.length)))) {
                        let tableStart = i;
                        let tableEnd = i;
                        
                        // 向后查找所有表格行
                        while (tableEnd < markdownLines.length - 1) {
                            const nextLine = markdownLines[tableEnd + 1].trim();
                            if (nextLine.includes('|') || nextLine === '') {
                                tableEnd++;
                            } else {
                                break;
                            }
                        }
                        
                        return { start: tableStart, end: tableEnd };
                    }
                }
            }
            
            return null;
        }
        
        // 查找代码块位置（渲染后处理版本）
        function findCodePositionPostRender(element, markdownLines) {
            const codeText = element.textContent.trim();
            if (!codeText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {
                if (markdownLines[i].includes('```')) {
                    let codeStart = i;
                    let codeEnd = i;
                    
                    // 查找代码块结束
                    for (let j = i + 1; j < markdownLines.length; j++) {
                        if (markdownLines[j].includes('```')) {
                            codeEnd = j;
                            break;
                        }
                    }
                    
                    // 检查代码块内容是否匹配
                    const codeBlockContent = markdownLines.slice(codeStart, codeEnd + 1).join('\\n');
                    if (codeBlockContent.includes(codeText.substring(0, 50))) {
                        return { start: codeStart, end: codeEnd };
                    }
                }
            }
            return null;
        }
        
        // 查找引用位置（渲染后处理版本）
        function findBlockquotePositionPostRender(element, markdownLines) {
            const quoteText = element.textContent.trim();
            if (!quoteText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                if (line.startsWith('>')) {
                    const quoteContent = line.substring(1).trim();
                    if (quoteContent.includes(quoteText.substring(0, 20))) {
                        let quoteStart = i;
                        let quoteEnd = i;
                        
                        // 向后扩展找到引用结束
                        while (quoteEnd < markdownLines.length - 1) {
                            const nextLine = markdownLines[quoteEnd + 1].trim();
                            if (nextLine.startsWith('>') || (nextLine === '' && quoteEnd + 2 < markdownLines.length)) {
                                quoteEnd++;
                            } else {
                                break;
                            }
                        }
                        
                        return { start: quoteStart, end: quoteEnd };
                    }
                }
            }
            return null;
        }
        
        // 查找列表项位置（渲染后处理版本）
        function findListItemPositionPostRender(element, markdownLines) {
            const liText = element.textContent.trim();
            if (!liText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                const listPattern = /^[-*+]\\s+(.+)$|^(\\d+)\\.\\s+(.+)$/;
                const match = line.match(listPattern);
                
                if (match) {
                    const listItemText = match[1] || match[3];
                    const normalizedListItem = listItemText.trim()
                        .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                        .replace(/\\*([^*]+)\\*/g, '$1')
                        .replace(/`([^`]+)`/g, '$1')
                        .replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1');
                    const normalizedLi = liText.replace(/\\s+/g, ' ').trim();
                    
                    if (normalizedListItem.includes(normalizedLi.substring(0, 20)) ||
                        normalizedLi.includes(normalizedListItem.substring(0, 20))) {
                        return { start: i, end: i };
                    }
                }
            }
            return null;
        }
        
        // 通用查找（用于其他元素）
        function findGenericPositionPostRender(element, markdownLines) {
            const elementText = element.textContent.trim();
            if (!elementText) return null;
            
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                if (line && line.includes(elementText.substring(0, 30))) {
                    return { start: i, end: i };
                }
            }
            return null;
        }
        
        // 查找元素在 markdown 中的位置（根据元素类型使用不同策略）
        function findElementPositionInMarkdown(element, markdownLines, tagName, elementIndex) {
            const elementText = element.textContent.trim();
            if (!elementText) return null;
            
            // 根据元素类型使用不同的匹配策略
            switch (tagName) {
                case 'h1':
                case 'h2':
                case 'h3':
                case 'h4':
                case 'h5':
                case 'h6':
                    return findHeadingPosition(element, markdownLines, parseInt(tagName.charAt(1)));
                    
                case 'p':
                    return findParagraphPosition(element, markdownLines, elementIndex);
                    
                case 'ul':
                case 'ol':
                    return findListPositionPostRender(element, markdownLines, tagName === 'ol');
                    
                case 'li':
                    return findListItemPositionPostRender(element, markdownLines);
                    
                case 'table':
                    return findTablePositionPostRender(element, markdownLines);
                    
                case 'blockquote':
                    return findBlockquotePositionPostRender(element, markdownLines);
                    
                case 'pre':
                case 'code':
                    return findCodePositionPostRender(element, markdownLines);
                    
                default:
                    return findGenericPositionPostRender(element, markdownLines);
            }
        }
        
        // 核心函数：为 DOM 元素添加行号（渲染后处理）
        function markElementsWithLineNumbers(container, markdownContent, frontMatterOffset) {
            try {
                const markdownLines = markdownContent.split('\\n');
                
                // 定义需要标记的元素类型（优先处理表格和列表，因为它们更容易出错）
                const elementTypes = ['table', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li', 'blockquote', 'pre', 'code'];
                
                elementTypes.forEach(tagName => {
                    const elements = container.querySelectorAll(tagName);
                    elements.forEach((element, index) => {
                        // 如果已经有行号，跳过
                        if (element.hasAttribute('data-line-start')) return;
                        
                        // 通过元素内容在 markdown 中查找位置
                        const position = findElementPositionInMarkdown(element, markdownLines, tagName, index);
                        
                        if (position) {
                            element.setAttribute('data-line-start', position.start + 1 + frontMatterOffset);
                            element.setAttribute('data-line-end', position.end + 1 + frontMatterOffset);
                            element.setAttribute('data-line-method', 'post-render');
                        } else {
                            // 如果找不到位置，记录警告（用于调试）
                            if (tagName === 'table' || tagName === 'ul' || tagName === 'ol') {
                                console.warn(`[markElementsWithLineNumbers] 无法定位 ${tagName} 元素位置:`, {
                                    tag: tagName,
                                    text: element.textContent.substring(0, 50),
                                    index: index
                                });
                            }
                        }
                    });
                });
            } catch (error) {
                console.error('[markElementsWithLineNumbers] 错误:', error);
                // 不抛出错误，让调用者处理
            }
        }
        
        // ========== 渲染后处理相关函数定义结束 ==========
        
        function parseMarkdownWithLineNumbers(markdownContent, frontMatterOffset = 0) {
            if (typeof marked === 'undefined') {
                console.error('marked.js is not loaded');
                return '<div style="padding: 20px; color: #d73a49;">错误：Markdown 解析库未加载。</div>';
            }
            
            try {
                // 重置标题 ID 跟踪器（用于 generateTOC，如果存在）
                if (!window._headingIds) window._headingIds = new Map();
                window._headingIds.clear();
                
                // 预处理：将 wiki-style 链接 [[文本]] 转换为 markdown 链接格式
                markdownContent = markdownContent.replace(/\[\[([^\]]+)\]\]/g, function(match, linkText) {
                    const normalizedText = linkText.trim().toLowerCase().replace(/\s+/g, '-');
                    return `[${linkText}](#${normalizedText})`;
                });
                
                // 创建自定义 renderer（只用于标题 ID 生成，保持与 generateTOC 一致）
                const renderer = new marked.Renderer();
                const originalHeading = renderer.heading.bind(renderer);
                
                // 只自定义 heading renderer（用于生成 ID，不影响其他功能）
                renderer.heading = function(text, level) {
                    // 从 HTML 文本中提取纯文本
                    const tempDiv = document.createElement('div');
                    tempDiv.innerHTML = text;
                    const plainText = tempDiv.textContent || tempDiv.innerText || '';
                    
                    // 生成 ID：与 generateTOC 中的逻辑完全一致
                    let id = plainText.trim().toLowerCase().replace(/[^\w\u4e00-\u9fa5]+/g, '-');
                    id = id.replace(/^-+|-+$/g, '');
                    
                    // 确保 ID 唯一
                    let uniqueId = id;
                    let idCounter = 0;
                    if (!window._headingIds) window._headingIds = new Map();
                    while (window._headingIds.has(uniqueId)) {
                        uniqueId = id + '-' + idCounter;
                        idCounter++;
                    }
                    window._headingIds.set(uniqueId, true);
                    
                    return `<h${level} id="${uniqueId}">${text}</h${level}>`;
                };
                
                // 使用标准 marked.parse 渲染（不添加行号）
                marked.setOptions({
                    renderer: renderer,
                    breaks: true,
                    gfm: true,
                    tables: true,
                    smartLists: true
                });
                
                const htmlContent = marked.parse(markdownContent);
                
                // 创建临时 DOM 容器进行渲染后处理
                const tempContainer = document.createElement('div');
                tempContainer.innerHTML = htmlContent;
                
                // 为所有元素添加行号（渲染后处理）
                markElementsWithLineNumbers(tempContainer, markdownContent, frontMatterOffset);
                
                return tempContainer.innerHTML;
            } catch (error) {
                console.error('Error in parseMarkdownWithLineNumbers:', error);
                try {
                    return marked.parse(markdownContent);
                } catch (parseError) {
                    console.error('Error in marked.parse fallback:', parseError);
                    return '<div style="padding: 20px; color: #d73a49;">解析 Markdown 时出错：' + parseError.message + '</div>';
                }
            }
        }
        
        function updatePreviewContent(viewType, highlightQuery = null, targetLine = null) {
            const previewContent = document.getElementById('previewContent');
            const previewToc = document.getElementById('previewToc');
            if (!previewContent) {
                console.error('previewContent element not found');
                return;
            }
            previewContent.className = 'preview-content ' + viewType;
            
            if (viewType === 'rendered') {
                // #region agent log
                fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:updatePreviewContent:rendered:entry',message:'updatePreviewContent rendered called',data:{markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'C'})}).catch(()=>{});
                // #endregion
                // 等待 marked.js 加载完成
                // 检查 marked 对象是否存在且已初始化（也检查 window.marked）
                const markedExists = typeof marked !== 'undefined' || typeof window.marked !== 'undefined';
                if (!markedExists || (typeof window.markedLoaded !== 'undefined' && !window.markedLoaded)) {
                    // #region agent log
                    fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:updatePreviewContent:waiting',message:'waiting for marked.js',data:{markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded,markedExists:markedExists},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'B'})}).catch(()=>{});
                    // #endregion
                    console.warn('marked.js 尚未加载，等待加载...', {
                        marked: typeof marked,
                        windowMarked: typeof window.marked,
                        markedLoaded: window.markedLoaded
                    });
                    // 等待最多 5 秒
                    let waitCount = 0;
                    const maxWait = 50; // 50 * 100ms = 5秒
                    const checkMarked = setInterval(() => {
                        waitCount++;
                        const markedAvailable = typeof marked !== 'undefined' || typeof window.marked !== 'undefined';
                        // #region agent log
                        if (waitCount % 10 === 0) {
                            fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:updatePreviewContent:checking',message:'checking marked availability',data:{waitCount,markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded,markedAvailable},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'A'})}).catch(()=>{});
                        }
                        // #endregion
                        // 如果 marked 存在，即使 markedLoaded 未设置，也认为已加载（兼容性处理）
                        if (markedAvailable && (window.markedLoaded === true || typeof window.markedLoaded === 'undefined')) {
                            clearInterval(checkMarked);
                            // 确保 markedLoaded 标记已设置
                            if (typeof window.markedLoaded === 'undefined') {
                                window.markedLoaded = true;
                            }
                            // #region agent log
                            fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:updatePreviewContent:success',message:'marked available, continuing',data:{markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'A'})}).catch(()=>{});
                            // #endregion
                            console.log('marked.js 已加载，继续渲染', {
                                marked: typeof marked,
                                windowMarked: typeof window.marked,
                                markedLoaded: window.markedLoaded
                            });
                            updatePreviewContent(viewType, highlightQuery, targetLine);
                        } else if (waitCount >= maxWait) {
                            clearInterval(checkMarked);
                            // #region agent log
                            fetch('http://127.0.0.1:7244/ingest/73eb53b5-2f67-40f5-a57b-566438eea853',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({location:'unified_server.py:updatePreviewContent:timeout',message:'marked.js load timeout',data:{markedType:typeof marked,windowMarked:typeof window.marked,markedLoaded:window.markedLoaded},timestamp:Date.now(),sessionId:'debug-session',runId:'run1',hypothesisId:'A'})}).catch(()=>{});
                            // #endregion
                            console.error('marked.js 加载超时', {
                                marked: typeof marked,
                                windowMarked: typeof window.marked,
                                markedLoaded: window.markedLoaded
                            });
                            previewContent.innerHTML = '<div style="padding: 20px; color: #d73a49;">错误：Markdown 解析库未加载，请刷新页面重试。</div>';
                            if (previewToc) previewToc.classList.add('hidden');
                        }
                    }, 100);
                    return;
                }
                
                try {
                    // 移除front matter后再渲染
                    const contentToRender = removeFrontMatter(rawContent);
                    const frontMatterInfo = getFrontMatterInfo(rawContent);
                    
                    // 使用新的解析函数，在解析时直接标记行号（传入 front matter 偏移量）
                    const htmlContent = parseMarkdownWithLineNumbers(contentToRender, frontMatterInfo.contentStart);
                    previewContent.innerHTML = htmlContent;
                    
                    // 等待DOM更新完成
                    setTimeout(() => {
                        try {
                            // 识别并美化链接
                            enhanceLinks(previewContent);
                            
                            // 如果需要高亮和跳转
                            if (highlightQuery && targetLine) {
                                highlightAndScrollToLine(previewContent, highlightQuery, targetLine);
                            }
                            
                            // 生成目录导航（优先）
                            if (previewToc) {
                                generateTOC(previewContent, previewToc);
                            }
                            
                            // 为预览元素添加双击编辑功能
                            if (permission === 'edit') {
                                setupInlineEditing(previewContent);
                            }
                            
                            // 为预览元素添加点击事件，跳转到编辑器对应位置（可选）
                            setupPreviewClickToEditor(previewContent);
                        } catch (error) {
                            console.error('Error in post-render processing:', error);
                        }
                    }, 10);
                } catch (error) {
                    console.error('Error parsing markdown:', error);
                    previewContent.innerHTML = '<div style="padding: 20px; color: #d73a49;">解析 Markdown 时出错：' + error.message + '</div>';
                    if (previewToc) previewToc.classList.add('hidden');
                }
            } else {
                // 原始文本模式：使用可编辑的textarea
                previewContent.innerHTML = '';
                previewToc.classList.add('hidden');
                const textarea = document.createElement('textarea');
                textarea.value = rawContent;
                textarea.id = 'rawTextarea';
                textarea.style.width = '100%';
                textarea.style.minHeight = '400px';
                textarea.style.padding = '16px';
                textarea.style.border = '1px solid #e1e4e8';
                textarea.style.borderRadius = '6px';
                textarea.style.fontFamily = "'Monaco', 'Menlo', 'Courier New', monospace";
                textarea.style.fontSize = '14px';
                textarea.style.resize = 'vertical';
                
                let saveTimeout = null;
                textarea.addEventListener('input', function() {
                    rawContent = textarea.value;
                    // 延迟自动保存（与分享页面保持一致）
                    if (saveTimeout) {
                        clearTimeout(saveTimeout);
                    }
                    saveTimeout = setTimeout(() => {
                        saveFileContent();
                    }, 2000);
                });
                textarea.addEventListener('blur', async function() {
                    // blur 时立即保存（与分享页面保持一致）
                    if (saveTimeout) {
                        clearTimeout(saveTimeout);
                        saveTimeout = null;
                    }
                    await saveFileContent();
                });
                previewContent.appendChild(textarea);
                
                // 如果是原始文本模式且需要跳转
                if (targetLine) {
                    setTimeout(() => {
                        const lines = textarea.value.split('\\n');
                        const lineHeight = parseInt(window.getComputedStyle(textarea).lineHeight) || 20;
                        textarea.scrollTop = (targetLine - 1) * lineHeight;
                        textarea.focus();
                        const startPos = textarea.value.split('\\n').slice(0, targetLine - 1).join('\\n').length + 1;
                        textarea.setSelectionRange(startPos, startPos);
                    }, 100);
                }
            }
        }
        
        function highlightAndScrollToLine(contentElement, query, targetLine) {
            // 将查询词转义用于正则表达式
            const escapedQuery = query.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&');
            const regex = new RegExp(`(${escapedQuery})`, 'gi');
            
            // 获取所有文本节点并高亮
            const walker = document.createTreeWalker(
                contentElement,
                NodeFilter.SHOW_TEXT,
                null,
                false
            );
            
            const textNodes = [];
            let node;
            while (node = walker.nextNode()) {
                if (node.textContent.toLowerCase().includes(query.toLowerCase())) {
                    textNodes.push(node);
                }
            }
            
            // 高亮匹配的文本
            textNodes.forEach(textNode => {
                const parent = textNode.parentNode;
                if (parent && parent.nodeName !== 'SCRIPT' && parent.nodeName !== 'STYLE') {
                    const highlighted = textNode.textContent.replace(regex, '<mark class="search-highlight">$1</mark>');
                    if (highlighted !== textNode.textContent) {
                        const wrapper = document.createElement('span');
                        wrapper.innerHTML = highlighted;
                        parent.replaceChild(wrapper, textNode);
                    }
                }
            });
            
            // 尝试找到目标行并滚动
            setTimeout(() => {
                const markdownLines = rawContent.split('\\n');
                if (targetLine > 0 && targetLine <= markdownLines.length) {
                    // 查找包含目标行的元素
                    const targetText = markdownLines[targetLine - 1].trim();
                    if (targetText) {
                        const allElements = contentElement.querySelectorAll('*');
                        for (let elem of allElements) {
                            if (elem.textContent && elem.textContent.includes(targetText.substring(0, 30))) {
                                elem.scrollIntoView({ behavior: 'smooth', block: 'center' });
                                // 添加高亮边框
                                elem.style.outline = '2px solid #0366d6';
                                elem.style.outlineOffset = '2px';
                                elem.style.borderRadius = '4px';
                                setTimeout(() => {
                                    elem.style.outline = '';
                                }, 3000);
                                break;
                            }
                        }
                    }
                }
            }, 200);
        }
        
        function enhanceLinks(container) {
            // 识别并美化链接
            const links = container.querySelectorAll('a');
            links.forEach(link => {
                const href = link.getAttribute('href');
                if (href) {
                    // 外部链接：添加外部链接图标
                    if (href.startsWith('http://') || href.startsWith('https://')) {
                        link.setAttribute('target', '_blank');
                        link.setAttribute('rel', 'noopener noreferrer');
                        // 添加外部链接图标
                        if (!link.querySelector('.external-link-icon')) {
                            const icon = document.createElement('span');
                            icon.className = 'external-link-icon';
                            icon.innerHTML = ' ↗';
                            icon.style.fontSize = '0.85em';
                            icon.style.opacity = '0.6';
                            link.appendChild(icon);
                        }
                    }
                    // 内部链接（包括 wiki-style 链接 [[文本]] 和普通内部链接）
                    if (href.startsWith('#') || href.startsWith('/')) {
                        link.classList.add('internal-link');
                        // 检查是否是 wiki-style 链接（通过检查链接文本是否匹配 wiki 格式）
                        const linkText = link.textContent.trim();
                        // 如果链接是通过 [[文本]] 转换来的，添加 wiki-link 类
                        if (linkText && !link.classList.contains('wiki-link')) {
                            // 检查原始 markdown 中是否有对应的 [[文本]] 格式
                            // 这里通过检查链接文本和 href 来判断
                            if (href.startsWith('#') && href.substring(1).toLowerCase().replace(/\\s+/g, '-') === linkText.toLowerCase().replace(/\\s+/g, '-')) {
                                link.classList.add('wiki-link');
                            }
                        }
                    }
                }
            });
            
            // 处理未识别为链接的 wiki-style 文本（如果 marked.js 没有识别）
            // 查找所有包含 [[...]] 格式的文本节点
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, null, false);
            const textNodes = [];
            let node;
            while (node = walker.nextNode()) {
                if (node.textContent.includes('[[') && node.textContent.includes(']]')) {
                    textNodes.push(node);
                }
            }
            
            textNodes.forEach(textNode => {
                const parent = textNode.parentNode;
                if (parent.tagName === 'A' || parent.tagName === 'CODE' || parent.tagName === 'PRE') {
                    return; // 跳过已经是链接或代码块的内容
                }
                const text = textNode.textContent;
                const wikiLinkRegex = /\[\[([^\]]+)\]\]/g;
                if (wikiLinkRegex.test(text)) {
                    const newHTML = text.replace(/\[\[([^\]]+)\]\]/g, '<a href="#$1" class="internal-link wiki-link">$1 🔗</a>');
                    const wrapper = document.createElement('span');
                    wrapper.innerHTML = newHTML;
                    parent.replaceChild(wrapper, textNode);
                }
            });
        }
        
        function generateTOC(contentElement, tocElement) {
            // 获取所有标题
            const headings = contentElement.querySelectorAll('h1, h2, h3, h4, h5, h6');
            
            if (headings.length === 0) {
                tocElement.classList.add('hidden');
                return;
            }
            
            tocElement.classList.remove('hidden');
            tocElement.innerHTML = '<div class="toc-title">📑 目录</div><ul class="toc-list"></ul>';
            const tocList = tocElement.querySelector('.toc-list');
            
            // 找到可滚动的容器
            function findScrollContainer(element) {
                let parent = element.parentElement;
                while (parent) {
                    const style = window.getComputedStyle(parent);
                    const overflowY = style.overflowY || style.overflow;
                    if (overflowY === 'auto' || overflowY === 'scroll') {
                        return parent;
                    }
                    if (parent === document.body || parent === document.documentElement) {
                        return window;
                    }
                    parent = parent.parentElement;
                }
                return window;
            }
            
            const scrollContainer = findScrollContainer(contentElement);
            
            headings.forEach((heading, index) => {
                // 如果标题已经有 ID（由 renderer 生成），直接使用它
                let id = heading.id;
                if (!id) {
                    // 基于标题文本生成 ID（与 renderer 完全一致的逻辑）
                    let plainText = heading.textContent.trim();
                    id = plainText.toLowerCase().replace(/[^\\w\\u4e00-\\u9fa5]+/g, '-');
                    // 移除首尾的连字符
                    id = id.replace(/^-+|-+$/g, '');
                    
                    // 确保 ID 唯一
                    let uniqueId = id;
                    let counter = 0;
                    while (document.getElementById(uniqueId)) {
                        uniqueId = id + '-' + counter;
                        counter++;
                    }
                    id = uniqueId;
                    heading.id = id;
                }
                
                // 创建目录项
                const li = document.createElement('li');
                const level = parseInt(heading.tagName.charAt(1));
                li.className = 'toc-item toc-h' + level;
                
                const link = document.createElement('a');
                link.href = '#' + id;
                link.className = 'toc-link';
                link.textContent = heading.textContent.trim();
                link.onclick = function(e) {
                    e.preventDefault();
                    
                    // 等待一小段时间确保 DOM 完全渲染
                    setTimeout(() => {
                        // 重新查找标题元素（确保获取最新的 DOM 元素）
                        const targetHeading = document.getElementById(id);
                        if (!targetHeading) {
                            console.error('无法找到标题元素，ID:', id);
                            return;
                        }
                        
                        // 获取标题相对于文档的位置（使用 offsetTop 累加）
                        function getElementTop(element) {
                            let top = 0;
                            let current = element;
                            while (current) {
                                top += current.offsetTop;
                                current = current.offsetParent;
                            }
                            return top;
                        }
                        
                        // 如果滚动容器是 window，计算相对于文档的位置
                        if (scrollContainer === window) {
                            // 计算目标滚动位置：标题相对于文档的位置 - 偏移量
                            const headerHeight = 0; // 可以根据实际固定头部高度调整
                            const offset = 80; // 偏移量，确保标题不会被遮挡
                            const targetScrollTop = getElementTop(targetHeading) - headerHeight - offset;
                            
                            // 平滑滚动到目标位置
                            window.scrollTo({
                                top: Math.max(0, targetScrollTop),
                                behavior: 'smooth'
                            });
                        } else {
                            // 计算标题相对于滚动容器的位置
                            const containerTop = getElementTop(scrollContainer);
                            const headingTop = getElementTop(targetHeading);
                            const scrollTop = scrollContainer.scrollTop || 0;
                            
                            // 计算目标滚动位置（标题相对于容器的位置，减去偏移量）
                            const offset = 20; // 偏移量
                            const targetScrollTop = headingTop - containerTop - offset;
                            
                            // 平滑滚动到目标位置
                            scrollContainer.scrollTo({
                                top: Math.max(0, targetScrollTop),
                                behavior: 'smooth'
                            });
                        }
                        
                        // 更新活动状态
                        document.querySelectorAll('.toc-link').forEach(l => l.classList.remove('active'));
                        link.classList.add('active');
                    }, 50);
                };
                
                li.appendChild(link);
                tocList.appendChild(li);
            });
            
            // 监听滚动，更新活动状态
            let ticking = false;
            const scrollTarget = scrollContainer === window ? window : scrollContainer;
            if (scrollTarget) {
                scrollTarget.addEventListener('scroll', function() {
                    if (!ticking) {
                        window.requestAnimationFrame(function() {
                            updateActiveTOCItem(headings);
                            ticking = false;
                        });
                        ticking = true;
                    }
                });
            }
        }
        
        function updateActiveTOCItem(headings) {
            const tocLinks = document.querySelectorAll('.toc-link');
            let activeIndex = -1;
            
            // 找到当前可见的第一个标题
            for (let i = 0; i < headings.length; i++) {
                const rect = headings[i].getBoundingClientRect();
                if (rect.top >= 0 && rect.top < 200) {
                    activeIndex = i;
                    break;
                }
            }
            
            // 如果没有找到，使用最后一个标题
            if (activeIndex === -1 && headings.length > 0) {
                const lastRect = headings[headings.length - 1].getBoundingClientRect();
                if (lastRect.top < window.innerHeight) {
                    activeIndex = headings.length - 1;
                }
            }
            
            // 更新活动状态
            tocLinks.forEach((link, index) => {
                if (index === activeIndex) {
                    link.classList.add('active');
                    // 自动滚动到可见区域（确保选中的目录项可见）
                    const tocElement = link.closest('.preview-toc');
                    if (tocElement) {
                        const linkRect = link.getBoundingClientRect();
                        const tocRect = tocElement.getBoundingClientRect();
                        // 如果链接不在可见区域，滚动到可见
                        if (linkRect.top < tocRect.top || linkRect.bottom > tocRect.bottom) {
                            link.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                        }
                    }
                } else {
                    link.classList.remove('active');
                }
            });
        }
        
        async function saveFileContent() {
            if (!currentFile) return;
            try {
                const response = await fetch(`${API_BASE}/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ path: currentFile, content: rawContent })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('自动保存成功！', 'success');
                    // 如果当前是渲染模式，更新渲染内容
                    if (document.getElementById('renderedViewBtn').classList.contains('active')) {
                        updatePreviewContent('rendered');
                    }
                } else {
                    showStatus('保存失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('保存失败: ' + error.message, 'error');
            }
        }
        
        function markElementLineNumbers(container) {
            // 为每个HTML元素标记对应的markdown行号
            // 这样双击时可以直接使用行号，而不需要文本匹配
            const markdownLines = rawContent.split('\\n');
            const frontMatterInfo = getFrontMatterInfo(rawContent);
            const contentToRender = removeFrontMatter(rawContent);
            const contentLines = contentToRender.split('\\n');
            
            // 获取所有可编辑元素
            const editableElements = container.querySelectorAll('h1, h2, h3, h4, h5, h6, p, li, blockquote, td, pre, code, ul, ol');
            
            editableElements.forEach((element) => {
                // 如果已经有行号标记，跳过
                if (element.hasAttribute('data-line-start')) return;
                
                const htmlText = element.textContent.trim();
                const tagName = element.tagName.toLowerCase();
                let startIndex = -1;
                let endIndex = -1;
                
                // 根据元素类型查找对应的markdown行（与分享页面相同的逻辑）
                if (tagName.startsWith('h')) {
                    const level = parseInt(tagName.charAt(1));
                    const headerPattern = new RegExp('^#{' + level + '}\\s+(.+)$');
                    for (let i = 0; i < contentLines.length; i++) {
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        const matchResult = line.match(headerPattern);
                        if (matchResult) {
                            const headerText = matchResult[1].trim();
                            const normalizedHeader = headerText.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                .replace(/\\*([^*]+)\\*/g, '$1')
                                .replace(/`([^`]+)`/g, '$1');
                            const normalizedHtml = htmlText;
                            if (normalizedHeader === normalizedHtml || normalizedHeader.includes(normalizedHtml) || normalizedHtml.includes(normalizedHeader)) {
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                break;
                            }
                        }
                    }
                } else if (tagName === 'p') {
                    for (let i = 0; i < contentLines.length; i++) {
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        if (line.match(/^[#*>\\-\\d+\\.\\s]/)) continue;
                        const normalizedLine = line.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                            .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                            .replace(/\\*([^*]+)\\*/g, '$1')
                            .replace(/`([^`]+)`/g, '$1');
                        const normalizedHtml = htmlText;
                        if (normalizedLine === normalizedHtml || normalizedLine.includes(normalizedHtml) || normalizedHtml.includes(normalizedLine)) {
                            startIndex = frontMatterInfo.contentStart + i;
                            endIndex = startIndex;
                            for (let j = i + 1; j < contentLines.length; j++) {
                                const nextLine = contentLines[j].trim();
                                if (nextLine === '' || nextLine.match(/^[#*>\\-\\d+\\.\\s]/)) break;
                                endIndex = frontMatterInfo.contentStart + j;
                            }
                            break;
                        }
                    }
                } else if (tagName === 'li') {
                    const listPattern = /^[\\-*]\\s+(.+)$|^\\d+\\.\\s+(.+)$/;
                    for (let i = 0; i < contentLines.length; i++) {
                        const line = contentLines[i].trim();
                        if (!line) continue;
                        const matchResult = line.match(listPattern);
                        if (matchResult) {
                            const content = (matchResult[1] || matchResult[2]).trim();
                            const normalizedContent = content.replace(/\\[([^\\]]+)\\]\\([^)]+\\)/g, '$1')
                                .replace(/\\*\\*([^*]+)\\*\\*/g, '$1')
                                .replace(/\\*([^*]+)\\*/g, '$1')
                                .replace(/`([^`]+)`/g, '$1');
                            const normalizedHtml = htmlText;
                            if (normalizedContent === normalizedHtml || normalizedContent.includes(normalizedHtml) || normalizedHtml.includes(normalizedContent)) {
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                break;
                            }
                        }
                    }
                } else if (tagName === 'blockquote') {
                    for (let i = 0; i < contentLines.length; i++) {
                        const line = contentLines[i].trim();
                        if (line.startsWith('>')) {
                            startIndex = frontMatterInfo.contentStart + i;
                            endIndex = startIndex;
                            for (let j = i + 1; j < contentLines.length; j++) {
                                const nextLine = contentLines[j].trim();
                                if (nextLine.startsWith('>') || (nextLine === '' && j < contentLines.length - 1 && contentLines[j + 1].trim().startsWith('>'))) {
                                    endIndex = frontMatterInfo.contentStart + j;
                                } else {
                                    break;
                                }
                            }
                            break;
                        }
                    }
                } else if (tagName === 'ul' || tagName === 'ol') {
                    const listItems = element.querySelectorAll('li');
                    if (listItems.length > 0) {
                        const firstItem = listItems[0];
                        const firstItemText = firstItem.textContent.trim();
                        for (let i = 0; i < contentLines.length; i++) {
                            const line = contentLines[i].trim();
                            if (line.match(/^[\\-*]\\s+|^\\d+\\.\\s+/) && line.includes(firstItemText)) {
                                startIndex = frontMatterInfo.contentStart + i;
                                endIndex = startIndex;
                                for (let j = i + 1; j < contentLines.length; j++) {
                                    const nextLine = contentLines[j].trim();
                                    if (nextLine === '' || (!nextLine.match(/^[\\-*]\\s+|^\\d+\\.\\s+|^\\s+/) && !nextLine.startsWith('  '))) {
                                        endIndex = frontMatterInfo.contentStart + j - 1;
                                        break;
                                    }
                                    endIndex = frontMatterInfo.contentStart + j;
                                }
                                break;
                            }
                        }
                    }
                } else if (tagName === 'pre' || tagName === 'code') {
                    const codeText = element.textContent;
                    for (let i = 0; i < contentLines.length; i++) {
                        if (contentLines[i].includes('```')) {
                            let codeStart = i;
                            let codeEnd = i;
                            for (let j = i + 1; j < contentLines.length; j++) {
                                if (contentLines[j].includes('```')) {
                                    codeEnd = j;
                                    break;
                                }
                            }
                            if (codeEnd > codeStart) {
                                const codeBlockContent = contentLines.slice(codeStart, codeEnd + 1).join('\\n');
                                if (codeBlockContent.includes(codeText)) {
                                    startIndex = frontMatterInfo.contentStart + codeStart;
                                    endIndex = frontMatterInfo.contentStart + codeEnd;
                                    break;
                                }
                            }
                        }
                    }
                }
                
                // 标记行号
                if (startIndex >= 0) {
                    element.setAttribute('data-line-start', startIndex);
                    element.setAttribute('data-line-end', endIndex >= startIndex ? endIndex : startIndex);
                }
            });
        }
        
        // 统一的跳转到编辑器函数
        function jumpToEditorAtLine(element) {
            // 获取行号（优先从当前元素，否则从父元素）
            let lineNumber = null;
            
            // 策略1：从当前元素获取行号
            if (element.hasAttribute('data-line-start')) {
                lineNumber = parseInt(element.getAttribute('data-line-start'));
            }
            // 策略2：从父元素获取行号
            else {
                let parent = element.parentElement;
                let depth = 0;
                const maxDepth = 5;
                
                while (parent && parent !== document.body && depth < maxDepth) {
                    if (parent.hasAttribute('data-line-start')) {
                        lineNumber = parseInt(parent.getAttribute('data-line-start'));
                        break;
                    }
                    parent = parent.parentElement;
                    depth++;
                }
            }
            
            // 策略3：通过内容查找位置
            if (!lineNumber || lineNumber <= 0) {
                const markdownLines = rawContent.split('\\n');
                const position = findMarkdownPositionByElement(element, markdownLines);
                if (position) {
                    lineNumber = position.start + 1; // 转换为1-based行号
                }
            }
            
            if (lineNumber && lineNumber > 0) {
                // 切换到Markdown tab
                switchView('markdown');
                
                // 等待编辑器初始化后跳转
                setTimeout(() => {
                    if (monacoEditor) {
                        // 跳转到编辑器对应行
                        monacoEditor.setPosition({ lineNumber: lineNumber, column: 1 });
                        monacoEditor.revealLineInCenter(lineNumber);
                        monacoEditor.focus();
                        
                        // 高亮当前行（使用 Monaco Editor 的装饰 API）
                        if (typeof monaco !== 'undefined' && monaco.Range) {
                            const decorations = monacoEditor.deltaDecorations([], [{
                                range: new monaco.Range(lineNumber, 1, lineNumber, 1),
                                options: {
                                    isWholeLine: true,
                                    className: 'monaco-line-highlight',
                                    glyphMarginClassName: 'monaco-line-highlight-glyph'
                                }
                            }]);
                            
                            // 3秒后清除高亮
                            setTimeout(() => {
                                monacoEditor.deltaDecorations(decorations, []);
                            }, 3000);
                        }
                    } else {
                        // 如果编辑器还没初始化，等待一下再试
                        setTimeout(() => {
                            if (monacoEditor) {
                                monacoEditor.setPosition({ lineNumber: lineNumber, column: 1 });
                                monacoEditor.revealLineInCenter(lineNumber);
                                monacoEditor.focus();
                            }
                        }, 500);
                    }
                }, 100);
            } else {
                // 如果无法定位，至少切换到 Markdown 视图
                switchView('markdown');
                showStatus('无法定位内容位置，已切换到 Markdown 模式', 'info');
            }
        }
        
        function setupInlineEditing(container) {
            // 为每个可编辑元素添加双击事件（包含所有 Markdown 元素）
            const editableElements = container.querySelectorAll(
                'h1, h2, h3, h4, h5, h6, ' +  // 标题
                'p, ' +                        // 段落
                'ul, ol, li, ' +               // 列表
                'blockquote, ' +               // 引用
                'pre, code, ' +                // 代码
                'table, thead, tbody, tr, th, td' // 表格
            );
            
            editableElements.forEach((element) => {
                // 添加双击事件和视觉提示
                element.style.cursor = 'pointer';
                element.title = '双击跳转到 Markdown 编辑器';
                
                // 添加鼠标悬停效果（让用户知道可编辑区域）
                element.style.transition = 'background-color 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease';
                element.style.borderRadius = '3px';
                
                // 鼠标进入：高亮显示
                element.addEventListener('mouseenter', function(e) {
                    e.stopPropagation();
                    // 根据元素类型设置不同的悬停效果
                    const tagName = this.tagName.toLowerCase();
                    if (tagName === 'table') {
                        this.style.backgroundColor = '#f0f8ff';
                        this.style.border = '2px solid #4a90e2';
                        this.style.boxShadow = '0 2px 8px rgba(74, 144, 226, 0.3)';
                    } else if (tagName === 'ul' || tagName === 'ol') {
                        this.style.backgroundColor = '#fff9e6';
                        this.style.border = '2px solid #ffc107';
                        this.style.boxShadow = '0 2px 8px rgba(255, 193, 7, 0.3)';
                    } else if (tagName === 'th' || tagName === 'td') {
                        this.style.backgroundColor = '#e3f2fd';
                        this.style.border = '1px solid #2196f3';
                    } else {
                        this.style.backgroundColor = '#f5f5f5';
                        this.style.border = '2px dashed #999';
                        this.style.boxShadow = '0 2px 4px rgba(0, 0, 0, 0.1)';
                    }
                });
                
                // 鼠标离开：恢复原样
                element.addEventListener('mouseleave', function(e) {
                    e.stopPropagation();
                    this.style.backgroundColor = '';
                    this.style.border = '';
                    this.style.boxShadow = '';
                });
                
                // 双击事件：跳转到 Markdown 编辑器
                element.addEventListener('dblclick', function(e) {
                    e.stopPropagation();
                    e.preventDefault();
                    jumpToEditorAtLine(this);
                });
            });
        }
        
        // 渲染后反向查找：通过元素内容在 markdown 中定位位置（统一使用 PostRender 版本）
        function findMarkdownPositionByElement(element, markdownLines) {
            const tagName = element.tagName.toLowerCase();
            const elementText = element.textContent.trim();
            
            if (!elementText) return null;
            
            // 表格：智能查找表格位置（使用 PostRender 版本）
            if (tagName === 'table') {
                return findTablePositionPostRender(element, markdownLines);
            }
            
            // 表格相关元素（thead, tbody, tr, th, td）：查找表格位置（通过父表格）
            if (tagName === 'thead' || tagName === 'tbody' || tagName === 'tr' || tagName === 'td' || tagName === 'th') {
                let tableElement = element;
                while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {
                    tableElement = tableElement.parentElement;
                }
                if (tableElement) {
                    return findTablePositionPostRender(tableElement, markdownLines);
                }
            }
            
            // 列表：智能查找列表位置（使用 PostRender 版本）
            if (tagName === 'ul' || tagName === 'ol') {
                return findListPositionPostRender(element, markdownLines, tagName === 'ol');
            }
            
            // 列表项：查找单个列表项（使用 PostRender 版本）
            if (tagName === 'li') {
                return findListItemPositionPostRender(element, markdownLines);
            }
            
            // 代码块：使用 PostRender 版本
            if (tagName === 'pre' || tagName === 'code') {
                return findCodePositionPostRender(element, markdownLines);
            }
            
            // 引用：使用 PostRender 版本
            if (tagName === 'blockquote') {
                return findBlockquotePositionPostRender(element, markdownLines);
            }
            
            // 标题：使用 findHeadingPosition
            if (tagName.match(/^h[1-6]$/)) {
                const level = parseInt(tagName.charAt(1));
                return findHeadingPosition(element, markdownLines, level);
            }
            
            // 段落：使用 findParagraphPosition（需要索引，这里使用 0）
            if (tagName === 'p') {
                return findParagraphPosition(element, markdownLines, 0);
            }
            
            // 其他元素：使用通用查找
            return findGenericPositionPostRender(element, markdownLines);
        }
        
        // 查找表格在 markdown 中的位置
        function findTablePosition(tableElement, markdownLines) {
            // 获取表格的所有文本内容（用于验证）
            const tableText = tableElement.textContent.trim();
            const tableRows = tableElement.querySelectorAll('tr');
            
            if (tableRows.length === 0) return null;
            
            // 获取表头文本（用于更精确的匹配）
            const headerRow = tableElement.querySelector('thead tr');
            const headerText = headerRow ? headerRow.textContent.trim() : '';
            
            // 获取第一行数据文本
            const firstDataRow = tableElement.querySelector('tbody tr');
            const firstDataText = firstDataRow ? firstDataRow.textContent.trim() : '';
            
            // 查找包含 | 的行
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                if (!line.includes('|')) continue;
                
                // 验证：检查这一行是否包含表头或第一行数据的内容
                const lineMatches = (headerText && line.includes(headerText.substring(0, 20))) ||
                                   (firstDataText && line.includes(firstDataText.substring(0, 20))) ||
                                   (tableText && line.includes(tableText.substring(0, 30)));
                
                if (lineMatches) {
                    // 找到表格开始，向后扩展找到表格结束
                    let tableStart = i;
                    let tableEnd = i;
                    
                    // 向前查找：可能表格前面有空行
                    while (tableStart > 0 && markdownLines[tableStart - 1].trim() === '') {
                        tableStart--;
                    }
                    
                    // 向后查找：找到所有表格行（包括空行分隔）
                    while (tableEnd < markdownLines.length - 1) {
                        const nextLine = markdownLines[tableEnd + 1].trim();
                        // 如果下一行包含 | 或者是空行，继续扩展
                        if (nextLine.includes('|') || nextLine === '') {
                            tableEnd++;
                        } else {
                            break;
                        }
                    }
                    
                    // 验证：提取表格内容并检查是否匹配
                    const tableContent = markdownLines.slice(tableStart, tableEnd + 1).join('\\n');
                    if (tableContent.includes(headerText.substring(0, 15)) || 
                        tableContent.includes(firstDataText.substring(0, 15)) ||
                        tableContent.includes(tableText.substring(0, 30))) {
                        return { start: tableStart, end: tableEnd };
                    }
                }
            }
            
            return null;
        }
        
        // 查找列表在 markdown 中的位置
        function findListPosition(listElement, markdownLines) {
            // 获取第一个列表项
            const firstLi = listElement.querySelector('li');
            if (!firstLi) return null;
            
            const firstLiText = firstLi.textContent.trim();
            if (!firstLiText) return null;
            
            // 获取所有列表项的文本（用于验证）
            const allListItems = Array.from(listElement.querySelectorAll('li')).map(li => li.textContent.trim());
            
            // 查找以列表标记开头的行
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                const isListLine = line.startsWith('- ') || line.startsWith('* ') || line.startsWith('+ ') || /^\d+\.\s+/.test(line);
                
                if (isListLine) {
                    // 检查这一行是否包含第一个列表项的内容
                    const lineMatches = line.includes(firstLiText.substring(0, 20)) || 
                                       firstLiText.includes(line.replace(/^[-*+]\s+|^\d+\.\s+/, '').substring(0, 20));
                    
                    if (lineMatches) {
                        // 找到列表开始，向后扩展找到列表结束
                        let listStart = i;
                        let listEnd = i;
                        
                        // 向后查找：找到所有列表项（包括缩进的子项）
                        while (listEnd < markdownLines.length - 1) {
                            const nextLine = markdownLines[listEnd + 1];
                            const nextLineTrimmed = nextLine.trim();
                            
                            // 如果下一行是列表项、空行、或者是缩进的内容，继续扩展
                            const isNextListLine = nextLineTrimmed.startsWith('- ') || 
                                                  nextLineTrimmed.startsWith('* ') || 
                                                  nextLineTrimmed.startsWith('+ ') || 
                                                  /^\d+\.\s+/.test(nextLineTrimmed);
                            const isIndented = nextLineTrimmed === '' || nextLine.startsWith('  ') || nextLine.startsWith('\\t');
                            
                            if (isNextListLine || isIndented) {
                                listEnd++;
                            } else {
                                break;
                            }
                        }
                        
                        // 验证：检查找到的列表是否包含所有列表项
                        const listContent = markdownLines.slice(listStart, listEnd + 1).join('\\n');
                        let matchCount = 0;
                        for (const itemText of allListItems.slice(0, 3)) { // 只检查前3项，避免过长
                            if (listContent.includes(itemText.substring(0, 15))) {
                                matchCount++;
                            }
                        }
                        
                        // 如果至少匹配了第一个列表项，认为找到了
                        if (matchCount > 0) {
                            return { start: listStart, end: listEnd };
                        }
                    }
                }
            }
            
            return null;
        }
        
        // 查找单个列表项在 markdown 中的位置
        function findListItemPosition(liElement, markdownLines) {
            const liText = liElement.textContent.trim();
            if (!liText) return null;
            
            // 查找包含该文本的列表行
            for (let i = 0; i < markdownLines.length; i++) {
                const line = markdownLines[i].trim();
                const isListLine = line.startsWith('- ') || line.startsWith('* ') || line.startsWith('+ ') || /^\d+\.\s+/.test(line);
                
                if (isListLine) {
                    const lineContent = line.replace(/^[-*+]\s+|^\d+\.\s+/, '').trim();
                    if (lineContent.includes(liText.substring(0, 20)) || liText.includes(lineContent.substring(0, 20))) {
                        return { start: i, end: i };
                    }
                }
            }
            
            return null;
        }
        
        function editElementInline(element) {
            // 防止重复编辑
            if (element.classList.contains('editing')) return;
            
            // 获取当前内容
            const content = rawContent;
            if (!content) {
                showStatus('无法获取文件内容', 'error');
                return;
            }
            
            const markdownLines = content.split('\\n');
            let startIndex = -1;
            let endIndex = -1;
            let targetElement = element;
            
            // 策略1：从当前元素获取行号
            if (element.hasAttribute('data-line-start')) {
                startIndex = parseInt(element.getAttribute('data-line-start'));
                endIndex = parseInt(element.getAttribute('data-line-end'));
                targetElement = element;
            }
            // 策略2：从父元素获取行号（增加深度限制到10层，并优化查找逻辑）
            else {
                let parent = element.parentElement;
                let depth = 0;
                const maxDepth = 10; // 增加到10层
                
                // 优先查找块级元素（包括表格相关元素）
                const blockElements = ['ul', 'ol', 'table', 'thead', 'tbody', 'tr', 'blockquote', 'pre'];
                const tagName = element.tagName.toLowerCase();
                
                // 根据当前元素类型，确定应该查找的父元素类型
                let targetParentTypes = [];
                if (tagName === 'thead' || tagName === 'tbody' || tagName === 'tr' || tagName === 'th' || tagName === 'td') {
                    // 表格相关元素：优先查找 table, thead, tbody, tr
                    targetParentTypes = ['table', 'thead', 'tbody', 'tr'];
                } else if (tagName === 'li') {
                    // 列表项：优先查找 ul, ol
                    targetParentTypes = ['ul', 'ol'];
                } else if (tagName === 'code') {
                    // 代码：优先查找 pre
                    targetParentTypes = ['pre'];
                } else {
                    // 其他元素：查找所有块级元素
                    targetParentTypes = blockElements;
                }
                
                while (parent && parent !== document.body && depth < maxDepth) {
                    const parentTagName = parent.tagName.toLowerCase();
                    
                    // 如果是目标父元素类型且有行号，优先使用
                    if (targetParentTypes.includes(parentTagName) && parent.hasAttribute('data-line-start')) {
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }
                    
                    // 如果是其他块级元素且有行号，也使用（作为备选）
                    if (blockElements.includes(parentTagName) && parent.hasAttribute('data-line-start')) {
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }
                    
                    // 其他元素也检查
                    if (parent.hasAttribute('data-line-start')) {
                        targetElement = parent;
                        startIndex = parseInt(parent.getAttribute('data-line-start'));
                        endIndex = parseInt(parent.getAttribute('data-line-end'));
                        break;
                    }
                    
                    parent = parent.parentElement;
                    depth++;
                }
            }
            
            // 策略3：渲染后反向查找（智能文本匹配）
            if (startIndex < 0) {
                const position = findMarkdownPositionByElement(element, markdownLines);
                if (position) {
                    startIndex = position.start;
                    endIndex = position.end;
                }
            }
            
            // 如果仍然无法定位，显示错误
            if (startIndex < 0) {
                console.error('[editElementInline] 无法定位内容位置:', {
                    tag: element.tagName,
                    text: element.textContent.substring(0, 30),
                    hasDataLineStart: element.hasAttribute('data-line-start'),
                    parentHasDataLineStart: element.parentElement ? element.parentElement.hasAttribute('data-line-start') : false,
                    dataLineStart: element.getAttribute('data-line-start'),
                    dataLineEnd: element.getAttribute('data-line-end')
                });
                showStatus('无法定位内容位置，请使用 Markdown 模式编辑', 'error');
                return;
            }
            
            // 获取front matter信息
            const frontMatterInfo = getFrontMatterInfo(content);
            
            // 确保不会编辑front matter部分
            if (startIndex <= frontMatterInfo.end) {
                showStatus('无法编辑front matter部分，请使用markdown模式编辑', 'error');
                return;
            }
            
            // 验证索引有效性
            if (startIndex < 0 || startIndex >= markdownLines.length) {
                showStatus('行号超出范围，请刷新页面后重试', 'error');
                return;
            }
            
            // 智能区块检测（精简版）
            const tagName = element.tagName.toLowerCase();
            let finalStartIndex = startIndex;
            let finalEndIndex = endIndex;
            
            // 表格相关元素：总是编辑整个表格
            // 包括 table, thead, tbody, tr, th, td
            if (tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                tagName === 'tr' || tagName === 'td' || tagName === 'th') {
                // 如果是表格子元素，先找到表格元素
                let tableElement = element;
                if (tagName !== 'table') {
                    while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {
                        tableElement = tableElement.parentElement;
                    }
                }
                
                // 如果找到了表格元素且有行号，使用表格的行号
                if (tableElement && tableElement.hasAttribute('data-line-start')) {
                    finalStartIndex = parseInt(tableElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(tableElement.getAttribute('data-line-end'));
                } else {
                    // 否则通过内容查找表格边界
                    // 向前找到表格开始
                    while (finalStartIndex > 0 && markdownLines[finalStartIndex - 1].includes('|')) {
                        finalStartIndex--;
                    }
                    // 向后找到表格结束
                    while (finalEndIndex < markdownLines.length - 1 && markdownLines[finalEndIndex + 1].includes('|')) {
                        finalEndIndex++;
                    }
                }
            }
            // 列表相关元素：编辑整个列表块
            // 包括 ul, ol, li
            else if (tagName === 'li' || tagName === 'ul' || tagName === 'ol') {
                // 如果是列表项，先找到列表元素
                let listElement = element;
                if (tagName === 'li') {
                    while (listElement && listElement.tagName.toLowerCase() !== 'ul' && listElement.tagName.toLowerCase() !== 'ol') {
                        listElement = listElement.parentElement;
                    }
                }
                
                // 如果找到了列表元素且有行号，使用列表的行号
                if (listElement && listElement.hasAttribute('data-line-start')) {
                    finalStartIndex = parseInt(listElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(listElement.getAttribute('data-line-end'));
                } else {
                    // 否则通过内容查找列表边界
                    const isListLine = (line) => /^[\\s]*[-*+]\\s+|^[\\s]*\\d+\\.\\s+/.test(line);
                    // 向前扩展
                    while (finalStartIndex > 0 && isListLine(markdownLines[finalStartIndex - 1])) {
                        finalStartIndex--;
                    }
                    // 向后扩展
                    while (finalEndIndex < markdownLines.length - 1 && isListLine(markdownLines[finalEndIndex + 1])) {
                        finalEndIndex++;
                    }
                }
            }
            // 代码块：编辑整个代码块
            else if (tagName === 'pre' || tagName === 'code') {
                // 如果是 code 元素，先找到 pre 元素
                let codeElement = element;
                if (tagName === 'code') {
                    while (codeElement && codeElement.tagName.toLowerCase() !== 'pre') {
                        codeElement = codeElement.parentElement;
                    }
                }
                
                // 如果找到了 pre 元素且有行号，使用 pre 的行号
                if (codeElement && codeElement.hasAttribute('data-line-start')) {
                    finalStartIndex = parseInt(codeElement.getAttribute('data-line-start'));
                    finalEndIndex = parseInt(codeElement.getAttribute('data-line-end'));
                } else {
                    // 否则通过内容查找代码块边界
                    // 查找 ``` 标记
                    for (let i = finalStartIndex; i >= 0; i--) {
                        if (markdownLines[i].includes('```')) {
                            finalStartIndex = i;
                            break;
                        }
                    }
                    for (let i = finalEndIndex; i < markdownLines.length; i++) {
                        if (markdownLines[i].includes('```')) {
                            finalEndIndex = i;
                            break;
                        }
                    }
                }
            }
            // 其他情况：单行编辑（不扩展）
            
            // 获取要编辑的内容
            let markdownContent = '';
            if (finalStartIndex >= 0 && finalEndIndex >= finalStartIndex && finalEndIndex < markdownLines.length) {
                markdownContent = markdownLines.slice(finalStartIndex, finalEndIndex + 1).join('\\n');
            } else if (finalStartIndex >= 0 && finalStartIndex < markdownLines.length) {
                markdownContent = markdownLines[finalStartIndex];
                finalEndIndex = finalStartIndex;
            } else {
                showStatus('无法获取内容，请切换到 Markdown 模式编辑', 'error');
                return;
            }
            
            // 更新索引
            startIndex = finalStartIndex;
            endIndex = finalEndIndex;
            
            // 确保编辑框显示原始markdown内容（去除前后空白，但保留内部格式）
            markdownContent = markdownContent.trim();
            
            // 创建编辑输入框（使用textarea以支持多行）
            const input = document.createElement('textarea');
            input.className = 'inline-edit-input';
            // 确保显示原始markdown内容
            input.value = markdownContent;
            const lineCount = markdownContent.split('\\n').length;
            // 根据内容行数调整输入框大小
            // 表格需要更大的编辑区域，至少显示所有行
            const isTable = tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                           tagName === 'tr' || tagName === 'td' || tagName === 'th' || 
                           (markdownContent.includes('|') && lineCount > 1);
            const minRows = isTable ? Math.max(lineCount, 8) : Math.max(lineCount, 3);  // 表格至少8行高度
            input.rows = minRows;
            input.style.minHeight = Math.max(lineCount * 24, isTable ? 200 : 80) + 'px';
            input.style.resize = 'vertical';
            input.style.fontFamily = 'monospace';
            input.style.fontSize = '14px';
            input.style.lineHeight = '1.6';
            input.style.padding = '12px';
            input.style.border = '2px solid #0366d6';
            input.style.borderRadius = '4px';
            input.style.width = '100%';
            input.style.boxSizing = 'border-box';
            input.style.backgroundColor = '#fafbfc';
            
            // 保存原始内容和行号
            const originalHTML = element.innerHTML;
            element.setAttribute('data-original-html', originalHTML);
            element.setAttribute('data-start-index', startIndex);
            element.setAttribute('data-end-index', endIndex);
            
            // 如果是表格编辑，需要隐藏整个表格，在表格位置显示编辑区域
            // 包括 table, thead, tbody, tr, th, td
            if (isTable && (tagName === 'table' || tagName === 'thead' || tagName === 'tbody' || 
                           tagName === 'tr' || tagName === 'td' || tagName === 'th')) {
                // 找到表格的父元素（table）
                let tableElement = element;
                while (tableElement && tableElement.tagName.toLowerCase() !== 'table') {
                    tableElement = tableElement.parentElement;
                }
                
                if (tableElement && tableElement.tagName.toLowerCase() === 'table') {
                    // 保存表格的原始HTML和显示状态
                    const tableOriginalHTML = tableElement.innerHTML;
                    tableElement.setAttribute('data-original-table-html', tableOriginalHTML);
                    tableElement.setAttribute('data-table-editing', 'true');
                    
                    // 创建编辑容器
                    const editContainer = document.createElement('div');
                    editContainer.className = 'table-edit-container';
                    editContainer.style.width = '100%';
                    editContainer.style.margin = '16px 0';
                    editContainer.appendChild(input);
                    
                    // 隐藏表格，显示编辑容器
                    tableElement.style.display = 'none';
                    tableElement.parentElement.insertBefore(editContainer, tableElement);
                    tableElement.setAttribute('data-edit-container', '');
                    editContainer.setAttribute('data-table-element', '');
                    
                    // 保存编辑容器引用，用于后续恢复
                    element.setAttribute('data-edit-container-element', '');
                    editContainer.setAttribute('data-edit-element', '');
                } else {
                    // 如果找不到表格元素，使用原来的逻辑
                    element.innerHTML = '';
                    element.appendChild(input);
                }
            } else {
                // 非表格编辑，使用原来的逻辑
                element.innerHTML = '';
                element.appendChild(input);
            }
            
            // 聚焦输入框
            input.focus();
            input.select();
            
            // 防抖保存函数
            let saveTimeout = null;
            const debouncedSave = function() {
                clearTimeout(saveTimeout);
                saveTimeout = setTimeout(function() {
                    // 从元素属性中获取行号，确保使用最新的
                    const savedStartIndex = parseInt(element.getAttribute('data-start-index'));
                    const savedEndIndex = parseInt(element.getAttribute('data-end-index'));
                    saveInlineEditAuto(element, input.value, savedStartIndex, savedEndIndex);
                }, 500); // 500ms 延迟保存
            };
            
            // 失焦时立即保存
            input.addEventListener('blur', function() {
                clearTimeout(saveTimeout);
                // 从元素属性中获取行号，确保使用最新的
                const savedStartIndex = parseInt(element.getAttribute('data-start-index'));
                const savedEndIndex = parseInt(element.getAttribute('data-end-index'));
                saveInlineEditAuto(element, input.value, savedStartIndex, savedEndIndex);
            });
            
            // 输入时防抖保存（可选，如果用户希望实时保存）
            // input.addEventListener('input', debouncedSave);
            
            // ESC 取消编辑
            input.addEventListener('keydown', function(e) {
                if (e.key === 'Escape') {
                    e.preventDefault();
                    cancelInlineEdit(element);
                }
            });
        }
        
        async function saveInlineEditAuto(element, newMarkdownContent, startIndex, endIndex) {
            // 使用当前的rawContent重新构建markdownLines，确保使用最新内容
            const currentMarkdownLines = rawContent.split('\\n');
            
            // 获取front matter信息，确保不会修改front matter
            const frontMatterInfo = getFrontMatterInfo(rawContent);
            
            // 确保不会修改front matter部分
            if (startIndex >= 0 && startIndex <= frontMatterInfo.end) {
                showStatus('无法编辑front matter部分，请使用markdown模式编辑', 'error');
                cancelInlineEdit(element);
                return;
            }
            
            // 验证索引有效性
            if (startIndex < 0 || startIndex >= currentMarkdownLines.length) {
                showStatus('无法找到对应的内容位置，请使用markdown模式编辑', 'error');
                cancelInlineEdit(element);
                return;
            }
            
            // 确保endIndex有效
            if (endIndex < startIndex) {
                endIndex = startIndex;
            }
            if (endIndex >= currentMarkdownLines.length) {
                endIndex = currentMarkdownLines.length - 1;
            }
            
            // 更新markdown区域（在原位置精确替换）
            const newLines = newMarkdownContent.split('\\n');
            // 计算需要删除的行数
            const deleteCount = endIndex - startIndex + 1;
            // 在原位置替换
            currentMarkdownLines.splice(startIndex, deleteCount, ...newLines);
            
            // 更新rawContent（保持front matter不变）
            rawContent = currentMarkdownLines.join('\\n');
            
            // 保存到服务器
            try {
                const response = await fetch(`${API_BASE}/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ path: currentFile, content: rawContent })
                });
                
                const data = await response.json();
                if (data.success) {
                    // 如果是表格编辑，需要恢复表格显示
                    const editContainer = element.closest('.table-edit-container');
                    if (!editContainer) {
                        // 尝试通过input找到编辑容器
                        const input = element.querySelector('textarea.inline-edit-input');
                        if (input && input.parentElement && input.parentElement.classList.contains('table-edit-container')) {
                            const container = input.parentElement;
                            // 找到对应的表格元素（在编辑容器之前）
                            let prevSibling = container.previousElementSibling;
                            while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {
                                prevSibling = prevSibling.previousElementSibling;
                            }
                            if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {
                                // 恢复表格显示
                                prevSibling.style.display = '';
                                prevSibling.removeAttribute('data-table-editing');
                                prevSibling.removeAttribute('data-edit-container');
                                // 移除编辑容器
                                container.remove();
                            }
                        }
                    } else {
                        // 找到对应的表格元素（在编辑容器之前）
                        let prevSibling = editContainer.previousElementSibling;
                        while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {
                            prevSibling = prevSibling.previousElementSibling;
                        }
                        if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {
                            // 恢复表格显示
                            prevSibling.style.display = '';
                            prevSibling.removeAttribute('data-table-editing');
                            prevSibling.removeAttribute('data-edit-container');
                            // 移除编辑容器
                            editContainer.remove();
                        }
                    }
                    
                    // 静默保存，不显示提示
                    // 重新渲染预览
                    updatePreviewContent('rendered');
                } else {
                    showStatus('保存失败: ' + (data.message || ''), 'error');
                    // 恢复原始内容
                    cancelInlineEdit(element);
                }
            } catch (error) {
                showStatus('保存失败: ' + error.message, 'error');
                // 恢复原始内容
                cancelInlineEdit(element);
            }
        }
        
        function cancelInlineEdit(element) {
            // 检查是否是表格编辑
            const editContainer = element.closest('.table-edit-container');
            if (!editContainer) {
                // 尝试通过input找到编辑容器
                const input = element.querySelector('textarea.inline-edit-input');
                if (input && input.parentElement && input.parentElement.classList.contains('table-edit-container')) {
                    const container = input.parentElement;
                    // 找到对应的表格元素（在编辑容器之前）
                    let prevSibling = container.previousElementSibling;
                    while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {
                        prevSibling = prevSibling.previousElementSibling;
                    }
                    if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {
                        // 恢复表格显示
                        prevSibling.style.display = '';
                        prevSibling.removeAttribute('data-table-editing');
                        prevSibling.removeAttribute('data-edit-container');
                        // 移除编辑容器
                        container.remove();
                        return;
                    }
                }
            } else {
                // 找到对应的表格元素（在编辑容器之前）
                let prevSibling = editContainer.previousElementSibling;
                while (prevSibling && prevSibling.tagName.toLowerCase() !== 'table') {
                    prevSibling = prevSibling.previousElementSibling;
                }
                if (prevSibling && prevSibling.getAttribute('data-table-editing') === 'true') {
                    // 恢复表格显示
                    prevSibling.style.display = '';
                    prevSibling.removeAttribute('data-table-editing');
                    prevSibling.removeAttribute('data-edit-container');
                    // 移除编辑容器
                    editContainer.remove();
                    return;
                }
            }
            
            // 非表格编辑，使用原来的逻辑
            const originalHTML = element.getAttribute('data-original-html');
            if (originalHTML) {
                element.innerHTML = originalHTML;
                element.removeAttribute('data-original-html');
            }
        }
        
        function editCurrentFile() {
            if (!currentFile) {
                showStatus('请先选择文件', 'error');
                return;
            }
            document.getElementById('editContent').value = rawContent;
            document.getElementById('editTitle').textContent = '编辑: ' + currentFile;
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.add('active');
        }
        
        // 编辑文件名（重命名）
        function editFileName() {
            if (!currentFile) {
                showStatus('请先选择文件', 'error');
                return;
            }
            
            const titleText = document.getElementById('previewTitleText');
            const currentName = titleText.textContent;
            const fileName = currentName.split('/').pop();
            const fileNameWithoutExt = fileName.replace(/\\.md$/, '');
            
            // 创建输入框
            const input = document.createElement('input');
            input.type = 'text';
            input.value = fileNameWithoutExt;
            input.style.cssText = 'font-size: 20px; font-weight: 600; border: 2px solid #0366d6; border-radius: 4px; padding: 4px 8px; outline: none; width: 300px;';
            
            // 保存原始内容
            const originalText = titleText.textContent;
            titleText.textContent = '';
            titleText.appendChild(input);
            
            input.focus();
            input.select();
            
            const saveRename = async function() {
                const newName = input.value.trim();
                if (!newName || newName === fileNameWithoutExt) {
                    titleText.textContent = originalText;
                    return;
                }
                
                // 确保是 .md 文件
                const finalName = newName.endsWith('.md') ? newName : newName + '.md';
                
                try {
                const response = await fetch(`${API_BASE}/rename`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ old_path: currentFile, new_name: finalName })
                });
                    const data = await response.json();
                    if (data.success) {
                        showStatus('重命名成功！', 'success');
                        currentFile = data.new_path;
                        titleText.textContent = data.new_path;
                        // 重新加载文件内容
                        await previewFile(data.new_path);
                    } else {
                        showStatus('重命名失败: ' + (data.message || ''), 'error');
                        titleText.textContent = originalText;
                    }
                } catch (error) {
                    showStatus('重命名失败: ' + error.message, 'error');
                    titleText.textContent = originalText;
                }
            };
            
            input.addEventListener('blur', saveRename);
            input.addEventListener('keydown', function(e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    input.blur();
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    titleText.textContent = originalText;
                }
            });
        }
        
        function cancelEdit() {
            document.getElementById('previewSection').classList.add('active');
            document.getElementById('editSection').classList.remove('active');
        }
        
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type + ' active';
            setTimeout(() => {
                status.classList.remove('active');
            }, 3000);
        }
        
        async function saveFile() {
            if (!currentFile) return;
            const content = document.getElementById('editContent').value;
            try {
                const response = await fetch(`${API_BASE}/save`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: currentFile, content: content })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件保存成功！', 'success');
                    rawContent = content;
                    await previewFile(currentFile);
                } else {
                    showStatus('保存失败', 'error');
                }
            } catch (error) {
                showStatus('保存失败: ' + error.message, 'error');
            }
        }
        
        async function uploadFile() {
            const fileName = document.getElementById('newFileName').value.trim();
            if (!fileName) {
                showStatus('请输入文件名称', 'error');
                return;
            }
            
            // 组合完整路径，自动添加 .md 扩展名
            let filePath = fileName;
            if (!filePath.endsWith('.md')) {
                filePath += '.md';
            }
            if (selectedCreateFileFolder) {
                filePath = selectedCreateFileFolder + '/' + filePath;
            }
            
            // 创建空文件（默认内容为空）
            const content = '';
            
            try {
                const response = await fetch(`${API_BASE}/upload`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ path: filePath, content: content })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件创建成功！', 'success');
                    closeCreateFileModal();
                    await loadFileTree();
                    await previewFile(filePath);
                } else {
                    showStatus('创建失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('创建失败: ' + error.message, 'error');
            }
        }
        
        async function createFolder() {
            const folderName = document.getElementById('newFolderName').value.trim();
            if (!folderName) {
                showStatus('请输入文件夹名称', 'error');
                return;
            }
            
            // 组合完整路径
            let fullPath = folderName;
            if (selectedParentFolder) {
                fullPath = selectedParentFolder + '/' + folderName;
            }
            
            try {
                const response = await fetch(`${API_BASE}/create-folder`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ path: fullPath })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件夹创建成功！', 'success');
                    closeCreateFolderModal();
                    await loadFileTree();
                } else {
                    showStatus('创建失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('创建失败: ' + error.message, 'error');
            }
        }
        
        // 删除文件相关变量（已在后面定义，这里删除重复声明）
        
        // 移动文件/文件夹相关变量
        let moveFileData = {
            path: '',
            name: '',
            type: ''  // 'file' or 'folder'
        };
        let selectedMoveFolder = '';
        
        async function showMoveFileModal() {
            if (!currentFile) {
                showStatus('请先选择文件', 'error');
                return;
            }
            moveFileData.path = currentFile;
            moveFileData.name = currentFile.split('/').pop();
            moveFileData.type = 'file';
            
            // 获取当前文件所在的目录
            const currentDir = currentFile.includes('/') ? currentFile.substring(0, currentFile.lastIndexOf('/')) : '';
            selectedMoveFolder = currentDir;
            
            // 加载文件夹树（排除当前要移动的文件）
            await buildFolderTree('moveFileFolderTree', selectMoveFolder, [currentFile]);
            
            // 定位到当前位置并选中
            if (currentDir) {
                await selectMoveFolderByPath(currentDir);
            } else {
                // 选中根目录
                const rootNode = document.querySelector('#moveFileFolderTree .tree-node.root');
                if (rootNode) {
                    await selectTreeNode(rootNode, '', 'moveFileFolderTree', selectMoveFolder);
                }
            }
            
            document.getElementById('moveFileModal').classList.add('active');
        }
        
        async function showMoveFolderModal(folderPath, folderName) {
            moveFileData.path = folderPath;
            moveFileData.name = folderName;
            moveFileData.type = 'folder';
            
            // 获取当前文件夹所在的目录
            const currentDir = folderPath.includes('/') ? folderPath.substring(0, folderPath.lastIndexOf('/')) : '';
            selectedMoveFolder = currentDir;
            
            // 加载文件夹树（排除当前要移动的文件夹及其子目录）
            await buildFolderTree('moveFileFolderTree', selectMoveFolder, [folderPath]);
            
            // 定位到当前位置并选中
            if (currentDir) {
                await selectMoveFolderByPath(currentDir);
            } else {
                // 选中根目录
                const rootNode = document.querySelector('#moveFileFolderTree .tree-node.root');
                if (rootNode) {
                    await selectTreeNode(rootNode, '', 'moveFileFolderTree', selectMoveFolder);
                }
            }
            
            document.getElementById('moveFileModal').classList.add('active');
        }
        
        // 根据路径选择文件夹节点
        async function selectMoveFolderByPath(targetPath) {
            const pathParts = targetPath.split('/').filter(p => p);
            const treeContainer = document.getElementById('moveFileFolderTree');
            let currentNode = treeContainer.querySelector('.tree-node.root');
            
            // 先选中根目录
            if (pathParts.length === 0) {
                await selectTreeNode(currentNode, '', 'moveFileFolderTree', selectMoveFolder);
                return;
            }
            
            // 逐层展开并定位到目标路径
            for (let i = 0; i < pathParts.length; i++) {
                const part = pathParts[i];
                const currentPath = pathParts.slice(0, i + 1).join('/');
                
                // 展开当前节点
                if (!currentNode.classList.contains('expanded')) {
                    const toggle = currentNode.querySelector('.tree-toggle');
                    if (toggle) {
                        await toggleTreeNode(toggle, 'moveFileFolderTree', selectMoveFolder);
                    }
                }
                
                // 查找子节点
                const children = currentNode.querySelector('.tree-children');
                const childNodes = children ? children.querySelectorAll('.tree-node') : [];
                let found = false;
                
                for (const childNode of childNodes) {
                    const childPath = childNode.getAttribute('data-folder-path');
                    if (childPath === currentPath) {
                        currentNode = childNode;
                        found = true;
                        
                        // 如果是最后一个路径部分，选中它
                        if (i === pathParts.length - 1) {
                            await selectTreeNode(currentNode, currentPath, 'moveFileFolderTree', selectMoveFolder);
                        }
                        break;
                    }
                }
                
                if (!found) {
                    break;
                }
            }
        }
        
        function closeMoveFileModal() {
            document.getElementById('moveFileModal').classList.remove('active');
            moveFileData = { path: '', name: '', type: '' };
            selectedMoveFolder = '';
            document.getElementById('moveSelectedFolderDisplay').style.display = 'none';
        }
        
        // 移动文件/文件夹的选择处理
        async function selectMoveFolder(folderPath, node, containerId) {
            selectedMoveFolder = folderPath;
            
            if (!node.classList.contains('expanded')) {
                const toggle = node.querySelector('.tree-toggle');
                if (toggle && toggle.querySelector('svg')) {
                    await toggleTreeNode(toggle, containerId, selectMoveFolder);
                }
            }
            
            const display = document.getElementById('moveSelectedFolderDisplay');
            const pathDisplay = document.getElementById('moveSelectedFolderPath');
            if (display && pathDisplay) {
                if (folderPath) {
                    pathDisplay.textContent = folderPath;
                } else {
                    pathDisplay.textContent = '根目录';
                }
                display.style.display = 'block';
            }
        }
        
        async function confirmMoveFile() {
            if (!moveFileData.path) return;
            
            try {
                const response = await fetch(`${API_BASE}/move`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({
                        source_path: moveFileData.path,
                        target_dir: selectedMoveFolder
                    })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('移动成功！', 'success');
                    closeMoveFileModal();
                    
                    // 如果移动的是当前预览的文件，更新预览
                    if (moveFileData.type === 'file' && currentFile === moveFileData.path) {
                        currentFile = '';
                        showWelcomePage();
                    }
                    
                    // 刷新文件树
                    await loadFileTree(currentDirectory);
                } else {
                    showStatus('移动失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('移动失败: ' + error.message, 'error');
            }
        }
        
        async function confirmDeleteFile() {
            if (!deleteFileData.path) return;
            try {
                const response = await fetch(`${API_BASE}/delete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ path: deleteFileData.path })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('删除成功！', 'success');
                    closeDeleteFileModal();
                    // 删除后显示首页
                    showWelcomePage();
                    // 刷新文件树
                    await loadFileTree(currentDirectory);
                } else {
                    showStatus('删除失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        async function deleteCurrentFile() {
            showDeleteFileModal();
        }
        
        // 重命名文件夹
        // 重命名文件夹相关变量
        let renameFolderData = {
            path: '',
            currentName: '',
            listItem: null
        };
        
        function showRenameFolderModal(folderPath, currentName, listItem) {
            renameFolderData.path = folderPath;
            renameFolderData.currentName = currentName;
            renameFolderData.listItem = listItem;
            document.getElementById('renameFolderName').value = currentName;
            document.getElementById('renameFolderModal').classList.add('active');
            // 聚焦输入框并选中文本
            setTimeout(() => {
                const input = document.getElementById('renameFolderName');
                input.focus();
                input.select();
            }, 100);
            
            // 添加键盘事件监听
            const input = document.getElementById('renameFolderName');
            const handleKeyDown = (e) => {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    confirmRenameFolder();
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    closeRenameFolderModal();
                }
            };
            input.addEventListener('keydown', handleKeyDown);
            // 存储事件处理器以便后续移除
            input._renameKeyHandler = handleKeyDown;
        }
        
        function closeRenameFolderModal() {
            document.getElementById('renameFolderModal').classList.remove('active');
            const input = document.getElementById('renameFolderName');
            input.value = '';
            // 移除键盘事件监听
            if (input._renameKeyHandler) {
                input.removeEventListener('keydown', input._renameKeyHandler);
                delete input._renameKeyHandler;
            }
            renameFolderData = { path: '', currentName: '', listItem: null };
        }
        
        async function confirmRenameFolder() {
            const newName = document.getElementById('renameFolderName').value.trim();
            if (!newName || newName === '') {
                showStatus('文件夹名称不能为空', 'error');
                return;
            }
            
            if (newName === renameFolderData.currentName) {
                closeRenameFolderModal();
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/rename`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ old_path: renameFolderData.path, new_name: newName })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('重命名成功！', 'success');
                    closeRenameFolderModal();
                    // 如果当前在要重命名的文件夹内，需要导航到新路径
                    if (currentDirectory && currentDirectory.startsWith(renameFolderData.path)) {
                        const newPath = data.new_path;
                        navigateToPath(newPath);
                    } else {
                        // 否则刷新当前目录
                        await loadFileTree();
                    }
                } else {
                    showStatus('重命名失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('重命名失败: ' + error.message, 'error');
            }
        }
        
        async function renameFolder(folderPath, currentName, listItem) {
            showRenameFolderModal(folderPath, currentName, listItem);
        }
        
        // 删除文件夹
        // 删除文件夹相关变量
        let deleteFolderData = {
            path: '',
            name: ''
        };
        
        function showDeleteFolderModal(folderPath, folderName) {
            deleteFolderData.path = folderPath;
            deleteFolderData.name = folderName;
            document.getElementById('deleteFolderMessage').textContent = '确定要删除文件夹 "' + folderName + '" 及其所有内容吗？删除后将移动到回收站，7天后自动清理。';
            document.getElementById('deleteFolderModal').classList.add('active');
        }
        
        function closeDeleteFolderModal() {
            document.getElementById('deleteFolderModal').classList.remove('active');
            deleteFolderData.path = '';
            deleteFolderData.name = '';
        }
        
        // 删除文件夹
        async function deleteFolder(folderPath, folderName) {
            showDeleteFolderModal(folderPath, folderName);
        }
        
        async function confirmDeleteFolder() {
            if (!deleteFolderData.path) return;
            
            try {
                const response = await fetch(`${API_BASE}/delete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ path: deleteFolderData.path })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('删除成功！文件已移动到回收站', 'success');
                    closeDeleteFolderModal();
                    // 如果当前在要删除的文件夹内或其子目录，回到根目录
                    if (currentDirectory && (currentDirectory === deleteFolderData.path || currentDirectory.startsWith(deleteFolderData.path + '/'))) {
                        navigateToPath('');
                    } else {
                        // 否则刷新当前目录
                        await loadFileTree();
                    }
                } else {
                    showStatus('删除失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        // 删除文件相关变量
        let deleteFileData = {
            path: '',
            name: ''
        };
        
        // 分享文件相关变量
        let shareFileData = {
            path: '',
            name: ''
        };
        
        async function showShareFileModal(filePath, fileName) {
            shareFileData.path = filePath;
            shareFileData.name = fileName;
            
            // 加载当前分享状态
            try {
                const response = await fetch(`${API_BASE}/share-status?path=${encodeURIComponent(filePath)}`, {
                    credentials: 'include'
                });
                const data = await response.json();
                
                if (data.success && data.enabled) {
                    document.getElementById('shareEnabled').checked = true;
                    document.getElementById('sharePermission').value = data.permission || 'view';
                    const expiresAt = new Date(data.expires_at);
                    const now = new Date();
                    const hoursLeft = Math.ceil((expiresAt - now) / (1000 * 60 * 60));
                    if (hoursLeft <= 24) {
                        document.getElementById('shareExpires').value = '24';
                    } else if (hoursLeft <= 168) {
                        document.getElementById('shareExpires').value = '168';
                    } else {
                        document.getElementById('shareExpires').value = '720';
                    }
                    document.getElementById('shareLinkInput').value = data.share_url || '';
                    document.getElementById('shareLinkGroup').style.display = 'block';
                    // 显示当前有效期
                    const formatDate = (date) => {
                        const year = date.getFullYear();
                        const month = String(date.getMonth() + 1).padStart(2, '0');
                        const day = String(date.getDate()).padStart(2, '0');
                        const hours = String(date.getHours()).padStart(2, '0');
                        const minutes = String(date.getMinutes()).padStart(2, '0');
                        return `${year}-${month}-${day} ${hours}:${minutes}`;
                    };
                    document.getElementById('expiresText').textContent = `有效期至：${formatDate(expiresAt)}`;
                } else {
                    document.getElementById('shareEnabled').checked = false;
                    document.getElementById('sharePermission').value = 'view';
                    document.getElementById('shareExpires').value = '168';
                    document.getElementById('shareLinkGroup').style.display = 'none';
                }
            } catch (error) {
                document.getElementById('shareEnabled').checked = false;
                document.getElementById('sharePermission').value = 'view';
                document.getElementById('shareExpires').value = '168';
                document.getElementById('shareLinkGroup').style.display = 'none';
            }
            
            toggleShareSettings();
            document.getElementById('shareFileModal').classList.add('active');
        }
        
        function toggleShareSettings() {
            const enabled = document.getElementById('shareEnabled').checked;
            document.getElementById('shareSettings').style.display = enabled ? 'block' : 'none';
            if (!enabled) {
                document.getElementById('shareLinkGroup').style.display = 'none';
            } else {
                updateExpiresDisplay();
            }
        }
        
        function updateExpiresDisplay() {
            const expiresSelect = document.getElementById('shareExpires');
            const expiresText = document.getElementById('expiresText');
            if (!expiresSelect || !expiresText) return;
            
            const hours = parseInt(expiresSelect.value);
            const now = new Date();
            const expiresAt = new Date(now.getTime() + hours * 60 * 60 * 1000);
            
            const formatDate = (date) => {
                const year = date.getFullYear();
                const month = String(date.getMonth() + 1).padStart(2, '0');
                const day = String(date.getDate()).padStart(2, '0');
                const hours = String(date.getHours()).padStart(2, '0');
                const minutes = String(date.getMinutes()).padStart(2, '0');
                return `${year}-${month}-${day} ${hours}:${minutes}`;
            };
            
            expiresText.textContent = `有效期至：${formatDate(expiresAt)}`;
        }
        
        function closeShareFileModal() {
            document.getElementById('shareFileModal').classList.remove('active');
            shareFileData.path = '';
            shareFileData.name = '';
        }
        
        async function saveShareSettings() {
            if (!shareFileData.path) return;
            
            const enabled = document.getElementById('shareEnabled').checked;
            
            // 如果开启分享，需要配置时间和权限
            if (enabled) {
                const permission = document.getElementById('sharePermission').value;
                const expires = parseInt(document.getElementById('shareExpires').value);
                
                try {
                    const response = await fetch(`${API_BASE}/share`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'include',
                        body: JSON.stringify({
                            path: shareFileData.path,
                            enabled: true,
                            permission: permission,
                            expires: expires
                        })
                    });
                    
                    const data = await response.json();
                    if (data.success) {
                        if (data.share_url) {
                            document.getElementById('shareLinkInput').value = data.share_url;
                            document.getElementById('shareLinkGroup').style.display = 'block';
                            showStatus('分享已开启，链接已生成', 'success');
                            // 刷新文件列表以更新分享标记
                            await loadFileTree();
                        } else {
                            showStatus('操作失败: 未生成分享链接', 'error');
                        }
                    } else {
                        showStatus('操作失败: ' + (data.message || ''), 'error');
                    }
                } catch (error) {
                    showStatus('操作失败: ' + error.message, 'error');
                }
            } else {
                // 关闭分享
                try {
                    const response = await fetch(`${API_BASE}/share`, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'include',
                        body: JSON.stringify({
                            path: shareFileData.path,
                            enabled: false
                        })
                    });
                    
                    const data = await response.json();
                    if (data.success) {
                        document.getElementById('shareLinkGroup').style.display = 'none';
                        showStatus('分享已关闭', 'success');
                        // 刷新文件列表以更新分享标记
                        await loadFileTree();
                    } else {
                        showStatus('操作失败: ' + (data.message || ''), 'error');
                    }
                } catch (error) {
                    showStatus('操作失败: ' + error.message, 'error');
                }
            }
        }
        
        function copyShareLink() {
            const input = document.getElementById('shareLinkInput');
            input.select();
            document.execCommand('copy');
            showStatus('链接已复制到剪贴板', 'success');
        }
        
        
        function showDeleteFileModal(filePath, fileName) {
            deleteFileData.path = filePath;
            deleteFileData.name = fileName;
            document.getElementById('deleteFileMessage').textContent = '确定要删除文件 "' + fileName + '" 吗？删除后将移动到回收站，7天后自动清理。';
            document.getElementById('deleteFileModal').classList.add('active');
        }
        
        function closeDeleteFileModal() {
            document.getElementById('deleteFileModal').classList.remove('active');
            deleteFileData.path = '';
            deleteFileData.name = '';
        }
        
        async function confirmDeleteFile() {
            if (!deleteFileData.path) return;
            
            try {
                const response = await fetch(`${API_BASE}/delete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ path: deleteFileData.path })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('删除成功！文件已移动到回收站', 'success');
                    closeDeleteFileModal();
                    await loadFileTree();
                    if (previewFileData && previewFileData.path === deleteFileData.path) {
                        showWelcomePage();
                    }
                } else {
                    showStatus('删除失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        async function searchDocuments(query) {
            if (!query || query.length < 2) {
                document.getElementById('searchResults').classList.remove('active');
                return;
            }
            
            // 保存搜索历史
            saveSearchHistory(query);
            
            try {
                const response = await fetch(`${API_BASE}/search`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',  // 包含 Session Cookie（系统内使用）
                    body: JSON.stringify({ query: query })
                });
                const data = await response.json();
                if (data.success) {
                    displaySearchResults(data.results, query);
                }
            } catch (error) {
                showStatus('搜索失败: ' + error.message, 'error');
            }
        }
        
        function displaySearchResults(results, query) {
            const resultsDiv = document.getElementById('searchResults');
            const contentDiv = document.getElementById('searchResultsContent');
            
            if (results.length === 0) {
                contentDiv.innerHTML = '<p style="padding: 16px; color: #586069;">未找到匹配的文档</p>';
            } else {
                contentDiv.innerHTML = '';
                results.forEach(result => {
                    const item = document.createElement('div');
                    item.className = 'search-result-item';
                    item.innerHTML = `<h3>${result.file}</h3>`;
                    result.matches.forEach(match => {
                        const matchDiv = document.createElement('div');
                        matchDiv.className = 'match-line';
                        matchDiv.innerHTML = `<span class="match-line-number">第 ${match.line} 行:</span> <span class="match-line-content">${escapeHtml(match.content)}</span>`;
                        matchDiv.style.cursor = 'pointer';
                        matchDiv.onclick = (e) => {
                            e.stopPropagation();
                            previewFileWithHighlight(result.file, match.line, query);
                            document.getElementById('searchResults').classList.remove('active');
                        };
                        item.appendChild(matchDiv);
                    });
                    contentDiv.appendChild(item);
                });
            }
            
            resultsDiv.classList.add('active');
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.remove('active');
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        async function previewFileWithHighlight(filePath, lineNumber, searchQuery) {
            currentFile = filePath;
            
            // 隐藏首页和搜索结果，显示预览区域
            document.getElementById('welcomeSection').classList.remove('active');
            document.getElementById('searchResults').classList.remove('active');
            document.getElementById('previewSection').classList.add('active');
            document.getElementById('editSection').classList.remove('active');
            
            // 更新文件树选中状态
            document.querySelectorAll('.file-tree-item').forEach(item => {
                item.classList.remove('active');
                if (item.textContent.includes(filePath)) {
                    item.classList.add('active');
                }
            });
            
            // 显示标题操作按钮
            document.getElementById('previewTitleActions').style.display = 'flex';
            
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(filePath)}`);
                const data = await response.json();
                if (data.success && !data.is_dir) {
                    rawContent = data.content;
                    document.getElementById('previewTitleText').textContent = filePath;
                    document.getElementById('viewToggle').style.display = 'flex';
                    document.getElementById('previewWrapper').style.display = 'flex';
                    
                    // 切换到预览模式
                    document.getElementById('renderedViewBtn').classList.add('active');
                    document.getElementById('rawViewBtn').classList.remove('active');
                    
                    // 更新预览内容并高亮
                    updatePreviewContent('rendered', searchQuery, lineNumber);
                    
                    // 显示预览区域
                    document.getElementById('welcomeSection').classList.remove('active');
                    document.getElementById('previewSection').classList.add('active');
                    document.getElementById('editSection').classList.remove('active');
                }
            } catch (error) {
                showStatus('加载文件失败: ' + error.message, 'error');
            }
        }
        
        // 搜索历史管理
        const SEARCH_HISTORY_KEY = 'markdown_search_history';
        const MAX_HISTORY_ITEMS = 10;
        
        function getSearchHistory() {
            try {
                const history = localStorage.getItem(SEARCH_HISTORY_KEY);
                return history ? JSON.parse(history) : [];
            } catch (e) {
                return [];
            }
        }
        
        function saveSearchHistory(query) {
            if (!query || query.trim().length < 2) return;
            
            try {
                let history = getSearchHistory();
                // 移除重复项
                history = history.filter(item => item !== query);
                // 添加到开头
                history.unshift(query);
                // 限制历史记录数量
                history = history.slice(0, MAX_HISTORY_ITEMS);
                localStorage.setItem(SEARCH_HISTORY_KEY, JSON.stringify(history));
                updateSearchHistoryDisplay();
            } catch (e) {
                console.error('保存搜索历史失败:', e);
            }
        }
        
        function clearSearchHistory(event) {
            if (event) {
                event.stopPropagation();
                event.preventDefault();
            }
            try {
                localStorage.removeItem(SEARCH_HISTORY_KEY);
                updateSearchHistoryDisplay();
            } catch (e) {
                console.error('清除搜索历史失败:', e);
            }
        }
        
        function updateSearchHistoryDisplay() {
            const history = getSearchHistory();
            const historyList = document.getElementById('searchHistoryList');
            
            if (history.length === 0) {
                historyList.innerHTML = '<div class="search-history-item" style="color: #6a737d; cursor: default;">暂无搜索历史</div>';
            } else {
                historyList.innerHTML = '';
                history.forEach(item => {
                    const historyItem = document.createElement('div');
                    historyItem.className = 'search-history-item';
                    historyItem.textContent = item;
                    historyItem.onclick = () => {
                        document.getElementById('searchInput').value = item;
                        searchDocuments(item);
                        hideSearchHistory();
                    };
                    historyList.appendChild(historyItem);
                });
            }
        }
        
        function handleSearchInput(event) {
            // 阻止浏览器自动填充
            const input = event.target;
            const value = input.value.trim();
            const history = getSearchHistory();
            
            // 如果检测到可能是浏览器自动填充的值（如用户名），清空它
            if (value && !history.includes(value) && value.length < 20 && !value.includes(' ')) {
                const testValue = value.toLowerCase();
                // 检查是否是常见的用户名格式（如 admin, user, test 等）
                if (testValue === 'admin' || testValue.match(/^[a-z0-9_]+$/)) {
                    setTimeout(() => {
                        if (input.value === value && !history.includes(value)) {
                            input.value = '';
                            showSearchHistory();
                        }
                    }, 100);
                }
            }
        }
        
        function handleSearchInput(event) {
            // 阻止浏览器自动填充
            const input = event.target;
            const value = input.value.trim();
            const history = getSearchHistory();
            
            // 如果检测到可能是浏览器自动填充的值（如用户名），清空它
            if (value && !history.includes(value) && value.length < 20 && !value.includes(' ')) {
                const testValue = value.toLowerCase();
                // 检查是否是常见的用户名格式（如 admin, user, test 等）
                if (testValue === 'admin' || testValue.match(/^[a-z0-9_]+$/)) {
                    setTimeout(() => {
                        if (input.value === value && !history.includes(value)) {
                            input.value = '';
                            showSearchHistory();
                        }
                    }, 100);
                }
            }
        }
        
        function showSearchHistory() {
            const historyDiv = document.getElementById('searchHistory');
            const input = document.getElementById('searchInput');
            
            // 阻止浏览器自动填充
            input.setAttribute('autocomplete', 'off');
            input.setAttribute('data-lpignore', 'true');
            input.setAttribute('data-form-type', 'other');
            
            // 如果检测到浏览器自动填充的值（如用户名），清空它
            const currentValue = input.value.trim();
            const history = getSearchHistory();
            if (currentValue && !history.includes(currentValue) && currentValue.length < 20) {
                // 可能是浏览器自动填充，清空
                input.value = '';
            }
            
            if (input.value.trim() === '') {
                updateSearchHistoryDisplay();
                historyDiv.classList.add('active');
            }
        }
        
        function hideSearchHistory() {
            // 延迟隐藏，以便点击历史项时能触发
            setTimeout(() => {
                const historyDiv = document.getElementById('searchHistory');
                historyDiv.classList.remove('active');
            }, 200);
        }
        
        function handleSearchKeyup(event) {
            const query = event.target.value.trim();
            
            // 如果输入框为空，显示历史记录
            if (query === '') {
                showSearchHistory();
                document.getElementById('searchResults').classList.remove('active');
                return;
            }
            
            // 隐藏历史记录
            hideSearchHistory();
            
            if (event.key === 'Enter') {
                if (query.length >= 2) {
                    saveSearchHistory(query);
                    searchDocuments(query);
                }
            } else {
                clearTimeout(searchTimeout);
                searchTimeout = setTimeout(() => {
                    if (query.length >= 2) {
                        searchDocuments(query);
                    } else {
                        document.getElementById('searchResults').classList.remove('active');
                    }
                }, 500);
            }
        }
        
        // 初始化拖放功能（延迟执行，确保DOM已加载）
        setTimeout(function() {
            const dropZone = document.getElementById('fileDropZone');
            if (dropZone) {
                dropZone.addEventListener('dragover', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.add('dragover');
                });
                
                dropZone.addEventListener('dragleave', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.remove('dragover');
                });
                
                dropZone.addEventListener('drop', function(e) {
                    e.preventDefault();
                    e.stopPropagation();
                    dropZone.classList.remove('dragover');
                    
                    const files = e.dataTransfer.files;
                    if (files.length > 0) {
                        const file = files[0];
                        if (!file.name.endsWith('.md')) {
                            showStatus('仅支持 Markdown (.md) 格式文件', 'error');
                            return;
                        }
                        
                        // 模拟文件选择
                        const dataTransfer = new DataTransfer();
                        dataTransfer.items.add(file);
                        const fileInput = document.getElementById('fileInput');
                        fileInput.files = dataTransfer.files;
                        handleFileSelect({ target: fileInput });
                    }
                });
            }
        }, 100);
        
        // 初始化
        if (checkAuth()) {
            loadFileTree();
            // 确保搜索框为空并禁用浏览器自动填充
            const searchInput = document.getElementById('searchInput');
            searchInput.value = '';
            searchInput.setAttribute('autocomplete', 'off');
            searchInput.setAttribute('data-lpignore', 'true');
            searchInput.setAttribute('data-form-type', 'other');
            // 阻止浏览器自动填充（使用readonly技巧）
            searchInput.addEventListener('focus', function() {
                this.setAttribute('autocomplete', 'off');
                this.setAttribute('readonly', 'readonly');
                setTimeout(() => {
                    this.removeAttribute('readonly');
                }, 100);
            });
            // 监听输入，如果检测到自动填充的值，清空
            searchInput.addEventListener('input', function() {
                const value = this.value.trim();
                const history = getSearchHistory();
                // 如果值不在历史记录中且很短（可能是用户名），清空
                if (value && !history.includes(value) && value.length < 20 && !value.includes(' ')) {
                    const testValue = value.toLowerCase();
                    // 检查是否是常见的用户名格式
                    if (testValue === 'admin' || testValue.match(/^[a-z0-9_]+$/)) {
                        setTimeout(() => {
                            if (this.value === value && !history.includes(value)) {
                                this.value = '';
                                showSearchHistory();
                            }
                        }, 100);
                    }
                }
            });
            // 初始化搜索历史显示
            updateSearchHistoryDisplay();
        }
    </script>
</body>
</html>'''
    
    def get_user_management_html(self):
        """返回账号管理页面 HTML"""
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>账号管理 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            line-height: 1.6;
        }
        .header {
            background: #fff;
            border-bottom: 1px solid #e1e4e8;
            padding: 16px 32px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .header-left {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .back-btn {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            padding: 8px;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 4px;
            font-size: 14px;
            transition: all 0.2s;
            text-decoration: none;
        }
        .back-btn:hover {
            background: #f5f7fa;
        }
        .header h1 {
            font-size: 20px;
            font-weight: 600;
            color: #24292e;
        }
        .container {
            max-width: 1000px;
            margin: 0 auto;
            padding: 32px;
        }
        .section {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 8px;
            padding: 24px;
            margin-bottom: 24px;
        }
        .section h2 {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 16px;
            color: #24292e;
            padding-bottom: 12px;
            border-bottom: 2px solid #e1e4e8;
        }
        .actions {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
        }
        .search-box {
            display: flex;
            gap: 10px;
            margin-bottom: 20px;
            align-items: center;
        }
        .search-box input {
            flex: 1;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }
        .search-box select {
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }
        .form-group .hint {
            font-size: 12px;
            color: #666;
            margin-top: 5px;
        }
        .form-group .hint.error {
            color: #e74c3c;
        }
        .password-strength {
            margin-top: 5px;
            font-size: 12px;
        }
        .password-strength.weak { color: #e74c3c; }
        .password-strength.medium { color: #f39c12; }
        .password-strength.strong { color: #27ae60; }
        .btn {
            padding: 8px 16px;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 14px;
            font-weight: 500;
            transition: all 0.2s;
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .btn-primary { background: #0366d6; color: white; }
        .btn-primary:hover { background: #0256c2; }
        .btn-success { background: #28a745; color: white; }
        .btn-success:hover { background: #22863a; }
        .btn-danger { background: #dc3545; color: white; }
        .btn-danger:hover { background: #c82333; }
        .btn-secondary { background: #6c757d; color: white; }
        .btn-secondary:hover { background: #5a6268; }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 20px;
        }
        th, td {
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #e1e4e8;
        }
        th {
            background: #f6f8fa;
            font-weight: 600;
            color: #24292e;
        }
        tr:hover {
            background: #f6f8fa;
        }
        .badge {
            padding: 4px 8px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 600;
        }
        .badge-admin {
            background: #e74c3c;
            color: white;
        }
        .badge-user {
            background: #3498db;
            color: white;
        }
        .modal {
            display: none;
            position: fixed;
            z-index: 1000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background: rgba(0,0,0,0.5);
            align-items: center;
            justify-content: center;
        }
        .modal.active {
            display: flex;
        }
        .modal-content {
            background: white;
            padding: 24px;
            border-radius: 8px;
            width: 90%;
            max-width: 500px;
            max-height: 90vh;
            overflow-y: auto;
            box-shadow: 0 8px 24px rgba(0,0,0,0.12);
        }
        .modal-header {
            margin-bottom: 20px;
        }
        .modal-header h2 {
            margin-bottom: 10px;
        }
        .form-group {
            margin-bottom: 15px;
        }
        .form-group label {
            display: block;
            margin-bottom: 5px;
            font-weight: 500;
        }
        .form-group input, .form-group select {
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }
        .modal-actions {
            display: flex;
            gap: 10px;
            justify-content: flex-end;
            margin-top: 20px;
        }
        .status {
            padding: 12px 16px;
            margin: 16px 0;
            border-radius: 6px;
            display: none;
            border: 1px solid;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
            border-color: #c3e6cb;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
            border-color: #f5c6cb;
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="header-left">
            <a href="/files-manager" class="back-btn">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M10 12L6 8l4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
                返回文档管理
            </a>
            <h1>👥 账号管理</h1>
        </div>
        <div>
            <button class="btn btn-success" onclick="showCreateUserModal()">➕ 创建账号</button>
        </div>
    </div>
    <div class="container">
        <div class="section">
            <div class="section-header">
                <h2>用户列表</h2>
            </div>
            <div id="status" class="status"></div>
            <div class="search-box">
            <input type="text" id="searchInput" placeholder="搜索用户名..." oninput="filterUsers()">
            <select id="roleFilter" onchange="filterUsers()">
                <option value="">所有角色</option>
                <option value="admin">管理员</option>
                <option value="user">普通用户</option>
            </select>
            </div>
            <table id="usersTable">
            <thead>
                <tr>
                    <th>用户名</th>
                    <th>角色</th>
                    <th>创建时间</th>
                    <th>最后修改</th>
                    <th>操作</th>
                </tr>
            </thead>
            <tbody id="usersTableBody">
            </tbody>
        </table>
        </div>
    </div>
    
    <!-- 创建/编辑用户模态框 -->
    <div id="userModal" class="modal">
        <div class="modal-content">
            <div class="modal-header">
                <h2 id="modalTitle">创建账号</h2>
            </div>
            <div class="form-group">
                <label for="modalUsername">用户名</label>
                <input type="text" id="modalUsername" required>
            </div>
            <div class="form-group">
                <label for="modalPassword">密码<span id="passwordRequired">*</span></label>
                <input type="password" id="modalPassword" placeholder="编辑时留空则不修改密码" oninput="checkPasswordStrength()">
                <div id="passwordStrength" class="password-strength"></div>
                <div class="hint">密码至少6位字符</div>
            </div>
            <div class="form-group" id="confirmPasswordGroup" style="display: none;">
                <label for="modalConfirmPassword">确认密码<span id="confirmPasswordRequired">*</span></label>
                <input type="password" id="modalConfirmPassword" placeholder="请再次输入密码" oninput="checkPasswordMatch()">
                <div id="passwordMatch" class="hint"></div>
            </div>
            <div class="form-group">
                <label for="modalRole">角色</label>
                <select id="modalRole">
                    <option value="user">普通用户</option>
                    <option value="admin">管理员</option>
                </select>
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeUserModal()">取消</button>
                <button class="btn btn-primary" onclick="saveUser()">保存</button>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        let editingUsername = null;
        
        async function loadUsers() {
            try {
                const response = await fetch(`${API_BASE}/list-users`);
                const data = await response.json();
                if (data.success) {
                    const tbody = document.getElementById('usersTableBody');
                    tbody.innerHTML = '';
                    
                    data.users.forEach(user => {
                        const tr = document.createElement('tr');
                        const roleBadge = user.role === 'admin' 
                            ? '<span class="badge badge-admin">管理员</span>'
                            : '<span class="badge badge-user">普通用户</span>';
                        
                        tr.innerHTML = `
                            <td>${user.username}</td>
                            <td>${roleBadge}</td>
                            <td>${user.created_at || '未知'}</td>
                            <td>${user.updated_at || user.created_at || '未知'}</td>
                            <td>
                                ${user.username !== 'admin' ? `
                                    <button class="btn btn-primary" onclick="editUser('${user.username}')" style="padding: 5px 10px; font-size: 12px;">编辑</button>
                                    <button class="btn btn-danger" onclick="showDeleteUserModal('${user.username}')" style="padding: 5px 10px; font-size: 12px;">删除</button>
                                ` : '<span style="color: #999;">默认管理员</span>'}
                            </td>
                        `;
                        tbody.appendChild(tr);
                    });
                }
            } catch (error) {
                showStatus('加载用户列表失败: ' + error.message, 'error');
            }
        }
        
        function showCreateUserModal() {
            editingUsername = null;
            document.getElementById('modalTitle').textContent = '创建账号';
            document.getElementById('modalUsername').value = '';
            document.getElementById('modalPassword').value = '';
            document.getElementById('modalConfirmPassword').value = '';
            document.getElementById('modalRole').value = 'user';
            document.getElementById('modalUsername').disabled = false;
            document.getElementById('passwordRequired').style.display = 'inline';
            document.getElementById('confirmPasswordRequired').style.display = 'inline';
            document.getElementById('confirmPasswordGroup').style.display = 'block';
            document.getElementById('passwordStrength').textContent = '';
            document.getElementById('passwordMatch').textContent = '';
            document.getElementById('userModal').classList.add('active');
        }
        
        async function editUser(username) {
            editingUsername = username;
            document.getElementById('modalTitle').textContent = '编辑账号';
            document.getElementById('modalUsername').value = username;
            document.getElementById('modalPassword').value = '';
            document.getElementById('modalConfirmPassword').value = '';
            document.getElementById('modalUsername').disabled = true;
            document.getElementById('passwordRequired').style.display = 'none';
            document.getElementById('confirmPasswordGroup').style.display = 'none';
            document.getElementById('passwordStrength').textContent = '';
            
            // 加载用户当前角色
            try {
                const response = await fetch(`${API_BASE}/list-users`);
                const data = await response.json();
                if (data.success) {
                    const user = data.users.find(u => u.username === username);
                    if (user) {
                        document.getElementById('modalRole').value = user.role;
                    }
                }
            } catch (error) {
                console.error('加载用户信息失败:', error);
            }
            
            document.getElementById('userModal').classList.add('active');
        }
        
        function closeUserModal() {
            document.getElementById('userModal').classList.remove('active');
            editingUsername = null;
            document.getElementById('passwordStrength').textContent = '';
            document.getElementById('passwordMatch').textContent = '';
        }
        
        function checkPasswordStrength() {
            const password = document.getElementById('modalPassword').value;
            const strengthDiv = document.getElementById('passwordStrength');
            
            if (!password) {
                strengthDiv.textContent = '';
                return;
            }
            
            if (password.length < 6) {
                strengthDiv.textContent = '密码太短（至少6位）';
                strengthDiv.className = 'password-strength weak';
                return;
            }
            
            let strength = 0;
            if (password.length >= 8) strength++;
            if (/[a-z]/.test(password) && /[A-Z]/.test(password)) strength++;
            if (/[0-9]/.test(password)) strength++;
            if (/[^a-zA-Z0-9]/.test(password)) strength++;
            
            if (strength <= 1) {
                strengthDiv.textContent = '密码强度：弱';
                strengthDiv.className = 'password-strength weak';
            } else if (strength === 2) {
                strengthDiv.textContent = '密码强度：中';
                strengthDiv.className = 'password-strength medium';
            } else {
                strengthDiv.textContent = '密码强度：强';
                strengthDiv.className = 'password-strength strong';
            }
        }
        
        function checkPasswordMatch() {
            const password = document.getElementById('modalPassword').value;
            const confirmPassword = document.getElementById('modalConfirmPassword').value;
            const matchDiv = document.getElementById('passwordMatch');
            
            if (!confirmPassword) {
                matchDiv.textContent = '';
                return;
            }
            
            if (password === confirmPassword) {
                matchDiv.textContent = '✓ 密码匹配';
                matchDiv.className = 'hint';
                matchDiv.style.color = '#27ae60';
            } else {
                matchDiv.textContent = '✗ 密码不匹配';
                matchDiv.className = 'hint error';
            }
        }
        
        function filterUsers() {
            const searchTerm = document.getElementById('searchInput').value.toLowerCase();
            const roleFilter = document.getElementById('roleFilter').value;
            const rows = document.querySelectorAll('#usersTableBody tr');
            
            rows.forEach(row => {
                const username = row.cells[0].textContent.toLowerCase();
                const roleBadge = row.cells[1].textContent;
                const role = roleBadge.includes('管理员') ? 'admin' : 'user';
                
                const matchesSearch = !searchTerm || username.includes(searchTerm);
                const matchesRole = !roleFilter || role === roleFilter;
                
                row.style.display = (matchesSearch && matchesRole) ? '' : 'none';
            });
        }
        
        async function saveUser() {
            const username = document.getElementById('modalUsername').value.trim();
            const password = document.getElementById('modalPassword').value;
            const confirmPassword = document.getElementById('modalConfirmPassword').value;
            const role = document.getElementById('modalRole').value;
            
            // 用户名验证
            if (!username) {
                showStatus('请输入用户名', 'error');
                return;
            }
            
            if (username.length < 3 || username.length > 20) {
                showStatus('用户名长度应在3-20个字符之间', 'error');
                return;
            }
            
            if (!/^[a-zA-Z0-9_]+$/.test(username)) {
                showStatus('用户名只能包含字母、数字和下划线', 'error');
                return;
            }
            
            // 密码验证
            if (!editingUsername) {
                // 创建用户时密码必填
                if (!password) {
                    showStatus('请输入密码', 'error');
                    return;
                }
                if (password.length < 6) {
                    showStatus('密码至少需要6个字符', 'error');
                    return;
                }
                if (password !== confirmPassword) {
                    showStatus('两次输入的密码不一致', 'error');
                    return;
                }
            } else {
                // 编辑用户时，如果填写了密码，需要验证
                if (password) {
                    if (password.length < 6) {
                        showStatus('密码至少需要6个字符', 'error');
                        return;
                    }
                }
            }
            
            try {
                const url = editingUsername 
                    ? `${API_BASE}/update-user`
                    : `${API_BASE}/create-user`;
                
                const requestBody = {
                    username: username,
                    role: role
                };
                
                // 只有填写了密码时才发送密码
                if (password) {
                    requestBody.password = password;
                }
                
                const response = await fetch(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(requestBody)
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus(data.message || '操作成功！', 'success');
                    closeUserModal();
                    await loadUsers();
                    // 重置搜索
                    document.getElementById('searchInput').value = '';
                    document.getElementById('roleFilter').value = '';
                    filterUsers();
                } else {
                    showStatus(data.message || '操作失败', 'error');
                }
            } catch (error) {
                showStatus('操作失败: ' + error.message, 'error');
            }
        }
        
        // 删除用户相关变量
        let deleteUserData = {
            username: ''
        };
        
        function showDeleteUserModal(username) {
            deleteUserData.username = username;
            document.getElementById('deleteUserMessage').textContent = '确定要删除用户 "' + username + '" 吗？';
            document.getElementById('deleteUserModal').classList.add('active');
        }
        
        function closeDeleteUserModal() {
            document.getElementById('deleteUserModal').classList.remove('active');
            deleteUserData.username = '';
        }
        
        async function confirmDeleteUser() {
            if (!deleteUserData.username) return;
            
            try {
                const response = await fetch(`${API_BASE}/delete-user`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username: deleteUserData.username })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus(data.message || '删除成功！', 'success');
                    closeDeleteUserModal();
                    await loadUsers();
                } else {
                    showStatus(data.message || '删除失败', 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        async function deleteUser(username) {
            showDeleteUserModal(username);
        }
        
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => { status.style.display = 'none'; }, 3000);
        }
        
        loadUsers();
    </script>
</body>
</html>'''
    
    def get_trash_manager_html(self, session):
        """返回回收站管理页面 HTML"""
        username = session.get('username', '') if session else ''
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>回收站管理 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            line-height: 1.6;
        }
        .header {
            background: #fff;
            border-bottom: 1px solid #e1e4e8;
            padding: 16px 32px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .header-left {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .back-btn {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            padding: 8px;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 4px;
            font-size: 14px;
            transition: all 0.2s;
            text-decoration: none;
        }
        .back-btn:hover {
            background: #f5f7fa;
        }
        .header h1 {
            font-size: 20px;
            font-weight: 600;
            color: #24292e;
        }
        .container {
            max-width: 1000px;
            margin: 0 auto;
            padding: 32px;
        }
        .section {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 8px;
            padding: 24px;
            margin-bottom: 24px;
        }
        .section h2 {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 16px;
            color: #24292e;
            padding-bottom: 12px;
            border-bottom: 2px solid #e1e4e8;
        }
        .status {
            padding: 12px 16px;
            margin: 16px 0;
            border-radius: 6px;
            display: none;
            border: 1px solid;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
            border-color: #c3e6cb;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
            border-color: #f5c6cb;
        }
        .trash-tree {
            margin-top: 16px;
        }
        .tree-item {
            padding: 8px 12px;
            border-bottom: 1px solid #e1e4e8;
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .tree-item:hover {
            background: #f6f8fa;
        }
        .tree-item.folder {
            font-weight: 500;
        }
        .tree-icon {
            width: 16px;
            height: 16px;
            flex-shrink: 0;
        }
        .tree-content {
            flex: 1;
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .tree-name {
            flex: 1;
        }
        .tree-path {
            font-size: 12px;
            color: #586069;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
        }
        .tree-date {
            font-size: 12px;
            color: #586069;
        }
        .tree-actions {
            display: flex;
            gap: 8px;
        }
        .btn {
            padding: 6px 12px;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 13px;
            font-weight: 500;
            transition: all 0.2s;
        }
        .btn-primary {
            background: #0366d6;
            color: white;
        }
        .btn-primary:hover {
            background: #0256c2;
        }
        .btn-danger {
            background: #dc3545;
            color: white;
        }
        .btn-danger:hover {
            background: #c82333;
        }
        .empty-state {
            text-align: center;
            padding: 60px 20px;
            color: #586069;
        }
        .empty-state svg {
            width: 64px;
            height: 64px;
            margin: 0 auto 16px;
            opacity: 0.5;
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="header-left">
            <a href="/files-manager" class="back-btn">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M10 12L6 8l4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
                返回文档管理
            </a>
            <h1>🗑️ 回收站管理</h1>
        </div>
    </div>
    <div class="container">
        <div class="section">
            <h2>已删除的文件和文件夹</h2>
            <div id="status" class="status"></div>
            <div id="trashTree" class="trash-tree">
                <div class="empty-state">
                    <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6h14z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                    </svg>
                    <p>回收站为空</p>
                </div>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        
        async function loadTrash() {
            try {
                const response = await fetch(`${API_BASE}/list-trash`, {
                    credentials: 'include'
                });
                const data = await response.json();
                if (data.success) {
                    displayTrashItems(data.items);
                } else {
                    showStatus('加载回收站失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('加载回收站失败: ' + error.message, 'error');
            }
        }
        
        function displayTrashItems(items) {
            const container = document.getElementById('trashTree');
            if (items.length === 0) {
                container.innerHTML = '<div class="empty-state"><svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6h14z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg><p>回收站为空</p></div>';
                return;
            }
            
            container.innerHTML = '';
            items.forEach(item => {
                const div = document.createElement('div');
                div.className = 'tree-item ' + (item.type === 'folder' ? 'folder' : '');
                
                const icon = item.type === 'folder' 
                    ? '<svg class="tree-icon" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 4h3l1 2h8v8H2V4z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg>'
                    : '<svg class="tree-icon" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M4 2h8v12H4V2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M6 5h4M6 8h4M6 11h2" stroke="currentColor" stroke-width="1" stroke-linecap="round"/></svg>';
                
                const date = new Date(item.deleted_at).toLocaleString('zh-CN');
                
                div.innerHTML = `
                    ${icon}
                    <div class="tree-content">
                        <div class="tree-name">${escapeHtml(item.name)}</div>
                        <div class="tree-path">${escapeHtml(item.original_path)}</div>
                        <div class="tree-date">${date}</div>
                        <div class="tree-actions">
                            <button class="btn btn-primary" onclick="restoreItem('${escapeHtml(item.trash_path)}', '${escapeHtml(item.original_path)}')">恢复</button>
                            <button class="btn btn-danger" onclick="deletePermanently('${escapeHtml(item.trash_path)}')">永久删除</button>
                        </div>
                    </div>
                `;
                container.appendChild(div);
            });
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        async function restoreItem(trashPath, originalPath) {
            if (!confirm('确定要恢复 "' + originalPath + '" 吗？')) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/restore`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({
                        trash_path: trashPath,
                        original_path: originalPath
                    })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('恢复成功！', 'success');
                    await loadTrash();
                } else {
                    showStatus('恢复失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('恢复失败: ' + error.message, 'error');
            }
        }
        
        async function deletePermanently(trashPath) {
            if (!confirm('确定要永久删除此文件吗？此操作不可恢复！')) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/delete-permanently`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ trash_path: trashPath })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('永久删除成功！', 'success');
                    await loadTrash();
                } else {
                    showStatus('删除失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => { status.style.display = 'none'; }, 3000);
        }
        
        loadTrash();
    </script>
</body>
</html>'''
    
    def get_api_guide_html(self, session):
        """返回AI接入指南页面 HTML"""
        username = session.get('username', 'your_username') if session else 'your_username'
        base_url = f"http://{self.headers.get('Host', '127.0.0.1:8000')}"
        
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>AI接入指南 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            line-height: 1.6;
        }
        .header {
            background: #fff;
            border-bottom: 1px solid #e1e4e8;
            padding: 16px 32px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .header-left {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .back-btn {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            padding: 8px;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 4px;
            font-size: 14px;
            transition: all 0.2s;
        }
        .back-btn:hover {
            background: #f5f7fa;
        }
        .header h1 {
            font-size: 20px;
            font-weight: 600;
            color: #24292e;
        }
        .container {
            max-width: 1000px;
            margin: 0 auto;
            padding: 32px;
        }
        .section {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 8px;
            padding: 24px;
            margin-bottom: 24px;
        }
        .section h2 {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 16px;
            color: #24292e;
            padding-bottom: 12px;
            border-bottom: 2px solid #e1e4e8;
        }
        .section h3 {
            font-size: 16px;
            font-weight: 600;
            margin-top: 24px;
            margin-bottom: 12px;
            color: #24292e;
        }
        .section p {
            margin-bottom: 12px;
            color: #586069;
        }
        .section ul {
            margin-left: 24px;
            margin-bottom: 16px;
        }
        .section li {
            margin-bottom: 8px;
            color: #586069;
        }
        .code-block {
            background: #f6f8fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 16px;
            margin: 16px 0;
            overflow-x: auto;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 13px;
            line-height: 1.6;
        }
        .code-block code {
            color: #24292e;
        }
        .endpoint {
            background: #f6f8fa;
            border-left: 3px solid #0366d6;
            padding: 12px 16px;
            margin: 12px 0;
            border-radius: 4px;
        }
        .endpoint-method {
            display: inline-block;
            padding: 2px 8px;
            border-radius: 3px;
            font-size: 12px;
            font-weight: 600;
            margin-right: 8px;
        }
        .method-get { background: #28a745; color: #fff; }
        .method-post { background: #0366d6; color: #fff; }
        .endpoint-url {
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            color: #0366d6;
            font-weight: 500;
        }
        .param-table {
            width: 100%;
            border-collapse: collapse;
            margin: 16px 0;
        }
        .param-table th,
        .param-table td {
            padding: 8px 12px;
            text-align: left;
            border-bottom: 1px solid #e1e4e8;
        }
        .param-table th {
            background: #f6f8fa;
            font-weight: 600;
            color: #24292e;
        }
        .param-table td {
            color: #586069;
        }
        .param-name {
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            color: #0366d6;
            font-weight: 500;
        }
        .note {
            background: #fff3cd;
            border: 1px solid #ffc107;
            border-radius: 4px;
            padding: 12px;
            margin: 16px 0;
        }
        .note strong {
            color: #856404;
        }
        .note p {
            margin: 0;
            color: #856404;
        }
        .api-key-section {
            background: #f6f8fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 16px;
            margin: 16px 0;
        }
        .api-key-item {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 4px;
            padding: 12px;
            margin-bottom: 12px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .api-key-info {
            flex: 1;
        }
        .api-key-name {
            font-weight: 600;
            color: #24292e;
            margin-bottom: 4px;
        }
        .api-key-value {
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 12px;
            color: #586069;
            word-break: break-all;
            margin: 4px 0;
        }
        .api-key-actions {
            display: flex;
            gap: 8px;
        }
        .btn-copy, .btn-delete {
            padding: 6px 12px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 13px;
            transition: all 0.2s;
        }
        .btn-copy {
            background: #0366d6;
            color: #fff;
        }
        .btn-copy:hover {
            background: #0256c2;
        }
        .btn-delete {
            background: #d73a49;
            color: #fff;
        }
        .btn-delete:hover {
            background: #c9302c;
        }
        .btn-add-key {
            background: #28a745;
            color: #fff;
            border: none;
            padding: 8px 16px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
            margin-top: 12px;
        }
        .btn-add-key:hover {
            background: #22863a;
        }
        .secret-key-display {
            background: #fff3cd;
            border: 1px solid #ffc107;
            border-radius: 4px;
            padding: 12px;
            margin: 12px 0;
        }
        .secret-key-display strong {
            color: #856404;
            display: block;
            margin-bottom: 8px;
        }
        .secret-key-value {
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 13px;
            color: #856404;
            word-break: break-all;
        }
        .prompt-template {
            background: #f6f8fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 20px;
            margin: 16px 0;
            position: relative;
        }
        .prompt-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        }
        .prompt-header h3 {
            margin: 0;
            font-size: 16px;
            font-weight: 600;
            color: #24292e;
        }
        .btn-copy-prompt {
            background: #0366d6;
            color: #fff;
            border: none;
            padding: 6px 16px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 13px;
            transition: all 0.2s;
        }
        .btn-copy-prompt:hover {
            background: #0256c2;
        }
        .btn-copy-prompt.copied {
            background: #28a745;
        }
        .prompt-content {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 4px;
            padding: 16px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 13px;
            line-height: 1.6;
            color: #24292e;
            white-space: pre-wrap;
            word-wrap: break-word;
            max-height: 500px;
            overflow-y: auto;
            user-select: all;
        }
        .prompt-note {
            margin-top: 12px;
            font-size: 12px;
            color: #586069;
            font-style: italic;
        }
        .prompt-item {
            background: #f6f8fa;
            border: 1px solid #e1e4e8;
            border-radius: 6px;
            padding: 12px;
            margin-bottom: 12px;
        }
        .prompt-item-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            cursor: pointer;
            user-select: none;
        }
        .prompt-item-title {
            font-weight: 600;
            color: #24292e;
            display: flex;
            align-items: center;
            gap: 8px;
        }
        .prompt-toggle {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            font-size: 14px;
            padding: 4px 8px;
        }
        .prompt-item-content {
            display: none;
            margin-top: 12px;
            padding-top: 12px;
            border-top: 1px solid #e1e4e8;
        }
        .prompt-item-content.expanded {
            display: block;
        }
        .prompt-item-code {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 4px;
            padding: 12px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 12px;
            line-height: 1.6;
            color: #24292e;
            white-space: pre-wrap;
            word-wrap: break-word;
            max-height: 400px;
            overflow-y: auto;
            user-select: all;
            margin-bottom: 8px;
        }
        .prompt-item-actions {
            display: flex;
            gap: 8px;
            margin-top: 8px;
        }
        .btn-copy-prompt-item {
            background: #0366d6;
            color: #fff;
            border: none;
            padding: 6px 12px;
            border-radius: 4px;
            cursor: pointer;
            font-size: 12px;
        }
        .btn-copy-prompt-item:hover {
            background: #0256c2;
        }
        .btn-copy-prompt-item.copied {
            background: #28a745;
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="header-left">
            <h1>AI接入指南</h1>
        </div>
    </div>
    
    <div class="container">
        <div class="section">
            <h2>🔑 API密钥管理</h2>
            <p>每个用户都有独立的API密钥，文件会自动推送到您的用户目录。您可以创建多个API密钥用于不同的应用场景。</p>
            <div class="note" id="apiKeyNote" style="display: none;">
                <p><strong>提示：</strong>请先登录系统以管理您的API密钥。</p>
            </div>
            
            <div class="api-key-section">
                <div id="apiKeysList"></div>
                <button class="btn-add-key" id="addApiKeyBtn" onclick="showCreateApiKeyModal()" style="display: none;">➕ 添加API密钥</button>
            </div>
            
            <div id="newApiKeyDisplay" class="secret-key-display" style="display: none;">
                <strong>⚠️ 请立即复制并保存您的API-Key，它只会显示一次！</strong>
                <div class="secret-key-value" id="newSecretKey"></div>
            </div>
        </div>
        
        <div class="section">
            <h2>📖 概述</h2>
            <p>本文档提供了 MarkDown 文档管理平台的 API 接口说明，支持通过 API-Key 认证方式推送和获取 Markdown 文件。</p>
            <p>系统使用简单的API-Key认证方式（类似Git token），只需要一个API-Key即可完成所有操作。</p>
            <div class="note">
                <p><strong>重要提示：</strong>所有文件操作都在您的用户目录（<code>''' + username + '''</code>）中进行，每个用户都有独立的目录空间。</p>
            </div>
        </div>
        
        <div class="section">
            <h2>🔑 认证方式</h2>
            <p>所有API接口都使用API-Key认证，支持以下三种方式传递API-Key：</p>
            <ul>
                <li>请求头：<code>X-API-Key: your_api_key</code></li>
                <li>请求头：<code>Authorization: Bearer your_api_key</code></li>
                <li>URL参数：<code>?api_key=your_api_key</code> 或 <code>?token=your_api_key</code></li>
            </ul>
        </div>
        
        <div class="section">
            <h2>📤 1. 文件推送接口</h2>
            <p>推送Markdown文件到您的用户目录。</p>
            
            <div class="endpoint">
                <span class="endpoint-method method-post">POST</span>
                <span class="endpoint-url">''' + base_url + '''/api/push</span>
            </div>
            
            <p><strong>请求参数：</strong></p>
            <table class="param-table">
                <thead>
                    <tr>
                        <th>参数名</th>
                        <th>类型</th>
                        <th>必填</th>
                        <th>说明</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td class="param-name">filename</td>
                        <td>string</td>
                        <td>是</td>
                        <td>文件名（会自动添加.md后缀）</td>
                    </tr>
                    <tr>
                        <td class="param-name">content</td>
                        <td>string</td>
                        <td>是</td>
                        <td>文件内容（Markdown格式）</td>
                    </tr>
                </tbody>
            </table>
            
            <p><strong>请求示例：</strong></p>
            <div class="code-block" id="pushExampleCode">
<code>curl -X POST ''' + base_url + '''/api/push \\
  -H "Content-Type: application/json" \\
  -H "X-API-Key: YOUR_API_KEY" \\
  -d '{
    "filename": "test.md",
    "content": "# 测试文件\\n\\n这是测试内容"
  }'</code>
            </div>
            
            <p><strong>响应示例：</strong></p>
            <div class="code-block">
<code>{
  "success": true,
  "message": "File pushed successfully",
  "path": "test.md",
  "user": "''' + username + '''"
}</code>
            </div>
        </div>
        
        <div class="section">
            <h2>📂 2. 获取目录列表接口</h2>
            <p>获取指定目录下的文件和文件夹列表。</p>
            
            <div class="endpoint">
                <span class="endpoint-method method-get">GET</span>
                <span class="endpoint-url">''' + base_url + '''/api/list?path=</span>
            </div>
            
            <p><strong>请求参数：</strong></p>
            <table class="param-table">
                <thead>
                    <tr>
                        <th>参数名</th>
                        <th>类型</th>
                        <th>必填</th>
                        <th>说明</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td class="param-name">path</td>
                        <td>string</td>
                        <td>否</td>
                        <td>目录路径（相对于用户根目录），为空则返回根目录</td>
                    </tr>
                </tbody>
            </table>
            
            <p><strong>请求示例：</strong></p>
            <div class="code-block">
<code>curl -X GET "''' + base_url + '''/api/list?path=subfolder" \\
  -H "X-API-Key: YOUR_API_KEY"</code>
            </div>
            
            <p><strong>响应示例：</strong></p>
            <div class="code-block">
<code>{
  "success": true,
  "items": [
    {"name": "file1.md", "path": "file1.md", "type": "file", "size": 1024},
    {"name": "subfolder", "path": "subfolder", "type": "dir"}
  ],
  "current_path": "subfolder"
}</code>
            </div>
        </div>
        
        <div class="section">
            <h2>📄 3. 获取文件内容接口</h2>
            <p>获取指定Markdown文件的内容。</p>
            
            <div class="endpoint">
                <span class="endpoint-method method-get">GET</span>
                <span class="endpoint-url">''' + base_url + '''/api/file?path=</span>
            </div>
            
            <p><strong>请求参数：</strong></p>
            <table class="param-table">
                <thead>
                    <tr>
                        <th>参数名</th>
                        <th>类型</th>
                        <th>必填</th>
                        <th>说明</th>
                    </tr>
                </thead>
                <tbody>
                    <tr>
                        <td class="param-name">path</td>
                        <td>string</td>
                        <td>是</td>
                        <td>文件路径（相对于用户根目录）</td>
                    </tr>
                </tbody>
            </table>
            
            <p><strong>请求示例：</strong></p>
            <div class="code-block">
<code>curl -X GET "''' + base_url + '''/api/file?path=test.md" \\
  -H "X-API-Key: YOUR_API_KEY"</code>
            </div>
            
            <p><strong>响应示例：</strong></p>
            <div class="code-block">
<code>{
  "success": true,
  "content": "# 测试文件\\n\\n这是测试内容",
  "path": "test.md"
}</code>
            </div>
        </div>
        
        <div class="section">
            <h2>💻 Python示例代码</h2>
            
            <div class="code-block" id="pythonExampleCode">
<code>import requests

BASE_URL = "''' + base_url + '''"
API_KEY = "YOUR_API_KEY"

# 1. 推送文件
push_response = requests.post(
    f"{BASE_URL}/api/push",
    headers={"X-API-Key": API_KEY},
    json={"filename": "test.md", "content": "# 测试"}
)
print("推送结果:", push_response.json())

# 2. 获取目录列表
list_response = requests.get(
    f"{BASE_URL}/api/list",
    headers={"X-API-Key": API_KEY}
)
print("目录列表:", list_response.json())

# 3. 获取文件内容
file_response = requests.get(
    f"{BASE_URL}/api/file?path=test.md",
    headers={"X-API-Key": API_KEY}
)
print("文件内容:", file_response.json())</code>
            </div>
        </div>
        
        <div class="section">
            <h2>⚠️ 错误处理</h2>
            <p>所有API接口在发生错误时会返回相应的HTTP状态码和错误信息：</p>
            <ul>
                <li><strong>400 Bad Request</strong>: 请求参数错误</li>
                <li><strong>401 Unauthorized</strong>: API-Key无效</li>
                <li><strong>403 Forbidden</strong>: 无权限访问</li>
                <li><strong>404 Not Found</strong>: 文件或目录不存在</li>
                <li><strong>500 Internal Server Error</strong>: 服务器内部错误</li>
            </ul>
            
            <p><strong>错误响应示例：</strong></p>
            <div class="code-block">
<code>{
  "success": false,
  "message": "Invalid API-Key"
}</code>
            </div>
        </div>
    </div>
    
    <!-- 创建API密钥模态框 -->
    <div id="createApiKeyModal" class="modal" style="display: none;">
        <div class="modal-content" style="max-width: 500px;">
            <div class="modal-header">
                <h2>创建API密钥</h2>
                <button onclick="closeCreateApiKeyModal()" style="background: none; border: none; font-size: 24px; cursor: pointer;">&times;</button>
            </div>
            <div class="form-group">
                <label>密钥名称（可选）</label>
                <input type="text" id="apiKeyName" placeholder="例如：生产环境、测试环境" style="width: 100%; padding: 8px; border: 1px solid #e1e4e8; border-radius: 4px;">
            </div>
            <div class="modal-actions">
                <button class="btn btn-secondary" onclick="closeCreateApiKeyModal()">取消</button>
                <button class="btn btn-primary" onclick="createApiKey()">创建</button>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        const BASE_URL = ''' + json.dumps(base_url) + ''';
        const USERNAME = ''' + json.dumps(username) + ''';
        let currentApiKeys = [];
        let hasSession = false;
        
        // 复制提示词模板（已废弃，现在使用copyPromptItem）
        function copyPromptTemplate() {
            // 这个函数已不再使用，保留以避免错误
            console.warn('copyPromptTemplate已废弃，请使用copyPromptItem');
        }
        
        // 检查是否有Session
        async function checkSession() {
            try {
                const response = await fetch(`${API_BASE}/api-keys`, {
                    credentials: 'include'
                });
                if (response.ok) {
                    hasSession = true;
                    document.getElementById('apiKeyNote').style.display = 'none';
                    document.getElementById('addApiKeyBtn').style.display = 'block';
                    await loadApiKeys();
                } else {
                    hasSession = false;
                    document.getElementById('apiKeyNote').style.display = 'block';
                    document.getElementById('addApiKeyBtn').style.display = 'none';
                    document.getElementById('apiKeysList').innerHTML = '<p style="color: #586069; padding: 12px;">请先登录系统以管理您的API密钥</p>';
                }
            } catch (error) {
                hasSession = false;
                document.getElementById('apiKeyNote').style.display = 'block';
                document.getElementById('addApiKeyBtn').style.display = 'none';
                document.getElementById('apiKeysList').innerHTML = '<p style="color: #586069; padding: 12px;">请先登录系统以管理您的API密钥</p>';
            }
        }
        
        // 加载API密钥列表
        async function loadApiKeys() {
            if (!hasSession) return;
            try {
                const response = await fetch(`${API_BASE}/api-keys`, {
                    credentials: 'include'
                });
                const data = await response.json();
                if (data.success) {
                    currentApiKeys = data.api_keys || [];
                    displayApiKeys(currentApiKeys);
                    updateCodeExamples(currentApiKeys);
                }
            } catch (error) {
                console.error('加载API密钥失败:', error);
            }
        }
        
        // 显示API密钥列表
        function displayApiKeys(apiKeys) {
            const listDiv = document.getElementById('apiKeysList');
            listDiv.innerHTML = '';
            
            if (apiKeys.length === 0) {
                listDiv.innerHTML = '<p style="color: #586069; padding: 12px;">暂无API密钥，请点击下方按钮创建</p>';
                return;
            }
            
            const baseUrl = BASE_URL || window.location.origin;
            const username = USERNAME || 'your_username';
            
            apiKeys.forEach(key => {
                const item = document.createElement('div');
                item.className = 'api-key-item';
                const pushUrl = `${baseUrl}/api/push`;
                const promptId = `prompt-${key.id}`;
                const promptContent = generatePromptTemplate(baseUrl, username, key.access_key, pushUrl);
                
                item.innerHTML = `
                    <div class="api-key-info">
                        <div class="api-key-name">${key.name || '未命名密钥'}</div>
                        <div class="api-key-value" style="margin: 8px 0;">
                            <strong>Access Key:</strong> <code style="color: #0366d6;">${key.access_key}</code>
                            <button class="btn-copy" onclick="copyToClipboard('${key.access_key}', 'Access Key')" style="margin-left: 8px; padding: 2px 8px; font-size: 11px; background: #0366d6; color: #fff; border: none; border-radius: 3px; cursor: pointer;">复制</button>
                        </div>
                        <div class="api-key-value" style="margin: 8px 0; background: #f6f8fa; padding: 8px; border-radius: 4px;">
                            <strong>接入URL:</strong> <code style="color: #0366d6;">${pushUrl}</code>
                            <button class="btn-copy" onclick="copyToClipboard('${pushUrl}', '接入URL')" style="margin-left: 8px; padding: 2px 8px; font-size: 11px; background: #0366d6; color: #fff; border: none; border-radius: 3px; cursor: pointer;">复制</button>
                        </div>
                        <div style="font-size: 11px; color: #959da5; margin-top: 4px;">
                            创建时间: ${key.created_at ? new Date(key.created_at).toLocaleString('zh-CN') : ''} ${key.last_used_at ? '| 最后使用: ' + new Date(key.last_used_at).toLocaleString('zh-CN') : ''}
                        </div>
                        
                        <!-- 提示词部分 -->
                        <div style="margin-top: 16px; border-top: 1px solid #e1e4e8; padding-top: 12px;">
                            <div class="prompt-item-header" onclick="togglePrompt('${promptId}')" style="cursor: pointer; display: flex; justify-content: space-between; align-items: center; padding: 8px; background: #f6f8fa; border-radius: 4px;">
                                <div class="prompt-item-title" style="display: flex; align-items: center; gap: 8px;">
                                    <span>🤖</span>
                                    <span style="font-weight: 500;">AI助手提示词</span>
                                </div>
                                <button class="prompt-toggle" onclick="event.stopPropagation(); togglePrompt('${promptId}')" style="background: none; border: none; color: #0366d6; cursor: pointer; font-size: 12px;">
                                    <span id="${promptId}-toggle">展开</span>
                                </button>
                            </div>
                            <div class="prompt-item-content" id="${promptId}-content" style="display: none; margin-top: 8px;">
                                <div class="prompt-item-code" id="${promptId}-code" style="background: #f6f8fa; padding: 12px; border-radius: 4px; font-family: 'Monaco', 'Menlo', monospace; font-size: 12px; line-height: 1.5; color: #24292e; white-space: pre-wrap; word-wrap: break-word; max-height: 300px; overflow-y: auto; user-select: all; margin-bottom: 8px;">${escapeHtml(promptContent)}</div>
                                <div class="prompt-item-actions" style="display: flex; gap: 8px;">
                                    <button class="btn-copy-prompt-item" onclick="copyPromptItem('${promptId}')" style="background: #0366d6; color: #fff; border: none; padding: 6px 12px; border-radius: 4px; cursor: pointer; font-size: 12px;">📋 复制提示词</button>
                                </div>
                            </div>
                        </div>
                    </div>
                    <div class="api-key-actions">
                        <button class="btn-delete" onclick="deleteApiKey(${key.id})" title="删除">删除</button>
                    </div>
                `;
                listDiv.appendChild(item);
            });
        }
        
        // 生成提示词模板（精简版）
        function generatePromptTemplate(baseUrl, username, apiKey, pushUrl) {
            return `你是文件推送助手。当用户要求保存Markdown内容时，调用以下API：

POST ${pushUrl}
请求头：X-API-Key: ${apiKey}
请求体：{"filename": "文件名（不含.md）", "content": "Markdown内容", "directory": "可选目录名"}

说明：
- filename只需文件名，不需要路径和.md后缀
- directory可选，用于组织文件到不同文件夹（如"docs"、"notes"）
- 如果文件已存在，会自动重命名避免覆盖
- 出错时请告知用户具体错误信息`;
        }
        
        // 切换提示词展开/收起
        function togglePrompt(promptId) {
            const content = document.getElementById(promptId + '-content');
            const toggle = document.getElementById(promptId + '-toggle');
            
            if (content.style.display === 'none' || !content.style.display) {
                content.style.display = 'block';
                toggle.textContent = '收起';
            } else {
                content.style.display = 'none';
                toggle.textContent = '展开';
            }
        }
        
        // 复制单个提示词
        function copyPromptItem(promptId) {
            const codeElement = document.getElementById(promptId + '-code');
            const text = codeElement.textContent || codeElement.innerText;
            
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(() => {
                    const btn = event.target;
                    const originalText = btn.textContent;
                    btn.textContent = '✓ 已复制';
                    btn.classList.add('copied');
                    setTimeout(() => {
                        btn.textContent = originalText;
                        btn.classList.remove('copied');
                    }, 2000);
                }).catch(err => {
                    console.error('复制失败:', err);
                    alert('复制失败，请手动选择文本复制');
                });
            } else {
                const range = document.createRange();
                range.selectNodeContents(codeElement);
                const selection = window.getSelection();
                selection.removeAllRanges();
                selection.addRange(range);
                try {
                    document.execCommand('copy');
                    const btn = event.target;
                    const originalText = btn.textContent;
                    btn.textContent = '✓ 已复制';
                    btn.classList.add('copied');
                    setTimeout(() => {
                        btn.textContent = originalText;
                        btn.classList.remove('copied');
                    }, 2000);
                } catch (err) {
                    alert('复制失败，请手动选择文本复制');
                }
                selection.removeAllRanges();
            }
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        // 更新代码示例中的API密钥
        function updateCodeExamples(apiKeys) {
            if (apiKeys.length > 0) {
                const firstKey = apiKeys[0];
                const accessKey = firstKey.access_key;
                
                // 更新curl示例
                const curlExample = document.getElementById('pushExampleCode');
                if (curlExample) {
                    curlExample.querySelector('code').textContent = curlExample.querySelector('code').textContent
                        .replace(/YOUR_API_KEY/g, accessKey)
                        .replace(/your_api_key/g, accessKey)
                        .replace(/YOUR_ACCESS_KEY/g, accessKey)
                        .replace(/your_access_key/g, accessKey);
                }
                
                // 更新Python示例
                const pythonExample = document.getElementById('pythonExampleCode');
                if (pythonExample) {
                    pythonExample.querySelector('code').textContent = pythonExample.querySelector('code').textContent
                        .replace(/YOUR_API_KEY/g, accessKey)
                        .replace(/your_api_key/g, accessKey)
                        .replace(/YOUR_ACCESS_KEY/g, accessKey)
                        .replace(/your_access_key/g, accessKey);
                }
            }
        }
        
        // 复制API密钥
        function copyApiKey(accessKey) {
            navigator.clipboard.writeText(accessKey).then(() => {
                alert('Access Key已复制到剪贴板');
            }).catch(() => {
                // 降级方案
                const textarea = document.createElement('textarea');
                textarea.value = accessKey;
                document.body.appendChild(textarea);
                textarea.select();
                document.execCommand('copy');
                document.body.removeChild(textarea);
                alert('Access Key已复制到剪贴板');
            });
        }
        
        // 显示创建API密钥模态框
        function showCreateApiKeyModal() {
            document.getElementById('createApiKeyModal').style.display = 'flex';
            document.getElementById('apiKeyName').value = '';
        }
        
        // 关闭创建API密钥模态框
        function closeCreateApiKeyModal() {
            document.getElementById('createApiKeyModal').style.display = 'none';
        }
        
        // 复制到剪贴板
        function copyToClipboard(text, label) {
            navigator.clipboard.writeText(text).then(() => {
                alert(`${label}已复制到剪贴板`);
            }).catch(() => {
                // 降级方案
                const textarea = document.createElement('textarea');
                textarea.value = text;
                document.body.appendChild(textarea);
                textarea.select();
                document.execCommand('copy');
                document.body.removeChild(textarea);
                alert(`${label}已复制到剪贴板`);
            });
        }
        
        // 创建API密钥
        async function createApiKey() {
            const name = document.getElementById('apiKeyName').value.trim();
            
            try {
                const response = await fetch(`${API_BASE}/api-keys`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ name: name })
                });
                
                const data = await response.json();
                if (data.success) {
                    // 显示新创建的API-Key（只显示一次）
                    const apiKeyDiv = document.getElementById('newApiKeyDisplay');
                    const apiKeyValue = document.getElementById('newSecretKey');
                    const baseUrl = window.location.origin;
                    const pushUrl = `${baseUrl}/api/push`;
                    apiKeyValue.innerHTML = `
                        <div style="margin-bottom: 8px;"><strong>API-Key:</strong> ${data.api_key.access_key}</div>
                        <div style="margin-top: 12px; padding-top: 12px; border-top: 1px solid #ffc107;">
                            <strong>接入URL:</strong> <code style="color: #856404;">${pushUrl}</code>
                        </div>
                    `;
                    apiKeyDiv.style.display = 'block';
                    
                    // 滚动到显示区域
                    apiKeyDiv.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    
                    // 复制API-Key到剪贴板
                    copyToClipboard(data.api_key.access_key, 'API-Key');
                    
                    closeCreateApiKeyModal();
                    await loadApiKeys();
                } else {
                    alert('创建失败: ' + (data.message || ''));
                }
            } catch (error) {
                alert('创建失败: ' + error.message);
            }
        }
        
        // 删除API密钥
        async function deleteApiKey(keyId) {
            if (!confirm('确定要删除此API密钥吗？删除后无法恢复！')) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/delete-api-key`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ id: keyId })
                });
                
                const data = await response.json();
                if (data.success) {
                    await loadApiKeys();
                } else {
                    alert('删除失败: ' + (data.message || ''));
                }
            } catch (error) {
                alert('删除失败: ' + error.message);
            }
        }
        
        // 页面加载时检查Session并加载API密钥列表
        document.addEventListener('DOMContentLoaded', function() {
            checkSession();
        });
    </script>
    
    <style>
        .modal {
            display: none;
            position: fixed;
            z-index: 1000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background-color: rgba(0,0,0,0.5);
            align-items: center;
            justify-content: center;
        }
        .modal-content {
            background: #fff;
            border-radius: 8px;
            padding: 24px;
            max-width: 500px;
            width: 90%;
            box-shadow: 0 8px 24px rgba(0,0,0,0.2);
        }
        .modal-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            padding-bottom: 12px;
            border-bottom: 1px solid #e1e4e8;
        }
        .modal-header h2 {
            margin: 0;
            font-size: 20px;
        }
        .form-group {
            margin-bottom: 16px;
        }
        .form-group label {
            display: block;
            margin-bottom: 6px;
            font-weight: 500;
            color: #24292e;
        }
        .modal-actions {
            display: flex;
            gap: 8px;
            justify-content: flex-end;
            margin-top: 20px;
        }
        .btn {
            padding: 8px 16px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
        }
        .btn-primary {
            background: #0366d6;
            color: #fff;
        }
        .btn-primary:hover {
            background: #0256c2;
        }
        .btn-secondary {
            background: #f5f7fa;
            color: #24292e;
        }
        .btn-secondary:hover {
            background: #e8ecf0;
        }
    </style>
    <script>
        // 页面加载时初始化
        document.addEventListener('DOMContentLoaded', function() {
            checkSession();
        });
    </script>
</body>
</html>'''
    
    def get_trash_manager_html(self, session):
        """返回回收站管理页面 HTML"""
        username = session.get('username', '') if session else ''
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="Permissions-Policy" content="unload=*, geolocation=*, microphone=*, camera=*">
    <link rel="icon" href="/favicon.ico">
    <title>回收站管理 - MarkDown 文档管理平台</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
            background: #fafbfc;
            color: #24292e;
            line-height: 1.6;
        }
        .header {
            background: #fff;
            border-bottom: 1px solid #e1e4e8;
            padding: 16px 32px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }
        .header-left {
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .back-btn {
            background: none;
            border: none;
            color: #0366d6;
            cursor: pointer;
            padding: 8px;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 4px;
            font-size: 14px;
            transition: all 0.2s;
            text-decoration: none;
        }
        .back-btn:hover {
            background: #f5f7fa;
        }
        .header h1 {
            font-size: 20px;
            font-weight: 600;
            color: #24292e;
        }
        .container {
            max-width: 1000px;
            margin: 0 auto;
            padding: 32px;
        }
        .section {
            background: #fff;
            border: 1px solid #e1e4e8;
            border-radius: 8px;
            padding: 24px;
            margin-bottom: 24px;
        }
        .section h2 {
            font-size: 20px;
            font-weight: 600;
            margin-bottom: 16px;
            color: #24292e;
            padding-bottom: 12px;
            border-bottom: 2px solid #e1e4e8;
        }
        .status {
            padding: 12px 16px;
            margin: 16px 0;
            border-radius: 6px;
            display: none;
            border: 1px solid;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
            border-color: #c3e6cb;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
            border-color: #f5c6cb;
        }
        .trash-tree {
            margin-top: 16px;
        }
        .tree-item {
            padding: 12px;
            border-bottom: 1px solid #e1e4e8;
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .tree-item:hover {
            background: #f6f8fa;
        }
        .tree-item.folder {
            font-weight: 500;
        }
        .tree-icon {
            width: 16px;
            height: 16px;
            flex-shrink: 0;
        }
        .tree-content {
            flex: 1;
            display: flex;
            align-items: center;
            gap: 16px;
        }
        .tree-name {
            flex: 0 0 200px;
            font-weight: 500;
        }
        .tree-path {
            flex: 1;
            font-size: 12px;
            color: #586069;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
        }
        .tree-date {
            flex: 0 0 180px;
            font-size: 12px;
            color: #586069;
        }
        .tree-actions {
            display: flex;
            gap: 8px;
        }
        .btn {
            padding: 6px 12px;
            border: none;
            border-radius: 6px;
            cursor: pointer;
            font-size: 13px;
            font-weight: 500;
            transition: all 0.2s;
        }
        .btn-primary {
            background: #0366d6;
            color: white;
        }
        .btn-primary:hover {
            background: #0256c2;
        }
        .btn-danger {
            background: #dc3545;
            color: white;
        }
        .btn-danger:hover {
            background: #c82333;
        }
        .empty-state {
            text-align: center;
            padding: 60px 20px;
            color: #586069;
        }
        .empty-state svg {
            width: 64px;
            height: 64px;
            margin: 0 auto 16px;
            opacity: 0.5;
        }
    </style>
</head>
<body>
    <div class="header">
        <div class="header-left">
            <a href="/files-manager" class="back-btn">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
                    <path d="M10 12L6 8l4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
                </svg>
                返回文档管理
            </a>
            <h1>🗑️ 回收站管理</h1>
        </div>
    </div>
    <div class="container">
        <div class="section">
            <h2>已删除的文件和文件夹</h2>
            <div id="status" class="status"></div>
            <div id="trashTree" class="trash-tree">
                <div class="empty-state">
                    <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                        <path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6h14z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
                    </svg>
                    <p>回收站为空</p>
                </div>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        
        async function loadTrash() {
            try {
                const response = await fetch(`${API_BASE}/list-trash`, {
                    credentials: 'include'
                });
                const data = await response.json();
                if (data.success) {
                    displayTrashItems(data.items);
                } else {
                    showStatus('加载回收站失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('加载回收站失败: ' + error.message, 'error');
            }
        }
        
        function displayTrashItems(items) {
            const container = document.getElementById('trashTree');
            if (items.length === 0) {
                container.innerHTML = '<div class="empty-state"><svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M3 6h18M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6h14z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg><p>回收站为空</p></div>';
                return;
            }
            
            container.innerHTML = '';
            items.forEach(item => {
                const div = document.createElement('div');
                div.className = 'tree-item ' + (item.type === 'folder' ? 'folder' : '');
                
                const icon = item.type === 'folder' 
                    ? '<svg class="tree-icon" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M2 4h3l1 2h8v8H2V4z" stroke="currentColor" stroke-width="1.2" fill="none"/></svg>'
                    : '<svg class="tree-icon" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M4 2h8v12H4V2z" stroke="currentColor" stroke-width="1.2" fill="none"/><path d="M6 5h4M6 8h4M6 11h2" stroke="currentColor" stroke-width="1" stroke-linecap="round"/></svg>';
                
                const date = item.deleted_at ? new Date(item.deleted_at).toLocaleString('zh-CN') : '未知';
                
                div.innerHTML = `
                    ${icon}
                    <div class="tree-content">
                        <div class="tree-name">${escapeHtml(item.name)}</div>
                        <div class="tree-path">${escapeHtml(item.original_path)}</div>
                        <div class="tree-date">${date}</div>
                        <div class="tree-actions">
                            <button class="btn btn-primary" onclick="restoreItem('${escapeHtml(item.trash_path)}', '${escapeHtml(item.original_path)}')">恢复</button>
                            <button class="btn btn-danger" onclick="deletePermanently('${escapeHtml(item.trash_path)}')">永久删除</button>
                        </div>
                    </div>
                `;
                container.appendChild(div);
            });
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        async function restoreItem(trashPath, originalPath) {
            if (!confirm('确定要恢复 "' + originalPath + '" 吗？')) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/restore`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({
                        trash_path: trashPath,
                        original_path: originalPath
                    })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('恢复成功！', 'success');
                    await loadTrash();
                } else {
                    showStatus('恢复失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('恢复失败: ' + error.message, 'error');
            }
        }
        
        async function deletePermanently(trashPath) {
            if (!confirm('确定要永久删除此文件吗？此操作不可恢复！')) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/delete-permanently`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'include',
                    body: JSON.stringify({ trash_path: trashPath })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus('永久删除成功！', 'success');
                    await loadTrash();
                } else {
                    showStatus('删除失败: ' + (data.message || ''), 'error');
                }
            } catch (error) {
                showStatus('删除失败: ' + error.message, 'error');
            }
        }
        
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => { status.style.display = 'none'; }, 3000);
        }
        
        loadTrash();
    </script>
</body>
</html>'''
    
    def log_message(self, format, *args):
        """自定义日志格式"""
        print(f"[{self.address_string()}] {format % args}")


def make_handler(docs_dir):
    """创建带有配置的处理器类"""
    class Handler(UnifiedHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, docs_dir=docs_dir, **kwargs)
    return Handler


def run_server(port=8000, docs_dir=None):
    """启动文件管理服务器"""
    base_dir = os.path.dirname(__file__)
    if docs_dir is None:
        docs_dir = os.path.join(base_dir, 'docs')
    
    handler_class = make_handler(docs_dir)
    # 绑定地址说明：
    # - 本机直接运行时默认绑定 127.0.0.1（更安全）
    # - Docker/容器内运行需要绑定 0.0.0.0，否则端口映射到宿主机后无法访问
    # 可通过环境变量 BIND_HOST 强制指定绑定地址
    bind_host = os.environ.get('BIND_HOST')
    if not bind_host:
        in_docker = os.path.exists('/.dockerenv') or os.environ.get('IN_DOCKER') == '1'
        bind_host = '0.0.0.0' if in_docker else '127.0.0.1'

    server = HTTPServer((bind_host, port), handler_class)
    
    print("=" * 60)
    print("🚀 文件管理服务器已启动")
    print("=" * 60)
    print(f"🌐 监听地址: {bind_host}:{port}")
    # 展示一个更友好的本机访问地址（对 0.0.0.0 显示 127.0.0.1）
    display_host = '127.0.0.1' if bind_host in ('0.0.0.0', '::') else bind_host
    print(f"📁 文件管理: http://{display_host}:{port}/files-manager")
    print(f"👥 账号管理: http://{display_host}:{port}/user-management")
    print(f"📂 文件目录: {os.path.abspath(docs_dir)}")
    print("=" * 60)
    print("按 Ctrl+C 停止服务")
    print()
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n\n👋 服务器已停止")
        server.shutdown()


if __name__ == '__main__':
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    docs_dir = sys.argv[2] if len(sys.argv) > 2 else None
    run_server(port, docs_dir)

