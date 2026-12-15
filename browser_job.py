"""Official portal UI automation with human verification; no challenge solving."""
from __future__ import annotations
import queue, shutil, threading, time, re
from urllib.parse import urlparse
from core import MAX, host_ok, visible_controls, input_label, autofill, click_named, XML_LABELS, SEARCH_LABELS

class BrowserJob:
    def __init__(self, state):
        self.state = state
        self.commands = queue.Queue(maxsize=16)
        self.lock = threading.Lock()
        self.view = {'active':'','image':None,'fields':[], 'message':'', 'page':'', 'version':0}
        self.thread = None
    def update(self, **kwargs):
        with self.lock:
            self.view.update(kwargs)
    def snapshot(self):
        with self.lock: return dict(self.view)
    def send(self, action, *args):
        try:
            with self.lock: active=self.view['active']
            self.commands.put_nowait((active,action,args)); return True
        except queue.Full: return False
    def start(self):
        s=self.state
        with s.lock:
            if s.working: return False
            ids=[k for k in s.rows if k not in s.blobs]
            if not ids: return False
            s.working=True; s.stop.clear(); s.skip.clear()
        while not self.commands.empty():
            try: self.commands.get_nowait()
            except queue.Empty: break
        self.thread=threading.Thread(target=self.run,args=(ids,),daemon=True)
        self.thread.start(); return True
    def run(self, ids):
        s=self.state
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                executable=shutil.which('chromium') or shutil.which('chromium-browser')
                with pw.chromium.launch(headless=True, **({'executable_path':executable} if executable else {})) as browser:
                    for rid in ids:
                        if s.stop.is_set(): break
                        with s.lock:
                            if rid in s.blobs: continue
                            r=dict(s.rows[rid]); s.active=rid
                        if not r['code'] or not host_ok(r['url'],r['provider']):
                            s.status(rid,'Cần kiểm tra','Không đủ mã hoặc link tra cứu hợp lệ.'); continue
                        self.process(browser,r)
        except Exception as e:
            s.log('Không chạy được trình duyệt trên máy chủ. Kiểm tra cấu hình Chromium hoặc mở link tra cứu thủ công. ('+type(e).__name__+')')
        finally:
            with s.lock: s.working=False; s.active=''
            self.update(active='',image=None,fields=[],message='Đã kết thúc lượt xử lý.',page='')
    def process(self,browser,r):
        s=self.state; rid=r['id']; provider=r['provider']; s.skip.clear()
        self.update(active=rid,image=None,fields=[],message='Đang mở website chính thức.',page='')
        s.status(rid,'Đang mở website')
        ctx=browser.new_context(accept_downloads=True,locale='vi-VN',viewport={'width':850,'height':720})
        ctx.set_default_timeout(2200)
        # Restrict actual navigation and network to provider and standard CDN hosts.
        extras=('google.com','gstatic.com','recaptcha.net','hcaptcha.com','cloudflare.com','cloudflareinsights.com','cloudflare.net','jsdelivr.net','unpkg.com','cdnjs.com','jquery.com','bootstrapcdn.com','googleapis.com')
        def route_guard(route):
            try:
                u=urlparse(route.request.url); host=(u.hostname or '').lower()
                if host_ok(route.request.url,provider) or (u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and any(host==d or host.endswith('.'+d) for d in extras)):
                    route.continue_()
                else: route.abort()
            except Exception:
                try: route.abort()
                except Exception: pass
        ctx.route('**/*',route_guard)
        def downloaded(d):
            try:
                path=d.path()
                if path and path.stat().st_size<=MAX:
                    s.ingest(d.suggested_filename,path.read_bytes(),'Tải từ website '+provider)
                else: s.log('File tải vượt giới hạn.')
            except Exception: s.log('Không đọc được tệp tải về.')
        ctx.on('page',lambda p:p.on('download',downloaded))
        fields=[]; field_version=0; attempted=False; menu=False; auto=True
        try:
            page=ctx.new_page()
            page.goto(r['url'],wait_until='domcontentloaded',timeout=25000)
            page.wait_for_timeout(1200)
            filled,captcha=autofill(page,r)
            if 'code' in filled and not captcha and not urlparse(page.url).query:
                click_named(page,SEARCH_LABELS,provider)
            s.status(rid,'Đang tra cứu','Chờ website; xác thực nếu được yêu cầu.')
            deadline=time.monotonic()+180
            nextshot=0
            while time.monotonic()<deadline and not s.stop.is_set() and not s.skip.is_set():
                with s.lock:
                    if rid in s.blobs: return
                pages=[p for p in ctx.pages if not p.is_closed() and host_ok(p.url,provider)]
                if not pages: raise RuntimeError('Trang không còn trong hệ thống được hỗ trợ')
                page=pages[-1]
                if auto and not attempted:
                    if click_named(page,XML_LABELS+([r'xml'] if menu else []),provider): attempted=True
                    elif not menu and click_named(page,[r'tai hoa don',r'tải hóa đơn'],provider): menu=True
                try:
                    target,action,args=self.commands.get_nowait()
                    if target!=rid: action,args='',()
                except queue.Empty: action,args='',()
                if action=='skip': s.skip.set(); break
                if action=='refresh': nextshot=0
                if action=='search':
                    attempted=False; menu=False; auto=True; click_named(page,SEARCH_LABELS,provider); nextshot=0
                if action=='download':
                    attempted=False; auto=True
                    if click_named(page,XML_LABELS+([r'xml'] if menu else []),provider): attempted=True
                    elif not menu: menu=click_named(page,[r'tai hoa don',r'tải hóa đơn'],provider)
                    nextshot=0
                if action=='fill_search' and len(args)==3:
                    version,index,value=args
                    if version==field_version and 0<=index<len(fields):
                        try:
                            # User reads and enters verification manually.
                            fields[index][1].fill(str(value)[:120],timeout=2000)
                            attempted=False; menu=False; auto=True
                            click_named(page,SEARCH_LABELS,provider); nextshot=0
                        except Exception: self.update(message='Ô nhập đã thay đổi. Làm mới ảnh và thử lại.')
                if time.monotonic()>=nextshot:
                    try:
                        old=[a for a,b in fields]; fresh=[]
                        for i,el in enumerate(visible_controls(page,'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=password]):not([type=submit]):not([type=button])',provider)):
                            if i>=15: break
                            try:
                                if el.get_attribute('readonly') is not None: continue
                                label=input_label(el) or 'Ô nhập '+str(i+1)
                                if re.search(r'\botp\b|password|mat khau|username|ten dang nhap',label): continue
                                fresh.append((label[:110],el))
                            except Exception: continue
                        if [a for a,b in fresh]!=old: field_version+=1
                        fields=fresh
                        screenshot=page.screenshot(type='jpeg',quality=62,timeout=4500)
                        self.update(image=screenshot,fields=[a for a,b in fields],version=field_version,page=urlparse(page.url).hostname or '',message='Nếu website yêu cầu mã xác thực: đọc mã trên ảnh, chọn ô nhập, gõ mã và bấm Gửi mã & tra cứu.')
                    except Exception: self.update(message='Chưa chụp được trang. Bấm làm mới hoặc mở website thủ công.')
                    nextshot=time.monotonic()+3
                page.wait_for_timeout(350)
            s.status(rid,'Chưa tải','Hết thời gian chờ hoặc đã bỏ qua; có thể chạy lại.')
        except Exception as e:
            s.status(rid,'Chưa tải','Không mở/tải được từ website trên máy chủ; dùng đường dẫn chính thức nếu cần.')
            s.log(f'Hóa đơn {r["number"]}: lỗi trình duyệt ({type(e).__name__}).')
        finally:
            ctx.close()
            self.update(active='',image=None,fields=[],message='',page='')
