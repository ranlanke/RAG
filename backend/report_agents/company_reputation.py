"""Chapter 5: attributed feedback and genuinely comparable market evidence."""
import json
import re
from collections import Counter,defaultdict
from decimal import Decimal
from urllib.parse import urlparse

from .company_evidence import source_body,document_pages,pending_ocr_notice
from .company_governance import cited_evidence_ids
from .company_governance import EID,_table,_period_rank,compact,get,refs,_primary_filing
from .company_history import _issuer_hosts
from .company_management import issuer as management_issuer
from .company_text import OriginalTextView,match_text
from .company_financial_statements import quarter_report_period
try:
    from ..company_publishers import statistics_publisher_identity,research_publisher_identity
except ImportError:
    from company_publishers import statistics_publisher_identity,research_publisher_identity
try:
    from ..company_charts import VERSION as CHART_VERSION
except ImportError:
    from company_charts import VERSION as CHART_VERSION

TITLE='行业口碑、产品认可度与同业竞争地位研判'
HEADINGS=('员工评价','竞品评价','合作方评价','行业地位','技术实力','综合软实力','同业对标')
VERSION='company-reputation-v5-attributed-original-research'

_INTERIM_COMPETITION = re.compile(
    r'(20\d{2})年半年度报告中指出，ToB服务市场竞争更加激烈，部分厂商采取低价策略，'
    r'大型央国企内部成立数科公司，且更多厂商（含大型互联网公司）进入该市场。'
    r'少数央/国企信息化公司正在自研软件及技术平台，对部分高端市场带来一定影响。'
)
_INTERIM_CUSTOMER_REPLACEMENTS = re.compile(
    r'截至(20\d{2})年上半年，?'
    r'累计替换(\d+)多家大型企业使用的国际厂商系统，一级央企累计签约(\d+)家。'
)
_INTERIM_CUSTOMER_INCOME = re.compile(
    r'在中型企业市场，(20\d{2})年上半年实现收入([\d,]+)万元，同比增长([\d.]+)%，云订阅收入占比达([\d.]+)%。'
    r'在小微企业市场，控股子公司([^，。\n]+?)报告期内实现业务总收入([\d,]+)万元，同比增长([\d.]+)%，'
    r'云订阅收入占比([\d.]+)%。'
)


def project_interim_customer_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep parent and subsidiary customer measures on the issuer's original bases."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    claims = (list(_INTERIM_COMPETITION.finditer(section)) +
              list(_INTERIM_CUSTOMER_REPLACEMENTS.finditer(section)) +
              list(_INTERIM_CUSTOMER_INCOME.finditer(section)))
    if not claims:
        return section
    originals = []
    issuer = match_compact(target)
    for sid,pages in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        cover = match_compact(pages[1])
        period = re.search(rf'{re.escape(issuer)}(20\d{{2}})年半年度报告',cover)
        if period:
            originals.append((period[1],sid,{page:match_compact(raw) for page,raw in pages.items()}))
    edits = []
    for claim in claims:
        year = claim[1]
        if claim.re is _INTERIM_COMPETITION:
            anchors = ('市场竞争更加激烈，有的厂商价格偏低，大型央国企内部成立数科公司',
                       '更多厂商（含大型互联网公司）进入企业服务（tob）市场',
                       '少数央/国企信息化公司正在自研软件及技术平台，会对部分高端市场带来一定影响')
            text = claim[0][:-1]
        elif claim.re is _INTERIM_CUSTOMER_REPLACEMENTS:
            _,customers,central = claim.groups()
            anchors = (f'累计替换{customers}多家大型企业使用的国际厂商系统',
                       rf'一级央企新增签约\d+家，累计签约{central}家')
            text = claim[0][:-1]
        else:
            _,mid,mid_growth,mid_cloud,subsidiary,small,small_growth,small_cloud = claim.groups()
            subsidiary_key = match_compact(subsidiary)
            cloud_amount = r'其中，云订阅收入[\d,]+万元，同比增长[\d.]+%'
            anchors = (
                rf'公司中型企业客户业务实现收入{mid}万元，同比增长{re.escape(mid_growth)}%，{cloud_amount}，'
                rf'占中型企业客户业务整体收入的比重达{re.escape(mid_cloud)}%',
                rf'公司控股子公司{re.escape(subsidiary_key)}实现小微企业客户业务收入{small}万元，'
                rf'同比增长{re.escape(small_growth)}%，{cloud_amount}，占{re.escape(subsidiary_key)}整体收入的比重达'
                rf'{re.escape(small_cloud)}%',
            )
            text = (f'{year}年上半年，公司中型企业客户业务收入{mid}万元，同比增长{mid_growth}%，'
                    f'云订阅收入占该业务收入的{mid_cloud}%。控股子公司{subsidiary}的小微企业客户业务收入'
                    f'{small}万元，同比增长{small_growth}%，云订阅收入占{subsidiary}整体收入的{small_cloud}%')
        witnesses = {(sid,page) for period,sid,pages in originals if period==year for page,body in pages.items()
                     if all(re.search(anchor,body) for anchor in anchors)}
        if len(witnesses)==1:
            sid,page = witnesses.pop()
            edits.append((claim.start(),claim.end(),f'{text}（半年报 PDF 第 {page} 页）。[{sid}]'))
    for start,end,text in sorted(edits,reverse=True):
        section = section[:start]+text+section[end:]
    return section


_OVERSEAS_RECAP = re.compile(
    r'(?m)^\*[ \t]+\*\*海外业务规模：\*\* 截至(?P<prior>20\d{2})年末，公司在40多个国家和地区累计销售并交付超过\s*'
    r'\*\*(?P<sold>[\d,]+)家\*\*[^\n]*\n'
    r'\*[ \t]+\*\*最新进展：\*\* 截至(?P<annual>20\d{2})年/(?P<interim>20\d{2})年报告期，累计服务超\s*'
    r'\*\*(?P<served>[\d,]+)家\*\*[^\n]*$'
)


def project_overseas_service_scope(section, target, sources, cutoff='', *, indexed_ids=None, preferred_ids=()):
    """Keep sales and delivery, cumulative service and service footprint in their own periods."""
    from .company_growth_review import _exchange_pages
    from .company_text import match_compact

    recap = _OVERSEAS_RECAP.search(section)
    if not recap:
        return section
    originals = list(_exchange_pages(sources,cutoff))
    def witnesses(title, excerpts):
        pages_by_content=defaultdict(set)
        header=re.compile(re.escape(match_compact(target+title))+r'(?!摘要)')
        for sid,pages in originals:
            if (indexed_ids is not None and sid not in indexed_ids) or not header.search(match_compact(pages[1])):
                continue
            for page,raw in pages.items():
                body=match_compact(raw)
                if all(value in body for value in excerpts):
                    pages_by_content[page,body].add(sid)
        return {(min(ids,key=lambda sid:(sid not in preferred_ids,sid)),page)
                for (page,_),ids in pages_by_content.items()}

    prior_claim = (f'截至目前，公司已在40多个国家和地区，累计销售并交付超过{recap["sold"]}家海外大型及中型企业客户，'
                   '其中海外本地客户占60%，中企出海客户占40%',
                   '海外业务收入同比增长超50%。新设立越南、日本、墨西哥、德国及阿联酋子公司')
    annual_claim = (f'截至报告期末，公司累计服务超{recap["served"]}家海外大型与中型企业及公共组织客户',
                    '具备40多个国家及地区交付经验，其中60%为海外本地客户，40%为中企出海客户')
    interim_claim = ('形成覆盖40余个国家和地区、辐射100多个国家和地区的全球服务网络',)
    prior = witnesses(recap['prior']+'年年度报告',prior_claim)
    annual = witnesses(recap['annual']+'年年度报告',annual_claim)
    interim = witnesses(recap['interim']+'年半年度报告',interim_claim)
    if any(len(matches)!=1 for matches in (prior,annual,interim)):
        return section
    (pid,ppage),(aid,apage),(iid,ipage) = (next(iter(matches)) for matches in (prior,annual,interim))
    interim_page = next(pages[ipage] for sid,pages in originals if sid==iid and ipage in pages)
    reported_clients = re.search(r'海外客户数量突破([\d,]+)家。',match_compact(interim_page))
    if not reported_clients:
        return section
    replacement = (
        f'{recap["prior"]}年年报披露时，公司在40多个国家和地区累计销售并交付超过{recap["sold"]}家海外大中型企业客户，'
        f'其中海外本地客户占60%，中企出海客户占40%。该年度海外业务收入同比增长超50%，'
        f'在越南、日本、墨西哥、德国和阿联酋新设子公司（年报 PDF 第 {ppage} 页）。[{pid}]'
        f'{recap["annual"]}年末累计服务超过{recap["served"]}家海外大中型企业及公共组织，'
        f'具备40多个国家和地区的交付经验，其中海外本地客户占60%，中企出海客户占40%（年报 PDF 第 {apage} 页）。[{aid}]'
        f'{recap["interim"]}年半年报披露海外客户数量突破{reported_clients[1]}家，服务网络覆盖40余个国家和地区、'
        f'辐射100多个国家和地区（半年报 PDF 第 {ipage} 页）。[{iid}]各期客户范围和业务口径有差异，无法据此计算客户增量。')
    return section[:recap.start()]+replacement+section[recap.end():]
METRICS={
 '员工满意度分数':('员工评价','分数'), '员工敬业度分数':('员工评价','分数'),
 '客户满意度':('综合软实力','%'), '接获的客户投诉数目':('综合软实力','宗'),
 '客户投诉回应率':('综合软实力','%'), '客户投诉解决率':('综合软实力','%'),
 '客户满意度调查次数':('综合软实力','次'),
 '接获关于产品及服务的投诉数':('综合软实力','个'),
 '接获关于产品及服务的投诉处理率':('综合软实力','%'),
 '用户满意度':('综合软实力','%'), '产品及服务投诉率':('综合软实力','%'),
}


def issuer_quoted_market_position(target, sources, evidence_ids, *, as_of=None):
    """Separate an issuer's quoted ranking from an independent comparison."""
    from .company_risk_register import later_than_research_cutoff
    from .company_source_review import evidence_id

    if not sources or not evidence_ids:
        return None
    hosts=_issuer_hosts(sources,target)
    issuer_title=compact(target)
    cited=set(evidence_ids)
    candidates=[]
    passage=re.compile(
        r'(?:据|根据)(?P<publisher>[\u3400-\u9fffA-Za-z0-9、及和／/（）()]{2,36}?)'
        r'(?:报告|数据)(?:显示|表明)[，,](?P<rank>[^。；]{0,180}(?:位居|排名|跻身)[^。；]{0,120})')
    for source in sources:
        eid=evidence_id(source)
        title=re.fullmatch(re.escape(issuer_title)+r'(20\d{2})年年度报告',compact(get(source,'title')))
        if (eid not in cited or not title or not management_issuer(source,target,hosts)
                or (as_of and later_than_research_cutoff(source,as_of))
                or source_body(source)[1]=='discovery_summary'):
            continue
        for page in document_pages(source):
            match=passage.search(re.sub(r'\s+','',page['text']))
            if match and ('市场' in match['rank'] or '行业' in match['rank']):
                candidates.append((int(title[1]),eid,page['page'],match['publisher'],match['rank']))
                break
    if not candidates:
        return None
    year,eid,page,publisher,quote=max(candidates)
    return {'id':'competition','support_ids':[],'evidence_ids':[eid],
            'source_location':{'year':year,'page':page,'publisher':publisher,'ranking_quote':quote},
            'text':(f'{year}年年度报告转引{publisher}的市场排名（PDF 第 {page} 页）。'
                    '独立核定竞争位次仍需原统计口径、样本和同期可比数据。')}



def assessment_market_scope(target,sources,annual_ids,cutoff='',*,indexed_ids=None):
    """Independently bind the two report scopes to their native disclosures."""
    from .company_listing_application import issuer_application_market_position

    annual=issuer_quoted_market_position(target,sources,annual_ids,as_of=cutoff)
    if not annual:
        return None
    listing=issuer_application_market_position(target,sources,cutoff,indexed_ids=indexed_ids)
    if not listing:
        return None
    location=annual['source_location']
    sid,=annual['evidence_ids']
    application=listing['source_id']
    _,_,revenue,share=listing['rows'][0]
    amount=format((Decimal(revenue)*10).normalize(),'f')
    annual_rank=re.search(r'位居([^，。；]{2,52}?第[一二三四五六七八九十\d]+位)，'
                          r'蝉联([^，。；]{2,52}?第[一二三四五六七八九十\d]+位)',location['ranking_quote'])
    rankings=('，原文列示'+annual_rank[1]+'及'+annual_rank[2]) if annual_rank else ''
    narrative=(
        f'{location["year"]}年年报转引{location["publisher"]}的市场排名{rankings}'
        f'（年报 PDF 第 {location["page"]} 页）。[{sid}]'
        f'港交所刊载的上市申请稿按{listing["year"]}年收入比较{listing["market"]}'
        f'（申请稿 PDF 第 {listing["context_page"]} 页）。[{application}]'
        f'本公司口径内收入{amount}亿元、市场份额{share}%（申请稿 PDF 第 {listing["table_page"]} 页）。[{application}]'
        f'该研究由发行人委托{listing["commissioner"]}编制'
        f'（申请稿 PDF 第 {listing["method_page"]} 页）。[{application}]'
        '两项披露各有地域和市场范围。独立核定竞争位次仍需原始研究和同口径同行数据。')
    return {'id':'competition','text':narrative,'support_ids':[],
            'evidence_ids':[sid,application],'paragraphs':[{'text':narrative,'evidence_ids':[sid,application]}],
            'locations':[{'evidence_id':sid,'page':location['page']},
                         *({'evidence_id':application,'page':listing[name]} for name in ('context_page','table_page','method_page'))]}


def project_assessment_market_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    anchor=re.search(r'(?ms)^### 竞争位置的证据边界\n\n(?P<block>[^\n]+)',section)
    if not anchor:
        return section,[]
    old=anchor['block']
    previous=re.fullmatch(
        r'公司定期报告转引[^。\n]{2,85}的排名(?:（20\d{2}年年度报告 PDF 第 \d+ 页）)?。'
        r'(?:本次掌握的是转引资料，市场份额、样本和竞品同期数据仍需要原报告支持。暂不形成独立竞争位次。)?'
        r'\[E-[0-9A-F]{12}\]',old)
    if not previous:
        return section,[]
    cited=cited_evidence_ids(old)
    if indexed_ids is not None:
        cited=set(cited)&indexed_ids
    proof=assessment_market_scope(target,sources,cited,cutoff,indexed_ids=indexed_ids)
    if not proof or proof['text']==old:
        return section,[]
    return section[:anchor.start('block')]+proof['text']+section[anchor.end('block'):],[old]


def verified_assessment_market_block(block,target,sources,cutoff,indexed_ids):
    cited=cited_evidence_ids(block)
    if not cited or not set(cited)<=indexed_ids:
        return False
    proof=assessment_market_scope(target,sources,cited,cutoff,indexed_ids=indexed_ids)
    return bool(proof and block.strip()==proof['text'])


_RANK_ROW_2025 = re.compile(
    r'(?m)^根据[^。\n]{4,50}(?P<year>20\d{2})年年度报告披露，公司在全球及中国市场的行业地位通过第三方机构报告进行了界定。'
    r'据IDC及赛迪顾问报告显示，公司位居全球企业级应用软件市场第九位，蝉联中国企业级应用软件市场第一位。'
    r'在细分领域方面，公司在中国[^。\n]{20,220}均实现市场占有率第一。'
    r'此外，据Gartner报告显示，公司在财务云、资产管理云市场占有率分别位居全球第五位、第七位，'
    r'均为亚太第一位，并入选Gartner千人以上规模企业HCM魔力象限。'
    r'上述排名数据来源于公司引用的第三方研究机构报告，具体统计口径（如分母定义、样本范围）'
    r'未在年报正文中详细展开，仅列示了排名结果及覆盖的市场领域。\[(?P<sid>E-[0-9A-F]{12})\]$'
)
_RANK_ROW_2024 = re.compile(
    r'(?m)^根据[^。\n]{4,50}(?P<year>20\d{2})年年度报告披露，公司在全球及中国市场的竞争地位'
    r'通过第三方机构（Gartner、IDC、赛迪）的排名进行界定。'
    r'在全球市场方面，公司被描述为“全球高生产力aPaaS市场”、“全球ERP SaaS市场”及'
    r'“全球财务（FMS）市场TOP10中唯一的亚太厂商”，同时也是“全球资产管理（EAM）市场TOP10中唯一的亚洲厂商”。'
    r'此外，公司是唯一入选“千人以上规模企业HCM云魔力象限”和“面向服务导向型企业ERP云魔力象限荣誉企业”的中国厂商。'
    r'\n\n在中国市场方面，报告指出公司持续蝉联[^。\n]{25,160}细分市场的第一名。'
    r'特别是在“中国超大型及大型企业应用SaaS市场”，公司连续多年稳居市场占有率第一。'
)
_CURRENT_ANNUAL_RANK = re.compile(
    r'据(?P<publisher>IDC及赛迪顾问)报告显示，公司(?P<positions>位居全球企业级应用软件市场第九位，'
    r'蝉联中国企业级应用软件市场第一位)，(?P<segments>并在中国企业资源管理[^。]{20,245}实现市场占有率第一)。'
    r'据Gartner报告显示，公司(?P<gartner>在财务云、资产管理云市场占有率分别位居全球第五位、第七位，'
    r'均为亚太第一位，并入选Gartner千人以上规模企业HCM魔力象限)。'
)
_OLDER_ANNUAL_RANK = re.compile(
    r'公司(?P<gartner>是全球高生产力aPaaS市场、全球ERPSaaS市场、全球财务（FMS）市场TOP10中唯一的亚太厂商，'
    r'全球资产管理（EAM）市场TOP10中唯一的亚洲厂商，也是唯一入选千人以上规模企业HCM云魔力象限、'
    r'面向服务导向型企业ERP云魔力象限荣誉企业的中国厂商)（源自Gartner报告）；'
    r'公司(?P<idc>持续蝉联中国aPaaS、中国SaaS、中国企业应用SaaS、中国ERP云、中国财务（FM）云、中国人力（HRM）云、'
    r'中国CRM云等市场第一，并在中国超大型及大型企业应用SaaS市场连续多年稳居市场占有率第一)（源自IDC、赛迪报告）。'
)


def _annual_brand_rankings(target,sources,year,cutoff,indexed_ids,*,sid=None,older=False,expected=None):
    from .company_growth_review import _exchange_pages

    title=compact(target+year+'年年度报告')
    proof={}
    specification=_OLDER_ANNUAL_RANK if older else _CURRENT_ANNUAL_RANK
    for eid,pages in _exchange_pages(sources,cutoff):
        if ((sid and eid!=sid) or (indexed_ids is not None and eid not in indexed_ids)
                or title not in compact(pages[1]) or compact('公司代码') not in compact(pages[1])):
            continue
        for page,body in pages.items():
            native=re.sub(r'\s+','',match_text(body))
            match=specification.search(native)
            if match and '品牌发展情况' in native:
                proof[eid,page]=match.groupdict()
    if len(proof)!=1:
        return None
    (eid,page),claims=proof.popitem()
    if expected is not None and any(compact(claims.get(key,''))!=compact(value) for key,value in expected.items()):
        return None
    cite=f'（年报 PDF 第 {page} 页）。[{eid}]'
    if older:
        text=(f'{year}年年报转引Gartner报告，称公司'+claims['gartner']+cite+'\n\n'+
              '同页转引IDC及赛迪报告，称公司'+claims['idc']+cite)
    else:
        text=(f'{year}年年报转引{claims["publisher"]}报告，称公司{claims["positions"]}，{claims["segments"]}'+cite+'\n\n'+
              f'同页转引Gartner报告，称公司{claims["gartner"]}'+cite)
    text=text.replace('ERPSaaS','ERP SaaS').replace('企业应用SaaS','企业应用 SaaS')
    return text+'完整样本、市场分母和同口径同行数据仍待核对。'


def project_annual_rankings(section,target,sources,cutoff='',*,indexed_ids=None):
    """Use the native issuer page for rankings and separate different studies."""
    ranges=[]
    for pattern in (_RANK_ROW_2025,_RANK_ROW_2024):
        for match in pattern.finditer(section):
            quote=_annual_brand_rankings(target,sources,match['year'],cutoff,indexed_ids,
                                         sid=match.groupdict().get('sid'),older=pattern is _RANK_ROW_2024)
            if quote:
                ranges.append((match,quote))
    for match,quote in sorted(ranges,key=lambda item:item[0].start(),reverse=True):
        section=section[:match.start()]+quote+section[match.end():]
    overstatement='本次已核对的资料中包含了源自IDC、赛迪及Gartner的市场份额排名及行业地位描述，证实了公司在特定细分市场的领先位置。'
    if overstatement in section:
        if ranges or any(
                (proof:=_annual_brand_rankings(target,sources,year,cutoff,indexed_ids,sid=sid,older=older)) and proof in section
                for sid,year in _rank_annual_sources(target,sources,set(cited_evidence_ids(section)),cutoff)
                for older in (False,True)):
            section=section.replace(overstatement,'本次核到了发行人定期报告对IDC、赛迪和Gartner研究的转引。各排名适用于原披露的市场及地域范围。',1)
    return section


def verified_annual_rankings_rewrite(section,finding,target,sources,indexed_ids,cutoff=''):
    """Reconcile only the material, issuer-bound ranking claims that survive projection."""
    original=finding['text'].strip()
    old=re.sub(r'\s+','',match_text(original))
    source_ids=finding.get('evidence_ids',())
    citations=set(source_ids)&indexed_ids
    if not citations:
        return False
    if finding.get('aspect')=='同业对标' and len(source_ids)==1 and set(source_ids)<=indexed_ids:
        old_cited=original+f'[{source_ids[0]}]'
        revised=project_annual_rankings(old_cited,target,sources,cutoff,indexed_ids=indexed_ids)
        if revised!=old_cited and compact(revised) in compact(section):
            return True
    older=('据原文披露：「是全球高生产力aPaaS市场、全球ERPSaaS市场、全球财务（FMS）市场TOP10中唯一的亚太厂商，'
           '也是全球资产管理（EAM）市场TOP10中唯一的亚洲厂商」')
    if finding.get('aspect')=='综合软实力' and old==older:
        return any((quote:=_annual_brand_rankings(target,sources,year,cutoff,indexed_ids,sid=eid,older=True))
                   and quote in section for eid,year in _rank_annual_sources(target,sources,citations,cutoff))
    if (finding.get('aspect')!='同业对标' or not old.startswith('根据'+compact(target)+'披露的年度报告（来源：')
            or not old.endswith('上述数据明确了公司在企业级应用软件赛道中的头部竞争地位及主要对标维度。')):
        return False
    native_claims=_CURRENT_ANNUAL_RANK.search(
        old.replace('。在具体细分领域，公司在','，并在').replace('此外，据','据'))
    if not native_claims:
        return False
    for sid,year in _rank_annual_sources(target,sources,indexed_ids,cutoff):
        quote=_annual_brand_rankings(target,sources,year,cutoff,indexed_ids,sid=sid,expected=native_claims.groupdict())
        if quote and quote in section:
            return True
    return False


def _rank_annual_sources(target,sources,indexed_ids,cutoff):
    from .company_growth_review import _exchange_pages

    prefix=re.escape(compact(target))
    for eid,pages in _exchange_pages(sources,cutoff):
        year=re.search(prefix+r'(20\d{2})年年度报告',compact(pages[1]))
        if eid in indexed_ids and year:
            yield eid,year[1]


def align_quoted_market_locator(section,target,sources):
    match=re.search(r'(?ms)^### 竞争位置的证据边界\n\n(?P<block>[^\n]+)',section)
    if not match:
        return section,[]
    block=match['block']
    lead=re.match(r'公司定期报告转引(?P<publisher>[^\n。]{2,36}?)对[^\n。]{2,40}的排名(?=。)',block)
    if not lead:
        return section,[]
    proof=issuer_quoted_market_position(target,sources,cited_evidence_ids(block))
    if not proof:
        return section,[]
    publisher_separator=r'[及与和、/／]'
    actual=re.split(publisher_separator,compact(proof['source_location']['publisher']))
    if re.split(publisher_separator,compact(lead['publisher']))!=actual:
        return section,[]
    year,page=(proof['source_location'][key] for key in ('year','page'))
    at=match.start('block')+lead.end()
    return section[:at]+f'（{year}年年度报告 PDF 第 {page} 页）'+section[at:],[block]


def consolidate_research_certification(section, target, sources, indexed_ids):
    """Keep the disclosed AI practices and certification in their respective paragraphs."""
    from .company_evidence import source_body
    from .company_source_review import evidence_id

    if '在人工智能' not in section or 'ISO/IEC 42001:2023' not in section:
        return section,[]
    anchors=('代码辅助生成','异常排查','评审优化')
    blocks=section.split('\n\n')
    certified={}
    for source in sources:
        eid=evidence_id(source)
        if eid not in indexed_ids or f'[{eid}]' not in section:
            continue
        raw,origin=source_body(source)
        raw=re.sub(r'\s+','',raw)
        if origin!='discovery_summary' and all(token in raw for token in (*anchors,'ISO/IEC42001:2023')):
            certified[eid]=raw
    if not certified:
        return section,[]
    archive=[]
    for index,block in enumerate(blocks):
        if not block.startswith(target+'在人工智能') or '\n' in block:
            continue
        sentences=block.split('。')
        if len(sentences) not in (4,5) or sentences[-1] or not all(anchor in sentences[1] for anchor in anchors):
            continue
        if 'ISO/IEC 42001:2023人工智能管理体系国际认证' not in sentences[2]:
            continue
        if ('具备行业领先地位' in sentences[0] and '年度报告披露' in sentences[1]
                and len(sentences)==5 and '上述信息源自公司官方披露' in sentences[3]):
            for eid in certified:
                if not any('年度报告披露' in item and '通过 ISO/IEC 42001:2023' in item and f'[{eid}]' in item
                           for item in blocks if item is not None):
                    continue
                blocks[index]=(f'年报披露了公司将 AI 用于研发流程的做法。'
                               f'判断这些做法的相对成效，仍需同口径的第三方测试或同业数据。[{eid}]')
                archive.append(block)
                break
        if ('具备一定技术积累' in sentences[0] and '披露的董事会文件' in sentences[1]
                and len(sentences)==4 and index+1<len(blocks)
                and blocks[index+1].startswith('在产品认可度方面，同一来源显示')):
            award=re.search(r'20\d{2}中国AI智能体百强',blocks[index+1])
            if not award:
                continue
            for eid,raw in certified.items():
                if award[0] not in raw:
                    continue
                if not any(all(anchor in item for anchor in anchors) and f'[{eid}]' in item for item in blocks[:index] if item is not None):
                    continue
                if not any('通过 ISO/IEC 42001:2023' in item for item in blocks if item is not None):
                    continue
                blocks[index]=None
                archive.extend((block,blocks[index+1]))
                blocks[index+1]=blocks[index+1].replace(
                    '在产品认可度方面，同一来源显示',f'在产品认可度方面，公司公开披露资料[{eid}]显示',1)
                break
    return '\n\n'.join(block for block in blocks if block is not None),archive


def align_employee_feedback(section, target, sources, indexed_ids, *, people_section=''):
    """Put the verified survey ahead of policy context and keep distinct disclosures."""
    from .company_people import align_people_source_scope, annual_turnover_disclosure

    match=re.search(r'(?ms)^### 员工评价\n\n(?P<body>.*?)(?=^### |\Z)',section)
    if not match:
        return section,[]
    body=match['body']
    origin=re.compile(r'调查原件见20\d{2}年可持续发展报告 PDF 第 \d+ 页。\[(E-[0-9A-F]{12})\]')
    cited,_=align_people_source_scope(origin.sub('',body,count=1),target,sources,survey_source_ids=indexed_ids)
    locator=origin.search(cited)
    if not locator:
        return section,[]
    blocks=cited.rstrip('\n').split('\n\n')
    first=next(i for i,block in enumerate(blocks) if locator[0] in block)
    shared_sources=set(cited_evidence_ids(blocks[first]))
    score=re.compile(r'20\d{2}年，公司员工满意度调查得分为\d{1,3}分（满分\d{1,3}分），'
                     r'共计[0-9,]+名员工参与(?:该|满意度)调查。')
    survey=score.search(blocks[first])
    if not survey:
        return section,[]
    people_survey=score.search(people_section)
    details_in_people=bool(people_survey and
        re.sub(r'(?:该|满意度)调查','调查',people_survey[0])==
        re.sub(r'(?:该|满意度)调查','调查',survey[0]) and locator[1] in cited_evidence_ids(people_section))
    management_terms=('董事会','业绩','年薪定级','岗位安排','绩效奖金制')
    described_management=any(block.startswith('根据') and '年度报告披露' in block and
        all(term in block for term in management_terms) for block in blocks)
    identical=re.compile(re.escape(survey[0].split('名员工参与')[0])+r'名员工参与(?:该|满意度)调查[。；]')
    scoped=re.compile(r'[，,]?但本次(?:提供的)?(?:本次)?已核对的资料中尚未见到普通员工的满意度调查、')
    interpretation=('并未提供员工对公司管理、文化或工作环境的主动主观评价数据'
                    '（如满意度调查、离职率分析或员工访谈记录）')
    turnover_gap='本次核对尚未见到第三方独立访谈记录或具体的员工离职率等量化评价指标。'
    turnover=annual_turnover_disclosure(target,sources,indexed_ids) if turnover_gap in body else None
    for i,block in enumerate(blocks):
        block=scoped.sub('。本次核对尚未见到',block)
        if i==first:
            block=block.replace('基于上述满意度得分及参与人数，可对员工对公司的整体评价进行初步研判。',
                                '该得分反映参与调查员工的反馈。问卷发放范围和分项结果仍待核对。')
            if details_in_people and all(word in block[:survey.start()] for word in ('敬业度','同事关系','学习与发展')):
                block='据公司可持续发展报告披露，'+block[survey.start():]
                source=origin.search(block)
                assert source is not None
                limit='该得分反映参与调查员工的反馈。问卷发放范围和分项结果仍待核对。'
                remaining=block[source.end():].replace(limit,'',1)
                block=block[:source.end()]+'参与者反馈及调查口径见第8章。'
                if remaining.strip():
                    block+='\n\n'+remaining.strip()
        if (described_management and block.startswith('**高管考评机制**') and
                all(term in block for term in management_terms) and not re.search(r'\d',block)):
            block=''
        if turnover and turnover_gap in block:
            eid=turnover['evidence_id']
            summary=f'公司已披露{turnover["period"]}整体员工流失率'
            if any('整体员工流失率' in line and turnover['period'] in line and turnover['value']+'%' in line
                   and f'[{eid}]' in line for line in people_section.splitlines()):
                summary+='，具体口径见第8章'
            else:
                summary+=f'为{turnover["value"]}%（PDF 第 {turnover["page"]} 页）'
            block=block.replace(turnover_gap,'本次核对尚未见到第三方独立访谈记录。'+summary+f'。[{eid}]')
        if block.startswith('**局限说明**'):
            block=block.replace('，但'+interpretation,'。这些激励执行数据应与员工反馈分开解读')
        if i!=first and shared_sources.intersection(cited_evidence_ids(block)):
            block=identical.sub('',block,count=1)
        if details_in_people and i!=first and '校企活动' in block and '学生参与' in block:
            lead=re.match(r'^根据[^。]*内部满意度调查数据及雇主品牌反馈。调查围绕[^。]*闭环管理机制。',block)
            if lead and not cited_evidence_ids(lead[0]):
                block='以下是公司披露的校招活动和学生反馈。'+block[lead.end():]
        blocks[i]=block
    blocks.insert(0,blocks.pop(first))
    revised='\n\n'.join(block for block in blocks if block)+body[len(body.rstrip('\n')):]
    if revised==body:
        return section,[]
    tail=section[match.end('body'):].replace('、量化满意度评分（如NPS）','、独立采集的量化满意度评分（如NPS）')
    return section[:match.start('body')]+revised+tail,[body.rstrip()]


def _value(value,unit):
    if value in {'/','—','-'}:return '未载'
    if '满分' in value:return value
    if unit=='分数':return value+'分'
    if unit=='%' and value.endswith(('以上','以下')):return value[:-2]+'%'+value[-2:]
    return value+unit


def counterparty_excerpt(raw, aliases):
    """One original cooperation passage, excluding repeated mobile headers.

    Do not deduplicate on numbers or approximate similarity: a later sentence
    may disclose a different product, geography or stage of the cooperation.
    """
    pieces=re.split(r'(?<=[。；])\s*|(?<!\bCo\.)(?<=[.!?])\s+(?=[A-Z])|\n\s*\n',raw)
    selected=[];seen=set()
    for piece in pieces:
        piece=re.sub(r'\s+',' ',piece).strip()
        key=compact(piece)
        if not piece or key in seen:continue
        seen.add(key)
        if re.search(r'[A-Za-z]',piece) and not re.search(r'[。；.!?]["”’)]*$',piece):continue
        if _mentions(piece,aliases) and re.search(r'jointly developed|collaboration|共同开发|签订合约|签署协议',piece,re.I):
            if 30<=len(piece)<=1000:selected.append(piece)
    # Each retained passage independently contains the target and action;
    # fragments around another legal entity are not joined by proximity.
    return selected[:2]


def aliases_for_target(target,sources):
    aliases={target}
    short=re.sub(r'(?:股份有限公司|有限责任公司|有限公司)$','',target)
    if len(short)>=2:aliases.add(short)
    for source in sources or []:
        if not _primary_filing(source,target):continue
        head=str(get(source,'content'))[:7000]
        quarter=quarter_report_period(str(get(source,'content')),target)
        if quarter:
            aliases.update(a for a in quarter['issuer_aliases'] if a not in {'公司','本公司','我们','本集团','集团'})
        m=re.search(r'公司(?:的)?外文名称缩写(?:[（(]如有[）)])?\s*[:：|]?\s*([A-Z][A-Z0-9.-]{1,20})',head)
        if m:aliases.add(m[1])
    return aliases


def benchmark_discovery_queries(sources,target,seen=None,as_of_date=''):
    """Use an abbreviation actually disclosed by the issuer, not a guessed brand."""
    from datetime import date
    seen=seen if seen is not None else set()
    try:year=date.fromisoformat(as_of_date).year if as_of_date else date.today().year
    except ValueError:return []
    aliases=sorted(a for a in aliases_for_target(target,sources) if a.isascii() and re.fullmatch(r'[A-Z][A-Z0-9.-]{1,19}',a))
    rows=[]
    for alias in aliases[:2]:
        query=f'"{alias}" {year} market share peers original statistics tracker'
        if query in seen:continue
        seen.add(query)
        rows.append({'module':TITLE,'query':query,'search_tier':'open_web','evidence_scope':'industry_context',
                     'company_role':'benchmark','company_name':target,'discovery_basis':'issuer_disclosed_abbreviation'})
    return rows


def _mentions(text,aliases):
    return any(re.search(r'(?<![A-Za-z0-9])'+re.escape(a)+r'(?![A-Za-z0-9])',text,re.I)
               if a.isascii() else a in text for a in aliases)


def _research_issuer(title,aliases):
    # Mentioning the parent inside a subsidiary's research headline does not
    # identify the parent as the issuer being assessed.
    title=re.sub(r'^\s*(?:20\d{2}年)?\s*','',title)
    return any(re.match(re.escape(a)+r'(?:[（(]\d{4,6}(?:\.[A-Z]+)?[）)])?(?:[:：|]|研究报告|研报|$)',title,re.I)
               for a in sorted(aliases,key=len,reverse=True))


def survey_table_rows(page):
    """Use explicit year headers and delimited cells, including score scales."""
    view=OriginalTextView(page.get('text'))
    raw=view.text.replace('|',' ')
    headers=list(re.finditer(r'指标(?:名称)?\s+单位\s+((?:20\d{2}年\s*){1,4})',raw))
    value=r'(?:[-+]?\d[\d,]*(?:\s*\.\s*\d+)?(?:以上|以下)?(?:\s*[（(]满分\s*\d+\s*分[）)])?|[/—-])'
    rows=[]
    for i,header in enumerate(headers):
        years=re.findall(r'20\d{2}',header[1])
        if len(set(years))!=len(years):continue
        end=headers[i+1].start() if i+1<len(headers) else len(raw)
        for metric,(aspect,unit) in METRICS.items():
            cells=r'\s+'.join('('+value+')' for _ in years)
            pattern=r'(?m)^[ \t]*(?P<metric>'+re.escape(metric)+r')\s+(?:\d{1,2}\s+)?'+re.escape(unit)+r'\s+'+cells+r'[ \t]*$'
            for m in re.finditer(pattern,raw[header.end():end]):
                values=[re.sub(r'\s+','',x) for x in m.groups()[1:]];order=sorted(range(len(years)),key=lambda j:years[j])
                current=order[-1];prior=order[-2] if len(order)>1 else None
                if values[current] in {'/','—','-'}:continue
                label=view.quote(header.end()+m.start('metric'),header.end()+m.end('metric'))
                fact=label+'：'+years[current]+'年'+_value(values[current],unit)
                if prior is not None:fact+='；'+years[prior]+'年'+_value(values[prior],unit)
                rows.append({'aspect':aspect,'metric':metric,'source_metric':label,'unit':unit,'value':values[current],
                             'previous_value':values[prior] if prior is not None else '—','period':years[current]+'年',
                             'previous_period':years[prior]+'年' if prior is not None else '', 'fact':fact,
                             'evidence_quote':view.quote(header.end()+m.start(),header.end()+m.end()).strip(),'page':page['page']})
    return rows


def _market_period(text):
    months={'Jan':1,'January':1,'Apr':4,'April':4,'May':5,'Jun':6,'June':6,'Jul':7,'July':7,'Aug':8,'August':8,'Sep':9,'September':9}
    m=re.search(r'(?:From Jan(?:uary)? to |January[-– ])([A-Za-z]+)\s+(20\d{2})',text)
    if m and m[1] in months:return f'{m[2]}年1—{months[m[1]]}月'
    return ''


def survey_chart_rows(page,source_sha,*,as_of_year=None):
    rows=[]
    if not re.fullmatch(r'[a-f0-9]{64}',str(source_sha or '')):return rows
    for chart in page.get('survey_charts') or []:
        if (chart.get('version')!=CHART_VERSION or chart.get('method')!='native_vector_line_chart'
                or chart.get('source_sha256')!=source_sha or chart.get('page')!=page.get('page')):continue
        caption=OriginalTextView(chart.get('caption'))
        if compact(caption.text) not in compact(OriginalTextView(page['text']).text):continue
        scale=re.search(r'[（(]满分\s*(\d+(?:\.\d+)?)\s*分[）)]',caption.text)
        if not scale or scale[1]!=chart.get('score_scale'):continue
        points=chart.get('points') or []
        if len(points)<2 or any(not re.fullmatch(r'20\d{2}',str(p.get('year',''))) for p in points):continue
        if as_of_year and any(int(p['year'])>as_of_year for p in points):continue
        if any(int(a['year'])>=int(b['year']) for a,b in zip(points,points[1:])):continue
        if any(not re.fullmatch(r'\d+(?:\.\d+)?',str(p.get('value',''))) for p in points):continue
        if any(not 0<=float(p['value'])<=float(scale[1]) for p in points):continue
        metric=caption.text[:scale.start()].strip();original_metric=caption.quote(0,scale.start()).strip()
        prior,current=points[-2:]
        unit='分数';suffix='（满分'+scale[1]+'分）'
        rows.append({'aspect':'员工评价','metric':metric,'source_metric':original_metric,'unit':unit,
            'value':current['value']+suffix,'previous_value':prior['value']+suffix,
            'period':current['year']+'年','previous_period':prior['year']+'年','page':page['page'],
            'fact':original_metric+'：'+current['year']+'年'+current['value']+'分'+suffix+'；'+prior['year']+'年'+prior['value']+'分'+suffix,
            'evidence_quote':chart['caption'],'chart_evidence':chart,'population_scope':original_metric,
            'definition':'图题原名及原始量表；年份、数值标签、折线顶点与坐标轴独立核对，不等同全体员工满意度'})
    return rows


def _market_rows(text,aliases):
    """Narrative benchmark rows require a stated period, scope and metric.

    The EV-battery profile preserves the publication's registered-vehicle
    denominator; no company name, supplier or share is embedded in this rule.
    Other market formats remain attributed context until a comparable row can
    be extracted with the same explicit basis.
    """
    period=_market_period(text)
    if not period or not re.search(r'EV\s*[,，]\s*PHEV\s*[,，]\s*HEV',text):return []
    if not re.search(r'registered\s+(?:around the world|worldwide)|registered\s+worldwide',text,re.I):return []
    entities=list(re.finditer(r'\b([A-Z]{2,15}(?:\s+[A-Z][A-Za-z0-9&.-]+){0,3})\b\s+(?:secured|remained|retained|recorded|posted|maintained|held|ranked|took|grew|kept|fell)\b',text))
    rows=[]
    for pos,m in enumerate(entities):
        end=entities[pos+1].start() if pos+1<len(entities) else len(text)
        quote=re.sub(r'\s+',' ',text[m.start():min(end,m.start()+650)]).strip()
        # Stop at the combined-share sentence: it is not one entity's share.
        quote=re.split(r'(?:The combined|Together,|The two companies)',quote)[0].strip()
        share=None;previous_share=''
        for pattern,group in [(r'share[^;\n]{0,150}?from\s+\d+(?:\.\d+)?%\s+to\s+(\d+(?:\.\d+)?)%',1),
                              (r'(?:market\s+)?share\s+(?:rose|climbed)[^;\n]{0,100}?to\s+(\d+(?:\.\d+)?)%',1),
                              (r'(?:with|capturing|a)\s+(\d+(?:\.\d+)?)%\s+market share',1),
                              (r'market share[^;\n]{0,80}?to\s+(\d+(?:\.\d+)?)%',1)]:
            hit=re.search(pattern,quote,re.I)
            if hit:share=hit[group];break
        if not share:continue
        prior=re.search(r'share[^;\n]{0,150}?from\s+(\d+(?:\.\d+)?)%\s+to\s+'+re.escape(share)+r'%',quote,re.I)
        if prior:previous_share=prior[1]+'%'
        rows.append({'entity':m[1],'value':share+'%','unit':'%', 'period':period,'metric':'全球注册EV/PHEV/HEV电池使用量份额',
                     'fact':quote,'evidence_quote':quote,'target_row':_mentions(m[1],aliases),
                     'previous_value':previous_share,
                     'basis':'全球注册EV、PHEV、HEV电池使用量；不等同第三方外供市场或整车份额'})
    # A source must contain the target as well as a peer under this exact basis.
    return rows if any(r['target_row'] for r in rows) and any(not r['target_row'] for r in rows) else []


def build_reputation_package(cleaned,target,sources=None,*,limit=30000,as_of=''):
    aliases=aliases_for_target(target,sources);hosts=_issuer_hosts(sources,target)
    cards_by_url=defaultdict(list)
    for card in cleaned.get('facts') or []:
        if isinstance(card,dict) and EID.fullmatch(str(card.get('evidence_id') or '')):
            cards_by_url[str(card.get('source_url') or '')].append(card)
    records=[];counts=Counter();seen=set()
    def add(card,kind,aspect,text,**fields):
        if not text or len(text)>1000:return
        record={'kind':kind,'aspect':aspect,'fact':text,'evidence_quote':fields.pop('evidence_quote',text),
                'evidence_id':card['evidence_id'],'evidence_ids':[card['evidence_id']],
                'source_url':card.get('source_url',''),'source_title':card.get('source_title',''),
                'publication_date':meta.get('publication_date',''),**fields}
        key=(kind,aspect,record.get('period'),compact(text))
        if key in seen:counts['duplicate_claim']+=1;return
        seen.add(key);records.append(record)
    for source in sources or []:
        url=str(get(source,'url'));raw,origin=source_body(source);meta=get(source,'source_metadata',{}) or {}
        inferred=statistics_publisher_identity(url,raw) or research_publisher_identity(url,raw)
        if inferred and not meta.get('publisher_role') and meta.get('publisher_verified') is not False:
            meta={**meta,**inferred}
        if origin=='discovery_summary':counts['discovery_only']+=1;continue
        if meta.get('entity_validation') in {'rejected','ambiguous'}:continue
        issuer=management_issuer(source,target,hosts)
        cards=[c for c in cards_by_url[url] if c.get('eligible_for_report') is not False
               and c.get('entity_match') not in {'mismatch','ambiguous','out_of_scope'} and c.get('source_entity_validation')!='rejected']
        # An omitted cleaner card is not an absent original. Recover only an
        # archive locator from an authenticated issuer or verified statistics
        # publisher; all claims below still come from original fields/pages.
        # Explicitly excluded cards never get resurrected by this fallback.
        if not cards and not cards_by_url[url] and (issuer or (meta.get('publisher_role') in {'statistics_origin','independent_research'} and meta.get('publisher_verified') is True)):
            from .company_risk_register import source_anchor
            anchor=source_anchor(source,{})
            if anchor:
                cards=[anchor];counts['original_locator_recovered']+=1
        if not cards:continue
        card=cards[0];title=str(get(source,'title'));host=(urlparse(url).hostname or '').lower().removeprefix('www.')
        if meta.get('publisher_role')=='independent_research' and meta.get('publisher_verified') is True:
            for original in re.split(r'(?<=[。；])\s*|\n\s*\n',raw):
                quote=original.strip();normal=match_text(quote)
                if not 25<=len(quote)<=650 or not _mentions(normal,aliases):continue
                if not re.search(r'市场份额|市场地位|竞争优势|主要市场',normal):continue
                if re.search(r'预计|预测|将会|将于|如果|未来',normal):continue
                add(card,'research_view','行业地位',quote,period=meta.get('publication_date') or '研究发布日期未明确',
                    mode='原发布机构研究观点／非完整定量对标',publisher=meta.get('publisher_name') or '原发布机构',rank=3,
                    note='保留原文主体、时点及归因；未载精确份额时不补数，不作为当前排名、独立访谈或投资评分。')
        extraction=meta.get('document_extraction') or {}
        counts['omitted_pdf_pages']+=int(extraction.get('omitted_pages') or 0)
        counts['low_text_pdf_pages']+=len(extraction.get('needs_ocr_pages') or [])
        if issuer:
            report_year=re.search(r'20\d{2}',raw[:1500])
            for page in document_pages(source):
                chart_rows=survey_chart_rows(page,(extraction.get('survey_charts') or {}).get('source_sha256'),
                                             as_of_year=int(report_year[0]) if report_year else None)
                view=OriginalTextView(page['text'])
                method=re.search(r'(?:我们|本公司|本集团)[^。；\n]{0,25}(?:开展|组织|实施)[^。；\n]{0,30}员工(?:敬业度|满意度)调查[^。；]{0,220}[。；]',view.text)
                if method and not re.search(r'没有|未曾|未开展|尚未',method[0]):
                    year=re.search(r'20\d{2}',raw[:1500])
                    chart=re.search(r'[^\n]{0,30}员工调查分数[（(]满分\d+分[）)]',view.text)
                    quote=view.quote(method.start(),method.end())
                    add(card,'survey_method','员工评价',quote,period=year[0]+'年' if year else '文件年度未绑定',
                        page=page['page'],evidence_quote=quote,mode='公司披露的调查方法，非本项目独立调查',
                        survey_scope=view.quote(chart.start(),chart.end()) if chart else '',
                        chart_bound=bool(chart_rows),rank=4 if chart else 2)
                for row in survey_table_rows(page)+chart_rows:
                    aspect=row.pop('aspect');claim=row.pop('fact')
                    note='公司披露的调查分数；不是独立访谈，分数与NPS目标不相互替代。' if aspect=='员工评价' else '公司披露指标；不能据此认定市场整体认可或无投诉。'
                    if row['metric'] in {'客户满意度','用户满意度'}:
                        foot=re.search(re.escape(row['metric'])+r'指[^。\n]{1,100}',view.text)
                        row['definition']=view.quote(foot.start(),foot.end()) if foot else '本页未明确满意度定义'
                        note+=' '+row['definition']
                    if row['metric'].startswith('客户投诉') or row['metric']=='接获的客户投诉数目':
                        foot=re.search(r'包含售后阶段[^\n]{1,150}',view.text)
                        row['definition']=view.quote(foot.start(),foot.end()) if foot else '本页统计范围说明待核验'
                    scope=re.search(r'客户(?:服务|权益)[^。\n]{0,35}相关数据的统计口径[^。\n]{1,160}',view.text)
                    if scope:
                        row['population_scope']=view.quote(scope.start(),scope.end())
                        row['definition']=(row.get('definition','')+'；'+row['population_scope']).strip('；')
                    add(card,'survey',aspect,claim,mode='公司披露／非独立访谈',note=note,rank=3,**row)
        # Retain original company/brand attribution in research commentary.
        # Analysts' views are not competitors' or customers' statements.
        publisher=re.search(r'(?:来源[:：]|机构[:：])\s*([^\n]{1,50}证券[^\n]{0,20})',raw)
        if publisher and _research_issuer(title,aliases):
            date=re.search(r'20\d{2}[-/]\d{2}[-/]\d{2}',raw[:2500]);period=date[0].replace('/','-') if date else '研报日期未明确'
            views=[]
            for sentence in re.split(r'(?<=[。；])\s*',raw):
                sentence=re.sub(r'\s+',' ',sentence).strip()
                if not 25<=len(sentence)<=350 or 'http' in sentence or '|' in sentence:continue
                if re.search(r'我们认为|相比竞品|与主要竞品',sentence) and re.search(r'竞争|产品力|智驾|营销|渠道|不足|差距',sentence):
                    views.append(sentence)
            for view in views[-2:]:
                publisher_name=re.split(r'\s+20\d{2}[-/]',publisher[1].strip())[0]
                add(card,'research_view','竞品评价',view,period=period,mode='券商研究观点（转载）',publisher=publisher_name,rank=1)
            if re.search(r'分别为方面|同比\+24pp|3024万辆',compact(raw)):
                counts['layout_noise']+=1
        # Explicit counterparty-issued material may support a dated cooperation
        # statement. It cannot be upgraded to endorsement or current sales.
        if meta.get('publisher_role')=='counterparty_official' and meta.get('publisher_verified') is True and _mentions(raw,aliases):
            for sentence in counterparty_excerpt(raw,aliases):
                add(card,'partner_statement','合作方评价',sentence,period=meta.get('publication_date') or '公告日期未明确',
                    mode='合作方公开公告／非访谈',rank=3)
        for row in _market_rows(raw,aliases):
            claim=row.pop('fact')
            add(card,'benchmark','同业对标',claim,mode='原发布机构统计' if meta.get('publisher_role')=='statistics_origin' else '转载统计／原发布待核验',rank=3 if meta.get('publisher_role')=='statistics_origin' else 1,**row)
        if meta.get('publisher_role')=='independent_survey' and meta.get('scope_verified') is True and meta.get('evidence_scope')=='industry_context':
            # Industry survey background remains industry-level even when it
            # is issued by an authoritative body. Never assign its score to
            # the target or rank it against the company's own service NPS.
            scope=str(meta.get('industry_name') or '')
            article=raw
            stamp=re.search(r'发布于[：:]\s*20\d{2}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}',article)
            if stamp:article=article[stamp.end():]
            sentences=[re.sub(r'\s+',' ',s).strip() for s in re.split(r'(?<=[。])\s*',article)]
            intro=next((s for s in sentences if 20<len(s)<350 and scope and scope in s and re.search(r'发布20\d{2}年.*用户满意度',s)),None)
            result=next((s for s in sentences if 20<len(s)<350 and re.search(r'指数达\s*\d+(?:\.\d+)?分',s)),None)
            method=next((s for s in sentences if 20<len(s)<500 and '有效调查样本' in s),None)
            if intro and result:
                claim=intro+result+(method or '')
                add(card,'industry_survey','综合软实力',claim,period=meta.get('publication_date') or '发布期未载',
                    mode='独立机构行业调查／非目标公司得分',rank=3,evidence_scope='industry_context')
    selected=[]
    # One latest period per survey metric; preserve source conflicts instead of
    # overwriting values or treating alternative units as equal.
    for metric in dict.fromkeys(r['metric'] for r in records if r['kind']=='survey'):
        rows=sorted([r for r in records if r['kind']=='survey' and r['metric']==metric],key=lambda r:(_period_rank(r['period']),r['rank']),reverse=True)
        if not rows:continue
        latest=rows[0];same=[r for r in rows if r['period']==latest['period']]
        values={(r['value'],r['unit']) for r in same}
        selected.append(latest)
        if len(values)>1:
            latest['note']+=' 同期来源数值存在差异，暂不形成比较结论。';counts['survey_conflict']+=1
            selected += [r for r in same[1:] if (r['value'],r['unit'])!=(latest['value'],latest['unit'])][:2]
    for kind,quota in [('research_view',2),('partner_statement',2),('industry_survey',1),('survey_method',1)]:
        selected += sorted([r for r in records if r['kind']==kind],key=lambda r:(_period_rank(r['period']),r.get('rank',0)),reverse=True)[:quota]
    benchmarks=[r for r in records if r['kind']=='benchmark']
    if benchmarks:
        best=max(benchmarks,key=lambda r:(_period_rank(r['period'])[0],int(re.search(r'—(\d+)月',r['period'])[1]),r['rank']))
        selected += [r for r in benchmarks if r['period']==best['period'] and r['source_url']==best['source_url']][:8]
    delivered=[]
    for r in selected:
        if len(json.dumps(delivered+[r],ensure_ascii=False))<max(0,limit-2500):delivered.append(r)
        else:counts['budget_excluded']+=1
    gaps=['独立员工、客户/竞品及合作方访谈尚需实际开展；公司披露、研究观点与公开合作公告不能替代访谈。',
          '调查样本数、抽样方法、回收率及独立验证范围仍需核对；投诉指标缺客户基数时不计算投诉率。',
          '不同产品、地区、时期、统计分母和自供/外供范围不得混成一个竞争力排名；历史观点需用新资料更新。']
    if counts['layout_noise']:gaps.append('转载研报存在数字/排版错乱，未将其中无法绑定市场和时期的份额作为定量对标。')
    if counts['survey_conflict']:gaps.append('同一调查指标同期来源值存在差异，须核对原页及统计范围。')
    if counts['omitted_pdf_pages']:gaps.append('部分PDF受提取页数或字符预算限制尚未覆盖全文，未选出指标不等于公司未披露。')
    if counts['low_text_pdf_pages']:gaps.append(pending_ocr_notice(sources,'部分PDF页面文字很少（可能含封面），未实际执行OCR；本章仅采用已取得的明确文本与表格。'))
    findings=[]
    score=next((r for r in delivered if r['kind']=='survey' and r['metric']=='员工满意度分数'),None)
    if score and not counts['survey_conflict']:
        numeric=r'([-+]?\d+(?:\.\d+)?)([（(]满分\d+分[）)])?'
        current=re.fullmatch(numeric,score['value']);prior=re.fullmatch(numeric,score['previous_value'])
        if current and prior and current[2]==prior[2]:
            delta=Decimal(current[1])-Decimal(prior[1])
            findings.append({'aspect':'员工评价','fact':'公司披露的员工满意度分数由'+_value(score['previous_value'],score['unit'])+'变为'+_value(score['value'],score['unit'])+'，差额'+str(delta)+'分；样本及调查方法的一致性仍需核对。','evidence_ids':score['evidence_ids']})
    for r in delivered:
        if r['kind']=='benchmark' and r['target_row'] and r.get('previous_value'):
            delta=Decimal(r['value'].rstrip('%'))-Decimal(r['previous_value'].rstrip('%'))
            findings.append({'aspect':'行业地位','fact':'同一统计发布记载，'+r['entity']+'份额由上年同期'+r['previous_value']+'变为'+r['value']+'，变化'+str(delta)+'个百分点；这是细分统计口径内的份额变化，不是整体产品质量结论。','evidence_ids':r['evidence_ids']})
    from .company_selection_audit import selection_audit
    from .company_time_context import annotate_time_context
    annotate_time_context({'facts':delivered},sources,as_of)
    return {'version':VERSION,'target_name':target,'facts':delivered,'findings':findings,'information_gaps':gaps,
            'selection_audit':selection_audit(records,delivered),
            'diagnostic':{'candidate_claims':len(records),'delivered_claims':len(delivered),
                          'by_kind':dict(Counter(r['kind'] for r in delivered)),'filters':dict(counts)}}


def render_reputation(package):
    facts=package['facts'];lines=['## 5. '+TITLE,'']
    for heading in HEADINGS:
        lines+=['### '+heading,'']
        rows=[r for r in facts if r['aspect']==heading and r['kind']!='industry_survey']
        if heading in {'员工评价','综合软实力'}:
            methods=[r for r in rows if r['kind']=='survey_method'];rows=[r for r in rows if r['kind']=='survey']
            for r in methods:
                lines+=['- '+r['period']+'，'+r['mode']+'：'+r['fact']+' '+refs(r)+f"（物理页{r['page']}）"]
                if r.get('survey_scope'):
                    if r.get('chart_bound'):
                        lines+=['- “'+r['survey_scope']+'”已按原图标签和坐标核对；样本人群按图题保留，不扩写为全体员工满意度。']
                    else:lines+=['- 原件另有“'+r['survey_scope']+'”图表；尚未可靠绑定各年图示分值，不能猜读为全体员工满意度或认定未披露调查结果。']
            if rows:
                lines+=_table(['指标','当期值','比较期值','性质与范围','来源／页码'],[
                    [r.get('source_metric',r['metric']),r['period']+' '+_value(r['value'],r['unit']),r['previous_period']+' '+_value(r['previous_value'],r['unit']),
                     r['mode']+'；'+r.get('definition',''),refs(r)+f"（PDF物理页{r['page']}）"] for r in rows])
                lines+=['','以上为公司披露的调查或服务指标，不能当作本次项目已完成的独立访谈。'+('分数和百分比、满意度和敬业度分开，不由一项总分推出各岗位一致满意。' if heading=='员工评价' else '满意度与投诉数量并列；投诉绝对量缺少客户基数，不能直接比较投诉发生率或认定质量改善。')]
                if any('差异' in r.get('note','') for r in rows):lines+=['同期记录存在数值差异，暂不据此下比较结论。']
            else:lines+=['本章尚无可核对的调查结果，独立评价待核验。']
            if heading=='综合软实力':
                for r in facts:
                    if r['kind']=='industry_survey':
                        lines+=['','外部行业背景：'+r['fact']+' '+refs(r),
                                '该机构调查覆盖行业，未给出目标公司单独得分；不能与公司自报售后NPS直接比较，也不能将行业分数赋给目标公司。']
        elif heading=='竞品评价':
            lines+=['尚无本项目已完成的竞品访谈。下列材料如有列示，属于外部研究观点，不能改称竞品、员工或消费者的直接评价。']
            for r in rows:lines+=['- '+r['period']+'，'+r.get('publisher','研究来源')+'：'+r['fact']+' '+refs(r)]
        elif heading=='合作方评价':
            if rows:
                for r in rows:lines+=['- '+r['period']+' '+r['mode']+'：'+r['fact']+' '+refs(r)]
                lines+=['合作公告只支持其记载的产品、伙伴、日期及合作阶段，不证明持续履约、当前销售或对全部技术的认可。']
            else:lines+=['尚无可核对的合作方独立评价；目标公司的合作宣传不作为对方信任背书。']
        elif heading=='行业地位':
            rows=[r for r in facts if r['kind']=='benchmark' and r['target_row']]
            views=[r for r in facts if r['kind']=='research_view' and r['aspect']=='行业地位']
            if rows:
                for r in rows:lines+=['- '+r['period']+'，'+r['entity']+'在“'+r['metric']+'”口径下为'+r['value']+'。'+refs(r)]
                lines+=['该位置仅适用于所列细分市场、期间与统计分母，不能外推为整家公司所有业务的领先地位。']
            else:lines+=['本章尚未形成同口径行业位置数据，待补原发布机构统计。']
            for r in views:
                lines+=['- '+r['period']+'，'+r.get('publisher','研究来源')+'（'+r['mode']+'）：'+r['fact']+' '+refs(r),r.get('note','')]
        elif heading=='技术实力':
            lines+=['技术投入、产品发布、第三方测评和实际用户体验分别核对。研发投入及资本化见第四章、研发落地与经营数据见第六章；本章不重复计算研发占比，也不把业务分部收入当公司总收入。']
            if any(r['kind']=='partner_statement' for r in facts):lines+=['已列的特定产品合作可支持该产品存在技术协作，不能从其他品牌的合作推导目标公司的依赖关系。']
        elif heading=='同业对标':
            if rows:
                lines+=_table(['公司','期间','指标与统计范围','份额','证据性质','来源'],[
                    [r['entity'],r['period'],r['basis'],r['value'],r['mode'],refs(r)] for r in rows])
                lines+=['','只比较同一发布、同一期间和同一指标的公司；不将某同行半年业务毛利率写成全年，也不拿其业务毛利率与目标公司整体毛利率直接对比。']
            else:lines+=['尚无达到同产品、同期间、同地区及同分母条件的完整对标组，暂不拼表。']
        for finding in package.get('findings',[]):
            if finding['aspect']==heading:lines+=['',finding['fact']+refs(finding)]
        lines+=['']
    lines+=['**评价与对标的资料限制**','']+['- '+x for x in package['information_gaps']]
    return '\n'.join(lines)


def reputation_errors(text,package):
    errors=[]
    if text.strip()!=render_reputation(package).strip():errors.append('第五章出现未受原文支持的改写')
    allowed={eid for r in package['facts'] for eid in r['evidence_ids']}
    if set(cited_evidence_ids(text))-allowed:errors.append('第五章存在未知证据编号')
    if not package['facts']:errors.append('第五章没有可核对的评价及对标材料')
    return errors
