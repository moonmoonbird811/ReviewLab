from pathlib import Path
import os, hashlib, io, re, time
import pandas as pd
import streamlit as st
import report
from engine import analyze,clean,CATEGORIES,DB

ROOT=Path(__file__).parent
st.set_page_config(page_title='面单观察室',layout='wide',page_icon='📦')
st.markdown("""<style>.block-container{max-width:1360px;padding-top:3rem}
[data-testid=stMetric]{border:1px solid #dae5e4;border-radius:15px;padding:14px;background:#f4faf9;color:#12384a}
h1,h2,h3{letter-spacing:-.02em}</style>""",unsafe_allow_html=True)
st.caption('REVIEW LAB   /   AMAZON US     •     热敏面单打印机')
import monitor_ui
monitor_ui.service()
with st.sidebar:
    monitor_ui.badge()
    monitor_open=st.toggle('定时监控与差评预警',key='show_monitor')
if monitor_open:
    monitor_ui.page()
    st.stop()
if st.sidebar.toggle('Amazon 官方评论主题查询',value=False):
    import amazon_topics
    amazon_topics.page()
    st.stop()
st.title('竞品与差评分析 · 双阶段报告')
with st.sidebar:
    st.header('报告与工具')
    st.download_button('下载 CSV 模板',(ROOT/'导入模板.csv').read_bytes(),'template.csv')
    if st.button('清空本地分析缓存'):
        DB.unlink(missing_ok=True)
        st.session_state.pop('result',None)
        st.session_state.pop('report_data',None)
        st.rerun()
from relay_credentials import get_key, MODEL
model=MODEL
key=get_key()
size=4
f=ROOT/'reviews.csv'
if not f.exists():f=ROOT/'demo.csv'
source='模拟演示' if f.name=='demo.csv' else '本地评论'
try:
    raw=pd.read_excel(f,dtype=str,keep_default_na=False) if f.name.lower().endswith('xlsx') else pd.read_csv(f,dtype=str,keep_default_na=False,encoding='utf-8-sig')
    df,bad,dup=clean(raw)
except Exception as e:
    st.error('导入失败，请检查文件编码、列名和格式。'+str(e)[:160]);st.stop()
if source=='模拟演示':st.info('当前为模拟演示。将自己的评论文件保存为项目目录下的 reviews.csv 后刷新。')
st.caption(f'输入 {len(raw)} 条　 /　无效 {bad}　 /　重复 {dup}　 /　有效 {len(df)}')
a,b=st.columns([2,1])
selected=a.multiselect('竞品组 · 留空选全部',sorted(df['product'].unique()))
scope=b.selectbox('星级范围',['全部含未知','1–3 星','1–2 星','仅 1 星'])
if selected:df=df[df['product'].isin(selected)]
if scope!='全部含未知':df=df[df.stars.isin(list('123'[:{'1–3 星':3,'1–2 星':2,'仅 1 星':1}[scope]]))]
if df.empty:st.warning('当前范围没有评论，请调整星级或竞品筛选。');st.stop()
a,b,c,d=st.columns(4)
a.metric('筛选后评论',len(df));b.metric('竞品组',df['product'].nunique());c.metric('一星评论',int(df.stars.eq('1').sum()));d.metric('星级未知',int(df.stars.eq('').sum()))
with st.expander('星级分布与原文检索',expanded=not bool(key)):
    distribution=pd.crosstab(df['product'],df.stars.replace('','未知'))
    if len(distribution)>12:
        st.caption('图表只显示当前样本量最大的 12 个商品组，按上方选择框可单独比较其他机型。')
        distribution=distribution.loc[distribution.sum(axis=1).nlargest(12).index]
    st.bar_chart(distribution,horizontal=True,height=min(580,120+len(distribution)*36))
    query=st.text_input('检索评论原文',placeholder='例如 bluetooth、driver、jam')
    matched=df[df.review.str.contains(query,case=False,regex=False)] if query else df
    st.caption(f'命中 {len(matched)} 条，展示前 100 条。检索仅用于浏览，下方按竞品和星级抽样。')
    st.dataframe(matched.head(100),hide_index=True,width='stretch',column_config={'url':st.column_config.LinkColumn('商品页',display_text='查看')})
    if source=='模拟演示':
        st.download_button('下载模拟样本',f.read_bytes(),'demo.csv')
st.subheader('选择本轮分析样本')
left,right=st.columns(2)
st.session_state.sample_limit=min(st.session_state.get('sample_limit',12),len(df))
limit=int(left.number_input('本轮最多分析条数',1,len(df),value=None,key='sample_limit'))
seed=int(right.number_input('随机种子 · 固定可复现',0,99999,42))
sample=df.sample(frac=1,random_state=seed)
sample=sample.assign(seq=sample.groupby('product').cumcount()).sort_values('seq',kind='stable').head(limit).drop(columns='seq').reset_index(drop=True)
sig=hashlib.sha256((source+model+sample.to_json()).encode()).hexdigest()
auto=st.checkbox('逐条分析完成后自动生成竞品与运营报告',value=True)
st.caption('第一阶段发送产品名和评论文本。第二阶段另发分组统计、复核标记与每个重点主题最多五条代表性原文及引文，可能产生额外费用。取消勾选可先复核。请确认已脱敏并有权使用。')
st.dataframe(sample,height=210,width='stretch',hide_index=True)
run_report=False
launch=st.button('开始分析',type='primary')
if launch and not key:
    st.error('本机后台未配置分析服务，请检查 ReviewLab 凭据。')
    st.stop()
if launch and key:
    bar=st.progress(0.0,text='正在检查缓存并分批请求模型…')
    try:
        t=time.perf_counter()
        result,usage=analyze(sample,key,model,size,bar.progress)
        usage['本轮秒数']=round(time.perf_counter()-t,2)
        st.session_state.result=(sig,result,usage)
        st.session_state.revision=st.session_state.get('revision',0)+1
        run_report=auto
    except Exception as exc:
        st.error((str(exc) if isinstance(exc,(RuntimeError,ValueError)) else '响应格式或本地缓存异常')+'。已完成批次保留，可再次运行。')
        st.stop()
    finally:bar.empty()
if 'result' not in st.session_state or st.session_state.result[0]!=sig:
    st.stop()
_,res,usage=st.session_state.result
st.success('　 · 　'.join(f'{k} {v}' for k,v in usage.items()))
st.subheader('第一阶段 · 评论分析与复核')
st.caption('修改最终标签后，下方统计同步更新。模型建议保留原始版本，复核后请导出再切换批次。')
edit=res[['product','stars','review','translation','evidence','sentiment','severity','action']].copy()
edit.insert(2,'最终标签',res.labels.map(list))
edit.insert(3,'已复核',False)
edited=st.data_editor(edit,disabled=list(res.columns),column_config={'最终标签':st.column_config.MultiselectColumn(options=CATEGORIES,width='medium')},hide_index=True,width='stretch',key=sig+str(st.session_state.revision))
out=res.copy()
out['最终标签']=edited['最终标签'].map(lambda x:list(dict.fromkeys(x)) if hasattr(x,'__iter__') and not isinstance(x,str) else [])
out['已复核']=edited['已复核']
out['来源']=source
counts=out.groupby('product').size()
long=out.explode('最终标签').dropna(subset=['最终标签'])
matrix=pd.crosstab(long['product'],long['最终标签']).reindex(index=counts.index,fill_value=0)
matrix.insert(0,'样本量',counts)
st.subheader('竞品对比')
st.caption('每条可命中多个主题。矩阵统计提及条数，提及率以本轮该产品样本量为分母。')
st.dataframe(matrix,width='stretch')
rates=matrix.iloc[:,1:].div(counts,axis=0).mul(100).round(1)
st.subheader('第二阶段 · 竞品分析与运营优化报告')
ctx=report.prepare(out,source,scope,seed,model)
rid=report.fingerprint(ctx)
manual=st.button('按当前复核结果生成报告',disabled=not key)
if manual or run_report:
    try:
        with st.spinner('汇总竞品差异、详情页建议和客服问答…'):
            findings,notice=report.generate(ctx,key)
            st.session_state.report_data=(rid,findings,notice)
    except Exception as exc:
        st.error((str(exc) if isinstance(exc,(RuntimeError,ValueError)) else '报告结构或缓存异常')+'。第一阶段数据仍可导出，请单独重试第二阶段。')
saved=st.session_state.get('report_data')
actions=[]
if saved and saved[0]==rid:
    _,actions,notice=saved
    st.caption(notice+' · 点击报告内的证据编号可跳转到原文。')
    st.download_button('下载完整报告 HTML · 可打印为 PDF',report.render(ctx,actions,notice).encode('utf-8'),'ReviewLab_report.html','text/html')
    for item in actions:
        with st.expander(item['topic']+'　'+' / '.join(item['refs'])):
            for title,field in zip(report.HEADS,report.FIELDS):
                st.text(title+'　'+item[field])
            for x in ctx['rows']:
                if x['id'] in item['refs']:st.text(x['id']+' · '+x['product']+' · '+x['review'])
else:
    st.info('暂无与当前标签、复核状态及样本匹配的报告，请点击上方按钮生成。')
out.insert(0,'证据编号',[x['id'] for x in ctx['rows']])
if not long.empty:
    st.bar_chart(long['最终标签'].value_counts(),horizontal=True,color='#078577')
    theme=st.selectbox('回查问题与建议',long['最终标签'].value_counts().index)
    for _,row in long[long['最终标签']==theme].iterrows():
        with st.expander(f"{row['product']} · {row.stars or '未知'} 星 · {row.severity}"):
            st.text(row.review);st.text('译文　'+row.translation);st.text('证据　'+row.evidence);st.text('模型建议　'+row.action)
            if re.match('^https?://',row.url):st.link_button('查看来源',row.url)
else:st.info('本轮无明确痛点。')
for col in ['labels','最终标签']:out[col]=out[col].map(lambda x:' | '.join(x))
def safe(v):
    return "'"+v if isinstance(v,str) and re.match(r'^\s*[=+@-]',v) else v
buf=io.BytesIO()
with pd.ExcelWriter(buf,engine='openpyxl') as writer:
    if actions:
        tasks=pd.DataFrame([[f['topic'],', '.join(f['refs'])]+[f[k] for k in report.FIELDS] for f in actions],columns=['主题','证据编号']+report.HEADS)
        tasks.map(safe).to_excel(writer,sheet_name='运营行动',index=False)
        sheet=writer.sheets['运营行动']
        sheet.freeze_panes='C2'
        for col in sheet.columns:sheet.column_dimensions[col[0].column_letter].width=40
    for name,frame in [('评论明细',out),('主题条数',matrix.reset_index()),('提及率百分数',rates.reset_index()),('运行记录',pd.DataFrame([dict(usage,模型=model,数据源=source,星级=scope,随机种子=seed)]))]:
        frame.map(safe).to_excel(writer,sheet_name=name,index=False)
        ws=writer.sheets[name];ws.freeze_panes='B2';ws.auto_filter.ref=ws.dimensions
        for col in ws.columns:ws.column_dimensions[col[0].column_letter].width=min(66,max(16,max(len(str(c.value)) for c in col)*1.5))
st.download_button('导出 Excel 分析报告',buf.getvalue(),'ReviewLab.xlsx')
st.download_button('导出复核明细 CSV',out.map(safe).to_csv(index=False).encode('utf-8-sig'),'review.csv')

