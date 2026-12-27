#!/usr/bin/env python3
"""
独立的文件管理服务器
不依赖 MkDocs，只提供文件管理功能
"""
import os
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote
import mimetypes

class FileManagerHandler(BaseHTTPRequestHandler):
    """文件管理处理器"""
    
    def __init__(self, *args, docs_dir=None, **kwargs):
        self.docs_dir = docs_dir or os.path.join(os.path.dirname(__file__), 'docs')
        super().__init__(*args, **kwargs)
    
    def do_GET(self):
        """处理 GET 请求"""
        parsed_path = urlparse(self.path)
        path = unquote(parsed_path.path).rstrip('/')
        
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
        
        if path == '/api/save':
            self.handle_save()
        elif path == '/api/upload':
            self.handle_upload()
        elif path == '/api/delete':
            self.handle_delete()
        else:
            self.send_error(404)
    
    def do_OPTIONS(self):
        """处理 CORS 预检请求"""
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()
    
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
                with open(full_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                self.send_json_response({'success': True, 'content': content})
            except FileNotFoundError:
                self.send_error(404, "File not found")
            except Exception as e:
                self.send_error(500, str(e))
        
        elif path == '/api/list':
            files = []
            for root, dirs, filenames in os.walk(self.docs_dir):
                for filename in filenames:
                    if filename.endswith('.md'):
                        rel_path = os.path.relpath(
                            os.path.join(root, filename),
                            self.docs_dir
                        )
                        files.append(rel_path.replace('\\', '/'))
            self.send_json_response({'success': True, 'files': files})
        else:
            self.send_error(404)
    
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
        """处理文件删除"""
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            
            data = json.loads(post_data.decode('utf-8'))
            file_path = data.get('path')
            
            if not file_path:
                self.send_error(400, "Missing path parameter")
                return
            
            full_path = os.path.join(self.docs_dir, file_path)
            if not os.path.abspath(full_path).startswith(os.path.abspath(self.docs_dir)):
                self.send_error(403, "Access denied")
                return
            
            if os.path.exists(full_path):
                os.remove(full_path)
                self.send_json_response({
                    'success': True,
                    'message': 'File deleted successfully'
                })
            else:
                self.send_error(404, "File not found")
        except Exception as e:
            self.send_error(500, str(e))
    
    def send_json_response(self, data):
        """发送 JSON 响应"""
        json_data = json.dumps(data).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Content-Length', str(len(json_data)))
        self.end_headers()
        self.wfile.write(json_data)
    
    def send_files_manager_page(self):
        """发送文件管理页面"""
        html = self.get_files_manager_html()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(html.encode('utf-8'))))
        self.end_headers()
        self.wfile.write(html.encode('utf-8'))
    
    def get_files_manager_html(self):
        """返回文件管理页面的 HTML（复用 unified_server.py 中的代码）"""
        # 读取 unified_server.py 中的 HTML 模板
        unified_server_path = os.path.join(os.path.dirname(__file__), 'unified_server.py')
        if os.path.exists(unified_server_path):
            with open(unified_server_path, 'r', encoding='utf-8') as f:
                content = f.read()
                # 提取 get_files_manager_html 方法中的 HTML
                start_marker = "def get_files_manager_html(self):"
                end_marker = "def log_message"
                start_idx = content.find(start_marker)
                end_idx = content.find(end_marker, start_idx)
                if start_idx != -1 and end_idx != -1:
                    html_section = content[start_idx:end_idx]
                    # 提取 return 语句后的 HTML
                    return_idx = html_section.find("return '''")
                    if return_idx != -1:
                        html_content = html_section[return_idx + 9:-3]  # 去掉 return ''' 和最后的 '''
                        return html_content
        
        # 如果无法读取，返回基本版本
        return self.get_basic_files_manager_html()
    
    def get_basic_files_manager_html(self):
        """基础文件管理页面 HTML"""
        return '''<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>文件管理</title>
    <script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #f5f5f5;
            padding: 20px;
        }
        .container {
            max-width: 1400px;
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
        .content {
            display: flex;
            height: calc(100vh - 120px);
        }
        .sidebar {
            width: 300px;
            border-right: 1px solid #eee;
            padding: 20px;
            overflow-y: auto;
        }
        .main-content {
            flex: 1;
            padding: 20px;
            overflow-y: auto;
        }
        .upload-section {
            margin-bottom: 20px;
            padding: 20px;
            background: #f8f9fa;
            border-radius: 6px;
        }
        .upload-section h2 {
            margin-bottom: 15px;
            font-size: 18px;
        }
        input[type="text"] {
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 4px;
            font-size: 14px;
            margin-bottom: 10px;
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
        }
        .btn {
            padding: 10px 20px;
            border: none;
            border-radius: 4px;
            cursor: pointer;
            font-size: 14px;
        }
        .btn-success {
            background: #27ae60;
            color: white;
        }
        .btn-success:hover { background: #229954; }
        .btn-primary {
            background: #3498db;
            color: white;
        }
        .btn-primary:hover { background: #2980b9; }
        .btn-danger {
            background: #e74c3c;
            color: white;
        }
        .btn-danger:hover { background: #c0392b; }
        .file-list {
            list-style: none;
        }
        .file-item {
            padding: 12px;
            border-bottom: 1px solid #eee;
            cursor: pointer;
            transition: background 0.2s;
        }
        .file-item:hover {
            background: #f8f9fa;
        }
        .file-item.active {
            background: #e3f2fd;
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
        .preview-content.raw {
            white-space: pre-wrap;
            font-family: 'Monaco', 'Menlo', 'Courier New', monospace;
            font-size: 14px;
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
    <div class="container">
        <div class="header">
            <h1>📁 文件管理</h1>
            <span id="status" class="status"></span>
        </div>
        <div class="content">
            <div class="sidebar">
                <div class="upload-section">
                    <h2>📤 上传文件</h2>
                    <input type="text" id="newFileName" placeholder="文件名（如: new-file.md）">
                    <textarea id="newFileContent" placeholder="文件内容（Markdown格式）"></textarea>
                    <button class="btn btn-success" onclick="uploadFile()">上传文件</button>
                </div>
                <h2 style="margin-top: 20px; margin-bottom: 15px;">📄 文件列表</h2>
                <ul class="file-list" id="fileList"></ul>
            </div>
            <div class="main-content">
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
                            <button class="btn btn-success" onclick="cancelEdit()">取消</button>
                        </div>
                    </div>
                    <textarea id="editContent" style="min-height: 400px;"></textarea>
                </div>
            </div>
        </div>
    </div>
    
    <script>
        const API_BASE = '/api';
        let currentFile = '';
        let rawContent = '';
        
        async function loadFileList() {
            try {
                const response = await fetch(`${API_BASE}/list`);
                const data = await response.json();
                if (data.success) {
                    const fileList = document.getElementById('fileList');
                    fileList.innerHTML = '';
                    data.files.forEach(file => {
                        const li = document.createElement('li');
                        li.className = 'file-item';
                        li.textContent = file;
                        li.onclick = () => previewFile(file);
                        fileList.appendChild(li);
                    });
                }
            } catch (error) {
                showStatus('加载文件列表失败: ' + error.message, 'error');
            }
        }
        
        async function previewFile(filePath) {
            currentFile = filePath;
            document.querySelectorAll('.file-item').forEach(item => {
                item.classList.remove('active');
                if (item.textContent === filePath) {
                    item.classList.add('active');
                }
            });
            
            try {
                const response = await fetch(`${API_BASE}/file?path=${encodeURIComponent(filePath)}`);
                const data = await response.json();
                if (data.success) {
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
                }
            } catch (error) {
                showStatus('保存失败: ' + error.message, 'error');
            }
        }
        
        async function uploadFile() {
            const fileName = document.getElementById('newFileName').value.trim();
            const content = document.getElementById('newFileContent').value;
            if (!fileName) {
                showStatus('请输入文件名', 'error');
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
                    await loadFileList();
                    await previewFile(filePath);
                }
            } catch (error) {
                showStatus('上传失败: ' + error.message, 'error');
            }
        }
        
        async function deleteCurrentFile() {
            if (!currentFile || !confirm('确定要删除文件 "' + currentFile + '" 吗？')) {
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
                    showStatus('文件删除成功！', 'success');
                    currentFile = '';
                    document.getElementById('previewSection').classList.remove('active');
                    await loadFileList();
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
        
        loadFileList();
    </script>
</body>
</html>'''
    
    def log_message(self, format, *args):
        """自定义日志格式"""
        print(f"[{self.address_string()}] {format % args}")


def make_handler(docs_dir):
    """创建带有配置的处理器类"""
    class Handler(FileManagerHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, docs_dir=docs_dir, **kwargs)
    return Handler


def run_server(port=8000, docs_dir=None):
    """启动文件管理服务器"""
    base_dir = os.path.dirname(__file__)
    if docs_dir is None:
        docs_dir = os.path.join(base_dir, 'docs')
    
    handler_class = make_handler(docs_dir)
    server = HTTPServer(('127.0.0.1', port), handler_class)
    
    print("=" * 60)
    print("🚀 文件管理服务器已启动")
    print("=" * 60)
    print(f"📁 文件管理: http://127.0.0.1:{port}/files-manager")
    print(f"📂 文档目录: {os.path.abspath(docs_dir)}")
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

