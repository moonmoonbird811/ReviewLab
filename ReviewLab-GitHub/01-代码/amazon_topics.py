"""Amazon US SP-API Customer Feedback, getItemReviewTopics."""
import json,os,re,urllib.request,urllib.error
from pathlib import Path
import pandas as pd
import streamlit as st

def load_example():
    return json.loads(Path(__file__).with_name('amazon_sample.json').read_text(encoding='utf8'))

def fetch(asin,token,sandbox=False):
    if not re.fullmatch('[A-Z0-9]{10}',asin):raise ValueError('请输入 10 位 ASIN')
    if not token.strip():raise ValueError('需要 Amazon LWA access token')
    host=('sandbox.' if sandbox else '')+'sellingpartnerapi-na.amazon.com'
    url=f'https://{host}/customerFeedback/2024-06-01/items/{asin}/reviews/topics?marketplaceId=ATVPDKIKX0DER&sortBy=MENTIONS'
    req=urllib.request.Request(url,headers={'x-amz-access-token':token.strip(),'User-Agent':'ReviewLab/1.0 (Language=Python)','Accept':'application/json'})
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args):return None
    try:
        with urllib.request.build_opener(NoRedirect).open(req,timeout=20) as r:data=json.load(r)
    except urllib.error.HTTPError as exc:
        raise ValueError(f'Amazon HTTP {exc.code}。请检查令牌、Brand Analytics 角色、站点与 ASIN 访问范围。') from None
    except (OSError,ValueError):raise ValueError('连接失败或响应无法解析，请稍后重试。') from None
    if not sandbox and data.get('asin')!=asin:raise ValueError('返回商品与请求不一致，已停止展示。')
    return data

def table(data,mode):
    rows=[]
    for k,label in [('negativeTopics','负面'),('positiveTopics','正面')]:
        for item in data.get('topics',{}).get(k,[]) or []:
            m=item.get('asinMetrics') or {}
            rows.append({'来源':mode,'返回 ASIN':data.get('asin'),'方向':label,'主题':item.get('topic'),
                '提及次数':m.get('numberOfMentions'),'出现比例 %':m.get('occurrencePercentage'),
                '星级影响':m.get('starRatingImpact'),'评论片段':' / '.join(item.get('reviewSnippets') or [])})
    return pd.DataFrame(rows)

def page():
    st.title('Amazon 美国站 · 官方评论主题')
    st.caption('Customer Feedback API  /  getItemReviewTopics　·　每周更新，主题和片段不等于逐条评论。')
    mode=st.radio('数据来源',['官方样例（离线）','静态沙箱','生产环境'],horizontal=True)
    if mode.startswith('官方'):
        data=load_example()
    else:
        sandbox=mode=='静态沙箱'
        asin=st.text_input('请求 ASIN','B08PD3JNPF' if sandbox else 'B01MA3EYC5',disabled=sandbox).strip().upper()
        key=st.text_input('Amazon LWA access token',type='password',key='amazon_'+mode,placeholder='仅用于 Amazon，请勿填写大模型密钥') or os.getenv('SP_API_SANDBOX_TOKEN' if sandbox else 'SP_API_ACCESS_TOKEN','')
        if not key:st.info('沙箱和生产环境均要求 Amazon 授权。可切换至官方样例体验。')
        if st.button('查询 Amazon',disabled=not key,type='primary'):
            st.session_state.pop('amazon_result',None)
            try:st.session_state.amazon_result=(mode,asin,fetch(asin,key,sandbox))
            except ValueError as err:st.error(str(err))
        saved=st.session_state.get('amazon_result')
        if not saved or saved[:2]!=(mode,asin):return
        data=saved[2]
    if mode!='生产环境':st.warning('固定示例为 LANTEFUL 鞋架，不能用来判断热敏打印机的实际表现。')
    st.text(data.get('itemName',''))
    dates=data.get('dateRange') or {}
    st.caption(f"返回 ASIN {data.get('asin')}　|　{str(dates.get('startDate'))[:10]} 至 {str(dates.get('endDate'))[:10]}")
    df=table(data,mode)
    if df.empty:st.info('未返回可用主题。');return
    left,right=st.columns(2)
    left.metric('负面主题',int((df['方向']=='负面').sum()))
    right.metric('正面主题',int((df['方向']=='正面').sum()))
    st.dataframe(df.drop(columns=['来源','返回 ASIN','评论片段']),width='stretch',hide_index=True)
    for _,row in df.iterrows():
        with st.expander(row['方向']+' · '+row['主题']):st.text(row['评论片段'] or '无片段')
    st.download_button('导出主题 CSV',df.to_csv(index=False).encode('utf-8-sig'),mode+'_topics.csv')
    st.download_button('导出原始 JSON',json.dumps(data,ensure_ascii=False,indent=2).encode(),mode+'_response.json')
    st.link_button('查看官方接口模型','https://github.com/amzn/selling-partner-api-models/blob/main/models/customer-feedback-api-model/customerFeedback_2024-06-01.json')
