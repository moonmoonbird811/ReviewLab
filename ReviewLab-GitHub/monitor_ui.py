import streamlit as st
import pandas as pd
from contextlib import closing
from datetime import datetime
from monitor import Monitor
from relay_credentials import get_key, MODEL

@st.cache_resource
def service():
    return Monitor().start()

def unread(m):
    with closing(m.open()) as c:
        return c.execute('SELECT COUNT(*) FROM alerts WHERE ack=0').fetchone()[0]

@st.fragment(run_every=10)
def badge():
    n=unread(service())
    if n:st.warning(f'🔔 {n} 条待处理低星评论')
    else:st.caption('预警中心 · 暂无未读提醒')

@st.fragment(run_every=10)
def panel():
    m=service()
    with closing(m.open()) as c:
        df=pd.read_sql_query('SELECT id,at,product,stars,dt,review,ack FROM alerts ORDER BY ack, id DESC',c)
        history=pd.read_sql_query('SELECT at,status,detail FROM runs ORDER BY id DESC LIMIT 30',c)
    waiting=df[df.ack==0]
    a,b,d=st.columns(3)
    a.metric('未处理',len(waiting))
    b.metric('其中一星',int((waiting.stars==1).sum()))
    running=m.config['enabled'] and m.thread.is_alive()
    d.metric('定时任务','运行中' if running else '已暂停')
    due=datetime.fromtimestamp(m.next_at).strftime('%H:%M:%S') if running and m.next_at else '—'
    st.caption(('正在处理本批次' if m.lock.locked() else '下次检查 '+due)+'　·　页面每 10 秒刷新')
    if len(waiting):
        newest=int(waiting.id.max())
        if st.session_state.get('notified')!=newest:
            st.toast(f'有 {len(waiting)} 条低星评论待复核',icon='🔔')
            st.session_state.notified=newest
        st.warning('优先核对一星评论。标记已处理后仍保留记录。')
        ids=st.multiselect('选择要标记的编号',waiting.id.tolist())
        if st.button('标记所选已处理',disabled=not ids):
            with closing(m.open()) as c,c:
                c.executemany('UPDATE alerts SET ack=1 WHERE id=?',[(int(i),) for i in ids])
            st.rerun()
        if st.button('标记当前全部已处理'):
            with closing(m.open()) as c,c:c.execute('UPDATE alerts SET ack=1 WHERE id<=?',(newest,))
            st.rerun()
    if not df.empty:
        df['ack']=df.ack.map({0:'待处理',1:'已处理'})
        df.columns=['编号','收到时间','商品','星级','评论日期','原文','状态']
        st.dataframe(df,hide_index=True,width='stretch')
    st.subheader('批次报告')
    files=sorted(m.out.glob('*.html'),reverse=True)
    if files:
        f=st.selectbox('选择报告',files,format_func=lambda x:x.stem)
        st.download_button('下载 HTML 报告',f.read_bytes(),f.name)
        if f.with_suffix('.csv').exists():
            st.download_button('下载本批低星 CSV',f.with_suffix('.csv').read_bytes(),f.stem+'.csv')
    else:st.caption('收到新低星评论后自动生成。')
    st.subheader('最近 30 次检查')
    history.columns=['执行时间','结果','明细']
    st.dataframe(history,hide_index=True,width='stretch')

def page():
    m=service()
    st.title('定时监控与差评预警')
    st.caption('监控本地 CSV 和 XLSX 文件。新增指首次入库，不代表 Amazon 刚发布。保持 Streamlit 服务运行，浏览器可以关闭。')
    st.code(str(m.inbox),language=None)
    st.download_button('下载监控模板',b'product,stars,review,date,url,review_id\r\n','monitor_template.csv')
    cfg=m.config.copy()
    intervals={1:'每分钟',5:'每 5 分钟',15:'每 15 分钟',60:'每小时',360:'每 6 小时',1440:'每 24 小时'}
    with st.expander('运行设置与自动 AI 分析',expanded=True):
        with st.form('monitor_settings'):
            on=st.checkbox('启用定时检查',cfg['enabled'])
            left,right=st.columns(2)
            freq=left.selectbox('检查间隔',list(intervals),index=list(intervals).index(cfg['seconds']//60),format_func=intervals.get)
            threshold=right.selectbox('预警范围',[1,2,3],index=cfg['threshold']-1,format_func=lambda x:f'≤ {x} 星')
            desktop=st.checkbox('Windows 桌面通知，仅显示数量',cfg['desktop'])
            model=MODEL
            cap=st.number_input('单批 AI 上限，超过后只生成本地报告',1,500,cfg['limit'])
            ai=st.checkbox('允许将新增低星评论发送给RelayRouter并自动调用双阶段分析',bool(m.secret))
            st.caption('自动分析使用本机后台凭据，按服务商标准计费。关闭后不再提交新批次。')
            if st.form_submit_button('保存并应用',type='primary'):
                key=get_key() if ai else ''
                if ai and not key:st.error('本机后台尚未配置分析服务')
                else:
                    m.configure(dict(enabled=on,seconds=freq*60,threshold=threshold,desktop=desktop,limit=cap,model=model),key if ai else '')
                    st.rerun()
    st.caption('历史文件请先暂停定时检查并保存，再放入文件，点击仅建基线。基线不会触发预警或 AI。')
    a,b=st.columns(2)
    if a.button('立即检查'):st.info(m.scan(force=True))
    if b.button('仅建基线',disabled=cfg['enabled']):st.info(m.scan(baseline=True,force=True))
    panel()

