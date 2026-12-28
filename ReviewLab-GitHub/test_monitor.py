import tempfile,time,threading,shutil
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from monitor import Monitor
from test_app import fake
import engine, pandas as pd
from contextlib import closing

with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)
    engine.DB=p/'ai.db'
    event=threading.Event()
    calls=[]
    def notice(n,u):
        calls.append((n,u));event.set();return 'test'
    m=Monitor(p,notice)
    def drop(file,data):
        f=m.inbox/file
        f.write_text('product,stars,review,date,url,review_id\n'+data,encoding='utf8')
        return f
    drop('old.csv','A,1,old,,,x')
    m.scan(True,True)
    assert not calls
    f=drop('new.csv','A,1,old,,,x\nA,1,bad,,,b\nA,2,lag,,,c\nA,5,good,,,d\nA,9,invalid,,,e')
    m.configure(dict(seconds=1))
    m.start()
    try:
        assert event.wait(8)
        time.sleep(1.2)
        assert calls==[(2,1)] and len(list(m.out.glob('*.html')))==1
    finally:
        m.stop.set();m.wake.set();m.thread.join(5)
    m=Monitor(p,notice)
    shutil.copy(f,m.inbox/'repeat.csv')
    m.scan(force=True)
    assert len(calls)==1
    m.configure(dict(seconds=300,enabled=False,threshold=2),'mock')
    pd.DataFrame([dict(product='B',stars=s,review='test'+str(s)) for s in (2,3)]).to_excel(m.inbox/'sample.xlsx',index=False)
    with patch('urllib.request.urlopen',side_effect=fake) as api:
        print(m.scan(force=True))
        assert api.call_count==2
    assert calls==[(2,1),(1,0)]
    with closing(m.open()) as c:
        assert c.execute('select count(*) from alerts').fetchone()[0]==3
    drop('fail.csv','X,1,broken,,,f')
    with patch('urllib.request.urlopen',side_effect=RuntimeError('test')):
        assert 'AI 失败' in m.scan(force=True)
    assert len(list(m.out.glob('*.html')))==3
    assert not Monitor(p).secret
    import monitor_ui
    with patch.object(monitor_ui,'service',return_value=m):
        a=AppTest.from_file(str(Path(__file__).with_name('app.py')),default_timeout=20).run()
        a.toggle[0].set_value(True).run()
        assert not a.exception and a.metric[0].value=='4'
        next(x for x in a.button if x.label=='标记当前全部已处理').click().run()
        assert not a.exception and a.metric[0].value=='0'
    print('Timer, baseline, dedup, restart, threshold, notification, AI, fallback, UI passed')

