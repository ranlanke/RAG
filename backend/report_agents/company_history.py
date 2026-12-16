"""Chapter 3: dated corporate events and growth supported by comparable data.

No company-specific milestones or template conclusions are embedded here.
Original-currency amounts, proposals/completions and reporting periods remain
separate. Registration details and control claims belong in chapter 2.
"""
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from difflib import SequenceMatcher
from urllib.parse import urlparse

from .company_governance import cited_evidence_ids
from .company_governance import (
    EID, _cell, _filing_period, _period_rank, _primary_filing,
    _table, compact, get, read_fields, refs,
)
from .report_prompts import _company_fact_has_trusted_target_anchor
from .company_text import match_text
from .company_evidence import source_body

TITLE = '历史沿革与成长质量'
HEADINGS = ('关键沿革与业务发展时间线', '成长质量核对', '历史遗留事项', '核验重点')
VERSION = 'company-history-v2-local-subject'
DATE = re.compile(r'(20\d{2}|19\d{2})年(?:(\d{1,2})月)?(?:(\d{1,2})日)?')
METRICS = ('营业收入','归属于上市公司股东的净利润','经营活动产生的现金流量净额')
EVENT_WORDS = re.compile(r'整体改制|改制设立|更名|收购|并购|增资|减资|回购|注销|增发|发行|配售|转增|送红股|上市(?!公司|规则|管理)|投产|量产|停产|停止生产|成立|设立|签署|发布|推出|上线')
RULE = re.compile(r'应当|不得|可以|有权|如发生|若发生|候选|假设|承诺函|竞业承诺|《不竞争承诺》|详情请见|公告编号')
NON_EVENT = re.compile(r'上市规则|上市管理|公司法|制订本章程|制定本章程|本所接受|特聘法律顾问|注册简称|本次注册|法律意见|榜单|排行榜|排名第|位列|荣获|论文|发表|研究论文|发布于|披露于|财务报表主要项目|合同负债|预收购房款|上市发行人董事进行证券交易|证券及期货条例第|概无[^。]{0,180}(?:权益|淡仓)')
PENDING = re.compile(r'拟|计划|预计|将于|尚未|尚待|待完成|不超过|意向|签署|签订|达成协议')
AMOUNT = r'[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}'
# “公司” inside another legal name (e.g. 有限责任公司成立) is not an
# issuer pronoun. Document ownership alone cannot resolve a paragraph owner.
ISSUER_PRONOUN = r'本公司(?!子公司)|本集团(?!子公司)|(?<![\u4e00-\u9fffA-Za-z])公司'


def accounting_background(text):
    """Accounting rules and measurement definitions are not issuer actions."""
    value=compact(text)
    return bool(re.search(r'财务报表的编制基础|财务报表按照财政部|信息披露编报规则|金融资产的分类|债务工具.*是指|合同现金流量特征与基本借贷安排相一致|交易性金融负债为纳入合并范围|公允价值变动.*计入当期损益',value))


def non_issuer_event_context(text):
    """Match script variants without rewriting the archived event quotation."""
    value=match_text(text)
    publication=re.search(r'(?:年度|半年度|季度|社会责任|可持续发展)报告(?:全文|摘要)?(?:的)?(?:发布|披露)日期|(?:发布|披露)(?:了|的)?[《“"]?(?:20\d{2}年)?(?:年度|半年度|季度|社会责任|可持续发展)报告',value)
    return bool(NON_EVENT.search(value) or accounting_background(value) or publication
                or re.search(r'引用日期|参考资料|参考文献|\[\s*引用|常见问题|成立于哪|成立年份[：:]|[?？]|(?:行为|主张|事实|罪名)[^。；]{0,30}成立|法院[^。；]{0,180}(?:认定|判决)|本版第\d+版|星期[一二三四五六日天].{0,20}(?:版|天气)|自本公司成立以来实施|都可能被授予|(?:现任|时任)[^。；]{0,35}(?:董事|首席|总裁)',value)
                or re.search(r'子公司|附属公司|参股公司|联营公司|(?:本公司|本集团)(?:的)?下属',value))


def _date(text, event=True):
    text=_normalize_year(text)
    dates=[m for m in DATE.finditer(text) if m.start()==0 or text[m.start()-1] not in '-—至']
    dates=[m for m in dates if not re.match(r'[\s）)]*(?:的?总股本|的?股本|为基数)',text[m.end():])]
    dates=[m for m in dates if m[2] or not re.match(r'(?:度(?![，,]?(?:本集团|本公司|公司))|限制性股票|股票期权|个人业绩|绩效)',text[m.end():])]
    dates=[m for m in dates if not re.search(r'目标|愿景|规划',text[m.end():m.end()+14])]
    if not dates:
        return ''
    # Approval, signing, announcement and closing may all occur on different
    # dates. Prefer a date attached to the stated action, never publication.
    chosen=[]
    for i,m in enumerate(dates):
        clause=text[m.end():dates[i+1].start() if i+1<len(dates) else len(text)]
        if (EVENT_WORDS.search(clause) or re.search(r'实施完成|实施完毕|完成|召开|审议通过',clause)) and not re.match(r'[^，。；]{0,45}(?:核准|批准|披露|公告)',clause):
            chosen.append(m)
    if not chosen and re.search(r'(?:并于|于)\d{1,2}月\d{1,2}日[^。]{0,20}上市',text):
        return ''  # Execution year omitted; do not substitute approval date.
    if event and not chosen:
        return ''  # A scheme/cohort year alone does not date the issuer action.
    m=max(chosen or dates,key=lambda x:(bool(x[3]),bool(x[2]),x.start())) if event else dates[0]
    y,month,day=m.groups()
    return y+('-'+month.zfill(2) if month else '')+('-'+day.zfill(2) if day else '')


def _normalize_year(text):
    digits=dict(zip('〇零一二三四五六七八九','00123456789'))
    return re.sub(r'[一二三四五六七八九〇零]{4}年',lambda m:''.join(digits[c] for c in m[0][:-1])+'年',text)


def _event_kind(text):
    text=match_text(text)
    if re.search(r'整体改制|改制设立|变更设立',text):
        return '工商沿革'
    if re.search(r'更名|成立|设立',text) and not re.search(r'发行|配售|上市|收购|发布|推出|量产|投产',text):
        return '工商沿革'
    return '资本事项' if re.search(r'增资|减资|回购|注销|增发|发行|配售|转增|送红股|证券交易所|联交所|[AH]\s*股|募资|募集',text) else '业务动作'


def _event_status(text):
    text=match_text(text)
    # Signature is a completed signing action, not completed acquisition or
    # funding. Do not let the word "完成" elsewhere erase that distinction.
    # A restriction on an employee's shares is not the completion status of
    # the board's repurchase decision.
    text=re.sub(r'尚未解除限售|尚未行权|未解除限售','',text)
    text=re.sub(r'员工持股计划|股权激励计划|股票期权激励计划|限制性股票激励计划','相应制度',text)
    if re.search(r'尚未|尚待|未完成',text):
        return '尚未完成'
    if re.search(r'提议|提议以|提出.{0,25}(?:利润分配|分红|派发)',text):
        return '计划／拟议'
    if re.search(r'拟|计划|预计|将于|将凭借|将逐步|并将|意向|不超过',text):
        return '计划／拟议'
    if re.search(r'签署|签订|达成协议',text) and not re.search(r'交割完成|完成交割|收购完成|完成收购|资金到账|配售完成',text):
        return '已签约／完成待核验'
    if re.search(r'审议通过|决议通过',text) and not re.search(r'实施完[毕成]|已实施|已完成|完成交割|资金到账',text):
        return '已决议／执行待核验'
    if re.search(r'核准|批准|同意',text) and not re.search(r'完成|注册登记|营业执照|在[^。]{1,35}(?:交易所|联交所)上市|于[^。]{1,30}上市',text):
        return '已核准／落地待核验'
    return '原文记载已发生'


def financial_rows(raw, period):
    """Read explicit current/prior headers, including flattened filing tables."""
    records=[]
    columns=None
    for line in raw.splitlines():
        if not line.strip().startswith('|'):
            if line.strip():
                columns=None
            continue
        cells=[c.strip() for c in line.strip().strip('|').split('|')]
        labels=[re.sub(r'\s+','',c) for c in cells]
        years=[(i,c) for i,c in enumerate(labels) if re.fullmatch(r'20\d{2}年',c)]
        current=next((i for i,c in enumerate(labels) if c in {'本报告期','本期','本年度'}),None)
        prior=next((i for i,c in enumerate(labels) if c in {'上年同期','上期','上年度'}),None)
        if len(years)>=2:
            ordered=sorted(years,key=lambda x:x[1],reverse=True)
            current,prior=ordered[0][0],ordered[1][0]
        if current is not None and prior is not None:
            change=next((i for i,c in enumerate(labels) if '增减' in c or '同比' in c),None)
            columns=(current,prior,change)
            continue
        label=re.fullmatch(r'('+ '|'.join(map(re.escape,METRICS))+r')[（(]([^）)]+)[）)]',cells[0]) if cells else None
        if not columns or not label or max(i for i in columns if i is not None)>=len(cells):
            continue
        current,prior,change=columns
        if not all(re.fullmatch(r'[-+]?\d[\d,]*(?:\.\d+)?',cells[i]) for i in (current,prior)):
            continue
        yoy=cells[change] if change is not None and re.fullmatch(r'[-+]?\d+(?:\.\d+)?%',cells[change]) else ''
        records.append(dict(metric=label[1],value=cells[current],previous_value=cells[prior],unit=label[2],yoy=yoy,period=period))
    if records:
        return records
    # Flattened PDFs have no cell boundaries. Require the exact two-year
    # header and two-decimal amounts; otherwise leave a gap rather than guess.
    text=re.sub(r'\s+','',raw)
    header=re.search(r'(20\d{2})年(20\d{2})年本年比上年增减(?:20\d{2}年)?',text)
    if not header or int(header[1])<=int(header[2]):
        return []
    table=text[header.end():header.end()+2600]
    for metric in METRICS:
        match=re.search(re.escape(metric)+r'[（(]([^）)]+)[）)]('+AMOUNT+r')('+AMOUNT+r')([-+]?\d+(?:\.\d+)?%)',table)
        if match:
            records.append(dict(metric=metric,unit=match[1],value=match[2],previous_value=match[3],yoy=match[4],period=period))
    return records


def _issuer_hosts(sources, target):
    from .company_issuer_identity import issuer_hosts
    return issuer_hosts(sources,target)


def _heading_events(raw):
    """Bind a bullet only to the adjacent year heading, never the year nav."""
    year='';headings=set();emitted=False
    for line in raw.splitlines():
        line=line.strip()
        if line.startswith('#') and not re.fullmatch(r'#{1,6}\s*(?:19|20)\d{2}年?',line):
            # Responsive sites often repeat a mobile timeline with missing
            # headings. Do not bind those bullets to a previous desktop year.
            heading=re.sub(r'^#+\s*','',line)
            if emitted and heading in headings:break
            headings.add(heading);year='';continue
        match=re.fullmatch(r'(?:#{1,6}\s*)?((?:19|20)\d{2})(?:年)?',line)
        if match:
            year=match[1];continue
        if not year or not re.match(r'^[•●·*-]\s*\D',line):continue
        # PDF/HTML extractors can collapse several bullets into one line.
        # Split actual bullet glyphs, never a hyphen inside a product version.
        for value in re.split(r'[•●·]',re.sub(r'^[•●·*-]\s*','',line)):
            value=value.strip()
            if not 5<=len(value)<=200 or re.search(r'目标|愿景|承诺|荣获|榜单|\bmax\b',value,re.I):continue
            if re.search(r'有限公司.{0,20}上市',value):continue
            if re.search(r'进入|下线|成立|创立|投产|量产|发布|推出|停止|上市|交付|建成|落成|合作|收购|首次发售',value):
                emitted=True
                yield year,value


def _release_topics(text):
    """Keep generations/versions distinct when comparing release dates."""
    pattern=r'(?:第[一二三四五六七八九十\d]+代)?[A-Z]{2,10}(?:-[A-Za-z0-9]+)?(?:\s*\d+(?:\.\d+)*)?'
    return {re.sub(r'\s+','',m[0]) for m in re.finditer(pattern,text)
            if (m.start()==0 or not text[m.start()-1].isascii() or not text[m.start()-1].isalnum())}


def _event_family(record):
    """Selection diversity only: do not merge facts or their evidence."""
    text=record['fact']
    if re.search(r'转增|送红股|送股',text):return '资本分配'
    if re.search(r'发行.{0,30}债券|债券.{0,30}发行',text):return '债券发行'
    if re.search(r'首次.{0,20}(?:发行|发售)|交易所.{0,15}上市|联交所.{0,5}上市',text) and not re.search(r'增发|非公开发行',text):
        return '上市发行-H' if re.search(r'H\s*股|香港|联交所',text) else '上市发行-A' if re.search(r'A\s*股|深圳|深交所',text) else '上市发行'
    if re.search(r'配售|增发|募资|募集|非公开发行',text):return '外部融资'
    if re.search(r'减资|回购|注销',text):return '回购减资'
    if re.search(r'停止|停产|退出',text):return '业务退出'
    if re.search(r'收购|并购',text):return '业务并购'
    if re.search(r'合资|合作',text):return '业务合作'
    if re.search(r'投产|量产|下线|交付',text):return '生产交付'
    if re.search(r'发布|推出',text):return '产品技术'
    return record['event_type']


def _select_events(rows,quota):
    # Prefer exact execution dates over coarse issuer website years. Keep a
    # first milestone and diverse recent actions before filling spare slots.
    if not rows:return []
    primary=[r for r in rows if r['source_rank']==max(x['source_rank'] for x in rows)]
    first_year=min(r['period'][:4] for r in primary)
    first=max((r for r in primary if r['period'].startswith(first_year)),
              key=lambda r:(len(r['period']),r['status']=='原文记载已发生'))
    selected=[first];families={_event_family(first)}
    recent=sorted(primary,key=lambda r:(r['period'],len(r['period']),bool(re.search(r'所得.*净额|募集.*净额|发行价|发行价格',r['fact']))),reverse=True)
    # Execution and decision are different facts; favor executed actions for
    # the limited summary, retaining incomplete status for any selected plan.
    recent.sort(key=lambda r:bool(re.search(r'待核验|拟议|尚未',r['status'])))
    for row in recent:
        if len(selected)>=quota:break
        if _event_family(row) not in families:
            selected.append(row);families.add(_event_family(row))
    for row in recent:
        if len(selected)>=quota:break
        # A year-only website entry adds no date detail to the same action.
        if any(row['period'][:4]==old['period'][:4] and _event_family(row)==_event_family(old) for old in selected):continue
        selected.append(row)
    return selected


def build_history_package(cleaned, target, sources=None, *, governance=None, limit=38000):
    by_url={str(get(s,'url')):s for s in sources or []}
    by_source=defaultdict(list)
    for f in cleaned.get('facts') or []:
        if isinstance(f,dict) and EID.fullmatch(str(f.get('evidence_id') or '')):
            by_source[str(f.get('source_url') or '')].append(f)
    records=[];counts=Counter();seen={}
    issuer_hosts=_issuer_hosts(sources,target)

    def add(card,kind,text,*,period='',source_rank=1,**fields):
        text=re.sub(r'\s+',' ',text).strip()
        if kind=='event':
            text=re.split(r'[，,](?=充分体现|创下|率先实现|构建了|通过更有温度|推动长期|赢得市场|彰显)',text)[0]
        if not 4<=len(text)<=650:
            counts['oversize_or_empty_claim']+=1
            return
        record=dict(kind=kind,fact=text,evidence_quote=text,evidence_scope='target_direct',
                    evidence_id=card['evidence_id'],evidence_ids=[card['evidence_id']],source_url=card.get('source_url',''),
                    source_title=card.get('source_title',''),period=period,source_rank=source_rank,**fields)
        key=json.dumps({k:v for k,v in record.items() if k not in {'evidence_id','evidence_ids','source_url','source_title','source_rank'}},ensure_ascii=False,sort_keys=True)
        if key in seen:
            if card['evidence_id'] not in seen[key]['evidence_ids']:
                seen[key]['evidence_ids'].append(card['evidence_id'])
            counts['duplicate_claim']+=1
            return
        seen[key]=record;records.append(record)

    # The admitted registry founding date is a historical start point. Do not
    # reproduce the whole chapter-2 table or infer capital contribution status.
    for r in (governance or {}).get('facts',[]):
        if r['kind']=='registry' and r['field']=='成立日期':
            add(r,'event',target+'登记成立日期为'+r['value']+'。',period=r['value'],source_rank=3,
                event_type='工商沿革',status='登记记录')

    def source_priority(item):
        src=by_url.get(item[0]);meta=get(src,'source_metadata',{}) or {}
        return 0 if _primary_filing(src,target) or get(src,'source_type') in {'official','filing'} or (meta.get('quality') or {}).get('source_type') in {'official','filing'} else 1

    for url,cards in sorted(by_source.items(),key=source_priority):
        src=by_url.get(url);raw,origin=source_body(src)
        if not raw:
            continue
        if origin=='discovery_summary':
            counts['discovery_summary_excluded']+=1;continue
        meta=get(src,'source_metadata',{}) or {}
        if meta.get('entity_validation') in {'rejected','related_entity_context','ambiguous'}:
            counts['rejected_source']+=1;continue
        primary=_primary_filing(src,target)
        host=(urlparse(url).hostname or '').lower().removeprefix('www.')
        issuer_site=host in issuer_hosts
        eligible=[f for f in cards if f.get('eligible_for_report') is not False
                  and f.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'}
                  and f.get('source_entity_validation')!='rejected'
                  and ((f.get('evidence_scope','target_direct') in {'','target_direct'} and _company_fact_has_trusted_target_anchor(f,target))
                       or ((primary or issuer_site) and f.get('claim_type')=='source_excerpt' and f.get('evidence_scope') in {'target_direct','industry_context','related_entity_context'}))]
        if not eligible:
            counts['no_admissible_card']+=1;continue
        f=eligible[0]
        authority=primary or issuer_site or get(src,'source_type') in {'official','filing'} or (meta.get('quality') or {}).get('source_type') in {'official','filing'}
        rank=3 if authority else 1
        period=_filing_period(src)
        # Issuer hosting authenticates ownership, not document genre. ESG,
        # annual reports and policy PDFs contain standalone future-year
        # headings too; they are not website history timelines.
        timeline_page=issuer_site and not urlparse(url).path.lower().endswith('.pdf') and not meta.get('document_pages') and not re.search(r'--- PDF page \d+ ---',raw)
        if timeline_page:
            for year,value in _heading_events(raw):
                add(f,'event',value,period=year,source_rank=rank,
                    event_type='资本事项' if '交易所上市' in value else '创业起点（公司自述）' if re.search(r'创立|创业|成立.*起步',value) else '业务动作',
                    status='官网沿革记载（公司自述）',date_basis='year_heading')
        if period:
            financial=financial_rows(raw,period)
            if primary and not financial:
                # Reuse the same original-page/header/unit checks as chapter
                # 12; integer 千元 tables must not become a false data gap.
                from .company_assessment import financial_observations
                financial=[{k:r[k] for k in ('metric','source_metric','value','previous_value','unit','currency','yoy','yoy_basis','period','page','cutoff','statement_scope','source_translation_note') if k in r}
                           for r in financial_observations(src,{'entity':target})]
            for metric in financial:
                currency=metric.get('currency') if metric.get('currency') in {'人民币','港元','美元'} else ''
                quote=f"{metric.get('source_metric') or metric['metric']}（{currency}{metric['unit']}）：本期{metric['value']}，上年同期{metric['previous_value']}"+(f"，同比{metric['yoy']}。" if metric['yoy'] else '。')
                add(f,'performance',quote,source_rank=rank,**metric)
        # Only bounded, explicit issuer actions become milestones. Personal
        # resumes, legal permissions and subsidiary histories remain excluded.
        text=re.sub(r'--- PDF page \d+ ---',' ',raw)
        text=re.sub(r'(?:網站|网站|网址|網址|Website)\s*[:：]\s*https?://[^\s|<>）)]+','',text,flags=re.I)
        prose=re.split(r'(?<=[。！？])\s*',text)
        for pos,sentence in enumerate(prose):
            # An IPO subsection can put quantity/price in one sentence and
            # listing date in the next. Keep the adjacent issuer statements
            # together instead of claiming the issue price is unavailable.
            if pos and re.search(r'公司.{0,40}发行.{0,70}上市',re.sub(r'\s+','',sentence)):
                previous=prose[pos-1]
                if len(previous)<300 and re.search(r'公司首次.{0,40}发行',previous) and re.search(r'发行价格',previous):
                    sentence=previous+sentence
            # A website's undelimited navigation/field list can precede its
            # first prose sentence. Strip that prelude only when the remaining
            # paragraph is a complete dated issuer action. PDF paragraph wraps
            # inside a sentence must never create incomplete milestones.
            if len(sentence)>550:
                paragraphs=re.split(r'\n\s*\n',sentence)
                starts=[i for i,p in enumerate(paragraphs) if DATE.search(_normalize_year(p)) and EVENT_WORDS.search(p)
                        and re.search(r'本公司|本集团|公司',p) and len(p)<500]
                if starts:sentence='\n\n'.join(paragraphs[starts[-1]:]).strip()
            sentence=re.sub(r'\s+',' ',sentence).strip()
            sentence=re.sub(r'(?<=[\u4e00-\u9fff\d])\s+(?=[\u4e00-\u9fff\d])','',sentence)
            action_start=re.search(r'20\d{2}年(?:度)?(?:\d{1,2}月(?:\d{1,2}日)?)?[，,]?(?:本集团|本公司|公司)(?:合计回购|已完成|完成|以|发行|签署)',sentence)
            if action_start and re.search(r'财务报表|资产负债表|主要会计数据|本年增加|本年减少',sentence[:action_start.start()]):
                # Financial-note page furniture and preceding balance tables
                # are retained in source storage, never as the action's date.
                sentence=sentence[action_start.start():]
            sentence=re.sub(re.escape(target)+r'\s*20\d{2}年(?:半年度|年度|第[一三]季度)报告(?:全文|摘要)?\d{0,3}','',sentence)
            sentence=re.sub(r'^\d{1,3}(?=前述|本公司|本集团|公司)','',sentence)
            sentence=re.sub(r'\[\d+(?:-\d+)?\]','',sentence)
            sentence=re.split(r'[，,](?=(?:19|20)\d{2}年(?:位居|荣获|获评|排名))',sentence)[0]
            if '每股收益' in sentence and '注：' in sentence:
                sentence=sentence.rsplit('注：',1)[-1]
            if not 10<=len(sentence)<=550 or not DATE.search(_normalize_year(sentence)) or not EVENT_WORDS.search(sentence):
                continue
            if RULE.search(sentence) or non_issuer_event_context(sentence) or re.search(r'用户查询|若你需要|先生|女士|工作经历|任职经历|前10名股东|上述股东|□||☑',sentence):
                continue
            if accounting_background(sentence) or ('该项收购' in sentence and len(sentence)<100):
                continue
            if sentence.count('《')>3 or sentence.count('》')>3:
                counts['layout_noise']+=1;continue
            if re.search(re.escape(target)+r'公开发行20\d{2}年公司债券.{0,15}募集说明书',sentence):
                counts['layout_noise']+=1;continue
            if '|' in sentence or 'http' in sentence or re.search(r'第[一二三四五六七八九十]+节',sentence):
                continue
            anchor=re.search(ISSUER_PRONOUN+r'(?:于|在|首次|成立|增发|向|[，,])',sentence)
            if compact(target) not in compact(sentence) and not (authority and anchor):
                counts['no_local_issuer_subject']+=1
                continue
            action=re.search(r'(?:'+re.escape(target)+r'|'+ISSUER_PRONOUN+r').{0,180}(?:整体改制|变更设立|更名|收购|并购|增资|减资|回购|注销|增发|发行(?!在外)|发售|配售|转增|送红股|上市(?!公司|规则|管理)|投产|量产|停止生产|成立|设立|签署|发布|推出|上线)',sentence)
            if not action:
                continue
            if re.search(r'(?:主办方|主办单位|承办方|协办方|出版方|发布单位)[：:\s]*$',
                         match_text(sentence[max(0,action.start()-15):action.start()])):
                counts['publisher_or_host_not_action_subject']+=1
                continue
            if re.search(r'子公司|附属公司|参股公司|联营公司',sentence):
                continue
            date=_date(sentence)
            if date:
                add(f,'event',sentence,period=date,source_rank=rank,event_type=_event_kind(sentence),status=_event_status(sentence))
        # Atomic excerpts can retain source line breaks that prose splitting
        # misses. Verify the quote and all figures before admitting the claim.
        for atom in eligible:
            if atom.get('claim_type') in {'source_excerpt','structured_field'}:
                continue
            claim=str(atom.get('fact') or '');quote=str(atom.get('evidence_quote') or '')
            if not quote or compact(quote) not in compact(raw) or RULE.search(claim):
                continue
            if not set(re.findall(r'\d+(?:\.\d+)?',claim))<=set(re.findall(r'\d+(?:\.\d+)?',quote)):
                continue
            date=_date(claim)
            if date and EVENT_WORDS.search(claim) and re.search(re.escape(target)+r'|本公司|本集团',claim):
                if not re.search(r'行业|先生|女士',claim) and not non_issuer_event_context(claim):
                    add(atom,'event',claim,period=date,source_rank=rank,event_type=_event_kind(claim),status=_event_status(claim))
            if re.search(r'历史遗留|未决诉讼|权属纠纷|历史债务|违规担保',claim) and re.search(r'判决|立案|收到|发生|承担',claim):
                add(atom,'legacy',claim,period=date or str(atom.get('date') or ''),source_rank=rank)
    events=sorted([r for r in records if r['kind']=='event'],key=lambda r:(-r['source_rank'],r['period']))
    dedup=[]
    for r in events:
        if any(r['period']==old['period'] and r['event_type']==old['event_type'] and r['status']==old['status']
               and set(re.findall(r'\d+(?:\.\d+)?',r['fact']))==set(re.findall(r'\d+(?:\.\d+)?',old['fact']))
               and SequenceMatcher(None,compact(r['fact']),compact(old['fact'])).ratio()>.78 for old in dedup):
            counts['near_duplicate_event']+=1;continue
        dedup.append(r)
    topic_events=defaultdict(list)
    for r in dedup:
        if '发布' in r['fact']:
            for token in _release_topics(r['fact']):
                topic_events[token].append(r)
    time_conflicts=[];conflict_events=[]
    for token,rows in topic_events.items():
        years={r['period'][:4] for r in rows}
        if len(years)>1 and len(years)<=3 and any(r.get('date_basis')=='year_heading' for r in rows):
            chosen_rows=[]
            for year in sorted(years):
                row=next(r for r in rows if r['period'].startswith(year))
                row['status']='来源时点差异待核验'
                chosen_rows.append(row)
            conflict_events+=chosen_rows
            time_conflicts.append({'topic':token,'periods':sorted(years),
                                   'evidence_ids':list(dict.fromkeys(e for r in chosen_rows for e in r['evidence_ids']))})
    # Balance start points, business milestones and recent capital actions.
    chosen=[]
    for event_type,quota in [('工商沿革',2),('创业起点（公司自述）',1),('业务动作',8),('资本事项',7)]:
        rows=[r for r in dedup if r['event_type']==event_type]
        if event_type=='工商沿革':
            registrations=[r for r in rows if r['status']=='登记记录']
            # A year/month-only description of the same incorporation adds
            # no event when its precise registry date is already available.
            # Conflicting dates and subsequent legal-form changes stay visible.
            def redundant_formation(row):
                text=match_text(row['fact'])
                formation=re.search(r'成立于|创立于|(?:'+re.escape(match_text(target))+r'|本公司)[^。]{0,35}成立',text)
                local_date=re.search(r'(?:成立于|创立于)\s*(\d{4})年(?:\s*(\d{1,2})月)?',text)
                formation_period=(local_date[1]+('-'+local_date[2].zfill(2) if local_date[2] else '')) if local_date else row['period']
                return (row['status']!='登记记录' and formation and not re.search(r'改制|变更|更名',text)
                        and any(r['period'].startswith(formation_period) and r['source_rank']>=row['source_rank'] for r in registrations))
            rows=[r for r in rows if not redundant_formation(r)]
            rows.sort(key=lambda r:(bool(re.search(r'核准|拟议|签约',r['status'])),-r['source_rank'],
                                    0 if r['status']=='登记记录' or '营业执照' in r['fact'] else 1,r['period']))
            chosen+=rows[:quota]
        else:
            chosen+=_select_events(rows,quota)
    chosen.sort(key=lambda r:r['period'])
    chosen+=[r for r in conflict_events if r not in chosen]
    chosen.sort(key=lambda r:r['period'])
    metrics={}
    for r in sorted((r for r in records if r['kind']=='performance'),key=lambda r:-r['source_rank']):
        key=(r['period'],r['metric'])
        if key in metrics and (r['value'],r['previous_value'],r['unit'],r['yoy'])!=(metrics[key]['value'],metrics[key]['previous_value'],metrics[key]['unit'],metrics[key]['yoy']):
            counts['financial_conflict']+=1
            metrics[key]['conflict']=True
            metrics[key].setdefault('alternative_records',[]).append(r)
            metrics[key]['evidence_ids']=list(dict.fromkeys(metrics[key]['evidence_ids']+r['evidence_ids']))
        else:
            metrics.setdefault(key,r)
    periods=sorted({r['period'] for r in metrics.values()},key=_period_rank,reverse=True)[:3]
    chosen+=[r for r in metrics.values() if r['period'] in periods]
    chosen+=[r for r in records if r['kind']=='legacy'][:3]
    selected=[]
    for r in chosen:
        if len(json.dumps(selected+[r],ensure_ascii=False))<=max(0,limit-2500):
            selected.append(r)
        else:counts['budget_excluded']+=1
    gaps=[]
    if not any(r['kind']=='event' and r['event_type']=='业务动作' for r in selected):
        gaps.append('业务演进阶段尚缺可核对原始节点，需补充官网沿革、产品/产线投产或并购交割材料。')
    if not any(r['kind']=='performance' for r in selected):
        gaps.append('成长质量尚缺同口径经营数据，不能由融资、上市或产品发布推出收入利润持续增长。')
    gaps.append('历史遗留事项的完整覆盖需结合工商变更、并购交割、权属及债务/担保材料核对；本章未覆盖不等于不存在。')
    if counts['layout_noise']:
        gaps.append('部分沿革图的文字提取存在版面错乱，未据此建立日期与事件对应；需对原页进行OCR/版面核对。')
    if counts['financial_conflict']:
        gaps.append('相同报告期的经营数据存在来源差异，冲突指标仅并存待核验，不用于成长趋势判断。')
    if time_conflicts:
        gaps.append('部分发布节点在官网沿革与其他披露中的年份不同；需核对原版文件、发布地区及技术版本，不任选一个日期覆盖。')
    from .company_selection_audit import selection_audit
    return {'version':VERSION,'target_name':target,'facts':selected,'information_gaps':gaps,'time_conflicts':time_conflicts,
            'selection_audit':selection_audit(records,selected),
            'diagnostic':{'candidate_claims':len(records),'delivered_claims':len(selected),
                          'by_kind':dict(Counter(r['kind'] for r in selected)),'filters':dict(counts)}}


def _trend(record):
    if record.get('conflict'):
        return None
    a=Decimal(record['value'].replace(',',''));b=Decimal(record['previous_value'].replace(',',''))
    return 1 if a>b else -1 if a<b else 0


def add_verified_annual_growth(section, assessment, admitted_rows, target):
    """Reuse one issuer annual table after the spending-intensive chapter stages."""
    from .company_accounting_tables import number

    if '**年度经营趋势（合并口径，人民币元）**' in section:
        return section
    annual=[r for r in assessment.get('financial_observations',[]) if r.get('entity')==target
            and r.get('period_kind')=='annual' and r.get('statistical_scope')=='issuer_main_accounting_table'
            and r.get('currency')=='人民币' and r.get('unit')=='元' and r.get('metric') in METRICS
            and re.fullmatch(r'20\d{2}-12-31',r.get('cutoff','')) and r.get('evidence_quote')
            and r.get('source_url') and r.get('evidence_ids')]
    if not annual:return section
    cutoff=max(r['cutoff'] for r in annual)
    candidates=[r for r in annual if r['cutoff']==cutoff]
    groups=defaultdict(dict)
    for metric in METRICS:
        items=[r for r in candidates if r['metric']==metric]
        amounts={(number(r['value']),number(r['previous_value'])) for r in items}
        if len(amounts)!=1 or None in next(iter(amounts),()) or any(r.get('printed_yoy_conflict') for r in items):
            return section
        for record in items:
            groups[record['source_url']][metric]=record
    complete=next((group for _,group in sorted(groups.items()) if set(group)==set(METRICS)),None)
    if not complete:return section
    year=cutoff[:4]
    passages=[row['text'] for row in admitted_rows if row.get('decision',{}).get('status')=='use'
              and any(type(p.get('original_offset')) is int and p['original_offset']>=0
                      and p.get('native_quote')==row['text']
                      and re.search(year+r'\s*年\s*年度报告',p.get('source_title') or '')
                      for p in row.get('provenance',[]))]
    for metric, record in complete.items():
        label=r'\s*'.join(map(re.escape,record.get('source_metric') or metric))
        pair=rf'{label}\s*(?:[（(]元[）)])?\s+{re.escape(record["value"])}\s+{re.escape(record["previous_value"])}(?![\d,.])'
        if not any(re.search(pair,text) for text in passages):return section

    def amount(value):
        if abs(value)<Decimal('100000000'):return f'{value:,f}元'
        return f'{value/Decimal("100000000"):.2f}亿元'

    heading=re.search(r'(?m)^### (?:同口径)?成长质量核对[ \t]*$',section)
    if not heading:return section
    tail=section[heading.end():]
    stop=re.search(r'(?m)^### ',tail)
    content=tail[:stop.start()] if stop else tail
    rest=tail[stop.start():] if stop else ''
    label='**年度经营数据补充**'
    content=re.sub(r'(?m)^'+re.escape(label)+r'[^\n]*\n*','',content)
    values=[number(complete[key]['value']) for key in METRICS]
    amounts=[amount(value) for value in values]
    if year+'年' in content and all(value.lstrip('-') in content for value in amounts):
        return section[:heading.end()]+content+rest
    profit_label='归母净亏损' if values[1]<0 else '归母净利润'
    references=refs({'evidence_ids':list(dict.fromkeys(eid for metric in METRICS for eid in complete[metric]['evidence_ids']))})
    blurb=(f'{label}  {year}年年度报告主要会计数据列示，营业收入为{amounts[0]}，'
           f'{profit_label}为{amount(abs(values[1]))}，经营活动现金流量净额为{amounts[2]}。{references}')
    return section[:heading.end()]+'\n\n'+blurb+'\n\n'+content.lstrip('\n')+rest


def supplement_comparable_annual_history(section,target,sources,indexed_ids,as_of=''):
    """Join two annual filings only when their overlapping fiscal years agree."""
    from .company_assessment import financial_observations
    from .company_assessment_sources import assessment_source_context
    from .company_governance import _table,get
    from .company_risk_register import iso_date,publication_date
    from .company_source_review import evidence_id

    heading=re.search(r'(?m)^### (?:同口径)?成长质量核对[ \t]*$',section)
    label='**年度经营趋势（合并口径，人民币元）**'
    if not heading or label in section:
        return section
    groups=defaultdict(list)
    for source in sources:
        match=re.search(r'(20\d{2})\s*年\s*年度报告',str(get(source,'title') or ''))
        if not match:
            continue
        year=int(match[1])
        url=get(source,'url')
        if as_of and (f'{year}-12-31'>as_of or
                      (publication_date(source,source_body(source)[0]) or iso_date(urlparse(str(url or '')).path) or '')>as_of):
            continue
        sid=evidence_id(source)
        if sid not in indexed_ids:
            continue
        context=assessment_source_context(source,target)
        if not context['usable'] or context['platform']:
            continue
        rows=financial_observations(source,{'entity':target,'evidence_ids':[sid],
            'source_url':url},pages=context['pages'])
        if len(rows)!=len(METRICS) or {r['metric'] for r in rows}!=set(METRICS):
            continue
        if any(r.get('cutoff')!=f'{year}-12-31' or r.get('period_kind')!='annual'
               or r.get('statistical_scope')!='issuer_main_accounting_table'
               or (r.get('currency'),r.get('unit'))!=('人民币','元')
               or not r.get('evidence_quote') or not r.get('page') or r.get('printed_yoy_conflict')
               or r.get('third_period')!=f'{year-2}年度' or r.get('third_value_comparable') is not True
               for r in rows):
            continue
        by_metric={r['metric']:r for r in rows}
        amounts=tuple(tuple(Decimal(by_metric[m][key].replace(',','')) for m in METRICS)
                      for key in ('value','previous_value','third_value'))
        pages=sorted({r['page'] for r in rows})
        groups[year].append((amounts,sid,'、'.join(map(str,pages))))
    if not groups:
        return section
    latest=max(groups)
    if any(not groups.get(y) or len({row[0] for row in groups[y]})!=1 for y in (latest,latest-1)):
        return section
    current,current_sid,current_pages=min(groups[latest])
    prior,prior_sid,prior_pages=min(groups[latest-1])
    if current[1:]!=prior[:2]:
        return section
    rows=[]
    for period,values in zip(range(latest-3,latest+1),(prior[-1],*reversed(current))):
        sid,pages=(prior_sid,prior_pages) if period==latest-3 else (current_sid,current_pages)
        rows.append([f'{period}年',*(f'{value:,f}' for value in values),f'PDF 第 {pages} 页 [{sid}]'])
    body=[label,'',*_table(['年度','营业收入','归母净利润','经营活动现金流量净额','年报来源'],rows),
          '',f'重叠年份已对照{latest-1}年年报第 {prior_pages} 页和{latest}年年报第 {current_pages} 页。'
          f'[{prior_sid}][{current_sid}]']
    tail=section[heading.end():].lstrip('\n')
    return section[:heading.end()]+'\n\n'+'\n'.join(body)+'\n\n'+tail


def comparable_annual_history_years(section, target, sources, as_of=''):
    """Reproduce the displayed table before using it to resolve a material gap."""
    from .company_governance import cited_evidence_ids

    pattern=r'(?m)^\*\*年度经营趋势（合并口径，人民币元）\*\*\n\n(?P<table>(?:^\|[^\n]*\n){6})'
    received=re.search(pattern,section)
    if not received:
        return ()
    ids=set(cited_evidence_ids(received['table']))
    rebuilt=supplement_comparable_annual_history('### 同口径成长质量核对\n\n核对。',target,sources,ids,as_of)
    proof=re.search(pattern,rebuilt)
    if not proof or proof['table']!=received['table']:
        return ()
    return tuple(map(int,re.findall(r'(?m)^\| (20\d{2})年 \|',proof['table'])))



_PARENT_HISTORY_CAPTION='**母公司单体年度经营趋势（人民币元）**'
_PARENT_METRICS=('营业收入','净利润','经营活动产生的现金流量净额')


def _parent_history_table(first,last,target,sources,cutoff,indexed_ids=None):
    from .company_financial_statements import annual_parent_operating_rows
    from .company_governance import _table
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    wanted=range(first,last+1)
    candidates={}
    issuer=re.escape(match_compact(target))
    for sid,pages in _exchange_pages(sources,cutoff):
        cover=re.search(issuer+r'(20\d{2})年年度报告(?!摘要)',match_compact(pages[1]))
        if not cover or (indexed_ids is not None and sid not in indexed_ids):
            continue
        year=int(cover[1])
        if year not in wanted:
            continue
        originals=[{'page':number,'text':text} for number,text in sorted(pages.items())]
        rows=annual_parent_operating_rows(originals,target,year)
        if set(rows)!=set(_PARENT_METRICS):
            continue
        positions=tuple(sorted({rows[metric][2] for metric in _PARENT_METRICS}))
        current=tuple(rows[metric][0] for metric in _PARENT_METRICS)
        previous=tuple(rows[metric][1] for metric in _PARENT_METRICS)
        candidates.setdefault(year,{}).setdefault((current,previous,positions),set()).add(sid)
    needed=range(first+1,last+1)
    if any(len(candidates.get(year,{}))!=1 for year in needed):
        return ''
    reports={year:next(iter(candidates[year].items())) for year in needed}
    if any(reports[year][0][1]!=reports[year-1][0][0] for year in range(first+2,last+1)):
        return ''
    output=[]
    for year in wanted:
        report_year=max(first+1,year)
        (current,previous,pages),ids=reports[report_year]
        pick=previous if year==first else current
        location=f'PDF 第 {"、".join(map(str,pages))} 页 [{min(ids)}]'
        output.append((f'{year}年',*(f'{value:,f}' for value in pick),location))
    table='\n'.join(_table(('年度','营业收入','净利润','经营活动现金流量净额','年报来源'),output))
    return _PARENT_HISTORY_CAPTION+'\n\n'+table


def project_parent_annual_history(section,target,sources,cutoff='',*,indexed_ids=None):
    if _PARENT_HISTORY_CAPTION in section:
        return section
    years=comparable_annual_history_years(section,target,sources,cutoff)
    if not years:
        return section
    table=_parent_history_table(years[0],years[-1],target,sources,cutoff,indexed_ids)
    cross_check=re.search(r'(?m)^重叠年份已对照[^\n]+$',section)
    if not table or not cross_check:
        return section
    note='母公司数据采用法人单体报表，跨年比较先核对相邻年报的重叠年份。集团合并趋势见上表。'
    return section[:cross_check.end()]+'\n\n'+table+'\n\n'+note+section[cross_check.end():]


def comparable_parent_history_years(section,target,sources,cutoff=''):
    years=comparable_annual_history_years(section,target,sources,cutoff)
    if not years or _PARENT_HISTORY_CAPTION not in section:
        return ()
    from .company_governance import cited_evidence_ids

    display=section.split(_PARENT_HISTORY_CAPTION,1)[1].lstrip('\n').partition('\n\n')[0]
    table=_parent_history_table(years[0],years[-1],target,sources,cutoff,set(cited_evidence_ids(display)))
    return years if table and table==_PARENT_HISTORY_CAPTION+'\n\n'+display else ()


_EARLY_REGISTRATION = re.compile(
    r'(?m)^(?P<issuer>[^。\n]+?)的历史沿革可追溯至(?P<origin>19\d{2})年，创始人(?P<founders>[^，。\n]+?)'
    r'成立(?P<office>[^。\n]+?)。(?P<first>19\d{2}年\d{1,2}月)，(?P<firm>[^。\n]+?)正式组建并登记注册，'
    r'初始注册资本(?P<capital>[\d,]+)万元；同年(?P<month>\d{1,2})月增至(?P<increase>[\d,]+)万元。'
    r'(?P<rename>19\d{2}年\d{1,2}月)更名为“(?P<revised>[^”\n]+)”，'
    r'(?P<next>19\d{2}年\d{1,2}月)注册资本增至(?P<next_amount>[\d,]+)万元。'
    r'(?P<group_date>19\d{2}年\d{1,2}月)，(?P<group>[^。\n]+?)在原有基础上组建成立，'
    r'注册资本增至(?P<group_amount>[\d,]+)万元；(?P<group_next>19\d{2}年\d{1,2}月)再次增至(?P<group_increase>[\d,]+)万元。'
    r'关键的组织形式变更发生在(?P<stock_date>19\d{2}年\d{1,2}月)，经(?P<authority>[^\n]+?)批准'
    r'（(?P<order>[^）\n]+)），(?P=group)整体变更为股份有限公司，名称变更为“(?P<stock_firm>[^”\n]+)”，'
    r'设立时注册资本为(?P<stock_capital>[\d,]+)万元，股本总额(?P<stock_shares>[\d,]+)万股。$'
)


def project_early_registration_history(section,target,sources,as_of='',*,indexed_ids=None):
    """Source the formation milestones without treating the predecessor as the listed entity."""
    from .company_growth_review import _issuer_prospectus_pages
    from .company_text import match_compact

    claim=_EARLY_REGISTRATION.search(section)
    if not claim or claim['issuer']!=target:
        return section
    events=((claim['first'],claim['capital']),(claim['first'][:5]+claim['month']+'月',claim['increase']),
            (claim['next'],claim['next_amount']),(claim['group_date'],claim['group_amount']),
            (claim['group_next'],claim['group_increase']))
    names=tuple(match_compact(claim[key]) for key in (
        'founders','office','firm','revised','group','stock_firm','authority','order','rename','stock_date'))
    witnesses=set()
    for sid,pages in _issuer_prospectus_pages(sources,target,as_of,indexed_ids):
        for n,text in pages.items():
            if ('发行人的设立及历次股权变动情况' not in text or not all(name in text for name in names)
                    or claim['origin']+'年成立的'+match_compact(claim['office']) not in text
                    or f'设立时的注册资本为{claim["stock_capital"]}万元，股本总额为{claim["stock_shares"]}万股' not in text):
                continue
            if all(re.search(re.escape(day)+r'[^。]{0,180}?注册资本[^。]{0,30}?'+re.escape(amount)+'万元',text)
                   for day,amount in events):
                witnesses.add((sid,n))
    if len(witnesses)!=1:
        return section
    sid,page=witnesses.pop()
    revised = (
        f'募集说明书将创业起点追溯至{claim["origin"]}年，当时{claim["founders"]}创办{claim["office"]}。'
        f'{claim["first"]}，{claim["firm"]}组建并登记，注册资本{claim["capital"]}万元，'
        f'同年{claim["month"]}月增至{claim["increase"]}万元。{claim["rename"]}更名为{claim["revised"]}，'
        f'{claim["next"]}注册资本增至{claim["next_amount"]}万元（募集说明书 PDF 第 {page} 页）。[{sid}]\n\n'
        f'{claim["group_date"]}，在前述企业基础上组建{claim["group"]}，注册资本为{claim["group_amount"]}万元，'
        f'{claim["group_next"]}增至{claim["group_increase"]}万元。{claim["stock_date"]}经{claim["authority"]}'
        f'批准（{claim["order"]}），整体变更为{claim["stock_firm"]}，设立时注册资本为'
        f'{claim["stock_capital"]}万元、股本为{claim["stock_shares"]}万股（募集说明书 PDF 第 {page} 页）。[{sid}]'
    )
    return section[:claim.start()]+revised+section[claim.end():]



_SHARE_CAPITAL_CHANGE_RECAP = re.compile(
    r'(?P<year>20\d{2})年(?P<month>\d{1,2})月转增后变更为(?P<shares>[\d,]+)元'
)
_REGISTRATION_LEDGER_RECAP = re.compile(
    r'(?m)^自(?P<start>20\d{2})年起，公司注册资本继续因股权激励行权、非公开发行及限制性股票回购注销发生细微调整：'
    r'[^\n]+?当前注册资本为(?P<capital>[\d,.]+)万元，实缴资本同为(?P=capital)万元。'
    r'控股股东为[^\n。]+，持股[\d,]+股，占比[\d.]+%。(?:上述工商变更事项均处于“完成”状态。)?$'
)


def project_history_registration_ledger(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep prospectus capital, the shareholder vote and current registration in their own periods."""
    from .company_financial_review import registration_capital_approval
    from .company_growth_review import _issuer_prospectus_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim=_REGISTRATION_LEDGER_RECAP.search(section)
    if not claim:
        return section
    available=set(indexed_ids) if indexed_ids is not None else {evidence_id(source) for source in sources}
    approval=registration_capital_approval(sources,target,available,cutoff)
    if not approval:
        return section
    _,registered,_,vote_date,vote,vote_page,confirmed=approval
    distribution=re.search(r'(20\d{2})年(?:\d{1,2}月通过转增股本安排|转增后)',claim[0])
    if not confirmed or not distribution:
        return section
    month,prospectus=confirmed
    witnesses=[]
    for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,available):
        if sid!=prospectus:
            continue
        capital=re.escape(claim['capital'])
        metrics=re.compile(rf'注册资本：{capital}万元实缴资本：{capital}万元')
        charter=[n for n,body in pages.items() if metrics.search(body) and '注册名称：'+match_compact(target) in body]
        amounts=set(re.findall(r'(?<![\d,])\d{1,3}(?:,\d{3}){3}(?=[元股])',claim[0]))
        amounts.add(f'{registered:,}')
        rows=[]
        transfer=[]
        for number,body in pages.items():
            for event in re.finditer(r'(20\d{2}年\d{1,2}月)，([^。]{4,245})。([^。]{0,110}股本总额变更为([\d,]+)股)。',body):
                row=(number,*event.groups())
                if event[1].startswith(distribution[1]+'年') and '资本公积金转增股本' in event[2]:
                    transfer.append(row)
                if event[4] in amounts:
                    rows.append(row)
        if len(transfer)!=1:
            continue
        if transfer[0][4] not in amounts:
            amounts.add(transfer[0][4])
            rows.extend(transfer)
        if len(charter)==1 and {row[4] for row in rows}==amounts and len(rows)==len(amounts):
            witnesses.append((sid,charter[0],rows))
    if len(witnesses)!=1:
        return section
    sid,profile,rows=witnesses[0]
    details=[]
    for number,date,action,_,shares in sorted(rows,key=lambda row:(row[0], int(row[1][:4]),int(row[1][5:-1]))):
        if new_issue:=re.search(r'非公开发行股票([\d,]+)股',action):
            event=f'非公开发行人民币普通股{new_issue[1]}股'
        elif cancelled:=re.search(r'([\d,]+)股限制性股票实施回购注销',action):
            event=f'回购注销{cancelled[1]}股限制性股票后'
        elif '资本公积金转增股本' in action:
            event='股东大会通过转增安排，转增完成后'
        elif '已满足行权条件' in action:
            event='该次行权完成后'
        else:
            return section
        details.append(f'{date}{event}，股本为{shares}股（募集说明书 PDF 第 {number} 页）。[{sid}]')
    if not any(line.startswith(month+'回购注销') for line in details):
        return section
    revised=(''.join(details)+'\n\n'
             f'{vote_date}股东大会通过登记注册资本变更议案（股东大会决议 PDF 第 {vote_page} 页）。[{vote}]'
             f'募集说明书列示注册资本与实缴资本均为{claim["capital"]}万元（募集说明书 PDF 第 {profile} 页）。[{sid}]'
             '确切工商办结日待核。后续登记和控股股东持股见第2章。')
    return section[:claim.start()]+revised+section[claim.end():]


def verified_history_registration_rewrite(section,finding,target,sources,indexed_ids,cutoff=''):
    old=finding['text'].strip()
    if not (_EARLY_REGISTRATION.search(old) and _REGISTRATION_LEDGER_RECAP.search(old)):
        return False
    revised=project_early_registration_history(old,target,sources,cutoff,indexed_ids=indexed_ids)
    revised=project_capital_distribution_timing(revised,target,sources,cutoff,indexed_ids=indexed_ids)
    revised=project_history_rename_timing(revised,target,sources,cutoff,indexed_ids=indexed_ids)
    revised=project_history_registration_ledger(revised,target,sources,cutoff,indexed_ids=indexed_ids)
    return revised!=old and revised in section


_HISTORICAL_CONSOLIDATION_RECAP = re.compile(
    r'根据《(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年半年度报告》第\d+页披露内容，'
    r'公司在(?P=year)年上半年无重大导致合并范围变更的历史遗留事项或新发交易：'
    r'非同一控制下企业合并、同一控制下企业合并、反向购买均不适用；本期不存在丧失子公司控制权的交易或事项；'
    r'也不存在通过多次交易分步处置对子公司投资且在本期丧失控制权的情形；除上述情况外，无其他原因导致的合并范围变动。'
    r'这表明在(?P=year)年上半年这一特定报告期内，公司的股权结构和合并报表范围保持稳定，'
    r'未发生因并购重组或资产剥离引发的重大结构性变化。'
)
_EARLY_CLOUD_GROWTH_CAUSE = (
    '在历史沿革中，公司曾面临传统业务与转型之间的矛盾。资料显示，由于国内云计算早期发展环境及公司传统产品销售模式的影响，'
    '云计算和互联网平台所需的免费策略聚集用户模式与公司原有业务存在冲突，这曾是制约公司平台用户数增长速度及向互联网模式转型的重要原因。'
)


def project_history_consolidation_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Give the consolidation note its own period and avoid inferring ownership stability."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_HISTORICAL_CONSOLIDATION_RECAP.search(section)
    if not claim or claim['issuer']!=target:
        return section
    year=claim['year']
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+year+'年半年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for page,raw in pages.items():
            body=match_compact(raw)
            if not all(label+'□适用√不适用' in body for label in ('非同一控制下企业合并','同一控制下企业合并','反向购买')):
                continue
            disposal=match_compact(pages.get(page+1,''))
            if ('本期是否存在丧失子公司控制权的交易或事项□适用√不适用' in disposal
                    and '通过多次交易分步处置对子公司投资且在本期丧失控制权的情形□适用√不适用' in disposal
                    and re.search(r'其他原因导致的合并范围变动[^：]+：□适用√不适用',disposal)):
                witnesses.add((sid,page))
    if len(witnesses)!=1:
        return section
    sid,page=witnesses.pop()
    updated=(f'{year}年半年报的合并范围附注将非同一控制下合并、同一控制下合并及反向购买均列为不适用'
             f'（半年报 PDF 第 {page} 页）。[{sid}]同期处置子公司导致丧失控制权、分步处置及其他合并范围变化也列为不适用'
             f'（半年报 PDF 第 {page+1} 页）。[{sid}]这些条目反映当期并表范围，股东持股变化见第2章。')
    section=section[:claim.start()]+updated+section[claim.end():]
    return section.replace(_EARLY_CLOUD_GROWTH_CAUSE,
        '早期云服务转型的经营节点见本章时间线。现有公开材料不足以量化免费获客对平台用户增长的影响。',1)


def project_capital_distribution_timing(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the implementation disclosure date and the reported share total."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim = _SHARE_CAPITAL_CHANGE_RECAP.search(section)
    if not claim:
        return section
    witnesses=set()
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if match_compact(target+claim['year']+'年半年度报告') not in match_compact(pages[1]):
            continue
        date=re.escape(claim['year']+'年'+claim['month']+'月')+r'\d{1,2}日'
        pattern=re.compile(
            rf'于(?P<day>{date})披露了?《公司(?P<cycle>20\d{{2}})年?年度权益分派实施公告》'
            r'[^。]+?转增(?P<increase>[\d,]+)股，本次分配后总股本为'+re.escape(claim['shares'])+'股'
        )
        for page,text in pages.items():
            found=pattern.search(match_compact(text))
            if found:
                witnesses.add((sid,page,found['day'],found['cycle'],found['increase']))
    if len(witnesses)!=1:
        return section
    sid,page,day,cycle,shares=witnesses.pop()
    revised=(f'{day}披露{cycle}年度权益分派实施公告，半年报列转增{shares}股，'
             f'分派后总股本为{claim["shares"]}股（半年报 PDF 第 {page} 页）[{sid}]')
    return section[:claim.start()]+revised+section[claim.end():]



_HISTORICAL_COSTS = re.compile(
    r'(?m)^(?P<cash>1\. \*\*经营现金流\*\*：[^\n]+\n)?'
    r'2\. \*\*费用高企\*\*：(?P<start>20\d{2})[-—](?P<end>20\d{2})年期间费用占营收比重分别为'
    r'(?P<ratio>\d+\.\d+%、\d+\.\d+%和\d+\.\d+%)，[^\n]+\n'
    r'3\. \*\*人员收缩\*\*：员工数量从(?P=start)年末的(?P<employees_first>[\d,]+)人降至'
    r'(?P=end)年末的(?P<employees_last>[\d,]+)人，[^\n]+\n'
    r'4\. \*\*研发投入\*\*：研发费用持续高位（(?P=start)[-—](?P=end)年分别为'
    r'(?P<research>\d+\.\d+亿、\d+\.\d+亿、\d+\.\d+亿元)），占营收比重升至(?P<research_share>\d+\.\d+%)。$'
)


def project_growth_cost_comparison(section,target,sources,as_of='',*,indexed_ids=None):
    """Compare expenses and staffing across the three years covered by one prospectus."""
    from .company_growth_review import _issuer_prospectus_pages

    claim=_HISTORICAL_COSTS.search(section)
    if not claim or int(claim['end'])!=int(claim['start'])+2:
        return section
    amounts=r'([\d,]+\.\d{2})'
    column_order=rf'科目{claim["end"]}年末/度{int(claim["start"])+1}年末/度{claim["start"]}年末/度'
    def read_row(pages,label,criteria,separator=''):
        pattern=re.compile(label+separator.join([amounts]*3))
        values={(n,tuple(match.groups())) for n,text in pages.items()
                if criteria(text) and (match:=pattern.search(text))}
        return values.pop() if len(values)==1 else (None,())
    def decimal(x):
        return Decimal(x.replace(',',''))
    tables=[]
    for sid,pages in _issuer_prospectus_pages(sources,target,as_of,indexed_ids):
        page,fees_desc=read_row(pages,'期间费用合计',lambda text:column_order in text and '期间费用=销售费用+管理费用+财务费用+研发费用' in text)
        if page is None:
            continue
        text=pages[page]
        revenue=re.search(r'近三年，发行人营业收入分别为'+amounts+'万元、'+amounts+'万元和'+amounts+'万元',text)
        rd_page,research_desc=read_row(pages,'研发费用',lambda text:column_order in text)
        staff=re.compile(rf'{claim["start"]}[-—]{claim["end"]}年末，发行人人员数量分别为'
                         r'([\d,]+)、([\d,]+)和([\d,]+)')
        employees={(n,match.groups()) for n,text in pages.items() if (match:=staff.search(text))}
        if not revenue or any(decimal(value)<=0 for value in revenue.groups()) or rd_page is None or len(employees)!=1:
            continue
        staff_page,headcount=employees.pop()
        fees=fees_desc[::-1]
        research=research_desc[::-1]
        rates=[f'{decimal(expense)*100/decimal(sales):.2f}%' for expense,sales in zip(fees,revenue.groups())]
        if (rates!=re.findall(r'\d+\.\d+%',claim['ratio']) or (headcount[0],headcount[-1])!=(claim['employees_first'],claim['employees_last'])
                or [f'{decimal(amount)/10000:.2f}' for amount in research]!=re.findall(r'\d+\.\d+',claim['research'])
                or f'{decimal(research[-1])*100/decimal(revenue[3]):.2f}%'!=claim['research_share']):
            continue
        rows=list(zip(range(int(claim['start']),int(claim['end'])+1),fees,rates,research,headcount))
        tables.append((sid,page,rd_page,staff_page,rows))
    if len(tables)!=1:
        return section
    sid,page,rd_page,staff_page,rows=tables[0]
    table='\n'.join(_table(
        ['年度','期间费用（万元）','费用占营收','研发费用（万元）','期末员工（人）'],
        [[f'{year}年',fees,ratio,rd,count] for year,fees,ratio,rd,count in rows],
    ))
    revised = (
        '**期间费用、研发费用及期末人员**\n\n'+table+'\n\n'
        f'期间费用包含销售、管理、财务和研发费用。费用率按同期营业收入计算（募集说明书 PDF 第 {page} 页）。[{sid}]'
        f'研发费用见募集说明书 PDF 第 {rd_page} 页。[{sid}]'
        f'期末人员见募集说明书 PDF 第 {staff_page} 页。[{sid}]'
        f'期间费用占营收比例由{rows[0][2]}升至{rows[-1][2]}。人员为期末存量，变动原因需与人员流动资料对照。'
    )
    if claim['cash']:
        revised=claim['cash'].removeprefix('1. ').rstrip()+'\n\n'+revised
    return section[:claim.start()]+revised+section[claim.end():]



_HISTORY_SUBSIDY = re.compile(
    r'政府补助方面，(?P<year>20\d{2})年计入当期损益的补助为(?P<current>\d+\.\d+)亿元，'
    r'较(?P<prior>20\d{2})年的(?P<previous>\d+\.\d+)亿元有所下降。'
)


def project_history_subsidy(section,target,sources,as_of='',*,indexed_ids=None):
    """Use the government subsidy note rather than the broader other-income line."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claim=_HISTORY_SUBSIDY.search(section)
    if not claim or int(claim['prior'])+1!=int(claim['year']):
        return section
    witnesses=set()
    for sid,pages in _exchange_pages(sources,as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+claim['year']+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        for n,raw in pages.items():
            text=match_compact(raw)
            if '计入当期损益的政府补助' not in text or '单位：元币种：人民币' not in text:
                continue
            totals=re.findall(r'(?m)^\s*合计\s+([\d,]+)\s+([\d,]+)\s*$',match_text(raw))
            for current,prior in totals:
                if [f'{Decimal(x.replace(",",""))/100000000:.2f}' for x in (current,prior)]==[claim['current'],claim['previous']]:
                    witnesses.add((sid,n,current,prior))
    if len(witnesses)!=1:
        return section
    sid,n,current,prior=witnesses.pop()
    revised=(f'{claim["year"]}年计入当期损益的政府补助为{current}元，'
             f'{claim["prior"]}年为{prior}元（年报 PDF 第 {n} 页）。[{sid}]')
    return section[:claim.start()]+revised+section[claim.end():]



_HISTORICAL_CONTINGENCY = re.compile(
    r'(?m)^募集说明书披露，截至(?P<year>20\d{2})年末发行人无重大未决诉讼或重大未决仲裁'
    r'（PDF 第 \d+ 页）。\[(?P<prospectus>E-[0-9A-F]{12})\]已核具体案件及其状态见第9章。'
    r'募集说明书“其他需说明的安排”标注为“无”，且截至(?P=year)年末不存在被关联方非经营性占用资金、对外担保及重大未决诉讼仲裁情况。'
    r'公司设有内部审计与监察机制负责内控评价及违规调查。潜在风险及不确定性因素包括：\n'
    r'1\. \*\*商誉减值\*\*：截至(?P=year)年末商誉原值(?P<goodwill>[\d.]+)亿元，累计计提减值准备(?P<impairment>[\d.]+)亿元，[^\n]+\n'
    r'2\. \*\*应收账款坏账\*\*：(?P=year)年末坏账准备余额(?P<receivable>[\d.]+)亿元，金额较大。\n'
    r'3\. \*\*承诺事项\*\*：截至(?P=year)年末资本承诺(?P<capital>[\d,.]+)万元，投资承诺(?P<invest>[\d,.]+)万元。\n'
    r'4\. \*\*受限资产\*\*：受限资产合计(?P<restricted>[\d,.]+)万元，占净资产比例(?P<rate>[\d.]+)%。$'
)


def project_dated_contingencies(section,target,sources,as_of='',*,indexed_ids=None):
    """Keep the issuer's dated contingency disclosure separate from balances and later cases."""
    from .company_growth_review import _exchange_pages, _issuer_prospectus_pages
    from .company_text import match_compact

    claim=_HISTORICAL_CONTINGENCY.search(section)
    if not claim:
        return section
    year=claim['year']
    def rounded(value):
        return f'{Decimal(value.replace(",",""))/100000000:.2f}'
    debt = (
        f'截至{year}年末，发行人不存在被控股股东及其他关联方非经营性占用资金的情况',
        f'截至{year}年末，发行人不存在对外担保事项',
        f'截至{year}年末，发行人无重大未决诉讼或重大未决仲裁',
        f'资本承诺{claim["capital"]}', f'投资承诺{claim["invest"]}',
        f'受限资产合计{claim["restricted"]}万元，占期末净资产的比例为{claim["rate"]}%'
    )
    prospectus=[(sid,n) for sid,pages in _issuer_prospectus_pages(sources,target,as_of,indexed_ids)
                if sid==claim['prospectus'] for n,text in pages.items() if all(term in text for term in debt)]
    if len(prospectus)!=1:
        return section
    amount=r'([\d,]+)'
    accounts=set()
    for sid,pages in _exchange_pages(sources,as_of):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        if not re.search(re.escape(match_compact(target+year+'年年度报告'))+r'(?!摘要)',match_compact(pages[1])):
            continue
        raw_exp=r'(?m)^\s*合计\s+'+amount+r'\s+'+amount+r'\s*$'
        for n,page in pages.items():
            if not all(term in match_compact(page) for term in ('商誉账面原值','商誉减值准备')):
                continue
            origins=re.findall(raw_exp,match_text(page))
            provisions=re.findall(r'(?m)^\s*合计\s+'+amount+r'\s+'+amount+r'\s+'+amount+r'\s*$',match_text(pages.get(n+1,'')))
            receivables=[]
            for receivable_page,text in pages.items():
                raw=match_text(text)
                table=raw.partition('坏账准备的情况')[2].partition('其中本期坏账准备收回或转回金额重要的')[0]
                total=table.rpartition('合计')[2].strip()
                values=re.fullmatch(r'(?:(?:-\s*)?[\d,]+\s+){5}'+amount,total)
                if values and rounded(values[1])==claim['receivable']:
                    receivables.append((receivable_page,values[1]))
            for original,_ in origins:
                for _,_,provision in provisions:
                    if (rounded(original),rounded(provision))==(claim['goodwill'],claim['impairment']) and len(receivables)==1:
                        accounts.add((sid,n,original,provision,*receivables[0]))
    if len(accounts)!=1:
        return section
    issuer_id,goodwill_page,goodwill,impairment,receivable_page,receivable=accounts.pop()
    bond_id,bond_page=prospectus[0]
    revised = (
        f'募集说明书披露，截至{year}年末，发行人无对外担保、无重大未决诉讼或仲裁，'
        f'也未列控股股东及其他关联方对发行人的非经营性资金占用（PDF 第 {bond_page} 页）。[{bond_id}]'
        '其后已核的具体案件及状态见第9章。\n\n'
        f'截至{year}年末，商誉账面原值{goodwill}元，累计减值准备{impairment}元'
        f'（年报 PDF 第 {goodwill_page}、{goodwill_page+1} 页）。[{issuer_id}]'
        f'应收账款坏账准备为{receivable}元（年报 PDF 第 {receivable_page} 页）。[{issuer_id}]\n\n'
        f'同一期末，资本承诺{claim["capital"]}万元、投资承诺{claim["invest"]}万元。'
        f'受限资产{claim["restricted"]}万元，占期末净资产{claim["rate"]}%，主要为货币资金'
        f'（募集说明书 PDF 第 {bond_page} 页）。[{bond_id}]'
    )
    updated=section[:claim.start()]+revised+section[claim.end():]
    duplicate=(f'截至{year}年末，公司无对外担保、无重大未决诉讼或仲裁，'
               f'受限资产占净资产比例较低（{claim["rate"]}%）。')
    return updated.replace(duplicate,'',1)



_HISTORICAL_CHARTER_DISPUTE = re.compile(
    r'根据《(?P<issuer>[^》\n]+?)章程》第(?P<article>[一二三四五六七八九十百]+)条规定，'
    r'公司建立了针对股东会、董事会决议效力的争议解决机制。若决议内容违反法律、行政法规，股东有权请求法院认定无效；'
    r'若召集程序、表决方式违规或内容违反章程，股东可在决议作出之日起六十日内请求撤销。'
    r'在法院作出最终判决前，相关方应当执行股东会决议，以确保公司正常运作。'
    r'这一制度安排明确了公司在面对内部治理争议时的合规边界和处理流程，但具体案件及状态见第9章。'
)


def project_history_charter_disputes(section,target,sources,as_of='',*,indexed_ids=None):
    """Cite the shareholder-approved clause, including its qualification on minor defects."""
    from .company_interim_governance import _approved_charters
    from .company_text import match_compact

    claim=_HISTORICAL_CHARTER_DISPUTE.search(section)
    if not claim or claim['issuer']!=target:
        return section
    witnesses=set()
    for sid,pages,_,_,_,vote,vote_page,day in _approved_charters(target,sources,as_of,indexed_ids):
        for page,raw in pages.items():
            body=match_compact(raw)
            if all(piece in body for piece in (
                    f'第{claim["article"]}条公司股东会、董事会的决议内容违反法律、行政法规的，股东有权请求人民法院认定无效',
                    '股东可以自决议作出之日起六十日内，请求人民法院撤销',
                    '会议的召集程序或者表决方式仅有轻微瑕疵，对决议未产生实质影响的除外',
                    '在人民法院作出撤销决议等判决或者裁定前，相关方应当执行股东会决议')):
                witnesses.add((sid,page,vote,vote_page,day))
    if len(witnesses)!=1:
        return section
    sid,page,vote,vote_page,day=witnesses.pop()
    revised=(
        f'{day}股东会通过章程修订（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
        f'该版第{claim["article"]}条规定，股东会或董事会决议内容违反法律、行政法规时，股东可请求法院认定无效。'
        '因召集、表决程序或决议内容违反有关规定而申请撤销，期限自决议作出起六十日。'
        '召集程序或表决方式仅有轻微瑕疵且对决议无实质影响的，属于该条列明的例外。'
        '在法院作出撤销决议等判决或裁定前，相关方应执行股东会决议'
        f'（章程 PDF 第 {page} 页）。[{sid}]具体案件及状态见第9章。'
    )
    return section[:claim.start()]+revised+section[claim.end():]



_HISTORICAL_LISTING_STATUS = re.compile(
    r'关于H股发行并上市的事项，(?:截至(?P<notice>20\d{2}年\d{1,2}月\d{1,2}日)披露时点，'
    r'仍处于申请更新阶段，最终能否成功上市取决于监管机构的批准情况，该事项本身构成当前的主要待决事项。'
    r'|公司(?P<month>\d{1,2})月公告披露已更新申请，详细程序及融资结果的核验边界见第10、12章。'
    r'\[(?P<evidence>E-[0-9A-F]{12})\])'
)
_HISTORY_LISTING_DATE = r'20\d{2}年\d{1,2}月\d{1,2}日'
_HISTORICAL_LISTING_TIMELINE = re.compile(
    rf'根据(?P<notice>{_HISTORY_LISTING_DATE})发布的进展公告，公司于(?P<submitted>{_HISTORY_LISTING_DATE})向香港联交所递交了本次发行的申请，'
    rf'并于同日刊登了申请资料；随后于(?P<first>{_HISTORY_LISTING_DATE})及(?P<latest>{_HISTORY_LISTING_DATE})分别更新了发行申请及部分公司信息和财务数据。'
    r'(?P<assessment>目前该事项处于进行中状态，尚需取得相关监管机构批准，存在不确定性。)'
)


def project_history_listing_progress(section,target,sources,as_of='',*,indexed_ids=None):
    """Ground the historical listing recap in the issuer's dated progress notice."""
    from .company_growth_review import _exchange_pages
    from .company_source_review import evidence_id
    from .company_text import match_compact

    claim=_HISTORICAL_LISTING_STATUS.search(section)
    timeline=_HISTORICAL_LISTING_TIMELINE.search(section)
    if not claim and not timeline:
        return section
    issuer=match_compact(target)
    published={evidence_id(source): tuple(map(int, found.groups())) for source in sources
               if (found:=re.search(r'/(20\d{2})-(\d{2})-(\d{2})/',str(get(source,'url') or '')))}
    def date_tuple(value):
        return tuple(map(int,re.findall(r'\d+',value)))

    witnesses=set()
    timeline_witnesses=set()
    later_record=False
    for sid,pages in _exchange_pages(sources,as_of):
        if ((indexed_ids is not None and sid not in indexed_ids)
                or (claim and claim['evidence'] and sid!=claim['evidence'])):
            continue
        cover=match_compact(pages[1])
        if (timeline and issuer in cover and re.search(r'h股[^。]{0,35}(?:发行结果|配发结果|上市完成)',cover)
                and published.get(sid, ()) >= date_tuple(timeline['latest'])):
            later_record=True
        if issuer+'关于发行h股并上市的进展公告' not in cover:
            continue
        events=[(tuple(map(int,event.groups())),number) for number,page in pages.items()
                for event in re.finditer(r'于(20\d{2})年(\d{1,2})月(\d{1,2})日向香港联交所更新了发行申请',
                                         match_compact(page))]
        conditions=[number for number,page in pages.items()
                    if all(term in match_compact(page) for term in ('尚需取得香港证监会和香港联交所','批准、核准或备案'))]
        if not events or len(conditions)!=1 or sid not in published:
            continue
        changed,number=max(events)
        if changed>published[sid]:
            continue
        if timeline:
            if (date_tuple(timeline['notice'])==published[sid] and date_tuple(timeline['latest'])==changed
                    and date_tuple(timeline['first']) in {event for event,_ in events}
                    and timeline['submitted']+'向香港联交所递交了本次发行的申请' in cover):
                timeline_witnesses.add(sid)
        if not claim:
            continue
        if claim['notice'] and tuple(map(int,re.findall(r'\d+',claim['notice'])))!=published[sid]:
            continue
        year,month,date=changed
        if claim['month'] and int(claim['month'])!=month:
            continue
        day=f'{year}年{month}月{date}日'
        witnesses.add((sid,day,number,conditions[0]))
    if timeline and not later_record and len(timeline_witnesses)==1:
        sid=timeline_witnesses.pop()
        revised=(f'该公告列明后续所需监管批准、核准或备案。报告截至日尚未核得完成发行或到账的原件。[{sid}]')
        section=section[:timeline.start('assessment')]+revised+section[timeline.end('assessment'):]
        claim=_HISTORICAL_LISTING_STATUS.search(section)
    if not claim or len(witnesses)!=1:
        return section
    sid,day,update,permit=witnesses.pop()
    revised=(f'{day}，公司向香港联交所更新H股发行申请（进展公告 PDF 第 {update} 页）。[{sid}]'
             f'该公告列明仍需取得有关批准、核准或备案（PDF 第 {permit} 页）。[{sid}]'
             '审批与发行结果见第10、12章。')
    return section[:claim.start()]+revised+section[claim.end():]


_REGISTRY_RENAME_TIMING = re.compile(
    r'(?P<year>20\d{2})年初，公司名称由“(?P<former>[^”\n]+)”变更为“(?P<current>[^”\n]+)”，'
    r'标志着从传统管理软件向互联网化发展的战略转型。'
)


def project_history_rename_timing(section,target,sources,as_of='',*,indexed_ids=None):
    from .company_growth_review import _exchange_pages
    from .company_history_timeline_originals import _corporate_rename, _name_changes

    claim=_REGISTRY_RENAME_TIMING.search(section)
    code=re.search(r'股票代码(?:为)?(\d{6})',section)
    if not claim or claim['current']!=target or not code:
        return section
    originals=[(sid,pages) for sid,pages in _exchange_pages(sources,as_of)
               if indexed_ids is None or sid in indexed_ids]
    event={'label':f'更名为{target}','date_label':claim['year']}
    decision=_corporate_rename(event,target,originals)
    if len(decision)!=1 or decision[0][1]!=claim['former']:
        return section
    day,former,_,_,_,sid,(page,)=decision[0]
    revised=(f'{day}股东大会通过名称变更议案，公司由{former}更名为{target}'
             f'（年报 PDF 第 {page} 页）。[{sid}]')
    before=former.removesuffix('股份有限公司')
    after=target.split('科技股份有限公司',1)[0]
    short=[row for row in _name_changes(sources,as_of,code[1],before,after)
           if indexed_ids is None or row[1] in indexed_ids]
    if len(short)==1:
        effective,alias_id,alias_page=short[0]
        revised+=(f'{effective}证券简称由“{before}”改为“{after}”'
                  f'（上交所市场资料 PDF 第 {alias_page} 页）。[{alias_id}]')
    return section[:claim.start()]+revised+section[claim.end():]


def align_history_issuer_scope(section, sources, target, indexed_ids, case_section):
    """Keep the shareholder's accounts and dated case disclosures in scope."""
    from .company_diligence import exchange
    from .company_evidence import document_pages
    from .company_source_review import evidence_id

    shareholder=re.compile(
        r'控股股东(?P<owner>[\u4e00-\u9fff（）()]+?公司)(?P<year>20\d{2})年净利润为'
        r'(?P<amount>-?\d+(?:\.\d+)?)亿元[，,]提示集团层面盈利压力。')
    blankets=('本次资料范围内未见披露重大历史遗留问题、未决诉讼或行政处罚。',
              '本次本次已核对的资料中尚未见到实际发生过的具体历史遗留诉讼或未决事项。',
              '本次已核对的资料中尚未见到实际发生过的具体历史遗留诉讼或未决事项。')
    signed_case=bool(re.search(r'(?m)^\|[^\n]*(?:判决|裁定)[^\n]*\[E-[0-9A-F]{12}\][^\n]*\|',case_section))
    owner_matches=list(shareholder.finditer(section))
    if not owner_matches and not (signed_case and any(blanket in section for blanket in blankets)):
        return section,[]
    summons={}
    owner_accounts=defaultdict(set)
    for source in sources:
        sid=evidence_id(source)
        raw,origin=source_body(source)
        meta=get(source,'source_metadata',{}) or {}
        cover=compact(raw[:1000])
        if (sid not in indexed_ids or origin=='discovery_summary'
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}
                or not (exchange(source) or meta.get('pdf_signature_verified') is True)
                or '发行人'+compact(target) not in cover or '募集说明书' not in cover):
            continue
        for page in document_pages(source):
            text=compact(page['text'])
            pending=re.search(r'截至(20\d{2})年末[，,]发行人无重大未决诉讼或重大未决仲裁',text)
            if pending:
                summons.setdefault(pending[1],set()).add((sid,page['page']))
            for m in owner_matches:
                owner=compact(m['owner'])
                if re.search(r'控股股东[^。]{0,55}'+re.escape(owner),text) and re.search(
                        re.escape(m['year'])+r'年度营业收入为[^。]{0,40}净利润为'
                        +re.escape(m['amount'])+r'亿元',text):
                    owner_accounts[m[0]].add((sid,page['page']))
    archive=[]
    blocks=section.split('\n\n')
    prior_case_scope='已核具体案件及其状态见第9章' in section
    for index,block in enumerate(blocks):
        if block.lstrip().startswith(('据原文披露','>','|')):
            continue
        revised=block
        for m in shareholder.finditer(block):
            if owner_accounts.get(m[0]):
                sid,page=min(owner_accounts[m[0]])
                revised=revised.replace(m[0],f'{m["owner"]}{m["year"]}年度净利润为{m["amount"]}亿元。'
                    f'该数来自控股股东自身财务资料（募集说明书 PDF 第 {page} 页）。[{sid}]',1)
        blanket=next((phrase for phrase in blankets if phrase in block),'')
        if blanket and signed_case and len(summons)==1:
            year=next(iter(summons))
            sid,page=min(summons[year])
            note=(f'募集说明书披露，截至{year}年末发行人无重大未决诉讼或重大未决仲裁'
                  f'（PDF 第 {page} 页）。[{sid}]已核具体案件及其状态见第9章。')
            if blanket!=blankets[0] and prior_case_scope:
                note='具体案件及状态见第9章。'
            revised=revised.replace(blanket,note,1)
            prior_case_scope=True
        if revised!=block:
            blocks[index]=revised
            archive.append(block)
    return '\n\n'.join(blocks),archive


def verified_historical_risk_rewrite(section, finding, target, sources, indexed_ids, cutoff, case_section):
    """Verify the full earlier risk passage after the original-backed reader projections."""
    from .company_financial_review import align_related_funds_across_chapters
    from .company_growth_review import align_growth_disclosures
    from .company_historical_risks import project_historical_risk_evidence, project_personnel_penalty_scope
    from .company_pledge_disclosure import qualify_historical_pledge_dates

    heading='### 历史遗留事项与核验边界\n\n'
    old=finding['text'].strip()
    if not case_section or not all(label in old for label in ('其他需说明的安排','决议效力的争议解决机制')):
        return False
    dated,previous=align_history_issuer_scope(heading+old,sources,target,indexed_ids,case_section)
    if not previous:
        return False
    checked=project_dated_contingencies(dated,target,sources,cutoff,indexed_ids=indexed_ids)
    if checked==dated:
        return False
    scoped=project_history_charter_disputes(checked,target,sources,cutoff,indexed_ids=indexed_ids)
    if scoped==checked:
        return False
    checked=project_history_consolidation_scope(scoped,target,sources,cutoff,indexed_ids=indexed_ids)
    checked=project_history_listing_progress(checked,target,sources,cutoff,indexed_ids=indexed_ids)
    checked=qualify_historical_pledge_dates(checked,target,sources,cutoff,index=indexed_ids)
    checked=align_growth_disclosures(checked,target,sources,cutoff,indexed_ids=indexed_ids)
    checked=project_historical_risk_evidence({3:checked},target,sources,cutoff,indexed_ids=indexed_ids)[3]
    checked=project_personnel_penalty_scope(checked,3,target,sources,cutoff,indexed_ids=indexed_ids)
    checked,_=align_related_funds_across_chapters(checked,3,sources,target,indexed_ids)
    return compact(checked.removeprefix(heading)) in compact(section)


def render_history(package):
    events=[r for r in package['facts'] if r['kind']=='event']
    performance=[r for r in package['facts'] if r['kind']=='performance']
    legacy=[r for r in package['facts'] if r['kind']=='legacy']
    lines=[f'## 3. {TITLE}','','### '+HEADINGS[0],'']
    lines+=_table(['事件日期','类型','原文事件','状态边界','来源'],[
        [r['period']+('（排序用；原文含多时点）' if len({m[1] for m in DATE.finditer(_normalize_year(r['fact']))})>1 else ''),
         r['event_type'],r['fact'],r['status']+('；第三方资料记载' if r['source_rank']<3 else ''),refs(r)] for r in events])
    if events:
        lines+=['','登记成立、改制、签约、核准、发行和挂牌日期各按原文动作保留；“拟议/签约”不代表交割或资金到账。资本公积转增、送股不当作外部现金融资，原币金额、股份数量与每股价格不相互替代。']
        lines+=['官网沿革中的创业及产品表述属于公司自述，创业起点不替代登记成立日期；发布、投产、下线等动作本身不能证明市场认可或商业成功。所列为已取得材料中的代表节点，不能视为完整融资及变更记录。']
    for conflict in package.get('time_conflicts',[]):
        lines+=['- '+conflict['topic']+'发布节点的来源年份为'+'／'.join(conflict['periods'])+'，已并列标记待核验；需确认事件范围、地区及版本后再确定节点。'+refs(conflict)]
    lines+=['','### '+HEADINGS[1],'']
    by_period=defaultdict(dict)
    for r in performance:by_period[r['period']][r['metric']]=r
    rows=[]
    for period,items in sorted(by_period.items(),key=lambda x:_period_rank(x[0])):
        values=[];ids=[]
        for metric in METRICS:
            r=items.get(metric)
            if not r:values.append('本章未形成可核对数据');continue
            currency=r.get('currency') if r.get('currency') in {'人民币','港元','美元'} else ''
            value=currency+r['value']+r['unit']+'；上年同期'+currency+r['previous_value']+r['unit']+(('；同比'+r['yoy']) if r['yoy'] else '')
            if r.get('conflict'):
                value+='；另有来源值：'+'／'.join(a['value']+a['unit']+'（上年同期'+a['previous_value']+a['unit']+'）' for a in r['alternative_records'])+'，差异待核验'
            values.append(value)
            ids+=r['evidence_ids']
        rows.append([period,*values,refs({'evidence_ids':list(dict.fromkeys(ids))})])
    lines+=_table(['数据期','营业收入','归母净利润','经营现金流净额','来源'],rows)
    notes={r.get('source_translation_note'):r for r in performance if r.get('source_translation_note')}
    lines+=['原件版本说明：'+note+refs(row) for note,row in notes.items()]
    if performance:
        lines+=['',('年度、半年度与三个月季度分别列示，季度不年化，只比较同季度上年同期，不自行换汇。' if any('季度业绩' in r['period'] for r in performance) else '年度与半年度分开，变化方向只比较源表同口径的本期和上年同期；不拿半年数与全年数相除，不自行换汇。')]
        for period,items in sorted(by_period.items(),key=lambda x:_period_rank(x[0])):
            revenue=items.get(METRICS[0]);profit=items.get(METRICS[1]);cash=items.get(METRICS[2])
            if not revenue or not profit or _trend(revenue) is None or _trend(profit) is None:continue
            dr,dp=_trend(revenue),_trend(profit)
            if dr>0 and dp<0:judgment='收入同比增加、归母净利润同比减少，规模与利润表现分化，不能写成同步高增长。'
            elif dr<0 and dp<0:judgment='收入与归母净利润同比减少，不支持沿用持续快速增长的概括。'
            elif dr>0 and dp>0:judgment='收入与归母净利润同比增加；这只能说明对应时期的变化，不能自动证明未来增长持续性。'
            else:judgment='收入与归母净利润的变化分别按源表保留，不用单一增长标签替代。'
            cited=revenue['evidence_ids']+profit['evidence_ids']
            if cash and _trend(cash) is not None:
                if dr>0 and _trend(cash)<0:judgment+='经营现金流净额同比减少，仍需核对利润与现金的差异。'
                cited+=cash['evidence_ids']
            lines+=['- '+period+'：'+judgment+refs({'evidence_ids':list(dict.fromkeys(cited))})]
        lines+=['','融资、上市、投产与发布只证明对应动作；资本市场背书、品牌认可、技术壁垒、回款质量或上市合规性需各自的直接材料。']
    else:
        lines+=['','本章尚无可用于同口径比较的经营数据，成长质量待核验，不按公司规模或融资阶段补写增长结论。']
    lines+=['','### '+HEADINGS[2],'']
    if legacy:
        lines+=_table(['事件期','明确记载事项','来源'],[[r['period'] or '事件日期未载',r['fact'],refs(r)] for r in legacy])
    else:
        lines+=['本章尚未形成可核对的具体历史遗留事件明细；不能据此认定没有遗留问题、出资瑕疵或上市规范性问题。']
    lines+=['','### '+HEADINGS[3],'']
    lines+=['- '+gap for gap in package['information_gaps']]
    if any(r['status']!='原文记载已发生' and r['status']!='登记记录' for r in events):
        lines+=['- 对计划或签约事项核对后续交割、资金到账及登记完成材料，不以较早的拟议日期代替落地时间。']
    return '\n'.join(lines)


def history_errors(text,package):
    errors=[]
    if text.strip()!=render_history(package).strip():errors.append('第三章出现未受原文事件或比较数据支持的改写')
    allowed={eid for r in package['facts'] for eid in r['evidence_ids']}
    if set(cited_evidence_ids(text))-allowed:errors.append('第三章存在未知证据编号')
    if not package['facts']:errors.append('第三章没有可核对事件或成长数据')
    return errors
