"""Test only (REMOTE=1 in run.env): a live view of the emulator on a private link.
The phone sees the emulator screen a few times a second, taps on it, and types straight into the app.
The link goes through a free Cloudflare quick tunnel and carries a random token; it lives only as long as the test run.
"""
import io, os, re, secrets, subprocess, threading, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765
TOKEN = secrets.token_urlsafe(18)
first = {}            # first time each kind of action happened (for the timing log)
_lock = threading.Lock()   # one emulator command at a time, so keys arrive in order

PAGE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Emulator</title><style>
body{margin:0;background:#111;color:#eee;font:16px system-ui}
#s{display:block;width:100%;touch-action:manipulation;user-select:none;-webkit-user-select:none}
#bar{position:sticky;bottom:0;display:flex;gap:6px;padding:6px;background:#222}
#t{flex:1;font:700 28px/1.2 monospace;padding:6px;border-radius:8px;border:2px solid #4b5563}
button{font:700 18px system-ui;padding:0 14px;border-radius:8px;border:0;background:#e5e7eb}
#fps{position:fixed;top:4px;right:6px;font-size:12px;opacity:.7}
</style></head><body>
<div id=fps></div><img id=s alt="">
<div id=bar><input id=t autocomplete=off autocorrect=off autocapitalize=off spellcheck=false placeholder="type here">
<button id=en>Enter</button><button id=bk>Back</button></div>
<script>
const s=document.getElementById('s'),t=document.getElementById('t');let n=0,t0=Date.now(),prev='';
const post=(p)=>fetch(p,{method:'POST'});
async function loop(){for(;;){try{const r=await fetch('shot.jpg?'+Date.now());const b=await r.blob();const u=URL.createObjectURL(b);
 const old=s.src;s.src=u;if(old.startsWith('blob:'))URL.revokeObjectURL(old);n++;
 if(Date.now()-t0>2000){document.getElementById('fps').textContent=(n*1000/(Date.now()-t0)).toFixed(1)+' fps';n=0;t0=Date.now();}}
 catch(e){await new Promise(r=>setTimeout(r,300));}}}
loop();
s.addEventListener('click',e=>{const r=s.getBoundingClientRect();post('tap?x='+((e.clientX-r.left)/r.width).toFixed(4)+'&y='+((e.clientY-r.top)/r.height).toFixed(4));});
t.addEventListener('input',()=>{const v=t.value;let i=0;while(i<prev.length&&i<v.length&&prev[i]===v[i])i++;
 for(let k=0;k<prev.length-i;k++)post('key?k=del');const add=v.slice(i);if(add)post('key?s='+encodeURIComponent(add));prev=v;});
t.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();post('key?k=enter');t.value='';prev='';}});
document.getElementById('en').onclick=()=>{post('key?k=enter');t.value='';prev='';};
document.getElementById('bk').onclick=()=>post('key?k=back');
</script></body></html>"""


_say = [lambda m: None]
NAMES = {'page': 'Live view opened', 'shot': 'Live screen showing', 'tap': 'First tap on the live screen',
         'key': 'First letter typed on the live view', 'enter': 'Enter pressed on the live view'}


def _mark(kind):
    if kind not in first:
        first[kind] = time.time()
        try:
            _say[0](NAMES.get(kind, kind) + '.')
        except Exception:
            pass


def start(d, log):
    """Start the live view and its tunnel. Returns the public link (or None)."""
    W, H = d.window_size()
    _say[0] = log

    class H_(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _ok(self, body=b'', ctype='text/plain'):
            self.send_response(200); self.send_header('content-type', ctype)
            self.send_header('cache-control', 'no-store'); self.send_header('content-length', str(len(body)))
            self.end_headers(); self.wfile.write(body)

        def _path(self):
            u = urllib.parse.urlsplit(self.path)
            parts = u.path.strip('/').split('/')
            if not parts or parts[0] != TOKEN:
                return None, None
            return (parts[1] if len(parts) > 1 else ''), dict(urllib.parse.parse_qsl(u.query))

        def do_GET(self):
            p, q = self._path()
            if p is None:
                self.send_response(404); self.end_headers(); return
            if p == '':
                _mark('page'); return self._ok(PAGE.encode(), 'text/html')
            if p == 'shot.jpg':
                from PIL import Image   # adb's own screen grab: the uiautomator one took 2 minutes on 26 Dec
                raw = subprocess.run(['adb', 'exec-out', 'screencap', '-p'], capture_output=True, timeout=10).stdout
                img = Image.open(io.BytesIO(raw))
                img = img.convert('RGB').resize((540, int(540 * img.height / img.width)))
                b = io.BytesIO(); img.save(b, 'JPEG', quality=75)
                _mark('shot'); return self._ok(b.getvalue(), 'image/jpeg')
            self.send_response(404); self.end_headers()

        def do_POST(self):
            p, q = self._path()
            if p is None:
                self.send_response(404); self.end_headers(); return
            with _lock:
                if p == 'tap':
                    _mark('tap'); d.click(int(float(q['x']) * W), int(float(q['y']) * H))
                elif p == 'key':
                    k = q.get('k')
                    if k == 'del':
                        d.press('del')
                    elif k == 'enter':
                        _mark('enter'); d.press('enter')
                    elif k == 'back':
                        d.press('back')
                    elif q.get('s'):
                        _mark('key')
                        txt = re.sub(r'[^A-Za-z0-9]', '', q['s'])
                        if txt:
                            d.shell(['input', 'text', txt])
            self._ok(b'ok')

    srv = ThreadingHTTPServer(('127.0.0.1', PORT), H_)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    cf = '/tmp/cloudflared'
    if not os.path.exists(cf):
        subprocess.run(['curl', '-sSL', '-o', cf,
                        'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64'], check=False)
        os.chmod(cf, 0o755)
    logf = open('/tmp/cloudflared.log', 'w')
    subprocess.Popen([cf, 'tunnel', '--no-autoupdate', '--metrics', '127.0.0.1:20241', '--url', f'http://127.0.0.1:{PORT}'],
                     stdout=logf, stderr=subprocess.STDOUT)
    url, until = None, time.time() + 60
    import json, urllib.request
    while time.time() < until and url is None:   # never block: ask cloudflared's own status page, and read its log file
        time.sleep(1)
        try:
            h = json.loads(urllib.request.urlopen('http://127.0.0.1:20241/quicktunnel', timeout=2).read()).get('hostname')
            if h:
                url = 'https://' + h
        except Exception:
            pass
        if url is None:
            m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', open('/tmp/cloudflared.log').read())
            if m:
                url = m.group(0)
    if url is None:
        print(open('/tmp/cloudflared.log').read()[-2000:], flush=True)
        log('Live view: the tunnel did not start.', push_too=False); return None
    return f'{url}/{TOKEN}/'
