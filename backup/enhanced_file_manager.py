#!/usr/bin/env python3
"""
增强版文件管理系统
功能：
- 密码校验登录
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

class EnhancedFileManagerHandler(BaseHTTPRequestHandler):
    """增强版文件管理处理器"""
    
    # 类变量：所有实例共享会话数据
    sessions = {}
    password_hash = None
    docs_dir = None
    
    def __init__(self, *args, docs_dir=None, password=None, **kwargs):
        # 设置类变量（只在第一次初始化时设置）
        if EnhancedFileManagerHandler.password_hash is None:
            EnhancedFileManagerHandler.password_hash = self.hash_password(password or 'admin123')
        if EnhancedFileManagerHandler.docs_dir is None:
            if docs_dir:
                EnhancedFileManagerHandler.docs_dir = os.path.abspath(docs_dir)
            else:
                # 默认使用当前工作目录的 docs 子目录
                EnhancedFileManagerHandler.docs_dir = os.path.abspath(os.path.join(os.getcwd(), 'docs'))
        
        # 使用类变量
        self.docs_dir = EnhancedFileManagerHandler.docs_dir
        self.password_hash = EnhancedFileManagerHandler.password_hash
        super().__init__(*args, **kwargs)
    
    def hash_password(self, password):
        """密码哈希"""
        return hashlib.sha256(password.encode()).hexdigest()
    
    def check_auth(self):
        """检查用户是否已登录"""
        # 检查 Cookie 中的 session
        cookie_header = self.headers.get('Cookie', '')
        session_id = None
        for cookie in cookie_header.split(';'):
            if 'session=' in cookie:
                session_id = cookie.split('session=')[1].strip()
                break
        
        if session_id and session_id in EnhancedFileManagerHandler.sessions:
            session = EnhancedFileManagerHandler.sessions[session_id]
            # 检查会话是否过期（24小时）
            if datetime.now() < session['expires']:
                return True
        
        return False
    
    def set_session(self):
        """设置会话"""
        session_id = base64.b64encode(os.urandom(32)).decode()[:32]
        expires = datetime.now() + timedelta(hours=24)
        EnhancedFileManagerHandler.sessions[session_id] = {'expires': expires}
        return session_id
    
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
        if not self.check_auth():
            self.redirect_to_login()
            return
        
        # API 路由
        if path.startswith('/api/'):
            self.handle_api(path, parsed_path)
        # 文件管理页面
        elif path == '/files-manager' or path == '/files-manager.html' or path == '/':
            self.send_files_manager_page()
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
        if not self.check_auth():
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
            password = query.get('password', [None])[0]
        else:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            password = data.get('password')
        
        if password and self.hash_password(password) == self.password_hash:
            session_id = self.set_session()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Set-Cookie', f'session={session_id}; Path=/; Max-Age=86400')
            self.end_headers()
            self.wfile.write(json.dumps({'success': True, 'message': '登录成功'}).encode('utf-8'))
        else:
            self.send_response(401)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'success': False, 'message': '密码错误'}).encode('utf-8'))
    
    def handle_logout(self):
        """处理登出请求"""
        cookie_header = self.headers.get('Cookie', '')
        for cookie in cookie_header.split(';'):
            if 'session=' in cookie:
                session_id = cookie.split('session=')[1].strip()
                if session_id in EnhancedFileManagerHandler.sessions:
                    del EnhancedFileManagerHandler.sessions[session_id]
                break
        
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Set-Cookie', 'session=; Path=/; Max-Age=0')
        self.end_headers()
        self.wfile.write(json.dumps({'success': True}).encode('utf-8'))
    
    def handle_api(self, path, parsed_path):
        """处理 API 请求"""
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
            # 列出文件和文件夹（相对于 docs_dir，使用相对路径显示）
            items = []
            try:
                # 确保目录存在
                docs_dir_abs = os.path.abspath(self.docs_dir)
                self.log_message(f"API /list: self.docs_dir={self.docs_dir}, abs={docs_dir_abs}, exists={os.path.exists(docs_dir_abs)}")
                
                if not os.path.exists(docs_dir_abs):
                    os.makedirs(docs_dir_abs, exist_ok=True)
                    self.log_message(f"Created directory: {docs_dir_abs}")
                
                for root, dirs, filenames in os.walk(docs_dir_abs):
                    # 添加文件夹
                    for dirname in dirs:
                        full_path = os.path.join(root, dirname)
                        rel_path = os.path.relpath(full_path, docs_dir_abs)
                        # 跳过当前目录本身
                        if rel_path == '.':
                            continue
                        rel_path_normalized = rel_path.replace('\\', '/')
                        items.append({
                            'name': rel_path_normalized,
                            'type': 'folder',
                            'path': rel_path_normalized
                        })
                    # 添加文件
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
                
                self.log_message(f"Found {len(items)} items")
            except Exception as e:
                self.log_message(f"Error listing files: {str(e)}")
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
                            
                            # 搜索内容
                            if query in content.lower():
                                # 找到匹配的行
                                lines = content.split('\n')
                                matches = []
                                for i, line in enumerate(lines, 1):
                                    if query in line.lower():
                                        matches.append({
                                            'line': i,
                                            'content': line.strip()[:100]  # 限制长度
                                        })
                                
                                if matches:
                                    results.append({
                                        'file': rel_path,
                                        'matches': matches[:5]  # 每个文件最多5个匹配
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
            <p>请输入密码登录</p>
        </div>
        <form id="loginForm" onsubmit="login(event)">
            <div class="form-group">
                <label for="password">密码</label>
                <input type="password" id="password" name="password" required autofocus>
            </div>
            <button type="submit" class="btn-login">登录</button>
            <div id="errorMessage" class="error-message"></div>
        </form>
    </div>
    
    <script>
        async function login(event) {
            event.preventDefault();
            const password = document.getElementById('password').value;
            const errorDiv = document.getElementById('errorMessage');
            const loginBtn = event.target.querySelector('button[type="submit"]');
            
            // 显示加载状态
            loginBtn.disabled = true;
            loginBtn.textContent = '登录中...';
            errorDiv.classList.remove('show');
            
            try {
                const response = await fetch('/api/login', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    credentials: 'include',  // 重要：包含 Cookie
                    body: JSON.stringify({ password: password })
                });
                
                const data = await response.json();
                if (data.success) {
                    // 登录成功，跳转到文件管理页面
                    window.location.href = '/files-manager';
                } else {
                    errorDiv.textContent = data.message || '密码错误';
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
    
    def send_files_manager_page(self):
        """发送文件管理页面"""
        html = self.get_files_manager_html()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def get_files_manager_html(self):
        """返回文件管理页面 HTML"""
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>文件管理系统</title>
    <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f5f5;
        }
        .header {
            background: #2c3e50;
            color: white;
            padding: 15px 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            box-shadow: 0 2px 4px rgba(0,0,0,0.1);
        }
        .header h1 { font-size: 20px; }
        .header-actions {
            display: flex;
            gap: 10px;
            align-items: center;
        }
        .search-box {
            padding: 8px 12px;
            border: none;
            border-radius: 4px;
            font-size: 14px;
            width: 300px;
        }
        .btn {
            padding: 8px 16px;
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
        .container {
            max-width: 1600px;
            margin: 0 auto;
            background: white;
            min-height: calc(100vh - 60px);
            display: flex;
        }
        .sidebar {
            width: 350px;
            border-right: 1px solid #eee;
            padding: 20px;
            overflow-y: auto;
            background: #fafafa;
        }
        .main-content {
            flex: 1;
            padding: 20px;
            overflow-y: auto;
        }
        .upload-section, .folder-section {
            margin-bottom: 20px;
            padding: 20px;
            background: white;
            border-radius: 6px;
            box-shadow: 0 1px 3px rgba(0,0,0,0.1);
        }
        .upload-section h2, .folder-section h2 {
            margin-bottom: 15px;
            font-size: 16px;
            color: #333;
        }
        .file-input-group {
            display: flex;
            gap: 10px;
            margin-bottom: 10px;
        }
        .file-input-group input {
            flex: 1;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }
        textarea {
            width: 100%;
            min-height: 150px;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            margin-bottom: 10px;
            resize: vertical;
        }
        .file-tree {
            list-style: none;
            margin-top: 10px;
        }
        .file-tree-item {
            padding: 8px 12px;
            cursor: pointer;
            border-radius: 4px;
            display: flex;
            align-items: center;
            gap: 8px;
            transition: background 0.2s;
        }
        .file-tree-item:hover {
            background: #f0f0f0;
        }
        .file-tree-item.active {
            background: #e3f2fd;
            font-weight: 500;
        }
        .file-tree-item.folder {
            font-weight: 600;
        }
        .file-icon {
            width: 20px;
            text-align: center;
        }
        .preview-section {
            display: none;
        }
        .preview-section.active {
            display: block;
        }
        .preview-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 15px;
            padding-bottom: 10px;
            border-bottom: 2px solid #eee;
        }
        .view-toggle {
            display: flex;
            gap: 8px;
            margin-bottom: 10px;
        }
        .view-toggle-btn {
            padding: 6px 12px;
            border: 1px solid #ddd;
            background: white;
            border-radius: 4px;
            cursor: pointer;
            font-size: 13px;
        }
        .view-toggle-btn.active {
            background: #3498db;
            color: white;
            border-color: #3498db;
        }
        .preview-content {
            background: #fafafa;
            padding: 20px;
            border-radius: 6px;
            min-height: 400px;
        }
        .preview-content.rendered {
            background: white;
            font-size: 16px;
            line-height: 1.8;
        }
        .preview-content.rendered h1,
        .preview-content.rendered h2,
        .preview-content.rendered h3 {
            margin-top: 24px;
            margin-bottom: 16px;
            font-weight: 600;
        }
        .preview-content.rendered h1 {
            font-size: 2em;
            border-bottom: 1px solid #eaecef;
            padding-bottom: 8px;
        }
        .preview-content.rendered h2 {
            font-size: 1.5em;
            border-bottom: 1px solid #eaecef;
            padding-bottom: 8px;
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
            margin-bottom: 16px;
        }
        .preview-content.rendered pre code {
            background: none;
            padding: 0;
        }
        .preview-content.raw {
            white-space: pre-wrap;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            line-height: 1.6;
        }
        .search-results {
            margin-top: 20px;
            padding: 20px;
            background: white;
            border-radius: 6px;
            display: none;
        }
        .search-results.active {
            display: block;
        }
        .search-result-item {
            padding: 15px;
            border-bottom: 1px solid #eee;
            cursor: pointer;
        }
        .search-result-item:hover {
            background: #f8f9fa;
        }
        .search-result-item h3 {
            color: #3498db;
            margin-bottom: 8px;
        }
        .search-result-item .match-line {
            color: #666;
            font-size: 13px;
            margin-left: 20px;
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
        #editContent {
            width: 100%;
            min-height: 500px;
            padding: 15px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            resize: vertical;
        }
    </style>
</head>
<body>
    <div class="header">
        <h1>📁 文件管理系统</h1>
        <div class="header-actions">
            <input type="text" class="search-box" id="searchInput" placeholder="搜索文档内容..." onkeyup="handleSearchKeyup(event)">
            <button class="btn btn-secondary" onclick="logout()">退出登录</button>
        </div>
    </div>
    <div class="container">
        <div class="sidebar">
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
    
    <script>
        const API_BASE = '/api';
        let currentFile = '';
        let rawContent = '';
        let searchTimeout = null;
        
        // 检查登录状态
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
        
        async function loadFileTree() {
            try {
                const response = await fetch(`${API_BASE}/list`);
                const data = await response.json();
                if (data.success) {
                    const fileTree = document.getElementById('fileTree');
                    fileTree.innerHTML = '';
                    
                    // 按类型和名称排序
                    data.items.sort((a, b) => {
                        if (a.type !== b.type) {
                            return a.type === 'folder' ? -1 : 1;
                        }
                        return a.name.localeCompare(b.name);
                    });
                    
                    data.items.forEach(item => {
                        const li = document.createElement('li');
                        li.className = 'file-tree-item ' + item.type;
                        const icon = item.type === 'folder' ? '📁' : '📄';
                        li.innerHTML = `<span class="file-icon">${icon}</span><span>${item.name}</span>`;
                        li.onclick = () => {
                            if (item.type === 'folder') {
                                // 文件夹：显示文件夹内容
                                showFolderContents(item.path);
                            } else {
                                // 文件：预览文件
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
        
        async function showFolderContents(folderPath) {
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(folderPath)}`);
                const data = await response.json();
                if (data.success && data.is_dir) {
                    // 显示文件夹内容
                    const fileTree = document.getElementById('fileTree');
                    fileTree.innerHTML = '';
                    
                    // 添加返回按钮
                    const backLi = document.createElement('li');
                    backLi.className = 'file-tree-item';
                    backLi.innerHTML = '<span class="file-icon">⬆️</span><span>返回上级</span>';
                    backLi.onclick = () => loadFileTree();
                    fileTree.appendChild(backLi);
                    
                    // 添加文件夹
                    data.dirs.forEach(dir => {
                        const li = document.createElement('li');
                        li.className = 'file-tree-item folder';
                        li.innerHTML = `<span class="file-icon">📁</span><span>${dir}</span>`;
                        li.onclick = () => showFolderContents(dir);
                        fileTree.appendChild(li);
                    });
                    
                    // 添加文件
                    data.files.forEach(file => {
                        const li = document.createElement('li');
                        li.className = 'file-tree-item';
                        li.innerHTML = `<span class="file-icon">📄</span><span>${file}</span>`;
                        li.onclick = () => previewFile(file);
                        fileTree.appendChild(li);
                    });
                }
            } catch (error) {
                showStatus('加载文件夹失败: ' + error.message, 'error');
            }
        }
        
        async function previewFile(filePath) {
            currentFile = filePath;
            document.getElementById('searchResults').classList.remove('active');
            
            // 更新选中状态
            document.querySelectorAll('.file-tree-item').forEach(item => {
                item.classList.remove('active');
                if (item.textContent.includes(filePath)) {
                    item.classList.add('active');
                }
            });
            
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(filePath)}`);
                const data = await response.json();
                if (data.success && !data.is_dir) {
                    rawContent = data.content;
                    document.getElementById('previewTitle').textContent = '预览: ' + filePath;
                    updatePreviewContent('rendered');
                    document.getElementById('previewSection').classList.add('active');
                    document.getElementById('editSection').classList.remove('active');
                }
            } catch (error) {
                showStatus('加载文件失败: ' + error.message, 'error');
            }
        }
        
        function switchView(viewType) {
            const renderedBtn = document.getElementById('renderedViewBtn');
            const rawBtn = document.getElementById('rawViewBtn');
            
            if (viewType === 'rendered') {
                renderedBtn.classList.add('active');
                rawBtn.classList.remove('active');
                updatePreviewContent('rendered');
            } else {
                rawBtn.classList.add('active');
                renderedBtn.classList.remove('active');
                updatePreviewContent('raw');
            }
        }
        
        function updatePreviewContent(viewType) {
            const previewContent = document.getElementById('previewContent');
            previewContent.className = 'preview-content ' + viewType;
            
            if (viewType === 'rendered') {
                if (typeof marked !== 'undefined') {
                    previewContent.innerHTML = marked.parse(rawContent);
                } else {
                    previewContent.textContent = rawContent;
                }
            } else {
                previewContent.textContent = rawContent;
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
        
        function cancelEdit() {
            document.getElementById('previewSection').classList.add('active');
            document.getElementById('editSection').classList.remove('active');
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
            const content = document.getElementById('newFileContent').value;
            if (!fileName) {
                showStatus('请输入文件路径', 'error');
                return;
            }
            let filePath = fileName;
            if (!filePath.endsWith('.md')) {
                filePath += '.md';
            }
            try {
                const response = await fetch(`${API_BASE}/upload`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: filePath, content: content })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件上传成功！', 'success');
                    document.getElementById('newFileName').value = '';
                    document.getElementById('newFileContent').value = '';
                    await loadFileTree();
                    await previewFile(filePath);
                } else {
                    showStatus('上传失败', 'error');
                }
            } catch (error) {
                showStatus('上传失败: ' + error.message, 'error');
            }
        }
        
        async function createFolder() {
            const folderName = document.getElementById('newFolderName').value.trim();
            if (!folderName) {
                showStatus('请输入文件夹路径', 'error');
                return;
            }
            try {
                const response = await fetch(`${API_BASE}/create-folder`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: folderName })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件夹创建成功！', 'success');
                    document.getElementById('newFolderName').value = '';
                    await loadFileTree();
                } else {
                    showStatus('创建失败', 'error');
                }
            } catch (error) {
                showStatus('创建失败: ' + error.message, 'error');
            }
        }
        
        async function deleteCurrentFile() {
            if (!currentFile || !confirm('确定要删除 "' + currentFile + '" 吗？')) {
                return;
            }
            try {
                const response = await fetch(`${API_BASE}/delete`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ path: currentFile })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('删除成功！', 'success');
                    currentFile = '';
                    document.getElementById('previewSection').classList.remove('active');
                    await loadFileTree();
                } else {
                    showStatus('删除失败', 'error');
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
            
            try {
                const response = await fetch(`${API_BASE}/search`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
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
                contentDiv.innerHTML = '<p>未找到匹配的文档</p>';
            } else {
                contentDiv.innerHTML = '';
                results.forEach(result => {
                    const item = document.createElement('div');
                    item.className = 'search-result-item';
                    item.innerHTML = `<h3>${result.file}</h3>`;
                    result.matches.forEach(match => {
                        const matchDiv = document.createElement('div');
                        matchDiv.className = 'match-line';
                        matchDiv.textContent = `第 ${match.line} 行: ${match.content}`;
                        item.appendChild(matchDiv);
                    });
                    item.onclick = () => previewFile(result.file);
                    contentDiv.appendChild(item);
                });
            }
            
            resultsDiv.classList.add('active');
            document.getElementById('previewSection').classList.remove('active');
            document.getElementById('editSection').classList.remove('active');
        }
        
        function handleSearchKeyup(event) {
            if (event.key === 'Enter') {
                const query = event.target.value.trim();
                searchDocuments(query);
            } else {
                // 防抖：延迟搜索
                clearTimeout(searchTimeout);
                searchTimeout = setTimeout(() => {
                    const query = event.target.value.trim();
                    if (query.length >= 2) {
                        searchDocuments(query);
                    } else {
                        document.getElementById('searchResults').classList.remove('active');
                    }
                }, 500);
            }
        }
        
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => { status.style.display = 'none'; }, 3000);
        }
        
        // 页面加载时检查登录并加载文件列表
        if (checkAuth()) {
            loadFileTree();
        }
    </script>
</body>
</html>'''
    
    def log_message(self, format, *args):
        """自定义日志格式"""
        print(f"[{self.address_string()}] {format % args}")


def make_handler(docs_dir, password):
    """创建带有配置的处理器类"""
    # 确保 docs_dir 是绝对路径
    if docs_dir:
        docs_dir_abs = os.path.abspath(docs_dir)
    else:
        # 默认使用脚本所在目录的 docs 子目录
        script_dir = os.path.dirname(os.path.abspath(__file__))
        docs_dir_abs = os.path.abspath(os.path.join(script_dir, 'docs'))
    
    # 重置类变量，确保使用新的 docs_dir
    EnhancedFileManagerHandler.docs_dir = docs_dir_abs
    EnhancedFileManagerHandler.password_hash = None  # 让它在初始化时重新设置
    
    class Handler(EnhancedFileManagerHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, docs_dir=docs_dir_abs, password=password, **kwargs)
    return Handler


def run_server(port=8000, docs_dir=None, password=None):
    """启动增强版文件管理服务器"""
    if docs_dir is None:
        # 默认使用脚本所在目录的 docs 子目录
        base_dir = os.path.dirname(os.path.abspath(__file__))
        docs_dir = os.path.join(base_dir, 'docs')
    
    # 确保使用绝对路径
    docs_dir = os.path.abspath(docs_dir)
    
    handler_class = make_handler(docs_dir, password)
    server = HTTPServer(('127.0.0.1', port), handler_class)
    
    print("=" * 60)
    print("🚀 增强版文件管理系统已启动")
    print("=" * 60)
    print(f"🔐 登录页面: http://127.0.0.1:{port}/login")
    print(f"📁 文件管理: http://127.0.0.1:{port}/files-manager")
    print(f"📂 文档目录: {os.path.abspath(docs_dir)}")
    print(f"🔑 默认密码: {password or 'admin123'}")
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

