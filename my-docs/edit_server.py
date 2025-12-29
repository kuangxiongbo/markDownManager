#!/usr/bin/env python3
"""
简单的在线编辑服务器
提供 REST API 来读取和保存 Markdown 文件
"""
import os
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import mimetypes

class EditHandler(BaseHTTPRequestHandler):
    """处理编辑请求的处理器"""
    
    def __init__(self, *args, docs_dir=None, **kwargs):
        self.docs_dir = docs_dir or os.path.join(os.path.dirname(__file__), 'docs')
        super().__init__(*args, **kwargs)
    
    def do_GET(self):
        """处理 GET 请求 - 读取文件"""
        parsed_path = urlparse(self.path)
        
        if parsed_path.path == '/api/file':
            # 读取文件内容
            query = parse_qs(parsed_path.query)
            file_path = query.get('path', [None])[0]
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            # 安全检查：确保文件在 docs 目录内
            full_path = os.path.join(self.docs_dir, file_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            try:
                with open(full_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(json.dumps({
                    'success': True,
                    'content': content
                }).encode('utf-8'))
            except FileNotFoundError:
                self.send_error(404, "File not found")
            except Exception as e:
                self.send_error(500, str(e))
        
        elif parsed_path.path == '/api/list':
            # 列出所有 Markdown 文件
            files = []
            for root, dirs, filenames in os.walk(self.docs_dir):
                for filename in filenames:
                    if filename.endswith('.md'):
                        rel_path = os.path.relpath(
                            os.path.join(root, filename),
                            self.docs_dir
                        )
                        files.append(rel_path.replace('\\', '/'))
            
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(json.dumps({
                'success': True,
                'files': files
            }).encode('utf-8'))
        
        elif parsed_path.path.startswith('/edit.html'):
            # 提供编辑页面
            edit_html = self.get_edit_html()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(edit_html.encode('utf-8'))
        
        else:
            self.send_error(404)
    
    def do_POST(self):
        """处理 POST 请求 - 保存文件"""
        if self.path == '/api/save':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            try:
                data = json.loads(post_data.decode('utf-8'))
                file_path = data.get('path')
                content = data.get('content', '')
                
                if not file_path:
                    self.send_error(400, "Missing path parameter")
                    return
                
                # 安全检查
                full_path = os.path.join(self.docs_dir, file_path)
                if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                    self.send_error(403, "Access denied")
                    return
                
                # 确保目录存在
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                
                # 保存文件
                with open(full_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Access-Control-Allow-Origin', '*')
                self.end_headers()
                self.wfile.write(json.dumps({
                    'success': True,
                    'message': 'File saved successfully'
                }).encode('utf-8'))
            except Exception as e:
                self.send_error(500, str(e))
        else:
            self.send_error(404)
    
    def do_OPTIONS(self):
        """处理 CORS 预检请求"""
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
    def get_edit_html(self):
        """返回编辑页面的 HTML"""
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>在线编辑文档</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f5f5;
            padding: 20px;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            overflow: hidden;
        }
        .header {
            background: #2c3e50;
            color: white;
            padding: 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .header h1 { font-size: 24px; }
        .file-selector {
            padding: 20px;
            border-bottom: 1px solid #eee;
        }
        .file-selector select {
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
        }
        .editor-container {
            display: flex;
            height: calc(100vh - 200px);
        }
        .editor {
            flex: 1;
            padding: 20px;
            border-right: 1px solid #eee;
        }
        .editor textarea {
            width: 100%;
            height: 100%;
            border: 1px solid #ddd;
            border-radius: 4px;
            padding: 15px;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
            resize: none;
        }
        .preview {
            flex: 1;
            padding: 20px;
            overflow-y: auto;
            background: #fafafa;
        }
        .preview-content {
            max-width: 800px;
            margin: 0 auto;
        }
        .actions {
            padding: 20px;
            border-top: 1px solid #eee;
            display: flex;
            gap: 10px;
            justify-content: flex-end;
        }
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
            transition: background 0.2s;
        }
        .btn-primary {
            background: #3498db;
            color: white;
        }
        .btn-primary:hover { background: #2980b9; }
        .btn-success {
            background: #27ae60;
            color: white;
        }
        .btn-success:hover { background: #229954; }
        .status {
            padding: 10px 20px;
            margin: 0 20px;
            border-radius: 4px;
            display: none;
        }
        .status.success {
            background: #d4edda;
            color: #155724;
            border: 1px solid #c3e6cb;
        }
        .status.error {
            background: #f8d7da;
            color: #721c24;
            border: 1px solid #f5c6cb;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📝 在线编辑文档</h1>
            <div id="status" class="status"></div>
        </div>
        <div class="file-selector">
            <select id="fileSelect">
                <option value="">选择文件...</option>
            </select>
        </div>
        <div class="editor-container">
            <div class="editor">
                <textarea id="editor" placeholder="选择文件开始编辑..."></textarea>
            </div>
            <div class="preview">
                <div class="preview-content" id="preview"></div>
            </div>
        </div>
        <div class="actions">
            <button class="btn btn-primary" onclick="loadFile()">重新加载</button>
            <button class="btn btn-success" onclick="saveFile()">保存文件</button>
        </div>
    </div>
    
    <script>
        const API_BASE = 'http://127.0.0.1:8001/api';
        let currentFile = '';
        
        // 加载文件列表
        async function loadFileList() {
            try {
                const response = await fetch(`${API_BASE}/list`);
                const data = await response.json();
                const select = document.getElementById('fileSelect');
                select.innerHTML = '<option value="">选择文件...</option>';
                data.files.forEach(file => {
                    const option = document.createElement('option');
                    option.value = file;
                    option.textContent = file;
                    select.appendChild(option);
                });
            } catch (error) {
                showStatus('加载文件列表失败: ' + error.message, 'error');
            }
        }
        
        // 加载文件内容
        async function loadFile() {
            const filePath = document.getElementById('fileSelect').value;
            if (!filePath) {
                showStatus('请先选择文件', 'error');
                return;
            }
            
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(filePath)}`);
                const data = await response.json();
                if (data.success) {
                    document.getElementById('editor').value = data.content;
                    currentFile = filePath;
                    updatePreview(data.content);
                    showStatus('文件加载成功', 'success');
                } else {
                    showStatus('加载文件失败', 'error');
                }
            } catch (error) {
                showStatus('加载文件失败: ' + error.message, 'error');
            }
        }
        
        // 保存文件
        async function saveFile() {
            if (!currentFile) {
                showStatus('请先选择文件', 'error');
                return;
            }
            
            const content = document.getElementById('editor').value;
            try {
                const response = await fetch(`${API_BASE}/save`, {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                    body: JSON.stringify({
                        path: currentFile,
                        content: content
                    })
                });
                const data = await response.json();
                if (data.success) {
                    showStatus('文件保存成功！页面将自动刷新...', 'success');
                    setTimeout(() => {
                        window.location.reload();
                    }, 1500);
                } else {
                    showStatus('保存失败', 'error');
                }
            } catch (error) {
                showStatus('保存失败: ' + error.message, 'error');
            }
        }
        
        // 更新预览
        function updatePreview(content) {
            // 简单的 Markdown 预览（可以集成 markdown-it 等库）
            const preview = document.getElementById('preview');
            preview.innerHTML = '<pre>' + escapeHtml(content) + '</pre>';
        }
        
        function escapeHtml(text) {
            const div = document.createElement('div');
            div.textContent = text;
            return div.innerHTML;
        }
        
        // 显示状态消息
        function showStatus(message, type) {
            const status = document.getElementById('status');
            status.textContent = message;
            status.className = 'status ' + type;
            status.style.display = 'block';
            setTimeout(() => {
                status.style.display = 'none';
            }, 3000);
        }
        
        // 监听文件选择变化
        document.getElementById('fileSelect').addEventListener('change', loadFile);
        
        // 监听编辑器内容变化
        document.getElementById('editor').addEventListener('input', function() {
            updatePreview(this.value);
        });
        
        // 页面加载时获取文件列表
        loadFileList();
    </script>
</body>
</html>'''


def make_handler(docs_dir):
    """创建带有 docs_dir 的处理器类"""
    class Handler(EditHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, docs_dir=docs_dir, **kwargs)
    return Handler


def run_server(port=8001, docs_dir=None):
    """启动编辑服务器"""
    if docs_dir is None:
        docs_dir = os.path.join(os.path.dirname(__file__), 'docs')
    
    handler_class = make_handler(docs_dir)
    server = HTTPServer(('127.0.0.1', port), handler_class)
    print(f"📝 在线编辑服务器已启动: http://127.0.0.1:{port}/edit.html")
    print(f"📁 文档目录: {os.path.abspath(docs_dir)}")
    server.serve_forever()


if __name__ == '__main__':
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8001
    docs_dir = sys.argv[2] if len(sys.argv) > 2 else None
    run_server(port, docs_dir)

