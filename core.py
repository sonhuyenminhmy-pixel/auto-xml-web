"""AUTO XML - human-assisted invoice retrieval; no CAPTCHA solving."""
from __future__ import annotations
import csv, hashlib, io, re, threading, unicodedata, zipfile
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from datetime import datetime
from decimal import Decimal, InvalidOperation
import fitz
from defusedxml import ElementTree as ET

MAX = 40 * 1024 * 1024
PROVIDERS = {
    'MISA': ('meinvoice.vn', 'https://www.meinvoice.vn/tra-cuu/'),
    'Viettel': ('viettel.vn', 'https://vinvoice.viettel.vn/utilities/invoice-search'),
    'Bkav': ('ehoadon.vn', 'https://tracuu.ehoadon.vn/'),
    'MobiFone': ('mobifoneinvoice.vn', 'https://tracuuhoadon.mobifoneinvoice.vn/'),
}
ALLOWED = {
    'MISA': ('meinvoice.vn',), 'Viettel': ('viettel.vn',), 'Bkav': ('ehoadon.vn',),
    'MobiFone': ('mobifoneinvoice.vn', 'mobifone.vn'),
}

def fold(t):
    return ''.join(c for c in unicodedata.normalize('NFD', str(t).lower().replace('đ','d')) if unicodedata.category(c)!='Mn')

def norm(t): return re.sub(r'\s+', ' ', fold(t)).strip()
def num(t):
    t=str(t).strip(); return str(int(t)) if t.isdigit() else t

def tax(t): return re.sub(r'\s+', '', str(t))
def match1(pattern,t,flags=0):
    m=re.search(pattern,t,flags); return m.group(1) if m else ''

def host_ok(url, provider):
    try:
        u=urlparse(url); h=(u.hostname or '').lower()
        return u.scheme=='https' and not u.username and not u.password and u.port in (None,443) and any(h==d or h.endswith('.'+d) for d in ALLOWED.get(provider,()))
    except ValueError: return False

def pdf_record(data, filename):
    r={'id':hashlib.sha256(data).hexdigest()[:24], 'files':[filename], 'provider':'', 'mst':'', 'buyer':'', 'serial':'', 'number':'', 'date':'', 'total':'', 'code':'', 'url':'', 'status':'Chờ tra cứu', 'note':''}
    embedded=[]
    with fitz.open(stream=data,filetype='pdf') as d:
        if d.needs_pass: raise ValueError('PDF có mật khẩu.')
        if len(d)>100: raise ValueError('PDF quá 100 trang; tách từng hóa đơn trước.')
        text='\n'.join(p.get_text(sort=True) for p in d)
        links=[a.get('uri','') for p in d for a in p.get_links()]
        for n in d.embfile_names():
            if n.lower().endswith(('.xml','.zip')):
                if d.embfile_info(n).get('size',0) <= MAX: embedded.append((n,d.embfile_get(n)))
    t=fold(text); head=t[:min(len(t),6000)]
    for prov,(dom,default) in PROVIDERS.items():
        if dom in t or any(dom in l.lower() for l in links):
            r['provider']=prov; r['url']=default; break
    r['serial']=match1(r'ky hieu[^:\n]{0,60}:\s*([0-9]?[ck]\d{2}[a-z]{3})',head).upper()
    r['number']=num(match1(r'\bso\s*(?:\((?:invoice )?no\.?\))?\s*:\s*(\d{1,12})\b',head))
    taxes=re.findall(r'(?:ma so thue|\bmst)(?:\s*\([^\n:]*\)|/cccd chu ho)?\s*:\s*(\d(?:[ \t]*\d){9}(?:[ \t]*-[ \t]*\d{3})?)',t)
    if taxes: r['mst']=tax(taxes[0])
    if len(taxes)>1: r['buyer']=tax(taxes[1])
    dm=re.search(r'ngay\s*(?:\([^)]*\))?\s*(\d{1,2})\s*thang\s*(?:\([^)]*\))?\s*(\d{1,2})\s*nam\s*(?:\([^)]*\))?\s*(\d{4})',t)
    if dm:
        try: r['date']=datetime(int(dm[3]),int(dm[2]),int(dm[1])).strftime('%Y-%m-%d')
        except ValueError: pass
    r['code']=match1(r'(?:ma (?:so )?bi mat|ma nhan hoa don|ma tra cuu(?: hddt nay| hoa don)?)\s*:\s*([A-Za-z0-9]{5,64})',t)
    if r['code']:
        m=re.search(r'\b'+re.escape(r['code'])+r'\b',text,re.I)
        if m: r['code']=m.group()
    for line in t.splitlines():
        if re.search(r'tong (?:cong )?tien thanh toan|\btong cong\s*:',line):
            part=line.rsplit(':',1)[-1]; amounts=re.findall(r'\d+(?:[.,]\d{3})*(?:,\d{1,2})?',part)
            if amounts: r['total']=amounts[-1].replace('.','').replace(',','.')
    for u in links:
        if host_ok(u,r['provider']) and r['code']:
            p=urlparse(u); q={k.lower():v for k,v in parse_qs(p.query).items()}
            if ((r['provider']=='MISA' and p.path.rstrip('/').lower()=='/tra-cuu' and q.get('sc')==[r['code']]) or
                (r['provider']=='Bkav' and p.path.rstrip('/').lower()=='/tchd' and q.get('mtc')==[r['code']])):
                r['url']=u; break
    if not r['code'] and r['url']:
        r['note']='Không đọc được mã tra cứu; cần kiểm tra PDF.'
    if not all(r[k] for k in ('provider','mst','serial','number','date','code')):
        r['status']='Cần kiểm tra'; r['note']=(r['note']+' Thiếu trường nhận diện hoặc PDF là ảnh.').strip()
    return r,embedded

def local(e): return e.tag.rsplit('}',1)[-1] if isinstance(e.tag,str) else ''
def child(e,name): return next((x for x in e if local(x)==name),None) if e is not None else None
def val(e,name):
    x=child(e,name); return (x.text or '').strip() if x is not None else ''

def xml_fields(data):
    if len(data)>MAX: raise ValueError('XML quá lớn')
    root=ET.fromstring(data)
    nodes=[x for x in root.iter() if local(x)=='DLHDon' and child(x,'TTChung') is not None and child(x,'NDHDon') is not None]
    if len(nodes)!=1: raise ValueError('Không nhận diện được đúng một hóa đơn XML chuẩn DLHDon.')
    hd=nodes[0]; tt=child(hd,'TTChung'); nd=child(hd,'NDHDon')
    nb=child(nd,'NBan'); nm=child(nd,'NMua'); pay=child(nd,'TToan')
    serial=val(tt,'KHHDon').upper(); form=val(tt,'KHMSHDon')
    if form and len(serial)==6: serial=form+serial
    return {'mst':tax(val(nb,'MST')),'buyer':tax(val(nm,'MST')),'serial':serial,'number':num(val(tt,'SHDon')),'date':val(tt,'NLap')[:10], 'total':val(pay,'TgTTTBSo'), 'signed':any(local(x)=='Signature' for x in root.iter())}

def amount_equal(a,b):
    try: return Decimal(a)==Decimal(b)
    except (InvalidOperation,ValueError): return False

def same_invoice(r,x):
    for k in ('mst','serial','number'):
        if not r[k] or not x[k] or r[k]!=x[k]: return False
    for k in ('buyer','date','total'):
        if r[k] and (not x[k] or not (amount_equal(r[k],x[k]) if k=='total' else r[k]==x[k])): return False
    return True

def extract_xml(name,data):
    if name.lower().endswith('.zip') or data[:4]==b'PK\x03\x04':
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files=[x for x in z.infolist() if x.filename.lower().endswith('.xml') and not x.is_dir()]
            if len(files)>200 or sum(x.file_size for x in files)>MAX: raise ValueError('ZIP vượt giới hạn an toàn.')
            for x in files: yield Path(x.filename).name,z.read(x)
    elif name.lower().endswith('.xml') or data.lstrip().startswith(b'<'):
        yield name,data

class State:
    def __init__(self):
        self.lock=threading.RLock(); self.rows={}; self.blobs={}; self.logs=[]; self.working=False; self.active=''; self.skip=threading.Event(); self.stop=threading.Event(); self.duplicates=0; self.count=0
    def log(self,msg):
        with self.lock: self.logs=(self.logs+[msg])[-60:]
    def add(self,name,data):
        r,attachments=pdf_record(data,name)
        with self.lock:
            self.count+=1
            prev=next((x for x in self.rows.values() if x['id']==r['id'] or (all(r[k] for k in ('mst','serial','number','date')) and all(x[k]==r[k] for k in ('mst','serial','number','date','total','code','buyer')))),None)
            if prev: prev['files'].append(name); self.duplicates+=1; rid=prev['id']
            else: self.rows[r['id']]=r; rid=r['id']
        for n,b in attachments: self.ingest(n,b,'PDF đính kèm')
        return rid
    def ingest(self,name,data,source):
        count=0; found=0
        try:
            for n,b in extract_xml(name,data):
                found+=1
                try: x=xml_fields(b)
                except Exception as e: self.log(f'{n}: XML chưa đối chiếu được ({e}).'); continue
                with self.lock:
                    matches=[r for r in self.rows.values() if same_invoice(r,x)]
                    if len(matches)!=1:
                        self.log(f'{n}: không khớp duy nhất một PDF; không đưa vào ZIP.'); continue
                    r=matches[0]; rid=r['id']
                    if rid in self.blobs and self.blobs[rid]!=b:
                        self.log(f'Hóa đơn {r["number"]}: XML khác bản đã lưu; giữ bản trước, cần kiểm tra.'); continue
                    self.blobs[rid]=b; r['status']='Đã đối chiếu'; r['note']=source+'; '+('có thẻ chữ ký số' if x['signed'] else 'không thấy thẻ chữ ký số')+'; chưa xác minh chữ ký.'; count+=1
            if not found: self.log(f'{name}: không chứa XML nhận diện được.')
        except Exception as e: self.log(f'{name}: không xử lý được ({e}).')
        return count
    def status(self,rid,status,note=''):
        with self.lock:
            if rid in self.rows and rid not in self.blobs:
                self.rows[rid]['status']=status; self.rows[rid]['note']=note
    def snapshot(self):
        with self.lock: return {'rows':[dict(r,files=list(r['files'])) for r in self.rows.values()],'working':self.working,'active':self.active,'count':self.count,'duplicates':self.duplicates,'done':len(self.blobs),'logs':self.logs[:]}
    def export(self):
        f=io.BytesIO(); report=io.StringIO(newline=''); w=csv.writer(report)
        w.writerow(['File PDF','Nhà cung cấp','MST','Ký hiệu','Số','Ngày','Tổng tiền','Trạng thái','Ghi chú'])
        def safe(s):
            s=str(s); return "'"+s if s[:1] in ('=','+','-','@','\t','\r') else s
        with self.lock, zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
            for rid,r in self.rows.items():
                w.writerow([safe('; '.join(r['files']))]+[safe(r[k]) for k in ('provider','mst','serial','number','date','total','status','note')])
                if rid in self.blobs:
                    name=re.sub(r'[^a-zA-Z0-9_-]','_',f'{r["mst"]}_{r["serial"]}_{r["number"]}')
                    z.writestr('XML/'+name+'.xml',self.blobs[rid])
            z.writestr('BAO_CAO.csv','\ufeff'+report.getvalue())
        return f.getvalue()

# Public browser UI only: do not use internal endpoints, solve CAPTCHA, or bypass challenges.
def visible_controls(page, selector, provider):
    for fr in page.frames:
        if not host_ok(fr.url,provider): continue
        try:
            loc=fr.locator(selector)
            for i in range(min(loc.count(),150)):
                el=loc.nth(i)
                if el.is_visible() and el.is_enabled(): yield el
        except Exception: continue

def input_label(el):
    try:
        return norm(el.evaluate('''e => [e.placeholder,e.name,e.id,e.getAttribute('aria-label'), ...Array.from(e.labels||[], x=>x.innerText), e.closest('.ant-form-item,.form-group,.el-form-item')?.querySelector('label')?.innerText].filter(Boolean).join(' ')'''))
    except Exception: return ''

def autofill(page,r):
    filled=set(); captcha=False
    if not host_ok(page.url,r['provider']): return filled,True
    for el in visible_controls(page,'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=password])',r['provider']):
        label=input_label(el)
        if re.search(r'captcha|ma bao mat|ma xac nhan|verification|securitycode|verifycode|otp',label): captcha=True; continue
        k=None
        if re.search(r'ma tra cuu|ma (?:so )?bi mat|so bao mat|ma nhan hoa don|secret|lookupcode|searchcode|tracuu',label): k='code'
        elif re.search(r'mst|ma so thue|taxcode|tax code',label) and not re.search(r'nguoi mua|ben mua|buyer',label): k='mst'
        elif re.search(r'so hoa don|invoice ?no|invoicenumber',label): k='number'
        elif re.search(r'ngay lap|ngay hoa don|invoice ?date|issuedate',label): k='date'
        elif re.search(r'ky hieu|serial',label): k='serial'
        if k and k not in filled and r[k]:
            try:
                value=r[k]
                if k=='date' and el.get_attribute('type')!='date': value=datetime.strptime(value,'%Y-%m-%d').strftime('%d/%m/%Y')
                el.fill(value,timeout=1200); filled.add(k)
            except Exception: pass
    for f in page.frames:
        if re.search(r'captcha|recaptcha|hcaptcha|turnstile',f.url,re.I): captcha=True
    for e in visible_controls(page,'img, iframe',r['provider']):
        try:
            attrs=' '.join(e.get_attribute(k) or '' for k in ('id','class','src','alt','title'))
            if re.search(r'captcha|recaptcha|hcaptcha|turnstile',attrs,re.I): captcha=True
        except Exception: pass
    return filled,captcha

def click_named(page,patterns,provider):
    for el in visible_controls(page,'button, a, [role=button], input[type=submit], input[type=button]',provider):
        try:
            labels=[norm(x) for x in [el.inner_text(timeout=350),el.get_attribute('title'),el.get_attribute('aria-label'),el.get_attribute('value') if el.evaluate('e=>e.tagName')=='INPUT' else None] if x]
            if any(re.fullmatch(p,label) for p in patterns for label in labels): el.click(timeout=1800); return True
        except Exception: continue
    for f in page.frames:
        if not host_ok(f.url,provider): continue
        for p in patterns:
            try:
                opts=f.get_by_text(re.compile('^(?:'+p+')$',re.I))
                for i in range(min(opts.count(),10)):
                    e=opts.nth(i)
                    if e.is_visible() and e.is_enabled(): e.click(timeout=1800); return True
            except Exception: continue
    return False

XML_LABELS=[r'tai hoa don dang xml',r'tải hóa đơn dạng xml',r'tai (?:ve )?(?:file |du lieu )?xml',r'tải (?:về )?(?:file |dữ liệu )?xml',r'tai (?:ve )?hoa don xml',r'tải (?:về )?hóa đơn xml',r'download xml']
SEARCH_LABELS=[r'tim kiem',r'tìm kiếm',r'tra cuu',r'tra cứu',r'tra cuu hoa don',r'tra cứu hóa đơn',r'search']
