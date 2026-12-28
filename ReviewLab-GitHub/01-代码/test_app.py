"""Run offline: python test_app.py. No remote requests, even with an environment key."""
import json,tempfile
from pathlib import Path
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import engine,report,io
def fake(req,timeout):
    payload=json.loads(req.data)
    rows=json.loads(payload['messages'][1]['content'])
    if isinstance(rows,dict):
        assert payload['messages'][0]['content']==report.PROMPT
        findings=[dict(topic=p['topic'],refs=[p['examples'][0]['id']],**{k:'模拟' for k in report.FIELDS}) for p in rows['priorities']]
        return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps({'findings':findings})}}],'usage':{'total_tokens':20}}).encode())
    assert set(rows[0])=={'id','product','review'}
    items=[dict(id=r['id'],translation='模拟翻译',evidence=r['review'][:6],sentiment='负面',labels=['连接配对'],severity='轻微',action='测试建议') for r in rows]
    return io.BytesIO(json.dumps({'choices':[{'message':{'content':json.dumps({'items':items})}}],'usage':{'total_tokens':10}}).encode())
def test():
    import os
    with patch('relay_credentials.get_key',return_value='mock'),tempfile.TemporaryDirectory() as tmp,patch('urllib.request.urlopen',side_effect=fake) as api:
        engine.DB=Path(tmp)/'cache.db'
        a=AppTest.from_file(str(Path(__file__).with_name('app.py')),default_timeout=25).run()
        assert not a.exception
        assert not a.sidebar.radio and not a.sidebar.slider and not a.sidebar.text_input
        a.main.button[0].click().run()
        assert not a.exception and not a.error and a.success
        calls=api.call_count
        assert calls==4 and a.session_state.report_data[1]
        a.main.button[0].click().run()
        assert not a.exception and not a.error and calls==api.call_count
        print('Mock batches, UI, Excel and cache OK:',calls)
        a.main.selectbox[0].select('1–3 星').run()
        assert int(a.metric[0].value)>0
        a.main.button[0].click().run()
        assert not a.exception and not a.error and a.success and a.session_state.report_data[1]
        a.main.button[1].click().run()
        assert not a.exception and not a.error
        print('Clean, filter and re-run OK')
if __name__=='__main__':test()
