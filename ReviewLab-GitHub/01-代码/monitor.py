"""Local incremental file monitor. No Streamlit calls in the worker thread."""
import os, sqlite3, threading, json, time, hashlib, subprocess, re
from datetime import datetime
from contextlib import closing
from pathlib import Path
import pandas as pd
import engine, report

ROOT=Path(__file__).resolve().parent

def now():
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

def notify(count,urgent):
    if os.name!='nt':return '仅站内通知'
    script="""Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$n=New-Object System.Windows.Forms.NotifyIcon
$n.Icon=[System.Drawing.SystemIcons]::Warning
$n.Visible=$true
$n.ShowBalloonTip(7000,'ReviewLab','%d new low ratings / %d one-star. Open ReviewLab for details.',[System.Windows.Forms.ToolTipIcon]::Warning)
Start-Sleep -Seconds 9
$n.Dispose()"""%(count,urgent)
    subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',script],
        creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return '已请求 Windows 通知'

def read_file(path):
    load=pd.read_excel if path.suffix.lower()=='.xlsx' else pd.read_csv
    raw=load(path,dtype=str,keep_default_na=False)
    raw.columns=[str(x).strip().lower() for x in raw.columns]
    raw=raw.rename(columns={'产品':'product','商品':'product','星级':'stars','评分':'stars','评论':'review','日期':'date','链接':'url','评论编号':'review_id'})
    if raw.columns.duplicated().any() or not {'product','stars','review'}<=set(raw.columns):
        raise ValueError('请检查 product、stars、review 三列及重复列')
    results=[];bad=0
    for r in raw.reindex(columns=engine.FIELDS+['review_id'],fill_value='').fillna('').to_dict('records'):
        r={k:str(v).strip() for k,v in r.items()}
        r['stars']=re.sub(r'^([1-5])\.0$',r'\1',r['stars'])
        if not r['product'] or not r['review'] or r['stars'] not in ('1','2','3','4','5'):
            bad+=1;continue
        parts=[r['product'].casefold(),r['review_id']] if r['review_id'] else [r['product'].casefold(),r['date'],' '.join(r['review'].casefold().split())]
        uid=hashlib.sha256(json.dumps(parts).encode()).hexdigest()
        results.append((uid,r))
    return results,bad

class Monitor:
    def __init__(self,root=ROOT,notifier=notify):
        self.root=Path(root)
        self.inbox=self.root/'inbox'
        self.out=self.root/'reports'
        for p in (self.inbox,self.out):p.mkdir(exist_ok=True,parents=True)
        self.db=self.root/'monitor.sqlite3'
        self.lock=threading.Lock()
        self.guard=threading.Lock()
        self.wake=threading.Event()
        self.stop=threading.Event()
        self.notifier=notifier
        self.next_at=0
        self.secret=''
        self.config=dict(enabled=True,seconds=300,threshold=3,desktop=True,model='RelayRouter/deepseek-v4.1-flash',limit=30)
        with closing(self.open()) as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY, data TEXT);
            CREATE TABLE IF NOT EXISTS seen(uid TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY,digest TEXT);
            CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY, batch TEXT, at TEXT, product TEXT, stars INTEGER, review TEXT, dt TEXT, url TEXT, ack INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,at TEXT, batch TEXT, detail TEXT, status TEXT);
            """)
            row=c.execute('SELECT data FROM settings WHERE id=1').fetchone()
            if row:self.config.update(json.loads(row[0]))
    def open(self):
        return sqlite3.connect(self.db,timeout=10)
    def configure(self,config,key=''):
        with self.guard,closing(self.open()) as c,c:
            self.config.update(config)
            self.secret=key.strip()
            c.execute('INSERT OR REPLACE INTO settings VALUES(1,?)',(json.dumps(self.config),))
        self.wake.set()
    def start(self):
        self.thread=threading.Thread(target=self.loop,name='ReviewLab monitor',daemon=True)
        self.thread.start()
        return self
    def loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            if self.config['enabled']:
                try:self.scan()
                except Exception as exc:
                    self.log('',type(exc).__name__,'扫描失败')
            self.next_at=time.time()+self.config['seconds']
            self.wake.wait(self.config['seconds'])
    def log(self,batch,detail,status):
        with closing(self.open()) as c,c:
            c.execute('INSERT INTO runs(at,batch,detail,status) VALUES(?,?,?,?)',(now(),batch,detail,status))
            c.execute('DELETE FROM runs WHERE id <= (SELECT max(id)-1000 FROM runs)')
    def analyze(self,batch,rows,config,key):
        frame=pd.DataFrame(rows)[engine.FIELDS]
        model=config['model']
        res,usage=engine.analyze(frame,key,model,4)
        res['最终标签']=res.labels
        res['已复核']=False
        ctx=report.prepare(res,'自动监控 · 本地新增低星评论 '+batch,'1–'+str(config['threshold'])+' 星','全部',model)
        actions,msg=report.generate(ctx,key)
        page=report.render(ctx,actions,msg)
        (self.out/(batch+'.html')).write_text(page,encoding='utf8')
        return 'AI 报告已生成'
    def scan(self,baseline=False,force=False):
        if not self.lock.acquire(False):return '已有任务运行中'
        try:
            with self.guard:cfg,key=self.config.copy(),self.secret
            batch=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            fresh=[];count=bad=dup=changed=0;errors=[]
            for path in sorted(self.inbox.iterdir()):
                if path.name.startswith(('~','.')) or path.is_symlink() or not path.is_file() or path.suffix.lower() not in ('.csv','.xlsx'):continue
                try:
                    pre=path.stat()
                    if not force and time.time()-pre.st_mtime<3:continue
                    digest=hashlib.sha256(path.read_bytes()).hexdigest()
                    with closing(self.open()) as c,c:
                        if c.execute('SELECT 1 FROM files WHERE name=? AND digest=?',(path.name,digest)).fetchone():continue
                        rows,invalid=read_file(path)
                        if pre.st_mtime_ns!=path.stat().st_mtime_ns:continue
                        new=[];skipped=0
                        for uid,r in rows:
                            if not c.execute('INSERT OR IGNORE INTO seen VALUES (?)',(uid,)).rowcount:
                                skipped+=1;continue
                            if not baseline and int(r['stars'])<=cfg['threshold']:
                                c.execute('INSERT INTO alerts(batch,at,product,stars,review,dt,url) VALUES(?,?,?,?,?,?,?)',
                                    (batch,now(),r['product'],int(r['stars']),r['review'],r['date'],r['url']))
                                new.append(r)
                        c.execute('INSERT OR REPLACE INTO files VALUES(?,?)',(path.name,digest))
                    changed+=1;bad+=invalid;dup+=skipped;count+=len(rows)-skipped;fresh.extend(new)
                except Exception as exc:
                    errors.append(path.name+' '+type(exc).__name__)
            detail=f'文件 {changed} · 新增 {count} · 重复 {dup} · 无效 {bad} · 预警 {len(fresh)}'
            if errors:detail+=' · 读取失败，下轮重试 '+', '.join(errors)
            status='已建基线' if baseline else ('部分失败' if errors else '检查完成')
            if fresh:
                frame=pd.DataFrame(fresh)
                if cfg['desktop']:
                    try:detail+=' · '+self.notifier(len(fresh),sum(r['stars']=='1' for r in fresh))
                    except Exception:detail+=' · 桌面通知失败，请查看预警中心'
                try:
                    safe=lambda v:"'"+v if isinstance(v,str) and re.match(r'^\s*[=+@-]',v) else v
                    frame.map(safe).to_csv(self.out/(batch+'.csv'),index=False,encoding='utf-8-sig')
                    summary=frame.groupby(['product','stars']).size().unstack(fill_value=0)
                    page='<meta charset="utf-8"><title>低星预警</title><style>body{font:16px/1.7 sans-serif;color:#153347;margin:5%}td,th{padding:10px;border:1px solid #ddd}table{border-collapse:collapse}</style>'
                    page+=f'<h1>新增低星评论 · {now()}</h1><p>本次 {len(frame)} 条，含 {int((frame.stars=="1").sum())} 条一星。按收到时间统计，非平台发布时间。</p>'
                    page+='<h2>各星级条数</h2>'+summary.to_html()+'<h2>待复核原文</h2>'+frame[['product','stars','date','review']].to_html(index=False)
                    (self.out/(batch+'.html')).write_text(page,encoding='utf8')
                    status='本地报告已生成'
                    if key and len(fresh)<=cfg['limit']:
                        try:status=self.analyze(batch,fresh,cfg,key)
                        except Exception as exc:status='AI 失败，保留本地报告 · '+type(exc).__name__
                    elif key:status='超过批次上限，仅本地报告'
                except Exception as exc:status='导出失败 · '+type(exc).__name__
            self.log(batch,detail,status)
            return status+'　'+detail
        finally:self.lock.release()

