import html
import inspect
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict
from urllib.parse import urlparse

from apis.xhs_pc_apis import XHS_Apis
from xhs_utils.common_util import load_env

xhs_api = XHS_Apis()
DEFAULT_COOKIES = load_env() or ""

SKIP_METHODS = {"__init__"}
METHODS = {
    name: method
    for name, method in inspect.getmembers(XHS_Apis, predicate=inspect.isfunction)
    if not name.startswith("_") and name not in SKIP_METHODS
}


def parse_input_value(raw_value: str, annotation: Any):
    if raw_value is None:
        return None
    text = str(raw_value).strip()
    if text == "":
        return None

    try:
        if annotation in (int, float, bool):
            if annotation is bool:
                return text.lower() in {"true", "1", "yes", "y", "on"}
            return annotation(text)
        if annotation in (dict, list):
            return json.loads(text)
        if text.startswith(("{", "[", '"')):
            return json.loads(text)
    except Exception:
        pass
    return text


def build_methods_meta():
    method_meta = []
    for name, method in METHODS.items():
        sig = inspect.signature(method)
        params = []
        for param in sig.parameters.values():
            if param.name == "self":
                continue
            default = "" if param.default is inspect._empty else repr(param.default)
            annotation = "" if param.annotation is inspect._empty else getattr(param.annotation, "__name__", str(param.annotation))
            params.append({
                "name": param.name,
                "default": default,
                "annotation": annotation,
                "required": param.default is inspect._empty,
            })
        method_meta.append({"name": name, "doc": inspect.getdoc(method) or "", "params": params})
    return method_meta


def merge_common_params(raw_params: Dict[str, str], common_params: Dict[str, str]) -> Dict[str, str]:
    merged_params = dict(raw_params)
    for key, value in (common_params or {}).items():
        if key not in merged_params or str(merged_params[key]).strip() == "":
            merged_params[key] = value
    return merged_params


class RequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, payload: Dict[str, Any], status=200):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str):
        body = html_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if urlparse(self.path).path != "/":
            self.send_error(404, "Not Found")
            return
        html_text = TEMPLATE.replace("__METHODS_JSON__", json.dumps(build_methods_meta(), ensure_ascii=False))
        html_text = html_text.replace("__DEFAULT_COOKIES__", html.escape(DEFAULT_COOKIES))
        self._send_html(html_text)

    def do_POST(self):
        if urlparse(self.path).path != "/run":
            self.send_error(404, "Not Found")
            return

        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self._send_json({"success": False, "error": "请求体必须为 JSON"}, status=400)
            return

        method_name = payload.get("method")
        input_params: Dict[str, str] = payload.get("params", {})
        common_params: Dict[str, str] = payload.get("common_params", {})

        if method_name not in METHODS:
            self._send_json({"success": False, "error": f"未知接口: {method_name}"}, status=400)
            return

        input_params = merge_common_params(input_params, common_params)
        method = getattr(xhs_api, method_name)
        sig = inspect.signature(method)
        kwargs = {}
        missing_required = []
        for param in sig.parameters.values():
            if param.name == "self":
                continue
            raw_value = input_params.get(param.name, "")
            parsed_value = parse_input_value(raw_value, param.annotation)
            if parsed_value is None:
                if param.default is inspect._empty:
                    missing_required.append(param.name)
                    continue
                kwargs[param.name] = param.default
            else:
                kwargs[param.name] = parsed_value

        if missing_required:
            self._send_json({"success": False, "error": f"缺少必填参数: {', '.join(missing_required)}"}, status=400)
            return

        try:
            result = method(**kwargs)
            serializable_result = json.loads(json.dumps(result, ensure_ascii=False, default=str))
            self._send_json({"success": True, "result": serializable_result, "called_with": kwargs})
        except Exception as exc:
            self._send_json({"success": False, "error": str(exc), "called_with": kwargs}, status=500)


TEMPLATE = """
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Spider_XHS PC接口调试面板</title>
  <style>
    body { font-family: Arial, sans-serif; margin: 0; background: #f5f7fb; }
    .container { max-width: 1180px; margin: 24px auto; padding: 16px; }
    .card { background: white; border-radius: 10px; box-shadow: 0 2px 10px rgba(0,0,0,.06); padding: 16px; margin-bottom: 16px; }
    label { display: block; font-weight: 600; margin: 8px 0 4px; }
    input, select, button, textarea { width: 100%; padding: 8px; border: 1px solid #d5d9e2; border-radius: 6px; box-sizing: border-box; }
    textarea { font-family: monospace; }
    button { cursor: pointer; background: #1677ff; color: white; border: none; margin-top: 12px; }
    .param-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 8px; }
    .muted { color: #6b7280; font-size: 12px; }
    .chip { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; margin-right:6px; }
    .chip-required { background:#fee2e2; color:#991b1b; }
    .chip-optional { background:#e5e7eb; color:#374151; }
    .section-title { margin: 8px 0; font-size: 14px; color:#111827; }
    .split { display:flex; gap: 8px; align-items:center; margin: 8px 0 12px; }
    pre { background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; overflow: auto; }
  </style>
</head>
<body>
<div class="container">
  <div class="card">
    <h2>Spider_XHS - PC端接口简易UI</h2>
    <p>根据接口参数自动渲染必填/可选输入项，先填通用信息，再执行任意 <code>XHS_Apis</code> 方法。</p>
  </div>

  <div class="card">
    <h3>通用必要信息</h3>
    <label>cookies_str（大多数接口必填）</label>
    <textarea id="common_cookies_str" rows="4" placeholder="请粘贴登录态 cookies"></textarea>
    <label style="margin-top:10px">proxies（可选，JSON）</label>
    <input id="common_proxies" placeholder='例如: {"http":"http://127.0.0.1:7890","https":"http://127.0.0.1:7890"}' />
  </div>

  <div class="card">
    <label>接口方法</label>
    <select id="methodSelect"></select>
    <div id="doc" class="muted" style="margin-top: 6px;"></div>
    <div class="split">
      <input type="checkbox" id="onlyRequired" checked style="width:auto" />
      <label for="onlyRequired" style="margin:0;font-weight:500">仅显示必填参数（取消可显示全部）</label>
    </div>
    <div id="paramsContainer" style="margin-top:12px"></div>
    <button onclick="runMethod()">执行接口</button>
  </div>

  <div class="card">
    <h3>执行结果</h3>
    <pre id="result">尚未执行</pre>
  </div>
</div>

<script>
  const methods = __METHODS_JSON__;
  const methodSelect = document.getElementById('methodSelect');
  const docEl = document.getElementById('doc');
  const paramsContainer = document.getElementById('paramsContainer');
  const resultEl = document.getElementById('result');
  const cookiesEl = document.getElementById('common_cookies_str');
  const proxiesEl = document.getElementById('common_proxies');
  const onlyRequiredEl = document.getElementById('onlyRequired');

  cookiesEl.value = `__DEFAULT_COOKIES__`;

  const ENUM_OPTIONS = {
    sort_type_choice: [[0,'综合排序'], [1,'最新'], [2,'最多点赞'], [3,'最多评论'], [4,'最多收藏']],
    note_type: [[0,'不限'], [1,'视频笔记'], [2,'普通笔记']],
    note_time: [[0,'不限'], [1,'一天内'], [2,'一周内'], [3,'半年内']],
    note_range: [[0,'不限'], [1,'已看过'], [2,'未看过'], [3,'已关注']],
    pos_distance: [[0,'不限'], [1,'同城'], [2,'附近']],
    refresh_type: [[1,'首次'], [3,'翻页']]
  };

  const PARAM_HINTS = {
    cookies_str: '登录态 cookie 字符串（建议先在上方通用区域填写）',
    proxies: '代理 JSON，例如 {"http":"http://127.0.0.1:7890","https":"http://127.0.0.1:7890"}',
    geo: 'JSON，经纬度对象，例如 {"latitude":39.9,"longitude":116.4}',
    url: '笔记完整链接',
    user_url: '用户主页链接（建议包含 xsec_token）',
    note_url: '笔记链接（建议包含 xsec_token）',
    query: '搜索关键词',
    require_num: '需要抓取的数量（整数）',
    page: '页码（整数）',
    cursor: '翻页游标',
    note_id: '笔记ID',
    xsec_token: 'xsec_token 字段',
    word: '关键词'
  };

  methods.forEach((m, idx) => {
    const option = document.createElement('option');
    option.value = idx;
    option.textContent = m.name;
    methodSelect.appendChild(option);
  });

  function escapeHtml(text) {
    return String(text || '')
      .replaceAll('&', '&amp;')
      .replaceAll('<', '&lt;')
      .replaceAll('>', '&gt;')
      .replaceAll('"', '&quot;')
      .replaceAll("'", '&#039;');
  }

  function buildInput(p) {
    const defaultText = p.default || '';
    const annotation = p.annotation || 'Any';
    const hint = PARAM_HINTS[p.name] || '';

    if (ENUM_OPTIONS[p.name]) {
      const options = ENUM_OPTIONS[p.name]
        .map(([value, label]) => `<option value="${value}" ${String(defaultText).includes(String(value)) ? 'selected' : ''}>${value} - ${label}</option>`)
        .join('');
      return `
        <select id="param_${p.name}">${options}</select>
        <div class="muted">${escapeHtml(hint)}</div>
      `;
    }

    const needTextArea = ['dict', 'list'].includes(annotation) || ['cookies_str','proxies','geo'].includes(p.name);
    if (needTextArea) {
      return `
        <textarea id="param_${p.name}" rows="3" placeholder="${p.required ? '必填' : '可选'}">${escapeHtml(defaultText)}</textarea>
        <div class="muted">${escapeHtml(hint)}</div>
      `;
    }

    const inputType = ['int', 'float'].includes(annotation) ? 'number' : 'text';
    return `
      <input type="${inputType}" id="param_${p.name}" placeholder="${p.required ? '必填' : '可选'}" value="${escapeHtml(defaultText)}" />
      <div class="muted">${escapeHtml(hint)}</div>
    `;
  }

  function renderParams() {
    const method = methods[Number(methodSelect.value)];
    const onlyRequired = onlyRequiredEl.checked;
    docEl.textContent = method.doc || '暂无说明';
    paramsContainer.innerHTML = '';

    const requiredParams = method.params.filter(p => p.required);
    const optionalParams = method.params.filter(p => !p.required);

    const renderBlock = (title, params, chipClass, chipText) => {
      if (!params.length) return;
      const titleEl = document.createElement('div');
      titleEl.className = 'section-title';
      titleEl.textContent = `${title}（${params.length}）`;
      paramsContainer.appendChild(titleEl);

      params.forEach(p => {
        const row = document.createElement('div');
        row.className = 'param-row';
        row.innerHTML = `
          <div>
            <label>${p.name} <span class="chip ${chipClass}">${chipText}</span></label>
            ${buildInput(p)}
          </div>
          <div>
            <label>类型/默认值</label>
            <input disabled value="${escapeHtml((p.annotation || 'Any') + ' / ' + (p.default || 'None'))}" />
          </div>
        `;
        paramsContainer.appendChild(row);
      });
    };

    renderBlock('必填参数', requiredParams, 'chip-required', '必填');
    if (!onlyRequired) {
      renderBlock('可选参数', optionalParams, 'chip-optional', '可选');
    }
  }

  async function runMethod() {
    const method = methods[Number(methodSelect.value)];
    const params = {};
    method.params.forEach(p => {
      const el = document.getElementById(`param_${p.name}`);
      params[p.name] = el ? el.value : '';
    });
    const common_params = {
      cookies_str: cookiesEl.value,
      proxies: proxiesEl.value,
    };

    resultEl.textContent = '执行中...';

    try {
      const resp = await fetch('/run', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({method: method.name, params, common_params})
      });
      const data = await resp.json();
      resultEl.textContent = JSON.stringify(data, null, 2);
    } catch (e) {
      resultEl.textContent = String(e);
    }
  }

  methodSelect.addEventListener('change', renderParams);
  onlyRequiredEl.addEventListener('change', renderParams);
  methodSelect.value = '0';
  renderParams();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", 5000), RequestHandler)
    print("UI started: http://127.0.0.1:5000")
    server.serve_forever()
