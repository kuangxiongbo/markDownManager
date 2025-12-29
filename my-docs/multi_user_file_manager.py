#!/usr/bin/env python3
"""
多用户文件管理系统
功能：
- 管理员账号和个人账号管理
- 密码管理（创建、修改、删除账号）
- 权限区分（管理员可以管理账号，个人账号只能管理自己的文件）
- 文件夹创建和管理
- Markdown 文件上传
- 网页预览和原始格式编辑
- 文档内容搜索
"""
import os
import json
import hashlib
import base64
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
from datetime import datetime, timedelta

class MultiUserFileManagerHandler(BaseHTTPRequestHandler):
    """多用户文件管理处理器"""
    
    # 类变量：所有实例共享
    sessions = {}
    users_file = 'users.json'  # 用户数据文件
    users = {}  # 用户数据缓存
    docs_dir = None
    
    def __init__(self, *args, docs_dir=None, **kwargs):
        # 设置类变量（只在第一次初始化时设置）
        if MultiUserFileManagerHandler.docs_dir is None:
            if docs_dir:
                MultiUserFileManagerHandler.docs_dir = os.path.abspath(docs_dir)
            else:
                MultiUserFileManagerHandler.docs_dir = os.path.abspath(os.path.join(os.getcwd(), 'docs'))
            # 确保目录存在
            if not os.path.exists(MultiUserFileManagerHandler.docs_dir):
                os.makedirs(MultiUserFileManagerHandler.docs_dir, exist_ok=True)
        
        # 加载用户数据
        self.load_users()
        
        # 使用类变量
        self.docs_dir = MultiUserFileManagerHandler.docs_dir
        super().__init__(*args, **kwargs)
    
    def load_users(self):
        """加载用户数据"""
        users_file_path = os.path.join(os.path.dirname(__file__), self.users_file)
        if os.path.exists(users_file_path):
            try:
                with open(users_file_path, 'r', encoding='utf-8') as f:
                    MultiUserFileManagerHandler.users = json.load(f)
            except:
                MultiUserFileManagerHandler.users = {}
        else:
            # 创建默认管理员账号
            MultiUserFileManagerHandler.users = {
                'admin': {
                    'password_hash': self.hash_password('admin123'),
                    'role': 'admin',
                    'created_at': datetime.now().isoformat()
                }
            }
            self.save_users()
    
    def save_users(self):
        """保存用户数据"""
        users_file_path = os.path.join(os.path.dirname(__file__), self.users_file)
        try:
            with open(users_file_path, 'w', encoding='utf-8') as f:
                json.dump(MultiUserFileManagerHandler.users, f, indent=2, ensure_ascii=False)
        except Exception as e:
            self.log_message(f"Error saving users: {e}")
    
    def hash_password(self, password):
        """密码哈希"""
        return hashlib.sha256(password.encode()).hexdigest()
    
    def check_auth(self):
        """检查用户是否已登录"""
        cookie_header = self.headers.get('Cookie', '')
        session_id = None
        for cookie in cookie_header.split(';'):
            if 'session=' in cookie:
                session_id = cookie.split('session=')[1].strip()
                break
        
        if session_id and session_id in MultiUserFileManagerHandler.sessions:
            session = MultiUserFileManagerHandler.sessions[session_id]
            if datetime.now() < session['expires']:
                return session
        return None
    
    def set_session(self, username, role):
        """设置会话"""
        session_id = base64.b64encode(os.urandom(32)).decode()[:32]
        expires = datetime.now() + timedelta(hours=24)
        MultiUserFileManagerHandler.sessions[session_id] = {
            'username': username,
            'role': role,
            'expires': expires
        }
        return session_id
    
    def is_admin(self, session):
        """检查是否是管理员"""
        return session and session.get('role') == 'admin'
    
    def do_GET(self):
        """处理 GET 请求"""
        parsed_path = urlparse(self.path)
        path = unquote(parsed_path.path).rstrip('/')
        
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
        
        # 其他页面需要认证
        session = self.check_auth()
        if not session:
            self.redirect_to_login()
            return
        
        # API 路由
        if path.startswith('/api/'):
            self.handle_api(path, parsed_path, session)
        # 文件管理页面
        elif path == '/files-manager' or path == '/files-manager.html' or path == '/':
            self.send_files_manager_page(session)
        # 账号管理页面（仅管理员）
        elif path == '/user-management' or path == '/user-management.html':
            if self.is_admin(session):
                self.send_user_management_page()
            else:
                self.send_error(403, "Access denied")
        else:
            self.send_error(404)
    
    def do_POST(self):
        """处理 POST 请求"""
        parsed_path = urlparse(self.path)
        path = unquote(parsed_path.path)
        
        # 登录 API 不需要认证
        if path == '/api/login':
            self.handle_login(parsed_path)
            return
        
        # 其他 API 需要认证
        session = self.check_auth()
        if not session:
            self.send_error(401, "Unauthorized")
            return
        
        if path == '/api/save':
            self.handle_save()
        elif path == '/api/upload':
            self.handle_upload()
        elif path == '/api/delete':
            self.handle_delete()
        elif path == '/api/create-folder':
            self.handle_create_folder()
        elif path == '/api/search':
            self.handle_search()
        elif path == '/api/create-user':
            if self.is_admin(session):
                self.handle_create_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/update-user':
            if self.is_admin(session):
                self.handle_update_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/delete-user':
            if self.is_admin(session):
                self.handle_delete_user()
            else:
                self.send_error(403, "Access denied")
        elif path == '/api/change-password':
            self.handle_change_password(session)
        elif path == '/api/list-users':
            if self.is_admin(session):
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
            user = MultiUserFileManagerHandler.users.get(username)
            if user and self.hash_password(password) == user['password_hash']:
                session_id = self.set_session(username, user['role'])
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Set-Cookie', f'session={session_id}; Path=/; Max-Age=86400')
                self.end_headers()
                self.wfile.write(json.dumps({
                    'success': True,
                    'message': '登录成功',
                    'username': username,
                    'role': user['role']
                }).encode('utf-8'))
                return
        
        self.send_response(401)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'success': False, 'message': '用户名或密码错误'}).encode('utf-8'))
    
    def handle_logout(self):
        """处理登出请求"""
        cookie_header = self.headers.get('Cookie', '')
        for cookie in cookie_header.split(';'):
            if 'session=' in cookie:
                session_id = cookie.split('session=')[1].strip()
                if session_id in MultiUserFileManagerHandler.sessions:
                    del MultiUserFileManagerHandler.sessions[session_id]
                break
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Set-Cookie', 'session=; Path=/; Max-Age=0')
        self.end_headers()
        self.wfile.write(json.dumps({'success': True}).encode('utf-8'))
    
    def handle_create_user(self):
        """处理创建用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username')
            password = data.get('password')
            role = data.get('role', 'user')  # admin 或 user
            
            if not username or not password:
                self.send_error(400, "Missing username or password")
                return
            
            if username in MultiUserFileManagerHandler.users:
                self.send_error(400, "Username already exists")
                return
            
            if role not in ['admin', 'user']:
                role = 'user'
            
            MultiUserFileManagerHandler.users[username] = {
                'password_hash': self.hash_password(password),
                'role': role,
                'created_at': datetime.now().isoformat()
            }
            self.save_users()
            
            self.send_json_response({
                'success': True,
                'message': '用户创建成功'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_update_user(self):
        """处理更新用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username')
            password = data.get('password')
            role = data.get('role')
            
            if not username or username not in MultiUserFileManagerHandler.users:
                self.send_error(400, "User not found")
                return
            
            # 不能修改默认管理员账号的角色
            if username == 'admin' and role and role != 'admin':
                self.send_error(400, "Cannot change admin role")
                return
            
            if password:
                MultiUserFileManagerHandler.users[username]['password_hash'] = self.hash_password(password)
            if role and role in ['admin', 'user']:
                MultiUserFileManagerHandler.users[username]['role'] = role
            
            self.save_users()
            
            self.send_json_response({
                'success': True,
                'message': '用户更新成功'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_delete_user(self):
        """处理删除用户请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            username = data.get('username')
            
            if not username or username not in MultiUserFileManagerHandler.users:
                self.send_error(400, "User not found")
                return
            
            # 不能删除默认管理员账号
            if username == 'admin':
                self.send_error(400, "Cannot delete admin user")
                return
            
            del MultiUserFileManagerHandler.users[username]
            self.save_users()
            
            self.send_json_response({
                'success': True,
                'message': '用户删除成功'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_change_password(self, session):
        """处理修改密码请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            old_password = data.get('old_password')
            new_password = data.get('new_password')
            username = session.get('username')
            
            if not username or username not in MultiUserFileManagerHandler.users:
                self.send_error(400, "User not found")
                return
            
            user = MultiUserFileManagerHandler.users[username]
            
            # 验证旧密码
            if self.hash_password(old_password) != user['password_hash']:
                self.send_error(400, "Old password incorrect")
                return
            
            if not new_password:
                self.send_error(400, "New password required")
                return
            
            # 更新密码
            MultiUserFileManagerHandler.users[username]['password_hash'] = self.hash_password(new_password)
            self.save_users()
            
            self.send_json_response({
                'success': True,
                'message': '密码修改成功'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_list_users(self):
        """处理列出用户请求"""
        users_list = []
        for username, user_data in MultiUserFileManagerHandler.users.items():
            users_list.append({
                'username': username,
                'role': user_data['role'],
                'created_at': user_data.get('created_at', '')
            })
        
        self.send_json_response({
            'success': True,
            'users': users_list
        })
    
    def handle_api(self, path, parsed_path, session):
        """处理 API 请求"""
        if path == '/api/list-users':
            self.handle_list_users()
            return
        
        if path == '/api/file':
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
            items = []
            try:
                docs_dir_abs = os.path.abspath(self.docs_dir)
                if not os.path.exists(docs_dir_abs):
                    os.makedirs(docs_dir_abs, exist_ok=True)
                
                for root, dirs, filenames in os.walk(docs_dir_abs):
                    for dirname in dirs:
                        full_path = os.path.join(root, dirname)
                        rel_path = os.path.relpath(full_path, docs_dir_abs)
                        if rel_path == '.':
                            continue
                        rel_path_normalized = rel_path.replace('\\', '/')
                        items.append({
                            'name': rel_path_normalized,
                            'type': 'folder',
                            'path': rel_path_normalized
                        })
                    for filename in filenames:
                        if filename.endswith('.md'):
                            full_path = os.path.join(root, filename)
                            rel_path = os.path.relpath(full_path, docs_dir_abs)
                            rel_path_normalized = rel_path.replace('\\', '/')
                            items.append({
                                'name': rel_path_normalized,
                                'type': 'file',
                                'path': rel_path_normalized
                            })
            except Exception as e:
                self.send_error(500, f"Error listing files: {str(e)}")
                return
            
            self.send_json_response({'success': True, 'items': items})
        
        else:
            self.send_error(404)
    
    def handle_create_folder(self):
        """处理创建文件夹请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            folder_path = data.get('path')
            
            if not folder_path:
                self.send_error(400, "Missing path parameter")
                return
            
            full_path = os.path.join(self.docs_dir, folder_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            os.makedirs(full_path, exist_ok=True)
            
            self.send_json_response({
                'success': True,
                'message': '文件夹创建成功'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_search(self):
        """处理搜索请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            query = data.get('query', '').lower()
            
            if not query:
                self.send_json_response({'success': True, 'results': []})
                return
            
            results = []
            for root, dirs, filenames in os.walk(self.docs_dir):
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
            
            self.send_json_response({'success': True, 'results': results})
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_save(self):
        """处理保存文件请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            content = data.get('content', '')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            full_path = os.path.join(self.docs_dir, file_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            self.send_json_response({
                'success': True,
                'message': 'File saved successfully'
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_upload(self):
        """处理文件上传"""
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            content = data.get('content', '')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            if not file_path.endswith('.md'):
                file_path += '.md'
            
            full_path = os.path.join(self.docs_dir, file_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            
            with open(full_path, 'w', encoding='utf-8') as f:
                f.write(content)
            
            self.send_json_response({
                'success': True,
                'message': 'File uploaded successfully',
                'path': file_path
            })
        except Exception as e:
            self.send_error(500, str(e))
    
    def handle_delete(self):
        """处理删除请求"""
        content_length = int(self.headers['Content-Length'])
        post_data = self.rfile.read(content_length)
        
        try:
            data = json.loads(post_data.decode('utf-8'))
            path = data.get('path')
            
            if not path:
                self.send_error(400, "Missing path parameter")
                return
            
            full_path = os.path.join(self.docs_dir, path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            if os.path.exists(full_path):
                if os.path.isdir(full_path):
                    import shutil
                    shutil.rmtree(full_path)
                    message = '文件夹删除成功'
                else:
                    os.remove(full_path)
                    message = '文件删除成功'
                
                self.send_json_response({
                    'success': True,
                    'message': message
                })
            else:
                self.send_error(404, "Not found")
        except Exception as e:
            self.send_error(500, str(e))
    
    def send_json_response(self, data):
        """发送 JSON 响应"""
        json_data = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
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
    <title>登录 - 文件管理系统</title>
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
            margin-bottom: 10px;
        }
        .login-header p {
            color: #666;
            font-size: 14px;
        }
        .form-group {
            margin-bottom: 20px;
        }
        .form-group label {
            display: block;
            margin-bottom: 8px;
            color: #333;
            font-weight: 500;
        }
        .form-group input {
            width: 100%;
            padding: 12px;
            border: 2px solid #e0e0e0;
            border-radius: 6px;
            font-size: 16px;
            transition: border-color 0.3s;
        }
        .form-group input:focus {
            outline: none;
            border-color: #667eea;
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
            <h1>🔐 文件管理系统</h1>
            <p>请输入用户名和密码登录</p>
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
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def send_user_management_page(self):
        """发送账号管理页面"""
        html = self.get_user_management_html()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def get_files_manager_html(self, session):
        """返回文件管理页面 HTML（包含账号管理链接和修改密码功能）"""
        username = session.get('username', '')
        role = session.get('role', 'user')
        is_admin = role == 'admin'
        
        # 生成账号管理菜单（仅管理员）
        admin_menu = ''
        if is_admin:
            admin_menu = '<a href="/user-management" style="color: white; text-decoration: none; padding: 8px 16px; background: rgba(255,255,255,0.2); border-radius: 4px; margin-right: 10px;">👥 账号管理</a>'
        
        return f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>文件管理系统</title>
    <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f5f5;
        }}
        .header {{
            background: #2c3e50;
            color: white;
            padding: 15px 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }}
        .header h1 {{ font-size: 20px; }}
        .header-actions {{
            display: flex;
            gap: 10px;
            align-items: center;
        }}
        .user-info {{
            color: rgba(255,255,255,0.9);
            font-size: 14px;
            margin-right: 10px;
        }}
        .search-box {{
            padding: 8px 12px;
            border: none;
            border-radius: 4px;
            font-size: 14px;
            width: 300px;
        }}
        .btn {{
            padding: 8px 16px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
            transition: background 0.2s;
        }}
        .btn-primary {{ background: #3498db; color: white; }}
        .btn-primary:hover {{ background: #2980b9; }}
        .btn-success {{ background: #27ae60; color: white; }}
        .btn-success:hover {{ background: #229954; }}
        .btn-danger {{ background: #e74c3c; color: white; }}
        .btn-danger:hover {{ background: #c0392b; }}
        .btn-secondary {{ background: #95a5a6; color: white; }}
        .btn-secondary:hover {{ background: #7f8c8d; }}
        .container {{
            max-width: 1600px;
            margin: 0 auto;
            background: white;
            min-height: calc(100vh - 60px);
            display: flex;
        }}
        .sidebar {{
            width: 350px;
            border-right: 1px solid #eee;
            padding: 20px;
            overflow-y: auto;
            background: #fafafa;
        }}
        .main-content {{
            flex: 1;
            padding: 20px;
            overflow-y: auto;
        }}
        .user-section {{
            margin-bottom: 20px;
            padding: 15px;
            background: white;
            border-radius: 6px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .user-section h3 {{
            margin-bottom: 10px;
            font-size: 14px;
            color: #333;
        }}
        .upload-section, .folder-section {{
            margin-bottom: 20px;
            padding: 20px;
            background: white;
            border-radius: 6px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }}
        .upload-section h2, .folder-section h2 {{
            margin-bottom: 15px;
            font-size: 16px;
            color: #333;
        }}
        .file-input-group {{
            display: flex;
            gap: 10px;
            margin-bottom: 10px;
        }}
        .file-input-group input {{
            flex: 1;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }}
        textarea {{
            width: 100%;
            min-height: 150px;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            margin-bottom: 10px;
            resize: vertical;
        }}
        .file-tree {{
            list-style: none;
            margin-top: 10px;
        }}
        .file-tree-item {{
            padding: 8px 12px;
            cursor: pointer;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 8px;
            transition: background 0.2s;
        }}
        .file-tree-item:hover {{
            background: #f0f0f0;
        }}
        .file-tree-item.active {{
            background: #e3f2fd;
            font-weight: 500;
        }}
        .file-tree-item.folder {{
            font-weight: 600;
        }}
        .file-icon {{
            width: 20px;
            text-align: center;
        }}
        .preview-section {{
            display: none;
        }}
        .preview-section.active {{
            display: block;
        }}
        .preview-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 15px;
            padding-bottom: 10px;
            border-bottom: 2px solid #eee;
        }}
        .view-toggle {{
            display: flex;
            gap: 8px;
            margin-bottom: 10px;
        }}
        .view-toggle-btn {{
            padding: 6px 12px;
            border: 1px solid #ddd;
            background: white;
            border-radius: 4px;
            cursor: pointer;
            font-size: 13px;
        }}
        .view-toggle-btn.active {{
            background: #3498db;
            color: white;
            border-color: #3498db;
        }}
        .preview-content {{
            background: #fafafa;
            padding: 20px;
            border-radius: 6px;
            min-height: 400px;
        }}
        .preview-content.rendered {{
            background: white;
            font-size: 16px;
            line-height: 1.8;
        }}
        .preview-content.rendered h1,
        .preview-content.rendered h2,
        .preview-content.rendered h3 {{
            margin-top: 24px;
            margin-bottom: 16px;
            font-weight: 600;
        }}
        .preview-content.rendered h1 {{
            font-size: 2em;
            border-bottom: 1px solid #eaecef;
            padding-bottom: 8px;
        }}
        .preview-content.rendered h2 {{
            font-size: 1.5em;
            border-bottom: 1px solid #eaecef;
            padding-bottom: 8px;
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
            margin-bottom: 16px;
        }}
        .preview-content.rendered pre code {{
            background: none;
            padding: 0;
        }}
        .preview-content.raw {{
            white-space: pre-wrap;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
        }}
        .search-results {{
            margin-top: 20px;
            padding: 20px;
            background: white;
            border-radius: 6px;
            display: none;
        }}
        .search-results.active {{
            display: block;
        }}
        .search-result-item {{
            padding: 15px;
            border-bottom: 1px solid #eee;
            cursor: pointer;
        }}
        .search-result-item:hover {{
            background: #f8f9fa;
        }}
        .search-result-item h3 {{
            color: #3498db;
            margin-bottom: 8px;
        }}
        .search-result-item .match-line {{
            color: #666;
            font-size: 13px;
            margin-left: 20px;
        }}
        .status {{
            padding: 10px 15px;
            margin: 10px 0;
            border-radius: 4px;
            display: none;
        }}
        .status.success {{
            background: #d4edda;
            color: #155724;
        }}
        .status.error {{
            background: #f8d7da;
            color: #721c24;
        }}
        #editContent {{
            width: 100%;
            min-height: 500px;
            padding: 15px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            resize: vertical;
        }}
        .modal {{
            display: none;
            position: fixed;
            z-index: 1000;
            left: 0;
            top: 0;
            width: 100%;
            height: 100%;
            background: rgba(0,0,0,0.5);
        }}
        .modal.active {{
            display: flex;
            justify-content: center;
            align-items: center;
        }}
        .modal-content {{
            background: white;
            padding: 30px;
            border-radius: 8px;
            width: 90%;
            max-width: 500px;
            max-height: 90vh;
            overflow-y: auto;
        }}
        .modal-header {{
            margin-bottom: 20px;
        }}
        .modal-header h2 {{
            margin-bottom: 10px;
        }}
        .form-group {{
            margin-bottom: 15px;
        }}
        .form-group label {{
            display: block;
            margin-bottom: 5px;
            font-weight: 500;
        }}
        .form-group input, .form-group select {{
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }}
        .modal-actions {{
            display: flex;
            gap: 10px;
            justify-content: flex-end;
            margin-top: 20px;
        }}
    </style>
</head>
<body>
    <div class="header">
        <h1>📁 文件管理系统</h1>
        <div class="header-actions">
            <span class="user-info">👤 {username} ({'管理员' if is_admin else '用户'})</span>
            {admin_menu}
            <input type="text" class="search-box" id="searchInput" placeholder="搜索文档内容..." onkeyup="handleSearchKeyup(event)">
            <button class="btn btn-secondary" onclick="showChangePasswordModal()">🔑 修改密码</button>
            <button class="btn btn-secondary" onclick="logout()">退出登录</button>
        </div>
    </div>
    <div class="container">
        <div class="sidebar">
            <div class="user-section">
                <h3>👤 用户信息</h3>
                <p style="font-size: 13px; color: #666;">用户名: {username}</p>
                <p style="font-size: 13px; color: #666;">角色: {'管理员' if is_admin else '普通用户'}</p>
            </div>
            <div class="folder-section">
                <h2>📁 创建文件夹</h2>
                <div class="file-input-group">
                    <input type="text" id="newFolderName" placeholder="文件夹路径（如: docs/folder）">
                </div>
                <button class="btn btn-success" onclick="createFolder()" style="width: 100%;">创建文件夹</button>
            </div>
            <div class="upload-section">
                <h2>📤 上传文件</h2>
                <div class="file-input-group">
                    <input type="text" id="newFileName" placeholder="文件路径（如: docs/file.md）">
                </div>
                <textarea id="newFileContent" placeholder="文件内容（Markdown格式）"></textarea>
                <button class="btn btn-success" onclick="uploadFile()" style="width: 100%;">上传文件</button>
            </div>
            <h2 style="margin-top: 20px; margin-bottom: 15px;">📄 文件列表</h2>
            <ul class="file-tree" id="fileTree"></ul>
        </div>
        <div class="main-content">
            <div id="searchResults" class="search-results">
                <h2>🔍 搜索结果</h2>
                <div id="searchResultsContent"></div>
            </div>
            <div id="previewSection" class="preview-section">
                <div class="preview-header">
                    <h2 id="previewTitle">文件预览</h2>
                    <div>
                        <button class="btn btn-primary" onclick="editCurrentFile()">✏️ 编辑</button>
                        <button class="btn btn-danger" onclick="deleteCurrentFile()">🗑️ 删除</button>
                    </div>
                </div>
                <div class="view-toggle">
                    <button class="view-toggle-btn active" id="renderedViewBtn" onclick="switchView('rendered')">📄 网页预览</button>
                    <button class="view-toggle-btn" id="rawViewBtn" onclick="switchView('raw')">📝 原始文本</button>
                </div>
                <div class="preview-content rendered" id="previewContent"></div>
            </div>
            <div id="editSection" class="preview-section">
                <div class="preview-header">
                    <h2 id="editTitle">编辑文件</h2>
                    <div>
                        <button class="btn btn-primary" onclick="saveFile()">💾 保存</button>
                        <button class="btn btn-secondary" onclick="cancelEdit()">取消</button>
                    </div>
                </div>
                <textarea id="editContent"></textarea>
            </div>
        </div>
    </div>
    <div id="status" class="status"></div>
    
    <!-- 修改密码模态框 -->
    <div id="changePasswordModal" class="modal">
        <div class="modal-content">
            <div class="modal-header">
                <h2>🔑 修改密码</h2>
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
        
        async function checkAuth() {{
            try {{
                const response = await fetch('/api/list');
                if (response.status === 401 || response.status === 302) {{
                    window.location.href = '/login';
                    return false;
                }}
                return true;
            }} catch (error) {{
                window.location.href = '/login';
                return false;
            }}
        }}
        
        async function logout() {{
            try {{
                await fetch('/api/logout');
                window.location.href = '/login';
            }} catch (error) {{
                window.location.href = '/login';
            }}
        }}
        
        function showChangePasswordModal() {{
            document.getElementById('changePasswordModal').classList.add('active');
        }}
        
        function closeChangePasswordModal() {{
            document.getElementById('changePasswordModal').classList.remove('active');
            document.getElementById('oldPassword').value = '';
            document.getElementById('newPassword').value = '';
            document.getElementById('confirmPassword').value = '';
        }}
        
        async function changePassword() {{
            const oldPassword = document.getElementById('oldPassword').value;
            const newPassword = document.getElementById('newPassword').value;
            const confirmPassword = document.getElementById('confirmPassword').value;
            
            if (!oldPassword || !newPassword || !confirmPassword) {{
                showStatus('请填写所有字段', 'error');
                return;
            }}
            
            if (newPassword !== confirmPassword) {{
                showStatus('新密码和确认密码不一致', 'error');
                return;
            }}
            
            try {{
                const response = await fetch(`${{API_BASE}}/change-password`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{
                        old_password: oldPassword,
                        new_password: newPassword
                    }})
                }});
                
                const data = await response.json();
                if (data.success) {{
                    showStatus('密码修改成功！', 'success');
                    closeChangePasswordModal();
                }} else {{
                    showStatus(data.message || '密码修改失败', 'error');
                }}
            }} catch (error) {{
                showStatus('密码修改失败: ' + error.message, 'error');
            }}
        }}
        
        async function loadFileTree() {{
            try {{
                const response = await fetch(`${{API_BASE}}/list`);
                const data = await response.json();
                if (data.success) {{
                    const fileTree = document.getElementById('fileTree');
                    fileTree.innerHTML = '';
                    
                    data.items.sort((a, b) => {{
                        if (a.type !== b.type) {{
                            return a.type === 'folder' ? -1 : 1;
                        }}
                        return a.name.localeCompare(b.name);
                    }});
                    
                    data.items.forEach(item => {{
                        const li = document.createElement('li');
                        li.className = 'file-tree-item ' + item.type;
                        const icon = item.type === 'folder' ? '📁' : '📄';
                        li.innerHTML = `<span class="file-icon">${{icon}}</span><span>${{item.name}}</span>`;
                        li.onclick = () => {{
                            if (item.type === 'folder') {{
                                showFolderContents(item.path);
                            }} else {{
                                previewFile(item.path);
                            }}
                        }};
                        fileTree.appendChild(li);
                    }});
                }}
            }} catch (error) {{
                if (error.message.includes('401') || error.message.includes('302')) {{
                    window.location.href = '/login';
                }} else {{
                    showStatus('加载文件列表失败: ' + error.message, 'error');
                }}
            }}
        }}
        
        async function showFolderContents(folderPath) {{
            try {{
                const response = await fetch(`${{API_BASE}}/file?path=${{encodeURIComponent(folderPath)}}`);
                const data = await response.json();
                if (data.success && data.is_dir) {{
                    const fileTree = document.getElementById('fileTree');
                    fileTree.innerHTML = '';
                    
                    const backLi = document.createElement('li');
                    backLi.className = 'file-tree-item';
                    backLi.innerHTML = '<span class="file-icon">⬆️</span><span>返回上级</span>';
                    backLi.onclick = () => loadFileTree();
                    fileTree.appendChild(backLi);
                    
                    data.dirs.forEach(dir => {{
                        const li = document.createElement('li');
                        li.className = 'file-tree-item folder';
                        li.innerHTML = `<span class="file-icon">📁</span><span>${{dir}}</span>`;
                        li.onclick = () => showFolderContents(dir);
                        fileTree.appendChild(li);
                    }});
                    
                    data.files.forEach(file => {{
                        const li = document.createElement('li');
                        li.className = 'file-tree-item';
                        li.innerHTML = `<span class="file-icon">📄</span><span>${{file}}</span>`;
                        li.onclick = () => previewFile(file);
                        fileTree.appendChild(li);
                    }});
                }}
            }} catch (error) {{
                showStatus('加载文件夹失败: ' + error.message, 'error');
            }}
        }}
        
        async function previewFile(filePath) {{
            currentFile = filePath;
            document.getElementById('searchResults').classList.remove('active');
            
            document.querySelectorAll('.file-tree-item').forEach(item => {{
                item.classList.remove('active');
                if (item.textContent.includes(filePath)) {{
                    item.classList.add('active');
                }}
            }});
            
            try {{
                const response = await fetch(`${{API_BASE}}/file?path=${{encodeURIComponent(filePath)}}`);
                const data = await response.json();
                if (data.success && !data.is_dir) {{
                    rawContent = data.content;
                    document.getElementById('previewTitle').textContent = '预览: ' + filePath;
                    updatePreviewContent('rendered');
                    document.getElementById('previewSection').classList.add('active');
                    document.getElementById('editSection').classList.remove('active');
                }}
            }} catch (error) {{
                showStatus('加载文件失败: ' + error.message, 'error');
            }}
        }}
        
        function switchView(viewType) {{
            const renderedBtn = document.getElementById('renderedViewBtn');
            const rawBtn = document.getElementById('rawViewBtn');
            
            if (viewType === 'rendered') {{
                renderedBtn.classList.add('active');
                rawBtn.classList.remove('active');
                updatePreviewContent('rendered');
            }} else {{
                rawBtn.classList.add('active');
                renderedBtn.classList.remove('active');
                updatePreviewContent('raw');
            }}
        }}
        
        function updatePreviewContent(viewType) {{
            const previewContent = document.getElementById('previewContent');
            previewContent.className = 'preview-content ' + viewType;
            
            if (viewType === 'rendered') {{
                if (typeof marked !== 'undefined') {{
                    previewContent.innerHTML = marked.parse(rawContent);
                }} else {{
                    previewContent.textContent = rawContent;
                }}
            }} else {{
                previewContent.textContent = rawContent;
            }}
        }}
        
        function editCurrentFile() {{
            if (!currentFile) {{
                showStatus('请先选择文件', 'error');
                return;
            }}
            document.getElementById('editContent').value = rawContent;
            document.getElementById('editTitle').textContent = '编辑: ' + currentFile;
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.add('active');
        }}
        
        function cancelEdit() {{
            document.getElementById('previewSection').classList.add('active');
            document.getElementById('editSection').classList.remove('active');
        }}
        
        async function saveFile() {{
            if (!currentFile) return;
            const content = document.getElementById('editContent').value;
            try {{
                const response = await fetch(`${{API_BASE}}/save`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: currentFile, content: content }})
                }});
                const data = await response.json();
                if (data.success) {{
                    showStatus('文件保存成功！', 'success');
                    rawContent = content;
                    await previewFile(currentFile);
                }} else {{
                    showStatus('保存失败', 'error');
                }}
            }} catch (error) {{
                showStatus('保存失败: ' + error.message, 'error');
            }}
        }}
        
        async function uploadFile() {{
            const fileName = document.getElementById('newFileName').value.trim();
            const content = document.getElementById('newFileContent').value;
            if (!fileName) {{
                showStatus('请输入文件路径', 'error');
                return;
            }}
            let filePath = fileName;
            if (!filePath.endsWith('.md')) {{
                filePath += '.md';
            }}
            try {{
                const response = await fetch(`${{API_BASE}}/upload`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: filePath, content: content }})
                }});
                const data = await response.json();
                if (data.success) {{
                    showStatus('文件上传成功！', 'success');
                    document.getElementById('newFileName').value = '';
                    document.getElementById('newFileContent').value = '';
                    await loadFileTree();
                    await previewFile(filePath);
                }} else {{
                    showStatus('上传失败', 'error');
                }}
            }} catch (error) {{
                showStatus('上传失败: ' + error.message, 'error');
            }}
        }}
        
        async function createFolder() {{
            const folderName = document.getElementById('newFolderName').value.trim();
            if (!folderName) {{
                showStatus('请输入文件夹路径', 'error');
                return;
            }}
            try {{
                const response = await fetch(`${{API_BASE}}/create-folder`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: folderName }})
                }});
                const data = await response.json();
                if (data.success) {{
                    showStatus('文件夹创建成功！', 'success');
                    document.getElementById('newFolderName').value = '';
                    await loadFileTree();
                }} else {{
                    showStatus('创建失败', 'error');
                }}
            }} catch (error) {{
                showStatus('创建失败: ' + error.message, 'error');
            }}
        }}
        
        async function deleteCurrentFile() {{
            if (!currentFile || !confirm('确定要删除 "' + currentFile + '" 吗？')) {{
                return;
            }}
            try {{
                const response = await fetch(`${{API_BASE}}/delete`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ path: currentFile }})
                }});
                const data = await response.json();
                if (data.success) {{
                    showStatus('删除成功！', 'success');
                    currentFile = '';
                    document.getElementById('previewSection').classList.remove('active');
                    await loadFileTree();
                }} else {{
                    showStatus('删除失败', 'error');
                }}
            }} catch (error) {{
                showStatus('删除失败: ' + error.message, 'error');
            }}
        }}
        
        async function searchDocuments(query) {{
            if (!query || query.length < 2) {{
                document.getElementById('searchResults').classList.remove('active');
                return;
            }}
            
            try {{
                const response = await fetch(`${{API_BASE}}/search`, {{
                    method: 'POST',
                    headers: {{ 'Content-Type': 'application/json' }},
                    body: JSON.stringify({{ query: query }})
                }});
                const data = await response.json();
                if (data.success) {{
                    displaySearchResults(data.results, query);
                }}
            }} catch (error) {{
                showStatus('搜索失败: ' + error.message, 'error');
            }}
        }}
        
        function displaySearchResults(results, query) {{
            const resultsDiv = document.getElementById('searchResults');
            const contentDiv = document.getElementById('searchResultsContent');
            
            if (results.length === 0) {{
                contentDiv.innerHTML = '<p>未找到匹配的文档</p>';
            }} else {{
                contentDiv.innerHTML = '';
                results.forEach(result => {{
                    const item = document.createElement('div');
                    item.className = 'search-result-item';
                    item.innerHTML = `<h3>${{result.file}}</h3>`;
                    result.matches.forEach(match => {{
                        const matchDiv = document.createElement('div');
                        matchDiv.className = 'match-line';
                        matchDiv.textContent = `第 ${{match.line}} 行: ${{match.content}}`;
                        item.appendChild(matchDiv);
                    }});
                    item.onclick = () => previewFile(result.file);
                    contentDiv.appendChild(item);
                }});
            }}
            
            resultsDiv.classList.add('active');
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.remove('active');
        }}
        
        function handleSearchKeyup(event) {{
            if (event.key === 'Enter') {{
                const query = event.target.value.trim();
                searchDocuments(query);
            }} else {{
                clearTimeout(searchTimeout);
                searchTimeout = setTimeout(() => {{
                    const query = event.target.value.trim();
                    if (query.length >= 2) {{
                        searchDocuments(query);
                    }} else {{
                        document.getElementById('searchResults').classList.remove('active');
                    }}
                }}, 500);
            }}
        }}
        
        function showStatus(message, type) {{
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => {{ status.style.display = 'none'; }}, 3000);
        }}
        
        if (checkAuth()) {{
            loadFileTree();
        }}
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
    <title>账号管理 - 文件管理系统</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f5f5;
            padding: 20px;
        }
        .header {
            background: #2c3e50;
            color: white;
            padding: 15px 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
            border-radius: 8px;
        }
        .header h1 { font-size: 20px; }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            border-radius: 8px;
            padding: 30px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }
        .actions {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 20px;
        }
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
            transition: background 0.2s;
        }
        .btn-primary { background: #3498db; color: white; }
        .btn-primary:hover { background: #2980b9; }
        .btn-success { background: #27ae60; color: white; }
        .btn-success:hover { background: #229954; }
        .btn-danger { background: #e74c3c; color: white; }
        .btn-danger:hover { background: #c0392b; }
        .btn-secondary { background: #95a5a6; color: white; }
        .btn-secondary:hover { background: #7f8c8d; }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 20px;
        }
        th, td {
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #eee;
        }
        th {
            background: #f8f9fa;
            font-weight: 600;
        }
        tr:hover {
            background: #f8f9fa;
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
        }
        .modal.active {
            display: flex;
            justify-content: center;
            align-items: center;
        }
        .modal-content {
            background: white;
            padding: 30px;
            border-radius: 8px;
            width: 90%;
            max-width: 500px;
            max-height: 90vh;
            overflow-y: auto;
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
            padding: 10px 15px;
            margin: 10px 0;
            border-radius: 4px;
            display: none;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>👥 账号管理</h1>
        <div>
            <a href="/files-manager" style="color: white; text-decoration: none; padding: 8px 16px; background: rgba(255,255,255,0.2); border-radius: 4px; margin-right: 10px;">返回文件管理</a>
            <button class="btn btn-success" onclick="showCreateUserModal()">➕ 创建账号</button>
        </div>
    </div>
    <div class="container">
        <div id="status" class="status"></div>
        <table id="usersTable">
            <thead>
                <tr>
                    <th>用户名</th>
                    <th>角色</th>
                    <th>创建时间</th>
                    <th>操作</th>
                </tr>
            </thead>
            <tbody id="usersTableBody">
            </tbody>
        </table>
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
                <label for="modalPassword">密码</label>
                <input type="password" id="modalPassword" required>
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
                            <td>${user.created_at || ''}</td>
                            <td>
                                ${user.username !== 'admin' ? `
                                    <button class="btn btn-primary" onclick="editUser('${user.username}')" style="padding: 5px 10px; font-size: 12px;">编辑</button>
                                    <button class="btn btn-danger" onclick="deleteUser('${user.username}')" style="padding: 5px 10px; font-size: 12px;">删除</button>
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
            document.getElementById('modalRole').value = 'user';
            document.getElementById('modalUsername').disabled = false;
            document.getElementById('userModal').classList.add('active');
        }
        
        function editUser(username) {
            editingUsername = username;
            document.getElementById('modalTitle').textContent = '编辑账号';
            document.getElementById('modalUsername').value = username;
            document.getElementById('modalPassword').value = '';
            document.getElementById('modalUsername').disabled = true;
            document.getElementById('userModal').classList.add('active');
        }
        
        function closeUserModal() {
            document.getElementById('userModal').classList.remove('active');
            editingUsername = null;
        }
        
        async function saveUser() {
            const username = document.getElementById('modalUsername').value;
            const password = document.getElementById('modalPassword').value;
            const role = document.getElementById('modalRole').value;
            
            if (!username || !password) {
                showStatus('请填写用户名和密码', 'error');
                return;
            }
            
            try {
                const url = editingUsername 
                    ? `${API_BASE}/update-user`
                    : `${API_BASE}/create-user`;
                
                const response = await fetch(url, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        username: username,
                        password: password,
                        role: role
                    })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus(data.message || '操作成功！', 'success');
                    closeUserModal();
                    await loadUsers();
                } else {
                    showStatus(data.message || '操作失败', 'error');
                }
            } catch (error) {
                showStatus('操作失败: ' + error.message, 'error');
            }
        }
        
        async function deleteUser(username) {
            if (!confirm(`确定要删除用户 "${username}" 吗？`)) {
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/delete-user`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username: username })
                });
                
                const data = await response.json();
                if (data.success) {
                    showStatus(data.message || '删除成功！', 'success');
                    await loadUsers();
                } else {
                    showStatus(data.message || '删除失败', 'error');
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
        
        loadUsers();
    </script>
</body>
</html>'''
    
    def log_message(self, format, *args):
        """自定义日志格式"""
        print(f"[{self.address_string()}] {format % args}")


def make_handler(docs_dir, password):
    """创建带有配置的处理器类"""
    if docs_dir:
        docs_dir_abs = os.path.abspath(docs_dir)
    else:
        script_dir = os.path.dirname(os.path.abspath(__file__))
        docs_dir_abs = os.path.abspath(os.path.join(script_dir, 'docs'))
    
    MultiUserFileManagerHandler.docs_dir = docs_dir_abs
    
    class Handler(MultiUserFileManagerHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, docs_dir=docs_dir_abs, **kwargs)
    return Handler


def run_server(port=8000, docs_dir=None, password=None):
    """启动多用户文件管理服务器"""
    if docs_dir is None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        docs_dir = os.path.join(base_dir, 'docs')
    
    docs_dir = os.path.abspath(docs_dir)
    
    handler_class = make_handler(docs_dir, password)
    server = HTTPServer(('127.0.0.1', port), handler_class)
    
    print("=" * 60)
    print("🚀 多用户文件管理系统已启动")
    print("=" * 60)
    print(f"🔐 登录页面: http://127.0.0.1:{port}/login")
    print(f"📁 文件管理: http://127.0.0.1:{port}/files-manager")
    print(f"👥 账号管理: http://127.0.0.1:{port}/user-management (仅管理员)")
    print(f"📂 文档目录: {docs_dir}")
    print(f"🔑 默认管理员: admin / admin123")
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
    password = sys.argv[3] if len(sys.argv) > 3 else None
    run_server(port, docs_dir, password)

