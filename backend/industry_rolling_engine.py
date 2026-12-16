"""Incremental industry research. External research and model transport are injected."""
import hashlib
import json
import re
from difflib import SequenceMatcher
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

try:
    from . import industry_chapter_specs as contracts
    from .industry_chart_renderer import clean_chart_label, render_market_scale_comparison, render_competition_landscape
    from .industry_chart_renderer import render_market_trend_chart, render_timeline_diagram
    from .industry_corpus import call_model, is_aggregator_url, product_names, strip_pdf_noise
    from .industry_chapter_specs import INDUSTRY_CHAPTER_SPECS, CHAIN, PLAYERS, SHARE, extract_chapter2_anchors
    from .industry_corpus import IndustryCorpusStore, classify_source_tier, is_company_name, model_json, model_reply, review_sources_incremental, source_id
    from .json_utils import parse_json_output
    from .industry_chart_renderer import render_industry_chain_diagram
    from .industry_fact_contracts import sanitize_internal_leakage, strip_model_formatting
except ImportError:
    import industry_chapter_specs as contracts
    from industry_chart_renderer import clean_chart_label, render_market_scale_comparison, render_competition_landscape
    from industry_chart_renderer import render_market_trend_chart, render_timeline_diagram
    from industry_corpus import call_model, is_aggregator_url, product_names, strip_pdf_noise
    from industry_chapter_specs import INDUSTRY_CHAPTER_SPECS, CHAIN, PLAYERS, SHARE, extract_chapter2_anchors
    from industry_corpus import IndustryCorpusStore, classify_source_tier, is_company_name, model_json, model_reply, review_sources_incremental, source_id
    from json_utils import parse_json_output
    from industry_chart_renderer import render_industry_chain_diagram
    from industry_fact_contracts import sanitize_internal_leakage, strip_model_formatting


REF = re.compile(r'\[(E-[A-Z0-9-]+)\]')
SPACED_REF = re.compile(r'\[\s*(E-[A-Z0-9-]+)\s*\]')
UNPREFIXED_REF = re.compile(r'\[([A-F0-9]{16,24})\]')
BARE_REF = re.compile(r'(?<![A-Za-z0-9\[])(E-[A-F0-9]{12,24})(?![A-Za-z0-9_\]\-])')
PSEUDO_REF = re.compile(r'\[\s*B-[A-F0-9]{12,24}\s*\]|\[\s*E-[^\]\n|]*[a-z_ ][^\]\n|]*\]|'
                        r'(?<![\w\[])E-[A-Za-z0-9_][A-Za-z0-9_-]*(?![\w\]])', re.ASCII)
INTERNAL_KEY = re.compile(r'(?<![a-z])anchors(?![a-z])|[a-zA-Z]+(?:_[a-zA-Z]+)+', re.I)
SOURCE_NOISE = re.compile(r'(?im)[ \t]*---\s*PDF page[ \t]*\d+[ \t]*(?:---)?[ \t]*|'
                          r'(?:^|(?<=[。；]))[ \t]*(?:>\s*)?(?:资料)?来源[：:][^。\r\n|]*(?=\r?$|[。|])')
INTERNAL = re.compile(r'待人工复核稿|本章尚未回答|尚无满足准入条件的完整陈述|样本观察（不能外推行业整体）[：:]?|来源观点（未作事实认定）[：:]?')
BOUNDARY = '现有披露的范围有限，进一步比较需要相同期间、相同业务边界的资料。'
SHARE_BOUNDARY = '各企业的产品范围和统计分母仍需对齐，现有披露不足以给出统一口径的 CR3/CR5。'
_SCENARIO_TYPES = ('基准', '乐观', '谨慎')
_RISK_CATEGORIES = ('行业系统性', '商业化经营', '技术工程', '合规安全', '资本供应链')
COMMERCIAL = r'交付|量产|商业化|合同|订单|签约|付费'
SHARE_FACT = re.compile(r'(?:份额|市占率|CR[35]|集中度).{0,18}\d+(?:\.\d+)?\s*[%％]|'
                        r'\d+(?:\.\d+)?\s*[%％].{0,12}(?:份额|市占率)|(?:排名|位列|位居).{0,6}[一二三四五六七八九十\d]', re.I)
GENERIC_TABLE = re.compile(r'平台型生态[^|\n]*\|[^\n]*垂直场景|垂直场景[^|\n]*\|[^\n]*平台型生态')
META_GAP = re.compile(r'结尾|截断|描述中断|正文中断|句子中断|语句中断|内容中断|原文摘要中关于')
COMPANY_DETAIL = re.compile(r'产品|商业化|定价|客户|渠道|交付|订单|研发|收入')
_COMPANY_OUTSIDE_BUSINESS = re.compile(r'前(?:任)?(?:高管|员工).{0,12}(?:创立|创办|成立)')
_COMPANY_STRUCTURE = re.compile(r'(?<![A-Za-z])VIE(?![A-Za-z])|可[变變]利益[实實][体體]|[合契]约控制', re.I)
_COMPANY_GOVERNANCE = re.compile(r'控股股[东東]|[实實][际際]控制人|主要股[东東]|股[权權][结結][构構]|'
                                  r'持股比例|不同投票[权權]|表[决決][权權]')
_COMPANY_IDENTITY = re.compile(r'成立[于於时時]|[创創]立[于於]|共同[创創]立|[注註][册冊](?:[地资資]|成立)|'
                               r'公司架[构構]|' + _COMPANY_GOVERNANCE.pattern)
_MARKET_MULTIPLE = re.compile(r'市盈率|市净率|市销率|(?<![A-Za-z])P[EBS](?:[-\s]*TTM|\s*\(TTM\))?(?![A-Za-z])', re.I)
_MARKET_TRADE = re.compile(r'收盘价|成交额|涨跌幅|(?:股价|股票|指数|板块).{0,12}(?:上涨|下跌|涨幅|跌幅)')
_DATED_MARKET_FACT = re.compile(_MARKET_MULTIPLE.pattern + '|' + _MARKET_TRADE.pattern, re.I)
_INSTITUTIONAL_MOVE = re.compile(r'券商|证券研究|投研|机构持仓|持仓比例|持股数|基金[持重]仓')
_AUTHORING_GUIDANCE = re.compile(
    r'返回\s*JSON|本章严禁重复展开|基于新增证据补写|保留已证内容|没有证据时自然说明|'
    r'过期资料只作为历史样本|机构持仓和评级须给出机构|行业及厂商横向落地率由|概念板块市值和涨跌幅由', re.I)
_PAGE_CONTROL = re.compile(r'导出\s*TXT|含分数明细|悬停查看理由|最低\s*AI\s*分|'
                           r'关于我们.{0,40}新闻中心.{0,10}加入我们|不用\s*title\s*和敬语|'
                           r'大厂智能体平台动向', re.I)
_BOARD_SESSION = re.compile(
    r'(?P<day>20\d{2}-\d{2}-\d{2})\s*(?:\|\s*)?(?P<board>板块\s*)?(?P<metric>涨跌幅|涨幅|跌幅)'
    r'\s*[:：为]?\s*(?P<value>[+\-−]?\d+(?:\.\d+)?\s*[%％])')
_MARKET_MONTH = re.compile(r'(20\d{2})(?:年|[-/.])(0?[1-9]|1[0-2])(?:月|[-/.]|(?!\d))')
_LEADING_PUNCTUATION = re.compile(r'^[；;、，,：:\s]+')


def _anchor_terms(anchors):
    return [c['name'] for c in anchors.get('representative_companies', [])] + list(anchors.get('sub_segments', []))


def _chapter_anchors(chapter, anchors):
    fields = {3: ['chain_layers', 'key_bottlenecks'], 4: ['sub_segments', 'policy_milestones'],
              6: ['representative_companies', 'sub_segments', 'development_stage', 'verified_market_figures',
                  'commercialization_signals', 'key_policy_titles', 'milestone_events']}
    def compact(value):
        if isinstance(value, list):
            return [compact(item) for item in value[:5]]
        if isinstance(value, dict):
            return {k: compact(v) for k, v in value.items()}
        if isinstance(value, str):
            owner = _shared_metric_chapter(value)
            if 2 <= chapter <= 13 and owner not in (None, chapter):
                return f'有关指标见第{owner}章'
            return value[:240]
        return value
    keys = list(fields.get(chapter, anchors))
    if chapter == 6:
        keys.extend(key for key in anchors if key not in keys)
    result = {key: compact(anchors[key]) for key in keys if key in anchors}
    if 5 <= chapter <= 13:
        for key in ('verified_market_figures', 'verified_growth_rates'):
            if result.get(key):
                result[key] = '统计口径见第4章'
    return result


def _prior_bodies(prior_chapters):
    for chapter, result in sorted((prior_chapters or {}).items()):
        yield chapter, result.get('markdown', '')


def _prior_statements(prior_chapters):
    for chapter, body in _prior_bodies(prior_chapters):
        if 2 <= chapter <= 13:
            lines = _normalize_refs(body).splitlines()
            table_rows = {}
            headings = set()
            for start, end, header, _ in _markdown_tables(lines):
                headings.update((start, start + 1))
                table_rows.update((i, header) for i in range(start + 2, end))
            for i, line in enumerate(lines):
                if i in headings:
                    continue
                if not line.strip() or line.lstrip().startswith(('#', '![', '图示来源')):
                    continue
                header = table_rows.get(i)
                for statement in [line] if header else _sentences(line):
                    refs = SPACED_REF.findall(statement)
                    statement = SPACED_REF.sub('', statement).strip(' |*')
                    if statement and not re.fullmatch(r'[:|\- ]+', statement):
                        yield chapter, statement, refs, header


def _shared_metric_chapter(text):
    if (re.search(r'落地(?:成功)?率', text) and re.search(r'\d+(?:\.\d+)?\s*[%％]', text)
            and re.search(r'整体|行业|国内|全国|平均|头部|白皮书|分别', text)):
        return 5
    if re.search(r'(?:金融|办公|客服|编程|医疗|政务|工业)智能体市场', text) and SHARE_FACT.search(text):
        return 6
    if (re.search(r'总市值.{0,10}\d[\d,.]*\s*(?:万?亿|万)元|单月涨跌幅.{0,8}\d+(?:\.\d+)?\s*[%％]', text)
            and re.search(r'板块|指数|关联|概念|(?:等|两家|多家)(?:相关|关联)?(?:企业|标的|公司)|单月涨跌幅', text)
            and not re.search(r'融资额|募资|投后估值|收购对价', text)):
        return 9
    return None


def _claim_key(text):
    text = re.sub(r'^(?:当前|目前|与此同时|此外|同时)[，,]?', '', text.strip())
    text = re.sub(r'往往|通常', '通常', text)
    text = re.sub(r'[−-](?=\d+(?:\.\d+)?\s*[%％])', '负', text)
    return _normalized(re.sub(r'(?<=\d)\.(?=\d)', '小数点', text))


_CLAIM_QUALIFIERS = re.compile(
    r'[+−-]?\d+(?:[.,]\d+)*\s*(?:[%％]|万亿元|亿元|万元|美元)?|不得|不再|不能|未|仅|大于|小于|超过|不足|下降|下滑|下调|低于|'
    r'上涨|上升|上调|高于|减少|增加|同比|环比|预计|预测|征求意见|施行')


def _claim_qualifiers(text):
    return [term.replace(' ', '').replace('％', '%') for term in _CLAIM_QUALIFIERS.findall(REF.sub('', text))]


_PLATFORM_BACKGROUND = re.compile(
    r'(?:中游)?(?:研发(?:与集成商|商)|开发商|研发集成商)(?:则|正|主要)?通过(?:构建|提供|建设)'
    r'(?:智能体)?开发平台(?:与托管服务)?[，,]?(?:从而)?降低(?:造Agent|技术|开发|智能体开发)门槛'
    r'(?:[，,](?:平台|生态)竞争(?:白热化|加剧))?', re.I)
_CONCENTRATION_BACKGROUND = re.compile(
    r'(?:(?:目前|当前)[，,]?)?(?:中国|国内|整体)?(?:AI智能体|智能体)?市场(?:仍)?(?:处于|呈现)'
    r'多强并立(?:的分散状态|态势)?[，,]尚未形成绝对垄断')
_GENERIC_CONSTRAINTS = re.compile(
    r'(?:行业|赛道)?(?:规模化落地|全面发展|增长|热度可持续性)?(?:仍)?(?:面临)?(?:三大(?:核心)?(?:瓶颈|约束)[：:]?)?'
    r'(?:数据(?:底座)?碎片化|数据孤岛)[、，,]高性能算力短缺(?:制约供给)?(?:[、，,]|及|与|和)'
    r'标准(?:协议|规范)(?:不统一|不完善)(?:三大(?:核心)?(?:瓶颈|约束))?')
_POLICY_BACKGROUND = re.compile(
    r'(?:政策层面[，,])?(?:20\d{2}年(?:\d{1,2}月)?)?(?:TC260|全国网络安全标准化技术委员会|有关部门|工信部|国家网信办)'
    r'(?:发布|印发)(?:的)?(?P<title>《[^》]+》)[，,]?(?:进一步)?'
    r'(?:细化|完善|明确)(?:了)?(?:部署使用标准|部署使用规范|部署(?:与|和)使用要求|权限边界|安全要求)'
    r'(?:[，,](?:为.+?提供了制度保障|标志着监管从宏观原则向具体操作要求的延伸))?', re.I)
_EFFECTIVE_CLAIM = re.compile(
    rf'(?P<before>{contracts.POLICY_DATE})起?(?:施行|实施|生效)的(?P<later_title>《[^》]+》)'
    rf'|(?P<earlier_title>《[^》]+》)(?:自|于)\s*(?P<after>{contracts.POLICY_DATE})起?(?:施行|实施|生效)')
_INDUSTRY_STAGE_LEAD = re.compile(
    r'^(?:(?:当前|目前|综合来看|尽管|整体而言|20\d{2}年)[，,]?\s*)?'
    r'(?:(?:中国)?(?:AI\s*)?智能体(?:行业|产业|市场|赛道)|行业)'
    r'(?:在[^，。]{0,34}下[，,]?)?(?:已|正处于|正)?(?:从|跨越|跨过|迈过)'
    r'[“「]?概念验证[”」]?(?:期|阶段)?[，,、]?\s*(?:正式)?'
    r'(?:转向|向|进入|迈向|迈入)(?:以[^。！？]{0,23}?(?:场景|应用))?'
    r'[“「]?(?:规模化(?:商用|落地|应用)|加速落地)[”」]?'
    r'(?:为特征的加速落地阶段|过渡的关键[期阶段]{1,2}|跨越的关键阶段|的深水区|阶段|期)?(?=[，,。！；!?；;\s\[]|$)', re.I)
_GENERIC_STAGE_TAIL = re.compile(r'^(?:历史数据|市场)?(?:呈现|呈)爆发式增长(?:态势)?[。！？；]?$')
_OFFICE_VISITS = re.compile(r'(?:桌面端|办公(?:智能体|类应用)|头部产品).{0,60}?(?:月访问量?|月度访问量)\s*'
                            r'(?:约|近|(?:突破|超过|达到|逾|破|为)\s*)?\d[\d,.，]*\s*(?:万|亿)(?:次)?')
_OFFICE_VISIT_SERIES = re.compile(
    r'(?P<period>20\d{2}\s*年\s*\d{1,2}\s*月)[^。！？]{0,55}头部产品\s*合计\s*月访问量\s*'
    r'(?P<comparison>突破|超过|达到)\s*(?P<value>\d[\d,.]*\s*(?:万|亿)\s*次)')
_COST_SURVEY_RATIO = re.compile(
    r'(?:定制(?:开发)?|运维).{0,26}(?:占比|占|成本).{0,12}(?<![\d.])40\s*[%％]'
    r'|(?:超[过]?|逾|达)\s*65\s*[%％].{0,35}预算超支'
    r'|算力.{0,13}占.{0,6}32\s*[%％]|系统集成.{0,13}占.{0,6}28\s*[%％]')
_COST_SAMPLE_NOTE = '二手材料转引的费用样本称定制开发及运维约占投入的 40%，并称超过 65% 的企业出现预算超支。原始统计样本、分母和费用边界待核。'


def _remove_stage_preamble(body):
    def retain(sentence):
        match = _INDUSTRY_STAGE_LEAD.match(sentence)
        if not match:
            return sentence
        tail = re.sub(r'^[，,\s]*(?:但(?:是)?[，,]?\s*)?', '', sentence[match.end():])
        text = REF.sub('', tail).strip()
        if not text.strip(' 。！？；;') or _GENERIC_STAGE_TAIL.fullmatch(text):
            return ''
        return tail if sentence[match.end():].lstrip().startswith(('，', ',')) else sentence

    blocks = []
    for block in re.split(r'\n[ \t]*\n+', body):
        lines = []
        for line in block.splitlines():
            original = list(_sentences(line))
            revised = original if line.lstrip().startswith(('|', '#', '!', '图示来源')) else list(map(retain, original))
            if original and not revised[0]:
                for index, sentence in enumerate(revised):
                    if sentence:
                        sentence = re.sub(r'^这一(?:转变|变化)[^：:。]{0,25}[：:]\s*', '', sentence)
                        sentence = re.sub(r'^这种差异主要源于统计范围的不同，前者[^。]{0,60}，后者[^。]{0,60}。',
                                          '各机构使用的统计范围不同，需分别核对消费级、企业级与垂直行业的覆盖边界。', sentence)
                        revised[index] = sentence
                        break
            lines.append(line if original == revised else ' '.join(filter(None, revised)))
        if paragraph := '\n'.join(line for line in lines if line.strip()):
            blocks.append(paragraph)
    cleaned = '\n\n'.join(blocks)
    if cleaned.startswith('二是') and '一是' not in cleaned:
        cleaned = re.sub(r'^二是|(?<=[；;])\s*三是', '', cleaned)
    return cleaned


def _align_office_visits(sections, chapter, evidence):
    series = [(row, match) for row in evidence.values() if '桌面端' in row['quote'] and '办公智能体' in row['quote']
              if (match := _OFFICE_VISIT_SERIES.search(row['quote']))]
    traffic_ids = {row['evidence_id'] for row, _ in series}
    for heading, body in sections.items():
        lines = []
        for line in body.splitlines():
            if not _OFFICE_VISITS.search(line) or line.lstrip().startswith(('!', '#', '图示来源')):
                lines.append(line)
                continue
            if line.lstrip().startswith('|'):
                cells = _cells(line)
                for index, cell in enumerate(cells[:-1]):
                    if not _OFFICE_VISITS.search(cell):
                        continue
                    clauses = re.split(r'[；;。]', cell)
                    retained = [clause.strip() for clause in clauses if clause.strip() and not _OFFICE_VISITS.search(clause)]
                    cells[index] = '；'.join(retained) or (
                        '核验客户能否针对可验收的工作结果持续采购' if chapter == 10 else '公开资料未单列')
                references = REF.sub(lambda m: '' if m[1] in traffic_ids else m[0], cells[-1])
                cells[-1] = '；'.join(part.strip() for part in re.split(r'[；;]', references)
                                     if part.strip() and not re.fullmatch(r'[^。\[\]（）()]{0,24}[（(]\s*[）)]', part.strip()))
                line = '| ' + ' | '.join(cells) + ' |'
                lines.append(line)
                continue
            retained = []
            for sentence in _sentences(line):
                traffic = _OFFICE_VISITS.search(sentence)
                if not traffic or chapter == 5 and not series:
                    retained.append(sentence)
                    continue
                tail = re.search(r'[，,]但[，,]?\s*(.+)', sentence[traffic.end():])
                if sentence.startswith('尽管') and tail and REF.search(tail[1]):
                    other = REF.sub(lambda m: '' if m[1] in traffic_ids else m[0], tail[1])
                    if REF.search(other):
                        retained.append(other)
            lines.append(' '.join(retained))
        sections[heading] = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip() or BOUNDARY
    if chapter == 5 and series:
        row, match = min(series, key=lambda pair: (
            'analysys.cn' not in pair[0].get('source_url', ''),
            '办公智能体平台市场研究' not in pair[0].get('source_title', '')))
        heading = INDUSTRY_CHAPTER_SPECS[5]['subheadings'][1]
        period, value = (re.sub(r'\s+', '', match[key]) for key in ('period', 'value'))
        observation = (f'{period}，桌面端 AI 原生办公智能体头部样本产品合计月访问量{match["comparison"]}{value} '
                       + _source_refs([row['evidence_id']]) + '。')
        boundary = '该指标统计访问次数。 评估企业采购与续费还需合同或客户留存资料。'
        remaining = sections[heading] if sections[heading] != BOUNDARY else ''
        sections[heading] = '\n\n'.join(filter(None, [observation + boundary, remaining.replace(boundary, '').strip()]))



_LANDING_SURVEY = re.compile(
    r'(?:(?P<period>20\d{2}年\d{1,2}月)发布的)?(?P<title>《[^》\n]{4,40}落地成效白皮书》)'
    r'[^。！？\n]{0,45}?落地率(?:仅)?(?:为|达|约)\s*(?P<rate>\d+(?:\.\d+)?[%％])')


def _align_landing_survey(sections, evidence, spec):
    records = [(row, match) for row in evidence.values() if (match := _LANDING_SURVEY.search(row['quote']))]
    sources = {row['evidence_id'] for row, _ in records}
    if len({(match['title'], match['rate']) for _, match in records}) != 1:
        return

    row, match = max(records, key=lambda pair: bool(pair[1]['period']))
    same_rate = re.escape(match['rate'].rstrip('%％')) + r'\s*[%％]'

    def survey_claim(text):
        if not re.search(r'落地(?:成功)?率', text):
            return False
        if sources.intersection(REF.findall(text)):
            return bool(re.search(r'\d+(?:\.\d+)?\s*[%％]', text))
        return bool(re.search(r'(?:国内|全国|中国|全行业)(?:的)?智能体(?:实际)?落地率'
                              r'[^。；\n]{0,10}?(?<![\d.])' + same_rate, text))

    ref = _source_refs([row['evidence_id']])
    qualifier = '现有转引未说明调查对象、样本分母和落地验收标准，无法据此推算全国水平或给厂商排名。'
    replaced_table_row = False
    for heading, body in sections.items():
        lines = []
        for line in body.splitlines():
            if line.lstrip().startswith('|'):
                if not survey_claim(line):
                    lines.append(line)
                elif not replaced_table_row and len(_cells(line)) == 5:
                    cells = _cells(line)
                    cells[1:] = ['落地调查', f'媒体转引{match["title"]}的落地率统计。',
                                 '原始调查对象、分母与验收标准仍待核对。', ref]
                    lines.append('| ' + ' | '.join(cells) + ' |')
                    replaced_table_row = True
                continue
            statements = list(_sentences(line))
            retained = [sentence for sentence in statements
                        if not survey_claim(sentence) and SPACED_REF.sub('', sentence).strip() != qualifier]
            lines.append(line if statements == retained else ' '.join(retained))
        sections[heading] = '\n'.join(lines).strip() or BOUNDARY
    heading = spec['subheadings'][1]
    when = (match['period'] + '发布的') if match['period'] else ''
    note = f'媒体转引{when}{match["title"]}，所报落地率为{match["rate"]} {ref}。{qualifier}'
    content = sections[heading] if sections[heading] != BOUNDARY else ''
    sections[heading] = '\n\n'.join(filter(None, (note, content)))


_MARKET_WIDE_VALUATION = re.compile(
    r'板块[^。；|\n]{0,36}(?:高估值|低估值|估值[^。；|\n]{0,16}(?:高位|低位|偏高|偏低))'
    r'|(?:高估值|低估值)[^。；|\n]{0,10}(?:并存|特征)')
_MARKET_ALLOCATION_TREND = re.compile(
    r'(?:机构(?:配置|持仓)(?:热度|方向)?|资金流向)[^。；|\n]{0,26}'
    r'(?:升温|回暖|分化|增配|减配|抬升|走低|转冷)')


def _separate_market_signals(sentence, evidence):
    claim = REF.sub('', sentence)
    if (_MARKET_WIDE_VALUATION.search(claim) or _MARKET_ALLOCATION_TREND.search(claim)) and not (
            _dated_institutional_move(claim) and any(_dated_institutional_move(evidence.get(eid, {}).get('quote', ''))
                                                    for eid in REF.findall(sentence))):
        return ''
    if re.search(r'ETF[^。；\n]{0,90}净流入', claim, re.I):
        amount = re.search(r'净流入(?:约|达|为|约为)?\s*[\d,.]+\s*(?:亿元|万元|元)', claim)
        if amount and not any(re.search(r'ETF[^。；\n]{0,100}净流入', evidence.get(eid, {}).get('quote', ''), re.I)
                              for eid in REF.findall(sentence)):
            return ''
        if amount:
            tail = claim[amount.end():]
            if re.match(r'^[，,]\s*(?:显示|反映|说明|意味着|表明|证明|印证)', tail):
                head = re.sub(r'^机构资金流向显示[，,]\s*', '', claim[:amount.end()].strip())
                return f'{head} {_source_refs(REF.findall(sentence))}。该数字仅反映所列ETF的资金流向。'
    return sentence

def _scope_cost_survey(sections, chapter, evidence):
    quoted_names = {'阿里云开发者社区', '行业统计'}
    source_ids = {row['source_id'] for row in evidence.values()
                  if all(name in row['quote'] for name in quoted_names) and _COST_SURVEY_RATIO.search(row['quote'])
                  and not re.search(r'样本量|有效问卷|样本为|纳入\s*\d+\s*家', row['quote'])}
    source_refs = {eid for eid, row in evidence.items() if row.get('source_id') in source_ids}
    if not source_refs:
        return
    implications = {
        6: '买方可将一次性实施、持续运维和迁移服务分别询价，再比较同一工作量下的替换成本。',
        7: '用同一批验收任务分别计量模型调用、系统集成、定制开发、运维和人工复核支出，核对不同部署方式的总成本。',
        10: '筛选标的时，核对新客户上线所需的定制工时、后续运维成本与续约回款，再判断交付能否随客户数增长而复用。',
        11: '情景推演可跟踪单位验收成本、实施预算偏差和人工复核工时，并将其与付费续约记录对照。',
    }
    note_ids = []
    added = False
    for heading, body in sections.items():
        revised = []
        for line in body.splitlines():
            if not _COST_SURVEY_RATIO.search(line) or not source_refs.intersection(REF.findall(line)):
                revised.append(line)
                continue
            if line.lstrip().startswith('|'):
                cells = _cells(line)
                if len(cells) >= 3:
                    for i, cell in enumerate(cells[1:-1], 1):
                        if _COST_SURVEY_RATIO.search(cell):
                            cells[i] = '分别核验定制开发、集成及运维费用'
                    line = '| ' + ' | '.join(cells) + ' |'
                revised.append(line)
                continue
            kept = []
            for sentence in _sentences(line):
                ids = source_refs.intersection(REF.findall(sentence))
                if _COST_SURVEY_RATIO.search(sentence) and ids:
                    note_ids.extend(eid for eid in REF.findall(sentence) if eid in ids)
                    if chapter in implications and not added:
                        kept.append(implications[chapter])
                        added = True
                else:
                    kept.append(sentence)
            revised.append(' '.join(kept))
        sections[heading] = re.sub(r'\n{3,}', '\n\n', '\n'.join(revised)).strip() or BOUNDARY
    if chapter == 13 and note_ids:
        heading = INDUSTRY_CHAPTER_SPECS[13]['subheadings'][1]
        note = _COST_SAMPLE_NOTE + ' ' + _source_refs(note_ids[:1])
        existing = sections[heading] if sections[heading] != BOUNDARY else ''
        if _COST_SAMPLE_NOTE not in existing:
            sections[heading] = '\n\n'.join(filter(None, [existing, note]))


_DATA_FRAGMENTATION_BACKGROUND = re.compile(
    r'(?:(?:当前)?行业(?:仍)?面临[，,]?)?(?:[“「]?数据孤岛[”」]?导致的)?(?:底座|数据底座)碎片化'
    r'(?:及|与|和)缺乏(?:统一)?(?:标准化)?协议(?:的瓶颈)?[，,]'
    r'新进入者若无法提供标准化服务将长期陷入[“「]?碎片化定制[”」]?困境')
_GENERIC_COMPETITIVE_PREDICTION = re.compile(
    r'^(?:未来|在此背景下|因此|总体而言)[，,]?具备[“「]平台能力\+行业经验\+效率提升[”」]'
    r'三重特征的企业将更易跑通商业闭环[，,](?:而)?缺乏标准化协议(?:构建能力)?的'
    r'(?:新进入者|厂商)将(?:被边缘化|面临[^。；\n]{0,36}(?:挑战|鸿沟))$')


_REPORT_BACKGROUND_TOPICS = (
    (6, re.compile(r'上游算力与模型供应商掌握核心话语权[，,]通过构建AI[- ]?Ready数据底座提供全链路能力[，,]'
                   r'使得中游集成商的毛利率(?:长期)?受高昂算力成本制约(?:[，,]利润空间被严重挤压)?', re.I)),
    (6, re.compile(r'(?:在头部厂商中[，,])?百度智能云、阿里云、华为云(?:则)?分别以'
                   r'全栈模型平台、云钉协同和全栈信创路线切入')),
    (7, re.compile(r'(?:下游客户议价能力随需求升级而增强[，,])?'
                   r'(?:企业|下游)?(?:客户对智能体的)?需求已从辅助式问答转向自主执行任务[，,]'
                   r'(?:企业)?追求可直接交付的业务结果[，,](?:这)?要求智能体具备'
                   r'[“「]理解、应答、行动、表达[”」]的全流程闭环能力')),
    (9, re.compile(r'(?:尽管短期估值[^。]{0,30}[，,]但)?(?:二级)?市场情绪'
                   r'受盈利改善预期及AI业务催化驱动(?:持续)?回暖', re.I)),
    (11, re.compile(r'蚂蚁数科提出智能体作为数字员工应[“「]按效果付费[”」][，,]'
                    r'标志着价值形态从交付工具向交付结果转变')),
)

_AGENT_CHAPTER_FOCUS = {
    2: '只写定义、分层分工与价值形成。定义只在首节写；毛利须有分部或项目成本，其他章节的政策、市场增速和风险不展开。',
    3: '只回答政策原文、适用对象、文件状态和申报条件。省市段用地方主管部门文件，写清发布、印发和施行的区别。厂商竞争、部署案例和商业化留给其他章节。',
    4: '区分历史实测、历史估计和预测。比较的分母、起止年、地域和软硬件边界须对应原文。小结只保留一条同口径结论，不自行给出增长率或行业阶段。',
    5: '只写带日期的热度信号及其局限。访问量、公司收入、试用、生产验收和回款是不同指标。政策目标不能当需求已经发生，股价由第9章核验。',
    6: '竞争按同一市场或实际业务角色比较。角色归类不能推导排名，云收入、模型调用量及应用份额分别表述。五力只在对应小节展开。',
    7: '架构定义只写一次；比较路线时给出同一任务、权限、异常和人工介入条件。技术案例指标限原项目，不能当全行业成本或效果。',
    8: '区分境内样本和全球统计、累计金额和单轮金额、投资公告和完成交割。案例资料不足时记录具体缺口，不推断地域或投资阶段占比。',
    9: '所有估值对比先统一标的、日期与倍数定义。孤立交易日、ETF单只个股持仓及无前后评级的材料不能证明板块趋势。',
    10: '按可核对的合同、成本和复购筛选机会。项目案例只支持该项目，不外推赛道排名、渗透率或毛利。通用平台竞争和投资情绪分别由第6、9章详写。',
    11: '只写可改变情景的假设、条件和观测指标。机构预测写清来源、样本和时间，不转写为事实或必然结果。投资标的分类留在第10章。',
    12: '逐公司、法人和期间对账。落到智能体业务前区分集团估值、云分部、产品收入和定价。供应商排名、套话及暂无可核凭据的份额不作为公司结论。',
    13: '只写风险的触发、影响和可执行检查。政策详情见第3章，市场和投资逻辑不重复；实测、媒体样本、法定要求和内部管理建议分开。',
}


def _report_background_topic(text):
    text = re.sub(r'^(?:从)?波特五力模型(?:分析|视角下|显示)[，,]\s*', '', text)
    return next(((chapter, index) for index, (chapter, pattern) in enumerate(_REPORT_BACKGROUND_TOPICS)
                 if pattern.fullmatch(text)), None)


def _background_chapter(sentence):
    # Match whole background statements. A company example or a chapter-specific
    # implication after a familiar premise is substantive and stays in the text.
    text = SPACED_REF.sub('', sentence).strip(' 。；;!！')
    text = re.sub(r'^(?:然而|同时|此外|与此同时|总的来看)[，,]', '', text)
    if _PLATFORM_BACKGROUND.fullmatch(text) or _CONCENTRATION_BACKGROUND.fullmatch(text):
        return 6
    if _GENERIC_CONSTRAINTS.fullmatch(text) or _DATA_FRAGMENTATION_BACKGROUND.fullmatch(text):
        return 13
    topic = _report_background_topic(text)
    return topic[0] if topic else None


def _investor_screening_background(sentence):
    text = SPACED_REF.sub('', sentence)
    return (not re.search(r'\d|[《「]|[，,](?:其中|例如|以.+?为例)', text)
            and re.search(r'投资人|投资者|投资机构', text)
            and re.search(r'DAU|流量指标', text, re.I)
            and re.search(r'留存.{0,14}毛利|毛利.{0,14}留存', text)
            and re.search(r'融资难度|付费能力|付费表现', text))


def _align_policy_effective_dates(body, evidence):
    dates = {}
    for eid, row in evidence.items():
        if row.get('source_tier') != 'primary_policy':
            continue
        title = row.get('source_title', '').strip('《》 ')
        for match in contracts.EFFECTIVE_ARTICLE.finditer(row['quote']):
            when = re.sub(r'\s+', '', match[1])
            dates.setdefault(title, {}).setdefault(when, eid)
    if not dates:
        return body
    aligned = []
    for line in body.splitlines():
        if line.lstrip().startswith(('|', '!', '#')):
            aligned.append(line)
            continue
        revised = []
        changed = False
        for sentence in _sentences(line):
            match = _EFFECTIVE_CLAIM.search(sentence)
            if match:
                title = (match['later_title'] or match['earlier_title'])[1:-1]
                disclosed = dates.get(title, {})
                if len(disclosed) == 1:
                    when, eid = next(iter(disclosed.items()))
                    start, end = match.span('before' if match['before'] else 'after')
                    changed |= sentence[start:end] != when or eid not in REF.findall(sentence)
                    sentence = sentence[:start] + when + sentence[end:]
                    if eid not in REF.findall(sentence):
                        sentence += f' [{eid}]'
            revised.append(sentence)
        aligned.append(' '.join(revised) if changed else line)
    return '\n'.join(aligned)


_FINANCE_CASE_COUNT = re.compile(
    r'融资(?:交易|事件|案例)?(?:数量)?\s*(?:达|共|超|约)*\s*(\d+)\s*(?:起|笔)'
    r'|(?:完成|记录|披露|发生)\s*(\d+)\s*(?:起|笔)\s*融资')
_FINANCE_GROWTH = re.compile(
    r'同比(?:增速|增长率|增长)?(?:高达|为|达)?\s*(\d+(?:\.\d+)?)\s*[%％]')
_FINANCE_PERIOD = re.compile(r'(?:(20\d{2})\s*年\s*)?(上半年|下半年|第[一二三四1-4]季度)')


def _financing_series(sentence):
    refs = set(REF.findall(sentence))
    count = _FINANCE_CASE_COUNT.search(sentence)
    growth = _FINANCE_GROWTH.search(sentence)
    if len(refs) != 1 or not (count or growth and re.search(r'融资(?:交易|事件|案例|笔数|数量)', sentence)):
        return None
    before_count = sentence[:(count or growth).start()]
    period = next(reversed(list(_FINANCE_PERIOD.finditer(before_count))), None)
    if not period:
        return None
    region = re.search(r'全球|中国(?:大陆)?|国内|美国|欧洲', before_count)
    geography = region[0].replace('国内', '中国') if region else ''
    return (next(iter(refs)), period[2], period[1], geography,
            (count[1] or count[2]) if count else None, growth[1] if growth else None)


def _same_financing_series(claim, established):
    if not claim:
        return False
    eid, period, year, region, count, growth = claim
    return any((eid, period) == (old[0], old[1])
               and all(not value or not previous or value == previous
                       for value, previous in zip((year, region), old[2:4]))
               and (not count or count == old[4]) and (not growth or growth == old[5])
               for old in established)


def _attribute_financing_statistics(body, evidence):
    lines = []
    for line in body.splitlines():
        if line.lstrip().startswith(('|', '!', '#')) or '峰值' not in line:
            lines.append(line)
            continue
        statements = []
        for sentence in _sentences(line):
            claim = _financing_series(sentence) if re.search(r'峰值|创.{0,5}新高', sentence) else None
            if claim and claim[4] and claim[5] and claim[0] in evidence:
                eid = claim[0]
                row = evidence[eid]
                title = row.get('source_title', '')
                period = re.match(r'20\d{2}年\d{1,2}月', title)
                for original in _sentences(row['quote']):
                    source_claim = _financing_series(original + ' ' + _source_refs([eid]))
                    if not (period and source_claim and _same_financing_series(claim, [source_claim])):
                        continue
                    growth = _FINANCE_GROWTH.search(original)
                    timing = next(_FINANCE_PERIOD.finditer(original))
                    excerpt = original[timing.start():growth.end()]
                    if '峰值' not in excerpt and len(excerpt) <= 110:
                        sentence = f'据所引行业报告，{excerpt} {_source_refs([eid])}。'
                        break
            statements.append(sentence)
        lines.append(' '.join(statements))
    return '\n'.join(lines)


def _financing_table_cases(body):
    return [(row[0], REF.findall(row[-1]))
            for _, _, columns, rows in _markdown_tables(body.splitlines()) if columns[0] == '融资主体'
            for row in rows if row[0] not in _MISSING_CELLS and REF.search(row[-1])]


def _repeated_financing_case(sentence, cases):
    if not cases or not re.search(r'融资|募资', sentence):
        return False
    ids = set(REF.findall(sentence))
    mentioned = [(name, refs) for name, refs in cases if name in sentence]
    if not ids:
        return len({name for name, _ in mentioned}) > 1
    matched = [(name, refs) for name, refs in mentioned if ids.intersection(refs)]
    if not matched or not ids <= set().union(*(refs for _, refs in matched)):
        return False
    return len({name for name, _ in matched}) > 1 or bool(re.search(_FINANCING_ROUND, sentence, re.I))


def _keep_non_financing_table_details(line, cases):
    cells = _cells(line)
    if not cases or len(cells) < 3 or not REF.search(cells[-1]):
        return line
    refs = set(REF.findall(cells[-1]))
    evidenced = [(name, ids) for name, ids in cases if refs.intersection(ids)]
    revised = cells.copy()
    for index, cell in enumerate(cells[1:-1], 1):
        statements = list(_sentences(cell))
        parts = [part for item in statements for part in re.split(r'(?<=[，,])', item)]
        kept = [item for item in parts if not any(re.fullmatch(
            rf'{re.escape(name)}(?:获|获得|完成)[^，,。；;]{{0,32}}{_FINANCING_ROUND}(?:融资)?[，,。；;]?',
            item.strip(), re.I) for name, _ in evidenced)]
        if kept != parts:
            revised[index] = ''.join(kept).strip('，,；; ') or '具名融资交易见第8章'
    return '| ' + ' | '.join(revised) + ' |' if revised != cells else line


def _keep_section_financing_facts(body, established, cases=()):
    paragraphs = []
    for block in re.split(r'\n[ \t]*\n+', body):
        lines = []
        for line in block.splitlines():
            if line.lstrip().startswith(('|', '#', '!', '图示来源')):
                lines.append(line)
                continue
            statements = list(_sentences(line))
            kept = [statement for statement in statements
                    if not (_same_financing_series(_financing_series(statement), established)
                            or _repeated_financing_case(statement, cases))]
            if kept:
                lines.append(line if len(kept) == len(statements) else ' '.join(kept))
        if lines:
            paragraphs.append('\n'.join(lines))
    return '\n\n'.join(paragraphs)


def _cross_chapter_prose(body, ownership, seen=None):
    prior = set(ownership['prior'])
    by_evidence = ownership.get('prior_by_evidence', {}) if seen is not None else {}
    chapters = ownership['chapters']
    current = ownership['current']
    established = ownership.get('prior_financing_series', ())
    cases = ownership.get('prior_financing_cases', ())
    blocks = []
    for block in re.split(r'\n[ \t]*\n+', body):
        lines = []
        for line in block.splitlines():
            if line.lstrip().startswith(('|', '#', '![', '图示来源')) or '|' in line:
                lines.append(_keep_non_financing_table_details(line, cases) if line.lstrip().startswith('|') else line)
                continue
            original = list(_sentences(line))
            kept = []
            for sentence in original:
                prose = SPACED_REF.sub('', sentence).strip(' 。；;！!')
                if _GENERIC_COMPETITIVE_PREDICTION.fullmatch(prose):
                    continue
                background_topic = _report_background_topic(prose)
                topic_key = ('background', background_topic)
                if background_topic and seen is not None and topic_key in seen:
                    continue
                financing_background = _investor_screening_background(sentence)
                if financing_background and 8 in chapters:
                    if current != 8 or (seen is not None and 'investor_screening' in seen):
                        continue
                key = _claim_key(sentence)
                series = _financing_series(sentence)
                if (_same_financing_series(series, established) or _repeated_financing_case(sentence, cases)
                        or (series and current == 8 and seen is not None and
                        _same_financing_series(series, (item[1] for item in seen
                                                       if isinstance(item, tuple) and item[0] == 'financing')))):
                    continue
                owner = _shared_metric_chapter(sentence) or _background_chapter(sentence)
                if owner is None and ownership.get('policy_titles'):
                    text = SPACED_REF.sub('', sentence).strip(' 。；;!！')
                    text = re.sub(r'^(?:然而|同时|此外|与此同时)[，,]', '', text)
                    policy = _POLICY_BACKGROUND.fullmatch(text)
                    if policy and policy['title'] in ownership['policy_titles']:
                        owner = 3
                if owner is None and re.search(r'行业|全国|全球|国内|中国|赛道|市场', sentence):
                    if re.search(r'融资(?:交易|事件|案例)?(?:数量)?\s*(?:达|共|超|约)*\s*\d+\s*(?:起|笔)|'
                                 r'(?:完成|记录|披露|发生)\s*\d+\s*(?:起|笔)\s*融资', sentence):
                        owner = 8
                    elif (re.search(r'行业|全国|全球|国内|中国|赛道', sentence) and _macro_market(sentence)
                          and not re.search(r'融资额|募资|市值|收购对价|订单额', sentence)):
                        owner = 4
                if (owner in chapters and owner != current
                        or len(key) >= 36 and (key in prior or seen is not None and key in seen)):
                    continue
                if len(key) >= 36 and by_evidence:
                    qualifiers = _claim_qualifiers(sentence)
                    similar = {previous for eid in REF.findall(sentence)
                               for previous, tags in by_evidence.get(eid, {}).items() if tags == qualifiers}
                    if any(min(len(key), len(previous)) >= .95 * max(len(key), len(previous))
                           and SequenceMatcher(None, previous, key, autojunk=False).ratio() >= .95
                           for previous in similar):
                        continue
                if seen is not None:
                    seen.add(key)
                    if background_topic:
                        seen.add(topic_key)
                    if financing_background:
                        seen.add('investor_screening')
                    if series and current == 8:
                        seen.add(('financing', series))
                kept.append(sentence)
            if kept:
                text = ' '.join(kept)
                lines.append(line if len(kept) == len(original) else re.sub(
                    r'^(?:与此同时|此外|同时|其中|相比之下|这一差距表明|这种差距表明)[，,]\s*', '', text))
        if lines:
            blocks.append('\n'.join(lines))
    lines = '\n\n'.join(blocks).splitlines()
    redundant_rows = set()
    for start, end, _, _ in _markdown_tables(lines):
        rows = range(start + 2, end)
        duplicates = []
        for i in rows:
            owner = _shared_metric_chapter(' '.join(_cells(lines[i])[:3]))
            if owner in chapters and owner != current:
                duplicates.append(i)
        if len(duplicates) < len(rows):
            redundant_rows.update(duplicates)
    return '\n'.join(line for i, line in enumerate(lines) if i not in redundant_rows)


def build_cross_chapter_dedup_brief(prior_chapters, current_chapter):
    counts = Counter(eid for chapter, body in _prior_bodies(prior_chapters) if 2 <= chapter <= 13
                     and chapter != current_chapter for eid in REF.findall(_normalize_refs(body)))
    topics = {}
    for chapter, text, refs, _ in _prior_statements(prior_chapters):
        if (chapter == current_chapter or (5 <= current_chapter <= 13 and _macro_market(text))
                or (_shared_metric_chapter(text) or _background_chapter(text)) not in (None, current_chapter)):
            continue
        titles = re.findall(r'《([^》]+)》', text)
        key = '《' + '》《'.join(titles) + '》' if titles else _normalized(text)[:90]
        if not titles and len(key) < 12:
            continue
        if key not in topics:
            topics[key] = [chapter, text, 0, 0]
        item = topics[key]
        item[2] += 1
        item[3] = max(item[3], *(counts[eid] for eid in refs), 0)
    brief = []
    for chapter, text, frequency, uses in sorted(topics.values(), key=lambda item: (-max(item[2:]), item[0])):
        if max(frequency, uses) < 2 and not re.search(r'《[^》]+》|市场规模|渗透率|CAGR|签约|交付|已发布|行业.{0,8}瓶颈', text, re.I):
            continue
        line = f'- 第{chapter}章：{text[:125]}'
        if sum(map(len, brief)) + len(brief) + len(line) > 1200:
            break
        brief.append(line)
    return '\n'.join(brief)


def build_prior_numeric_ledger(prior_chapters):
    ledger = {}
    metrics = [
        ('市场规模', re.compile(r'市场规模|市场体量|规模数值'), contracts.MARKET_AMOUNT),
        ('增速', re.compile(r'CAGR|复合(?:年均)?增(?:速|长率)|同比|增长率|增速', re.I), contracts.METRIC_PERCENT),
        ('渗透率', re.compile('渗透率'), contracts.METRIC_PERCENT),
    ]
    for chapter, quote, refs, header in _prior_statements(prior_chapters):
        evidence = prior_chapters[chapter].get('context_pack', {}).get('evidence_map', {})
        text = quote
        if header:
            cells = _cells(quote)
            text = ' | '.join(
                title + ' ' + (re.sub(r'(?<!\d)(20\d{2})(?![\d年])', r'\1年', cell)
                               if re.search('年份|年度|基准年|期间', title) else cell)
                for title, cell in zip(header, cells))
        for metric, trigger, amounts in metrics:
            if not trigger.search(text):
                continue
            # Assign percentages by the closest preceding indicator when both appear.
            for point in contracts.market_values(text, amounts, reuse_year=True):
                at = point['position']
                labels = [(m.start(), label) for label, pattern, pattern_amount in metrics
                          if pattern_amount is amounts for m in pattern.finditer(text[:at])]
                if labels and max(labels)[1] != metric:
                    continue
                regions = set(contracts.REGION.findall(text))
                region = point['geography'] or (next(iter(regions)) if len(regions) == 1 else '原句未明确')
                key = (metric, point['year'], region, point['value'], point['unit'])
                ledger.setdefault(key, dict(metric=metric, year=point['year'], geography=region, value=point['value'],
                    unit=point['unit'], first_chapter=chapter, quote=quote[:160],
                    evidence_ids=list(dict.fromkeys(refs)),
                    source_titles=list(dict.fromkeys(evidence[eid]['source_title'] for eid in refs
                                                     if evidence.get(eid, {}).get('source_title')))))
    return list(ledger.values())


def build_chapter_context_pack(store, chapter, *, anchors=None, scope=None, max_records_per_subtopic=24,
                               max_total_chars=28000, prior_chapters=None, report_chapters=()):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    terms = _anchor_terms(anchors or {})
    records = store.records
    focus = [scope] if scope else records
    focus_terms = {term.casefold() for item in focus
                   for term in [item.get('industry_name'), *(item.get('segments') or [])] if term}
    prior_chapter_uses = Counter(eid for ch, body in _prior_bodies(prior_chapters)
                                 if 2 <= ch < chapter for eid in set(REF.findall(_normalize_refs(body))))
    prior_claims, prior_by_evidence = {}, {}
    for ch, text, refs, header in _prior_statements(prior_chapters):
        if ch >= chapter or header or (_shared_metric_chapter(text) or _background_chapter(text)) == chapter:
            continue
        key = _claim_key(text)
        if len(key) >= 36:
            prior_claims[key] = None
            qualifiers = _claim_qualifiers(text)
            for eid in refs:
                prior_by_evidence.setdefault(eid, {})[key] = qualifiers
    policy = (prior_chapters or {}).get(3, {}).get('markdown', '') if chapter > 3 else ''
    financing = (prior_chapters or {}).get(8, {}).get('markdown', '') if chapter != 8 else ''
    chapters = sorted(set(report_chapters) | set(prior_chapters or {}))
    financing_cases = _financing_table_cases(financing)
    if not financing and chapter != 8 and 8 in chapters:
        financing_cases = [(row[0], REF.findall(row[-1])) for row in _disclosed_financing_rows(records, scope)]
    ownership = dict(current=chapter, chapters=chapters,
                     prior=list(prior_claims), prior_by_evidence=prior_by_evidence,
                     policy_titles=sorted(set(re.findall(r'《[^》]+》', policy))),
                     prior_financing_cases=financing_cases,
                     prior_financing_series=[series for text in financing.splitlines()
                                             for sentence in _sentences(text)
                                             if (series := _financing_series(sentence))])
    named = (scope or {}).get('named_companies') or []
    market_refs = {eid for ch, body in _prior_bodies(prior_chapters) if ch in (2, 4)
                   for eid in REF.findall(_normalize_refs(body))}
    excluded = set()
    hard_excluded = set()
    pools = {h: [] for h in spec['subheadings']}
    for row in records:
        if row.get('is_shell_noise') or row.get('source_tier') == 'toc_shell_low_value':
            continue
        q = row['quote']
        if chapter in (4, 5) and contracts.off_topic_market(q, scope or row):
            continue
        companies = _named_matches(row, named) if chapter == 12 else []
        if chapter == 12 and named and (not companies or _COMPANY_OUTSIDE_BUSINESS.search(q)):
            continue
        generic = bool(GENERIC_TABLE.search(q))
        broad_company_overview = chapter == 12 and (generic or re.search(
            '行业综述|行业概览|行业全景|市场综述', row.get('source_title', '')))
        other_firms = chapter == 12 and any(is_company_name(n) and not any(
            n in name or name in n for name in companies) for n in row.get('companies', []))
        detail_count = (len(set(COMPANY_DETAIL.findall(q))) if chapter == 12 and len(companies) == 1
                        and not broad_company_overview and not other_firms else 0)
        eid = row['evidence_id']
        primary_policy = chapter == 3 and row.get('source_tier') == 'primary_policy'
        effective_article = primary_policy and bool(contracts.EFFECTIVE_ARTICLE.search(q))
        ch_uses = prior_chapter_uses[eid]
        owner = _shared_metric_chapter(q)
        if owner in ownership['chapters'] and owner != chapter:
            excluded.add(eid)
            hard_excluded.add(eid)
        priority = min(4, detail_count) if detail_count else -2 * bool(broad_company_overview)
        if 5 <= chapter <= 13:
            if eid in market_refs and _macro_market(q):
                excluded.add(eid)
            if not detail_count:
                priority -= 3 * ch_uses
                if ch_uses >= 2:
                    excluded.add(eid)
                if ch_uses >= 3:
                    hard_excluded.add(eid)
        elif not primary_policy and not detail_count:
            priority -= min(2, ch_uses)
        publisher_estimate = chapter == 4 and bool(_publisher_market_estimate([row])[1])
        company_identity = (chapter == 12 and len(companies) == 1 and bool(_COMPANY_IDENTITY.search(q)))
        folded = q.casefold()
        focus_hit = sum(term in folded or bool(contracts.AGENT.search(term) and contracts.AGENT.search(q))
                        for term in focus_terms)
        anchored = sum(t in q for t in terms if t)
        holding_snapshot = (chapter == 9 and row.get('source_tier') == 'company_official'
                            and _HOLDING_SNAPSHOT.search(q))
        if chapter not in row['chapters'] and not anchored and not company_identity and not effective_article and not holding_snapshot and not (
                chapter == 13 and any(pattern.search(q) for _, pattern, *_ in _RISK_CONTROLS)) and not any(
                re.search(p, q, re.I) for p in spec['patterns'].values()):
            continue
        for h in pools:
            if chapter == 9:
                valuation, institutional = spec['subheadings'][:2]
                if h == valuation and not (_DATED_MARKET_FACT.search(q) and _MARKET_MONTH.search(q)):
                    continue
                if h == institutional and not (_dated_institutional_move(q) or holding_snapshot):
                    continue
            pattern = spec['patterns'].get(h)
            if chapter == 12 and named and h == spec['subheadings'][0]:
                # A registered subsidiary is not the named consolidated entity.
                subsidiary_title = company_identity and re.match(
                    re.escape(companies[0]) + r'\s*[（(][^）)]{1,18}[）)].{0,16}(?:公司|企業|企业)',
                    row.get('source_title', ''))
                if company_identity and not subsidiary_title:
                    official = row.get('source_tier') == 'company_official'
                    pools[h].append(((int(official) * 4, True, focus_hit, False, anchored,
                                      False, row.get('weight', 0), len(q)), row))
                continue
            direct = h in row['subtopics'] or bool(pattern and re.search(pattern, q, re.I))
            date_excerpt = effective_article and h == contracts.POLICY[3]
            risk_control = (chapter == 13 and h == spec['subheadings'][0]
                            and any(pattern.search(q) for _, pattern, *_ in _RISK_CONTROLS))
            portability = chapter == 6 and h == PLAYERS[3] and row.get('source_tier') == 'company_official' and _PORTABILITY.search(q)
            core_forecast = publisher_estimate and h == spec['subheadings'][1]
            scoped_share = (chapter == 6 and h == PLAYERS[1] and row.get('source_tier') in ('company_official', 'authoritative_research')
                            and bool(_SCOPED_SHARE_DISCLOSURE.search(q)))
            holdings = holding_snapshot and h == institutional
            index_snapshot = (chapter == 9 and h == valuation and row.get('source_tier') in ('company_official', 'authoritative_research')
                              and bool(_INDEX_MULTIPLE_SNAPSHOT.search(q)))
            if (direct or date_excerpt or holdings or index_snapshot or portability or risk_control or core_forecast or h == '本章小结' or (h == PLAYERS[0] and anchored)
                    or (not spec['patterns'] and chapter in row['chapters'])):
                specificity = ((h == PLAYERS[1] and bool(SHARE_FACT.search(q)))
                               or (h == CHAIN[2] and len(set(re.findall('上游|中游|下游', q))) >= 2))
                weight = .35 if is_aggregator_url(row.get('source_url')) else row.get('weight', 0)
                pools[h].append(((priority + int(date_excerpt) + 4 * bool(holdings or index_snapshot) + 2 * bool(portability) + 3 * scoped_share + 4 * risk_control + 5 * core_forecast, bool(direct or date_excerpt), focus_hit, specificity or bool(portability),
                                  anchored, primary_policy, weight, len(q)), row))
    groups, evidence = {h: [] for h in pools}, {}
    # Round robin prevents the first subsection from spending the entire quote budget.
    for h, pool in pools.items():
        ranked = [row for _, row in sorted(pool, key=lambda p: p[0], reverse=True)]
        if excluded:
            alternatives = _distinct_records(r for r in ranked if r['evidence_id'] not in excluded)
            if len(alternatives) >= 6:
                pools[h] = alternatives
                continue
        if hard_excluded:
            alternatives = _distinct_records(r for r in ranked if r['evidence_id'] not in hard_excluded)
            if len(alternatives) >= 4:
                pools[h] = alternatives
                continue
        pools[h] = _distinct_records(ranked)
    used = 0
    if chapter == 7 and contracts.AGENT.search((scope or {}).get('industry_name', '')):
        selected = set(_agent_architecture_sources(records).values())
        heading = spec['subheadings'][0]
        for row in records:
            eid = row['evidence_id']
            if eid in selected and len(groups[heading]) < max_records_per_subtopic:
                cost = len(row['context_quote'])
                if used + cost <= max_total_chars:
                    evidence[eid] = row
                    groups[heading].append(row)
                    used += cost
    for i in range(max(map(len, pools.values()), default=0)):
        for h, pool in pools.items():
            if i >= len(pool) or len(groups[h]) >= max_records_per_subtopic:
                continue
            row = pool[i]
            if row in groups[h]:
                continue
            eid = row['evidence_id']
            cost = len(row['context_quote']) if eid not in evidence else 0
            if used + cost <= max_total_chars:
                used += cost
                evidence[eid] = row
                groups[h].append(row)
    pack = dict(chapter=chapter, subtopics=groups, evidence_map=evidence, context_chars=used,
                cross_chapter_ownership=ownership,
                prior_table_signatures=_table_signatures(body for _, body in _prior_bodies(prior_chapters)),
                already_covered_in_prior_chapters=build_cross_chapter_dedup_brief(prior_chapters, chapter),
                prior_key_metrics=build_prior_numeric_ledger(prior_chapters) if chapter in (2, 4) else [],
                formal_policy_notices=[row for row in records if row.get('source_tier') == 'primary_policy'
                                       and (_FORMAL_POLICY_NOTICE.match(row['quote'])
                                            or '征求意见稿' in row.get('source_title', ''))])
    if chapter == 8:
        finance_sources = [row for row in records if row.get('source_tier') in
                           ('company_official', 'primary_policy', 'authoritative_research', 'industry_media')
                           and not row.get('is_shell_noise')]
        deal_ids = {eid for deal in _disclosed_financing_rows(finance_sources, scope) for eid in REF.findall(deal[-1])}
        pack['financing_table_rows'] = [row for row in finance_sources if row['evidence_id'] in deal_ids]
        pack['ipo_rows'] = [row for row in finance_sources if _LISTING_PRICING.search(row['quote'])]
    if chapter == 12 and named:
        pack['company_table_rows'] = [r for r in records if not r.get('is_shell_noise')
            and r.get('source_tier') != 'toc_shell_low_value' and not GENERIC_TABLE.search(r['quote'])
            and not _macro_market(r['quote']) and _named_matches(r, named)]
    return pack


def _macro_market(text):
    return '市场规模' in text and bool(re.search(r'万亿元|亿美元|亿元', text))


def _distinct_records(rows):
    seen, unique, per_source = set(), [], Counter()
    for row in rows:
        key = _normalized(row['quote'])
        sid = row['source_id']
        if key and key not in seen and per_source[sid] < 4:
            unique.append(row)
            seen.add(key)
            per_source[sid] += 1
    return unique


def _named_matches(row, names):
    return [name for name in names if name in row['quote'] or name in row.get('source_title', '')]


def _sections(markdown, spec):
    result = {h: [] for h in spec['subheadings']}
    heading = spec['subheadings'][0]
    for line in markdown.splitlines():
        if line.startswith('### ') and line[4:].strip() in result:
            heading = line[4:].strip()
        elif not line.startswith('#'):
            result[heading].append(line)
    return {h: '\n'.join(lines).strip() for h, lines in result.items()}


def _assemble(chapter, spec, sections):
    return '\n\n'.join([f"## {chapter}. {spec['title']}"] + [
        '### ' + h + '\n\n' + (sections.get(h) or BOUNDARY) for h in spec['subheadings']])


def _tables(spec, h, rows):
    return [t for t in spec['required_tables'] if t['heading'] == h
            and (not t['condition'] or any(SHARE_FACT.search(r['quote']) for r in rows))]


def _has_concentration(rows):
    # Separate estimates from different markets cannot establish a comparable pair.
    return any(all(re.search(label + r'.{0,14}?\d+(?:\.\d+)?\s*[%％]', r['quote'], re.I)
                   for label in ('CR3', 'CR5')) for r in rows)


_CONCENTRATION_ASSERTION = re.compile(
    r'CR[35](?:\s*/\s*CR[35])?(?:\s*(?:集中度|指标))?\s*'
    r'(?:极高|高度集中|较高|显著提升|明显上升|处于高位)'
    r'|(?:高|偏高的)\s*CR[35](?:\s*/\s*CR[35])?\s*(?:特征|格局|集中度)'
    r'|(?:中国|国内|全行业)?(?:AI\s*)?智能体(?:行业|市场)[^。；]{0,30}'
    r'(?:市场集中度较高|寡头(?:竞争|格局)|头部集中[、，,]长尾创新)', re.I)


def _supported_concentration(sentence, evidence):
    sources = [evidence[eid] for eid in REF.findall(sentence) if eid in evidence]
    scoped = [{'quote': clause} for row in sources if row.get('source_tier') in ('company_official', 'authoritative_research')
              for clause in _sentences(row['quote'])
              if re.search(r'(?:中国|国内)(?:AI\s*)?智能体市场', clause, re.I)]
    return _has_concentration(scoped)


_NON_VENDOR_SHARE = re.compile(r'投融资|融资轮次|募资|部署模式|私有化部署|公有云订阅|收入结构|付费方式')
_PORTABILITY = re.compile(r'(?:工作流|自主规划\s*Agent|应用配置).{0,35}(?:导入|导出)|(?:导入|导出).{0,30}(?:DSL|工作流|应用配置)'
                          r'|工作流.{0,35}外部知识库.{0,25}(?:使用|接入)', re.I)


def _vendor_share_row(row, evidence, scope=None):
    market, entities, share, _, refs = row
    if (market in _MISSING_CELLS or share in _MISSING_CELLS or market == '来源所述市场'
            or _NON_VENDOR_SHARE.search(market + entities)):
        return False
    if (contracts.AGENT.search((scope or {}).get('industry_name', ''))
            and not re.search(r'智能体|Agent|大模型|模型即服务|MaaS|AI\s*云|AI\s*编程|AI\s*基础设施|云基础设施服务',
                              market, re.I)):
        return False
    def scope_key(text):
        return _normalized(re.sub(r'云(?:计算|服务)', '云', text)).removesuffix('市场')
    market_key = scope_key(market)
    if len(market_key) < 3:
        return False
    for eid in REF.findall(refs):
        quote = evidence[eid]['quote']
        for sentence in _sentences(quote):
            if (market_key in scope_key(sentence) and SHARE_FACT.search(sentence)
                    and not _unsupported_numbers(share + ' ' + _source_refs([eid]), {eid: {'quote': sentence}})):
                return True
    return False


_SCOPED_SHARE_DISCLOSURE = re.compile(
    r'(?P<period>20\d{2}年(?:第[一二三四1-4]季度|上半年|下半年)?)\s*[，,]\s*'
    r'(?P<market>[^，,。；\n]{3,35}市场)(?:中|内)?\s*[，,]\s*'
    r'(?P<who>[^，,。；\n]{2,50}?)\s*(?:合计)?市场份额(?:为|达)?\s*(?P<share>约?\s*\d+(?:\.\d+)?\s*[%％])')
_GLOBAL_CLOUD_PROXY = re.compile(r'全球云(?:计算|服务|基础设施服务)市场')


def _explicit_vendor_shares(evidence, scope=None):
    rows = []
    for eid, record in evidence.items():
        if record.get('source_tier') not in ('company_official', 'authoritative_research'):
            continue
        for hit in _SCOPED_SHARE_DISCLOSURE.finditer(record['quote']):
            row = [hit['market'], hit['who'], hit['share'], hit['period'] + '，限所列市场口径', _source_refs([eid])]
            if row not in rows and _vendor_share_row(row, evidence, scope):
                rows.append(row)
    return rows[:4]



def _scope_financial_agent_share(sections, evidence):
    observations = []
    for eid, row in evidence.items():
        title = re.search(r'《[^》]{2,45}金融智能体市场[^》]{0,30}》', row['quote'])
        share = re.search(r'(?P<supplier>[\u4e00-\u9fff]{2,12})以\s*(?P<value>\d+(?:\.\d+)?[%％])的市场份额', row['quote'])
        if title and share:
            observations.append((title[0], share['supplier'], share['value'], eid))
    distinct = {(title, supplier, value) for title, supplier, value, _ in observations}
    if len(distinct) != 1:
        return
    title, supplier, value, eid = observations[0]
    related_ids = {row_id for _, _, _, row_id in observations}
    rate = re.compile(re.escape(value.rstrip('%％')) + r'\s*[%％]')
    for heading, body in sections.items():
        lines = []
        for line in body.splitlines():
            if line.lstrip().startswith(('|', '#', '!', '图示来源')):
                lines.append(line)
                continue
            sentences = list(_sentences(line))
            retained = [sentence for sentence in sentences if not (
                rate.search(sentence) and ('金融智能体' in sentence or supplier in sentence
                                           or related_ids.intersection(REF.findall(sentence))))]
            lines.append(line if retained == sentences else ' '.join(retained))
        sections[heading] = '\n'.join(lines).strip() or BOUNDARY
    note = (f'据所引材料转述{title}，{supplier}在该调查中的份额为{value} {_source_refs([eid])}。'
            '该值限于报告所定义的金融智能体市场；不同场景或厂商覆盖口径仍需另核。')
    body = sections[PLAYERS[1]]
    sections[PLAYERS[1]] = '\n\n'.join(filter(None, (note, body if body != BOUNDARY else '')))


def _portability_findings(rows):
    findings = {}
    for row in rows:
        if row.get('source_tier') != 'company_official' or not _PORTABILITY.search(row['quote']):
            continue
        host = row.get('source_url', '').split('/')[2:3]
        if not host:
            continue
        domain = '.'.join(host[0].split('.')[-2:])
        relevant = [sentence.strip(' 。') for sentence in _sentences(row['quote']) if _PORTABILITY.search(sentence)]
        if not relevant:
            continue
        finding = _source_refs([row['evidence_id']])
        findings.setdefault(domain, '。'.join(relevant[:2]) + ' ' + finding + '。')
    if len(findings) < 2:
        return []
    return [*list(findings.values())[:3],
            '这些披露支持把迁移拆为配置文件、知识库、接口鉴权和运行验收几个环节。'
            '平台内可以复用配置，仍需用同一业务流程核验跨平台迁移时需要重配的环节及工时，现有材料无法比较谁的实际迁移成本更低。']


def _normalized(text):
    return re.sub(r'[\W_]', '', SPACED_REF.sub('', text)).casefold()


def _cells(line):
    return [c.strip() for c in re.split(r'(?<!\\)\|', line.strip().strip('|'))]


def _markdown_tables(lines):
    i = 0
    while i + 1 < len(lines):
        header, separator = _cells(lines[i]), _cells(lines[i + 1])
        if len(header) < 2 or len(header) != len(separator) or not all(
                re.fullmatch(r':?-{3,}:?', cell) for cell in separator):
            i += 1
            continue
        end = i + 2
        data = []
        while end < len(lines):
            if re.match(r'^\s*\*{1,2}\s*(?:数据)?来源\s*[：:]', lines[end]):
                break
            row = _cells(lines[end])
            if len(row) != len(header):
                break
            data.append(row)
            end += 1
        yield i, end, header, data
        i = end


def _signatures(header, rows):
    head = '|'.join(map(_normalized, header))
    first = {_normalized(row[0]) for row in rows} - {'', '公开资料未单列'}
    body = {'|'.join(map(_normalized, row)) for row in rows}
    signatures = {head + '\n' + '\n'.join(sorted(body))}
    if len(first) >= 2:
        signatures.add(head + '\n首列\n' + '|'.join(sorted(first)))
    return signatures


def _table_signatures(bodies):
    return sorted({key for body in bodies for _, _, header, rows in _markdown_tables(body.splitlines())
                   for key in _signatures(header, rows)})


def _strip_duplicate_tables(body, tables, seen=()):
    lines = body.splitlines()
    seen = set(seen)
    expected = {tuple(map(_normalized, table['columns'])) for table in tables}
    drop = set()
    for start, end, header, rows in _markdown_tables(lines):
        keys = _signatures(header, rows)
        if tuple(map(_normalized, header)) not in expected and (
                seen.intersection(keys) or GENERIC_TABLE.search('|'.join(header))):
            tail = end
            while tail < len(lines) and not lines[tail].strip():
                tail += 1
            if tail < len(lines) and re.match(r'^\s*\*{1,2}\s*(?:数据)?来源\s*[：:]', lines[tail]):
                end = tail + 1
            drop.update(range(start, end))
        else:
            seen.update(keys)
    return '\n'.join(line for i, line in enumerate(lines) if i not in drop).strip()


_MISSING = '未单独披露'
_MISSING_CELLS = {'', '公开资料未单列', _MISSING, '未披露', '未单独披露', '未单列披露', '信息不足', '不详', '暂无'}
_RISK = re.compile('风险|隐患|瓶颈|合规|监管|断供|依赖|超支|失真|延迟|幻觉|孤岛|诉讼')
_TABLE_CLAUSE = re.compile(r'[。！？；;\r\n，]|(?<!\d),|,(?!\d)')


def _single_company(row, named):
    names = _named_matches(row, named) if named else [
        n for n in row.get('companies', ()) if is_company_name(n) and n in row['quote']]
    if len(names) == 1 and not any(
            n in row['quote'] and is_company_name(n) and names[0] not in n and n not in names[0]
            for n in row.get('companies', ())):
        return names[0]


def _table_excerpt(value, limit):
    text = ' '.join(strip_pdf_noise(value).replace('|', '／').split())
    if len(text) <= limit:
        return text
    end = max((m.start() for m in _TABLE_CLAUSE.finditer(text, 0, limit + 1)), default=0)
    return text[:end].rstrip()


def _company_business_quote(quote, scope):
    focus = [str((scope or {}).get('industry_name', '')), *((scope or {}).get('segments') or ())]
    return (not _PAGE_CONTROL.search(quote) and not _COMPANY_OUTSIDE_BUSINESS.search(quote)
            and _shared_metric_chapter(quote) is None
            and (not any(contracts.AGENT.search(str(term)) for term in focus) or bool(contracts.AGENT.search(quote))))


def _company_table_rows(table, rows, named, scope=None):
    if table['columns'][1].startswith('业务定位'):
        columns = (r'业务|定位|产品|平台|主营|模型', r'研发|商业化|交付|收入|订单|签约|上线',
                   r'客户|定价|渠道|收费|订阅|采购')
    else:
        columns = (r'竞品|可比|交易|对标|优势', r'短板|瓶颈', r'差异化|策略')
    companies, identities = {}, {}
    for row in rows:
        eid = row['evidence_id']
        name = _single_company(row, named)
        for matched in ([name] if name else _named_matches(row, named)):
            identities.setdefault(matched, eid)
        if not name or not _company_business_quote(row['quote'], scope):
            continue
        candidates = companies.setdefault(name, [[], [], []])
        quote = strip_pdf_noise(SOURCE_NOISE.sub('', row['quote']))
        for sentence in re.split(r'[。！？；;\r\n]', quote):
            for fragment in (_TABLE_CLAUSE.split(sentence) if len(sentence) > 120 else [sentence]):
                fact = _table_excerpt(fragment, 120)
                if fact and _company_business_quote(fact, scope):
                    for i, pattern in enumerate(columns):
                        if re.search(pattern, fact):
                            candidates[i].append((fact, eid))
    result = []
    for name in dict.fromkeys(named or identities):
        if name not in identities:
            continue
        values, ids = ['', '', ''], []
        # Fill each factual column before using the evidence budget on a second excerpt.
        candidates = companies.get(name, [[], [], []])
        for _ in range(2):
            for i, facts in enumerate(candidates):
                for fact, eid in facts:
                    combined = '；'.join(filter(None, [values[i], fact]))
                    if fact in values[i] or len(combined) > 120 or (eid not in ids and len(ids) == 4):
                        continue
                    values[i] = combined
                    if eid not in ids:
                        ids.append(eid)
                    break
        result.append([name, *[cell or _MISSING for cell in values], _source_refs(ids or [identities[name]])])
    return result


_PRODUCT_RELEASE = re.compile(r'(?:^|[。；，\n])\s*(?P<product>[\w\-·]{2,24}?)(?:已)?正式(?:发布|上线)(?=[。；，\s]|$)')
_PRODUCT_TRIAL = re.compile(r'(?:免费(?:领取|试用)|赠送)\s*(\d{1,3})\s*天(?:订阅权益|试用|免费订阅权益)')


def _fill_public_company_product_disclosures(sections, evidence, spec, named, candidates=()):
    records = {**{row['evidence_id']: row for row in candidates}, **evidence}
    launches = {}
    for row in records.values():
        name = _single_company(row, named)
        release = _PRODUCT_RELEASE.search(row['quote'])
        if not name or not release or row['source_tier'] != 'company_official':
            continue
        product = release['product']
        if product not in row['source_title']:
            continue
        recorded = [r for r in records.values() if r['source_tier'] == 'company_official'
                    and product in r['source_title'] and product in r['quote']]
        trial = next(((r, match) for r in recorded if (match := _PRODUCT_TRIAL.search(r['quote']))), None)
        channel = next((r for r in recorded if re.search(r'接入飞书|与飞书.{0,5}打通', r['quote'])), None)
        if trial or channel:
            launches.setdefault(name, (product, row, trial, channel))
    for table in spec['required_tables']:
        heading = table['heading']
        lines = sections[heading].splitlines()
        for start, end, columns, rows in _markdown_tables(lines):
            if list(map(_normalized, columns)) != list(map(_normalized, table['columns'])):
                continue
            for cells in rows:
                if cells[0] not in launches:
                    continue
                product, release, trial, channel = launches[cells[0]]
                if columns[1].startswith('业务定位'):
                    if release['quote'].count(product) > 1 and re.search(r'拆解任务.{0,5}调用工具', release['quote']):
                        cells[1] = product + '面向生产力场景，支持任务拆解、工具调用和多步执行。'
                    if cells[2] in _MISSING_CELLS or ('估值' in cells[2] and product not in cells[2]):
                        cells[2] = product + '已正式发布。'
                        if channel:
                            cells[2] += '已接入飞书企业工作场景。'
                            cells[-1] += ' ' + _source_refs([channel['evidence_id']])
                        cells[-1] += ' ' + _source_refs([release['evidence_id']])
                    if trial and cells[3] in _MISSING_CELLS:
                        row, duration = trial
                        cells[3] = f'{product}发布时提供{duration[1]}天订阅试用。企业收入、续费与客户结构待核。'
                        cells[-1] += ' ' + _source_refs([row['evidence_id']])
                elif channel:
                    group_valuation = '估值' in cells[1] and product not in cells[1]
                    if cells[1] in _MISSING_CELLS or group_valuation:
                        cells[1] = f'{product}已发布并接入飞书协作场景。'
                        cells[-1] += ' ' + _source_refs([release['evidence_id'], channel['evidence_id']])
                    if cells[2] in _MISSING_CELLS or '估值' in cells[2]:
                        cells[2] = '扩大部署前需验证组织知识权限与付费留存。'
                        cells[-1] += ' ' + _source_refs([channel['evidence_id']])
                    if cells[3] in _MISSING_CELLS and trial:
                        row, duration = trial
                        cells[3] = f'发布时提供{duration[1]}天订阅试用，可跟踪试用转付费。'
                        cells[-1] += ' ' + _source_refs([row['evidence_id']])
                ids = REF.findall(cells[-1])
                evidence.update((eid, records[eid]) for eid in ids if eid in records)
                if len(ids) != len(set(ids)):
                    cells[-1] = REF.sub('', cells[-1]).strip() + ' ' + _source_refs(ids)
            lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
            sections[heading] = '\n'.join(lines)
            break



def _align_platform_company_comparables(sections, evidence, spec, candidates):
    official = [row for row in candidates if row.get('source_tier') == 'company_official']
    ali = next((row for row in official if '阿里云百炼' in row.get('source_title', '')
                and all(term in row['quote'] for term in ('工作流', '知识库', '函数计算'))), None)
    connector = next((row for row in official if '阿里云百炼' in row.get('source_title', '')
                      and all(term in row['quote'] for term in ('外部知识库', '认证', '标识'))), None)
    baidu = next((row for row in official if '百度智能云' in row.get('source_title', '')
                  and all(term in row['quote'] for term in ('AppBuilder', '自主规划Agent', '导出', '重新上传'))), None)
    table = spec['required_tables'][1]
    heading = table['heading']
    lines = sections[heading].splitlines()
    for start, end, columns, rows in _markdown_tables(lines):
        if list(map(_normalized, columns)) != list(map(_normalized, table['columns'])):
            continue
        for cells in rows:
            if _ALIBABA_NAME.fullmatch(cells[0]) and ali and connector:
                cells[1:] = [
                    '百炼工作流可编排模型、知识库、API和函数计算节点，并检查节点输入输出。',
                    '跨工具复用知识库仍需配置检索接口、认证和知识库标识。实际交付成本待核。',
                    'Dify可通过外部知识库接入百炼检索。采购验证时可检查接入、权限回收与验收工时。',
                    _source_refs([ali['evidence_id'], connector['evidence_id']]),
                ]
                evidence.update((row['evidence_id'], row) for row in (ali, connector))
            elif cells[0] in ('百度', '百度集团', '百度智能云') and baidu:
                cells[1:] = [
                    '千帆AppBuilder支持按企业业务流程编排工作流Agent对话。',
                    '已披露的离线配置导入导出针对自主规划Agent。跨平台兼容、业务数据和权限复用仍需实测。',
                    '可将自主规划Agent配置导出再上传创建新应用。按同一流程验收配置复用和接管。',
                    _source_refs([baidu['evidence_id']]),
                ]
                evidence[baidu['evidence_id']] = baidu
        lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
        sections[heading] = '\n'.join(lines)
        break


_ALIBABA_NAME = re.compile(r'^阿里(?:巴巴(?:集团(?:控股有限公司)?)?)?$')
_PLATFORM_OWNERS = {'百炼': '阿里', '千帆': '百度', '扣子': '字节'}
_DIRECT_PLATFORM_CLAIM = re.compile(
    r'^(?:此外[，,]|同时[，,]|相比之下[，,])?'
    r'(?P<owner>阿里云|阿里巴巴|阿里|百度智能云|百度|字节跳动|腾讯云|腾讯|华为云|华为)'
    r'(?:则|也|主要|正|已)?(?:旗下(?:的)?|推出|发布|运营|通过|依托|凭借)'
    r'(?P<before>[^。；|]{0,38}?)(?P<platform>百炼|千帆|扣子)')


def _platform_misattribution(sentence):
    text = SPACED_REF.sub('', sentence)
    grouped = re.search(r'(?P<owners>百度[、与和]字节跳动[^。；，,]{0,14})(?:依托|通过)'
                        r'[^。；，,]{0,20}百炼', text)
    if grouped and not re.search(r'阿里|接入|集成|对接|调用|合作|第三方', grouped[0]):
        return True
    match = _DIRECT_PLATFORM_CLAIM.match(text)
    return bool(match and not match['owner'].startswith(_PLATFORM_OWNERS[match['platform']])
                and _PLATFORM_OWNERS[match['platform']] not in match['before']
                and not re.search(r'接入|集成|对接|调用|采购|对比|对标|合作|第三方|分别|[、；，,]',
                                  match['before']))


def _check_chapter_claim_ownership(body, evidence, scope=None, *, chapter=None, heading=None):
    excludes_embodied = '具身智能' in (scope or {}).get('excluded_segments', ())
    lines = []
    for line in body.splitlines():
        if line.lstrip().startswith(('|', '#', '!')):
            lines.append(line)
            continue
        statements = list(_sentences(line))
        retained = []
        for sentence in statements:
            if (excludes_embodied and re.search(r'延伸|向[^。]{0,15}渗透|进一步拓展|进入', sentence)
                    and re.search(r'具身交互|具身智能|物理世界', sentence)
                    and not re.search(r'排除|不纳入|不计入|仅作对照', sentence)):
                continue
            if _platform_misattribution(sentence):
                continue
            if chapter == 9 and _market_fact_after_cutoff(sentence, scope):
                continue
            if chapter and _unsupported_agent_summary(sentence, chapter, heading, evidence):
                continue
            if _CONCENTRATION_ASSERTION.search(sentence) and not _supported_concentration(sentence, evidence):
                continue
            # Recheck material figures after table, policy and summary normalization.
            if (re.search(r'\d+(?:\.\d+)?\s*[%％]', sentence)
                    and re.search(r'市占率|份额|普及率|落地率|毛利率|复合增长率|CAGR', sentence, re.I)
                    and _unsupported_numbers(sentence, evidence)
                    and (REF.search(sentence) or _unsupported_numbers(
                        sentence + ' ' + _source_refs(REF.findall(line)), evidence))):
                continue
            retained.append(sentence)
        lines.append(line if retained == statements else ' '.join(retained))
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()


def _market_fact_after_cutoff(sentence, scope):
    cutoff = (scope or {}).get('as_of_date', '')
    if not cutoff or not re.search(r'涨|跌|持股|资金流|成交|成交额|市盈率|市净率', sentence):
        return False
    for match in re.finditer(r'(20\d{2})年(\d{1,2})月(\d{1,2})日', sentence):
        year, month, day = map(int, match.groups())
        if f'{year:04d}-{month:02d}-{day:02d}' > cutoff:
            return True
    return False


def _unsupported_agent_summary(sentence, chapter, heading, evidence):
    text = SPACED_REF.sub('', sentence).strip()
    refs = REF.findall(sentence)
    if (chapter not in (5, 7) and 'Poppy' in text
            and re.search(r'标准化红利|整合碎片化|加速生态整合|40\s*家', text)):
        return True
    if (chapter in (6, 9, 10, 11, 12, 13)
            and re.search(r'(?:从|由)(?:单纯的)?(?:辅助式?问答|技术演示)[^。]{0,13}(?:转向|向)[^。]{0,15}'
                          r'(?:自主执行|实际项目交付)', text)
            and not re.search(r'披露|合同|截至|测试|(?:\d+\s*[%％万]|[0-9]年)', text)):
        return True
    if chapter == 3:
        if '试点城市' in text and not any('试点城市' in evidence.get(eid, {}).get('quote', '') for eid in refs):
            return True
        if '《关于规范应用促进智能体健康发展的实施意见》' in text:
            return True
    if chapter == 2 and (re.search(r'57\s*亿元.*83\.9\s*%', text)
                         or re.search(r'直接介入[^。]{0,10}物理世界', text)):
        return True
    if (chapter == 2 and heading != CHAIN[0]
            and re.search(r'排除具身智能|(?:回答问题|信息获取).{0,12}(?:执行操作|业务操作)', text)):
        return not re.search(r'有限公司|餐饮|套餐|客户|合同|收入|验收', text)
    if chapter == 4 and re.search(r'乐观情景.*30\s*[%％]?\s*[-—–至]\s*40\s*[%％]', text):
        return not any(re.search(r'30\s*[%％]?\s*[-—–至]\s*40\s*[%％]', evidence.get(eid, {}).get('quote', ''))
                       for eid in refs)
    if chapter == 5 and '140个行业高质量数据集' in text and '北京' not in text:
        return True
    if chapter == 6 and heading != PLAYERS[2] and text.startswith(('波特五力', '基于波特五力')):
        return True
    if chapter == 7:
        spec = INDUSTRY_CHAPTER_SPECS[7]
        if re.search(r'2700\s*元.*10\s*元', text):
            return heading != spec['subheadings'][2] or '京东云' not in text
        if re.search(r'(?:2028年|2026年)[^。]{0,12}(?:跌破10元|已降至30[-—至]50元)', text) and '单项目' not in text:
            return True
    if chapter == 9 and re.search(r'概念板块整体PE较低|科创板指数.*高于概念板块均值|概念股的低PE/PB', text, re.I):
        return True
    if chapter in (10, 11, 13) and re.search(
            r'实现高毛利交付|商业化优先级最高|投资优先级最高|确定性最高|技术适配性完美', text):
        return True
    if chapter == 10 and re.search(r'普遍超\s*80%|渗透率最高的第一场景', text):
        return True
    return chapter == 12 and bool(re.search(r'回购.*显示出市场对其AI|投资(?:估值偏低|往往伴随估值压制)', text))


def _qualify_agent_commercial_outlook(body, evidence, chapter):
    if chapter == 10:
        body = re.sub(
            r'在细分赛道的优先级研判上，金融、编程及客服场景已率先跑通商业闭环，成为当前确定性最高的投资方向。',
            '金融、编程和客服可纳入比选。先在同一统计期间核验续费率、交付成本和单客收入，再判断投资优先级。',
            body)
        body = re.sub(r'商业模式方面，行业正加速从“卖工具”向“卖结果”转变，66%\s*的企业倾向基于业务成果计费，'
                      r'按效果付费的RaaS模式在2026年进入快速增长阶段((?:\s*\[E-[A-Z0-9]+\])+)。',
                      r'公开材料讨论了效果付费意愿，并报道了部分企业的试点。尽调时需查实已签约客户、实际回款及业绩归因\1。', body)
    elif chapter == 11:
        for row in evidence.values():
            if ('IDC预测' in row['quote'] and '交易量或自动化成果' in row['quote']
                    and row['evidence_id'] in REF.findall(body)):
                body = re.sub(
                    r'IDC预测到2028年[，,]?\s*70%\s*的软件供应商将转向按业务结果(?:或交易量)?计费',
                    '据媒体转述，IDC预测到2028年，70%的软件供应商将转向按业务结果、交易量或自动化成果计费',
                    body, count=1)
                break
        body = re.sub(r'数字员工市场规模预计将从2025年的74\.7亿元猛增至2030年的2098\.4亿元，'
                      r'复合年增长率高达94\.9%，标志着智能体正式成为独立对结果负责的新型劳动力',
                      '爱分析估计其定义下的数字员工市场2025年为74.7亿元，预测2030年达到2098.4亿元，对应预测年复合增长率94.9%',
                      body)
    return body


_FORMAL_POLICY_NOTICE = re.compile(
    r'^(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)[，,]\s*'
    r'(?P<issuer>[^《》。；，,]{2,35}?)(?:正式)?(?P<action>印发|公布|发布)(?P<title>《[^》]+》)')


def _align_formal_policy_notices(sections, records, evidence):
    notices, drafts = {}, {}
    for row in records:
        if row.get('source_tier') != 'primary_policy':
            continue
        match = _FORMAL_POLICY_NOTICE.match(row['quote'])
        if match and '征求意见' not in match['title'] and match['title'][1:-1] in row.get('source_title', ''):
            notices.setdefault(match['title'], (match, row))
        draft = re.match(r'^(20\d{2}年\d{1,2}月\d{1,2}日)[，,]\s*([^《。]{2,30}?)'
                         r'公开征求《([^》]+?)(?:（征求意见稿）)?》', row['quote'])
        if draft and '征求意见稿' in row.get('source_title', ''):
            key = re.sub(r'^网络安全标准实践指南[—–-]+', '', draft[3])
            if key:
                drafts.setdefault(key, (draft, row))
    if not notices and not drafts:
        return
    mentioned_drafts = set()
    for heading, body in sections.items():
        lines = []
        for line in body.splitlines():
            cells = _cells(line) if line.lstrip().startswith('|') else []
            draft_key = next((key for key in drafts if len(cells) == 5 and key in cells[1]), None)
            if draft_key:
                draft, row = drafts[draft_key]
                cells[2] = draft[1] + '（公开征求意见）'
                cells[3] = '已公开征求意见。具体条款应按征求意见稿原文核对。'
                cells[4] = '适用于拟议的相关智能体部署安全范围。' + _source_refs([row['evidence_id']])
                evidence[row['evidence_id']] = row
                line = '| ' + ' | '.join(cells) + ' |'
            elif len(cells) == 5 and cells[1] in notices:
                match, row = notices[cells[1]]
                current = cells[2]
                if (('征求意见' in current or (date := re.search(r'20\d{2}年', current)) and date[0] != match['date'][:5])
                        and match['date'] not in current):
                    cells[2] = match['date'] + '（' + match['action'] + '）'
                    cells[-1] = _source_refs(dict.fromkeys([row['evidence_id'], *REF.findall(cells[-1])]))
                    evidence[row['evidence_id']] = row
                    line = '| ' + ' | '.join(cells) + ' |'
            elif not line.lstrip().startswith(('|', '#', '!')):
                original = list(_sentences(line))
                revised = []
                for sentence in original:
                    unqualified = next((key for key in drafts if key in sentence
                                        and '征求意见' not in sentence
                                        and re.search(r'发布|落地|要求|施行|实施', sentence)), None)
                    if unqualified:
                        if unqualified not in mentioned_drafts:
                            draft, row = drafts[unqualified]
                            revised.append(f'{draft[1]}，{draft[2]}就《{draft[3]}》公开征求意见 '
                                           f"{_source_refs([row['evidence_id']])}。")
                            evidence[row['evidence_id']] = row
                            mentioned_drafts.add(unqualified)
                        continue
                    found = next((notices[title] for title in re.findall(r'《[^》]+》', sentence) if title in notices), None)
                    if found:
                        match, row = found
                        date = re.match(r'^20\d{2}年(?:\d{1,2}月(?:\d{1,2}日)?)?[，,]?', sentence)
                        if (date and date[0][:5] != match['date'][:5]
                                and re.search(r'印发|公布|发布', sentence[:sentence.index(match['title'])])):
                            sentence = (f"{match['date']}，{match['issuer']}{match['action']}{match['title']} "
                                        f"{_source_refs([row['evidence_id']])}。")
                            evidence[row['evidence_id']] = row
                    revised.append(sentence)
                if revised != original:
                    line = ' '.join(revised)
            lines.append(line)
        sections[heading] = '\n'.join(lines)


_CLOUD_REVENUE_CLAIM = re.compile(
    r'89\.71\s*亿元|(?:AI相关产品|AI)收入.{0,35}(?:30\s*%|三位数)|百炼.{0,20}(?:同比增长|增)\s*8\s*倍'
    r'|(?:ARR|年化经常性收入).{0,26}(?:100|300)\s*亿元', re.I)


def _align_alibaba_cloud_reporting(sections, evidence, spec, scope, candidates=()):
    named = next((name for name in (scope or {}).get('named_companies', []) if _ALIBABA_NAME.fullmatch(name)), None)
    if not named:
        return
    cutoff = (scope or {}).get('as_of_date') or '9999-12-31'
    if cutoff < '2026-05-13':
        return
    primary = [row for row in [*evidence.values(), *candidates] if row.get('source_tier') == 'company_official'
               and (urlsplit(row.get('source_url', '')).hostname or '').endswith('.alibabagroup.com')
               and '阿里巴巴集团' in row.get('source_title', '')]
    march = next((r for r in primary if all(term in r['quote'] for term in ('2026年3月31日', '89.71亿元', '外部商业化收入'))), None)
    if not march:
        return
    september = next((r for r in primary if all(term in r['quote'] for term in ('2026年9月30日', '609.73亿元', '云计算及算力'))), None)
    september = september if cutoff >= '2026-11-19' else None
    september_ai = next((r for r in primary if all(term in r['quote'] for term in ('2026年9月30日', '179亿元', '外部经常性收入', '49%'))), None)
    september_ai = september_ai if cutoff >= '2026-11-19' else None
    evidence.update((row['evidence_id'], row) for row in (march, september, september_ai) if row)
    ref = _source_refs([march['evidence_id']])
    march_fact = '截至2026年3月31日的2026财年第四季度，阿里云AI相关产品收入为89.71亿元人民币，约占阿里云外部商业化收入的30%'
    sept_fact = '截至2026年9月30日，AI云计算及算力服务分部季度收入为609.73亿元人民币。分部包含平头哥；AI实验室及应用另列'
    gap = '上述披露为云业务或分部口径，单一智能体产品收入仍待专门披露。'
    disclosures = [march_fact + ' ' + ref + '。']
    if september:
        disclosures.append(sept_fact + ' ' + _source_refs([september['evidence_id']]) + '。')
    if september_ai:
        disclosures.append('9月季度业绩电话会披露，阿里云AI相关产品收入为179亿元人民币，占阿里云外部经常性收入的49%。'
                           '该比例与3月季度披露的商业化收入口径不同 '
                           + _source_refs([september_ai['evidence_id']]) + '。')
    disclosures.append(gap)
    note = ' '.join(disclosures)
    for heading, body in sections.items():
        lines = []
        for line in body.removeprefix(note).strip().splitlines():
            if (line.lstrip().startswith(('|', '!', '#', '图示来源')) or not _CLOUD_REVENUE_CLAIM.search(line)
                    or not re.search(r'阿里|百炼|89\.71\s*亿元', line)):
                lines.append(line)
                continue
            retained = [s for s in _sentences(line) if not _CLOUD_REVENUE_CLAIM.search(s)
                        and not re.match(r'^阿里.{0,12}商业化.{0,20}规模化回报阶段', s)]
            lines.append(' '.join(retained))
        sections[heading] = '\n'.join(lines).strip() or BOUNDARY
    table = spec['required_tables'][0]
    heading = table['heading']
    lines = sections[heading].splitlines()
    for start, end, columns, rows in _markdown_tables(lines):
        if list(map(_normalized, columns)) != list(map(_normalized, table['columns'])):
            continue
        for cells in rows:
            if cells[0] == named:
                cells[2] = '截至2026年3月31日，阿里云AI相关产品季度收入89.71亿元，约占其外部商业化收入30%。'
                cells[-1] = '2026财年第四季度。智能体产品收入仍待单列核验。 ' + ref
        lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
        break
    sections[heading] = '\n\n'.join([note, '\n'.join(lines).strip()]).strip()


def _risk_category(text):
    for category, pattern in [('合规安全', '合规|监管|诉讼|安全|法律'), ('资本供应链', '供应链|断供|融资|估值|资本'),
                              ('商业化经营', '经营|回款|订单|定价'),
                              ('技术工程', '研发|工程|失真|延迟|幻觉|孤岛|技术|模型'),
                              ('商业化经营', '商业化|客户|超支')]:
        if re.search(pattern, text):
            return category
    return '行业系统性'


_RISK_CONTROLS = (
    ('商业化经营', re.compile(r'成本结构判断失误.{0,20}预算超支|定制.{0,20}运维.{0,30}预算超支'),
     '定制和持续运维成本超过试点预算', '只按模型调用核算投入时，系统集成和定制运维会增加总支出',
     '分别记录集成、任务执行和人工复核成本，按单个已验收任务核算，再决定是否扩围'),
    ('技术工程', re.compile(r'多系统联动.{0,30}适配表现有所不同|多系统联动.{0,30}适配失效'),
     '多系统流程的适配表现随真实环境变化', '演示通过后进入生产链路，接口差异可能造成异常或任务中断',
     '用真实连接器、依赖系统和异常样本验收端到端流程，核对失败后的人工接管'),
    ('合规安全', re.compile(r'高自主性.{0,20}高权限.{0,45}越权操作|高权限.{0,28}隐私泄露.{0,16}越权'),
     '高权限自主动作可能越权、泄露隐私或失控', '有执行权限的智能体偏离授权范围时，异常可能进入业务系统',
     '验证高风险操作逐次授权、权限撤回和日志留存，授权失效时阻断执行'),
    ('资本供应链', re.compile(r'无法证明付费能力.{0,36}融资难度上升|融资难度.{0,28}付费能力'),
     '缺少付费验证的项目可能难以继续融资', '续融资推迟且承诺支出仍需支付时，现金可用期可能缩短',
     '按已确认资金和刚性支出核对现金可用期，在融资延期情景下验证备用方案'),
)


def _risk_control_rows(rows):
    return {label: [label, event, mechanism, action, _source_refs([record['evidence_id']])]
            for label, pattern, event, mechanism, action in _RISK_CONTROLS
            if (record := next((row for row in rows if pattern.search(row['quote'])), None)) is not None}


def _financing_entity(name, ids, evidence):
    normalized = _normalized(name)
    return (name not in _MISSING_CELLS and bool(normalized)
            and not re.search(r'某(?:智能体项目|项目|企业|公司|厂商)|信息不足|不详|暂无', name)
            and name.count('(') + name.count('（') == name.count(')') + name.count('）')
            and any(normalized in _normalized(evidence[k]['quote']) for k in ids))


_FINANCING_ROUND = r'(?:种子|天使[+＋]?|战略|(?:Pre[- ]?)?[A-G]\d?[+＋]{0,3})\s*轮'
_FINANCING_AMOUNT = (r'(?:(?:约|近|超|逾)?\s*(?:\d+(?:\.\d+)?|数千万|数百[万亿]|数[千万亿])\s*'
                     r'(?:万亿|亿|万)?(?:美元|人民币|港元|欧元|元(?:人民币)?)|(?:近|超|逾)\s*亿元(?:人民币)?)')
_FINANCING_CUMULATIVE = re.compile(
    rf'(?P<rounds>{_FINANCING_ROUND}(?:\s*(?:与|及|和|、)\s*{_FINANCING_ROUND})+)\s*融资.{{0,14}}?'
    rf'(?:两轮|多轮|合计|累计).{{0,10}}?(?P<total>{_FINANCING_AMOUNT})', re.I)
_FINANCING_DISCLOSURE = re.compile(
    r'^(?P<date>20\d{2}年\d{1,2}月(?:\d{1,2}日)?)(?P<reported>报道)?\s*[，,]?\s*'
    r'(?P<name>[\u4e00-\u9fff]{2,24}|[A-Za-z][A-Za-z0-9.-]{1,20}(?: [A-Za-z][A-Za-z0-9.-]{1,12}){0,2})\s*'
    r'(?:[（(](?:简称|以下简称)[“「]?(?P<alias>[^”」）)]{2,20})[”」]?[）)])?\s*'
    r'(?:公告|披露|宣布)(?:已)?(?:完成|获得|获)?\s*(?P<terms>.+)$', re.I)


def _disclosed_financing_rows(rows, scope):
    deals = {}
    cutoff = (scope or {}).get('as_of_date') or '9999-12-31'
    for row in rows:
        quote = row['quote']
        if any(segment in quote for segment in (scope or {}).get('excluded_segments', ())):
            continue
        if (contracts.AGENT.search((scope or {}).get('industry_name', ''))
                and not (contracts.AGENT.search(quote) or re.search(r'(?<![A-Za-z])AI\s*(?:法务|法律)', quote, re.I))):
            continue
        clauses = re.split(r'[。；;\n]', quote)
        for index, clause in enumerate(clauses):
            match = _FINANCING_DISCLOSURE.match(clause.strip())
            if not match:
                continue
            name, terms = match['alias'] or match['name'], match['terms']
            if (not is_company_name(name) or re.search(r'拟|计划|尚未|磋商|寻求|传闻|估值|认购意向', terms.split('融资', 1)[0])
                    or contracts.off_topic_market(quote, scope or row)):
                continue
            funding = re.search(rf'(?P<amount>{_FINANCING_AMOUNT})\s*(?P<round>{_FINANCING_ROUND})\s*融资'
                                rf'|(?P<round2>{_FINANCING_ROUND})\s*融资(?:额)?\s*(?:金额)?\s*(?:为|达|共)?(?P<amount2>{_FINANCING_AMOUNT})',
                                terms, re.I)
            cumulative = _FINANCING_CUMULATIVE.search(terms)
            if not funding and not cumulative:
                continue
            year, month, *days = map(int, re.findall(r'\d+', match['date']))
            if f'{year:04d}-{month:02d}-{(days or [1])[0]:02d}' > cutoff:
                continue
            if cumulative:
                tier = cumulative['rounds'].replace(' ', '')
                amount = '各轮累计' + cumulative['total'].strip() + '，单轮金额未单列'
            else:
                tier = (funding['round'] or funding['round2']).replace(' ', '')
                amount = (funding['amount'] or funding['amount2']).strip()
            following = clauses[index+1:index+3]
            investor = next((segment.strip(' ，,') for segment in [terms[(cumulative or funding).end():], *following]
                             if re.search(r'(?:本轮.{0,8}由|^由|^投资方|^领投方).{1,90}(?:领投|参投|参与|跟投|投资)', segment.strip(' ，,'))), '')
            use = next((part.strip() for part in following if re.match(r'^(?:(?:本轮资金|融资资金|资金|本轮融资)将用于|业务聚焦)', part.strip())), '')
            date_kind = match['reported'] or '披露'
            deals.setdefault((_normalized(name), tier), [name, f"{tier}（{match['date']}{date_kind}）",
                '；'.join(filter(None, [amount, _table_excerpt(investor, 100)])),
                _table_excerpt(use, 120) or '资金用途未单列', _source_refs([row['evidence_id']])])
    return list(deals.values())



_LISTING_PRICING = re.compile(
    r'(?P<issuer>[\u4e00-\u9fff]{4,32})[（(](?P<code>\d{5}\.HK)[）)]'
    r'[^。]{0,58}最终发售价及分配结果。[^。]{0,30}?(?P<listing>20\d{2}年\d{1,2}月\d{1,2}日)开始买卖'
    r'[^。]{0,35}?最终发售价每股(?P<price>\d+(?:\.\d+)?)港元'
    r'[^。]{0,24}?全球发售(?P<shares>[\d,]+)股H股[^。]{0,45}?净额(?P<net>\d+(?:\.\d+)?)百万港元')


def _align_industry_ipo(sections, evidence, spec, scope, candidates, *, original=''):
    if not contracts.AGENT.search((scope or {}).get('industry_name', '')):
        return
    heading = spec['subheadings'][1]
    current = sections[heading]
    originals = [row for row in candidates if row.get('source_tier') == 'company_official'
                 and (urlsplit(row.get('source_url', '')).hostname or '').endswith('.hkexnews.hk')]
    for row in originals:
        match = _LISTING_PRICING.search(row['quote'])
        if not match:
            continue
        company = match['issuer']
        short = re.sub(r'^北京|集团股份有限公司$', '', company)
        if short not in original and short not in current and not any(short in line for line in sections.values()):
            continue
        year, month, day = map(int, re.findall(r'\d+', match['listing']))
        if f'{year:04d}-{month:02d}-{day:02d}' > (scope or {}).get('as_of_date', '9999-12-31'):
            continue
        eid = row['evidence_id']
        evidence[eid] = row
        sections[heading] = (
            f'{company}（{match["code"]}）的发售价及分配公告列明，H股于{match["listing"]}开始买卖。'
            f'全球发售{match["shares"]}股，最终发售价每股{match["price"]}港元，'
            f'扣除估计上市开支后的所得款项净额为{match["net"]}百万港元 {_source_refs([eid])}。\n\n'
            '发行价格与发行所得款项用于核对上市交易本身。比较上市后估值应另取同一交易日股价、股本和经营数据；'
            '衡量股权退出还要结合禁售期与可流通股份。')
        break

def _label_financing_scope(rows, scope):
    if not contracts.AGENT.search((scope or {}).get('industry_name', '')):
        return rows
    ranked = []
    for row in rows:
        detail = row[3]
        if re.search(r'软硬(?:一体|协同)|边缘一体机|智能体硬件|墨水屏设备|端侧硬件', detail):
            rank, label = 2, '软硬件对照样本，融资额不能拆为软件部分。'
        elif re.search(r'治理平台|治理基础设施|安全治理', detail):
            rank, label = 1, '治理基础设施样本。'
        else:
            rank, label = 0, ''
        ranked.append((rank, [*row[:3], detail.rstrip('。') + '。' + label if label and label not in detail else detail, row[-1]]))
    return [row for _, row in sorted(ranked, key=lambda pair: pair[0])]



def _table_body(table, rows, scope=None):
    cols = table['columns']
    lines = ['| ' + ' | '.join(cols) + ' |', '| ' + ' | '.join(['---'] * len(cols)) + ' |']
    eligible = [r for r in rows if not contracts.off_topic_market(r['quote'], scope or r)
                and not GENERIC_TABLE.search(r['quote'])]
    if cols[0] == '公司主体':
        data = _company_table_rows(table, eligible, (scope or {}).get('named_companies', []), scope)
        return _markdown_table(table, data or [['公开资料未单列'] * len(cols)])
    for r in eligible:
        if len(lines) >= 14:
            break
        q = re.sub(r'(?m)^[ \t]*#{1,6}[ \t]+[^\r\n]+', '', strip_pdf_noise(SOURCE_NOISE.sub('', r['quote'])))
        q = ' '.join(q.replace('|', '／').split())
        firms = '、'.join(r.get('companies', [])) or '未披露'
        if cols[0] == '产业链环节':
            values = ['、'.join(re.findall('上游|中游|下游', q)) or '未指明', q, firms,
                      q if re.search('毛利|价值分配', q) else '未单列披露']
        elif cols[0] == '竞争梯队':
            tiers = set(re.findall(r'头部厂商|头部链主|腰部专业(?:厂商)?|腰部厂商|初创创新(?:企业)?|初创企业|海外巨头', q))
            values = [next(iter(tiers)) if len(tiers) == 1 else '未披露分层', firms, q, q if re.search(COMMERCIAL, q) else '未披露',
                      q if re.search('优势|壁垒|瓶颈', q) else '未披露']
        elif cols[0] == '发布机构':
            title = re.search('《[^》]+》', q)
            date = contracts.MONTH.search(q)
            values = [r['source_title'] or '见原文', title[0] if title else '未列文件名', date[0] if date else '未列日期', q]
        elif cols[0] == '发布机构/来源':
            years = re.findall(r'20\d{2}年', q)
            regions = contracts.REGION.findall(q)
            values = [r['source_title'], '、'.join(dict.fromkeys(regions)) or '见原文界定', '、'.join(years) or '未注明', q,
                      '预测' if re.search('预计|预测', q) else '见原文统计期间']
        elif cols[0] == '时间节点':
            date = contracts.MONTH.search(q)
            if not date or not re.search('印发|发布|签约|投产|落地|融资|交付|上线|突破|试点', q):
                continue
            kind = next((label for label in ('政策', '融资', '交付', '签约', '试点') if label in q), '产品与市场')
            event = contracts.clean_milestone_event(q, date[0])
            parts = re.split('，(?=带动|推动|使得|从而|有助于|促进)', event, maxsplit=1)
            values = [date[0], kind, parts[0], parts[1] if len(parts) == 2 else '影响尚待跟踪']
        elif cols[0] == '市场范围':
            if not SHARE_FACT.search(q):
                continue
            values = ['来源所述市场', firms, q, '见引文限定']
        elif cols[0] == '板块或标的':
            metrics = re.findall(r'市盈率|市净率|市销率|\b(?:PE|PB|PS)\b|估值|评级|持仓', q, re.I)
            if not metrics:
                continue
            periods = re.findall(r'20\d{2}年(?:\d{1,2}月)?', q)
            values = [firms if firms != '未披露' else r['source_title'],
                      '、'.join(dict.fromkeys(metrics + periods)), q, r['source_title']]
        elif cols[0] == '风险类别':
            risks = [s.strip() for s in re.split(r'[。；;]', q) if _RISK.search(s)]
            if not risks:
                continue
            risk = risks[0]
            parts = re.split('，(?=导致|造成|影响|使得|进而|可能)', risk, maxsplit=1)
            values = [_risk_category(risk), parts[0], parts[1] if len(parts) == 2 else _MISSING,
                      next((s for s in risks[1:] if re.search('缓解|应对|建议|应当', s)), _MISSING)]
        elif cols[0] == '融资主体':
            name = _single_company(r, [])
            if (not name or not re.search(r'融资|领投|跟投|并购|收购|投资', q)
                    or not _financing_entity(name, [r['evidence_id']], {r['evidence_id']: r})):
                continue
            values = [name, _MISSING, q, _MISSING]
        elif cols[0] == '情景类型':
            continue
        else:
            # Keep the observation in its factual column. Missing comparisons
            # cannot be inferred from an isolated quote.
            position = {'技术路线': 1, '细分赛道': 1}[cols[0]]
            values = ['未单独披露'] * (len(cols)-1)
            values[position] = q
        summaries = [_table_excerpt(v, 140) or _MISSING for v in values]
        lines.append('| ' + ' | '.join([*summaries, '[' + r['evidence_id'] + ']']) + ' |')
    if len(lines) == 2:
        lines.append('| ' + ' | '.join(['公开资料未单列'] * len(cols)) + ' |')
    return table['name'] + '\n\n' + '\n'.join(lines)


_AUTOMATED_EVALUATION = re.compile(r'自动评估|基于运行轨迹.{0,12}评估')
_OUTCOME_PRICING = re.compile(r'(?:按|基于)(?:业务)?结果.{0,8}(?:计费|收费|付费|结算)|效果(?:即服务|付费)|RaaS', re.I)


def _evidence_conditioned_scenarios(rows):
    evaluation = next((row for row in rows
                       if _AUTOMATED_EVALUATION.search(row['quote'])
                       and re.search(r'人工抽查|人工评估|生产环境|推进生产', row['quote'])), None)
    pricing = next((row for row in rows
                    if _OUTCOME_PRICING.search(row['quote'])
                    and re.search(r'效果归因|价值归因|贡献.{0,6}衡量|结果.{0,6}量化', row['quote'])), None)
    if not evaluation or not pricing:
        return []
    refs = _source_refs([evaluation['evidence_id'], pricing['evidence_id']])
    return [
        ['基准', '部分流程能自动评估，按结果结算仍限于易归因的任务',
         '先在标准流程将试点转为生产，复杂流程保留人工复核和项目制验收',
         '跟踪生产流程自动评估覆盖率及通过结果验收的合同占比，按同一业务口径比较', refs],
        ['乐观', '自动评估覆盖持续扩大，更多流程可按结果结算且能独立核算交付效果',
         '标准流程的验收方法可复制，企业再把部署和按结果结算扩展到更多流程',
         '关注自动评估覆盖率与通过结果验收的合同占比是否同步上升，并观察扩展到多少类流程', refs],
        ['谨慎', '自动评估覆盖停滞，效果归因争议继续限制按结果结算',
         '扩大部署的验收条件难以满足，企业把应用收缩在有人复核的试点或辅助环节',
         '关注自动评估覆盖率和通过结果验收的合同占比是否停滞或下滑，记录退回项目制的原因', refs],
    ]


def _synthesize_contract_table(chapter, table, rows, scope, invoke, emit, verified_body=''):
    evidence = {r['evidence_id']: r for r in rows}
    if not evidence or not invoke:
        return ''
    columns = table['columns']
    risk_instruction = (
        '风险表在有证据时覆盖4–5类不同维度，类别列只使用行业系统性、商业化经营（商业化落地）、技术工程、合规安全、资本供应链。'
        '按相互独立的风险触发条件分类，每类只写一行。交付归因与预算超支放商业化经营，算力断供与融资压力放资本供应链。'
        '同一事项不要换个类别重列，证据不足的维度不编造。'
        if chapter == 13 and columns[0] == '风险类别' else '')
    financing_instruction = (
        '融资表第一列必须是原文中明确出现的真实融资企业或主体名称，严禁编造“某智能体项目”或截断残片（如“AI)”），缺失项不得写“信息不足”。'
        if columns[0] == '融资主体' else '')
    scenario_instruction = (
        '情景类型只写基准、乐观、谨慎，各一行。先选证据中同一组关键变量，三个情景均据此给出不同前提、发展路径和可跟踪信号。'
        '触发信号应能被后续观察，区别于已经发生的里程碑；避免泛泛复述行业背景。'
        '情景是有证据支撑的条件推演，勿将预测或假设写成已发生事实。'
        if columns[0] == '情景类型' else '')
    cell_limit = 60 if chapter == 14 else 120
    size_instruction = ('每表3–5行，证据不足时仅列已核验的维度。重点方向表每行使用不同的风险条件和推进前提，'
                        '以可验收的场景或动作表述。行业结论不套用其他统计范围的集中度。' if chapter == 14 else '')
    schema = ('返回 JSON {rows:[{cells:[完整四列文字，最后一列写核验边界或推进前提],evidence_ids:[编号]}]}。'
              if chapter == 14 else '返回 JSON {rows:[{cells:[来源列以外的单元格],evidence_ids:[编号]}]}。')
    verified_body = REF.sub(lambda m: m[0] if m[1] in evidence else '', verified_body)
    reply = model_json(invoke, 'industry_table_synthesize',
        '依据所引原文和已核验正文逐行合成专属表格，按列概括事实，不推算缺失数字。'
        f'每格最多{cell_limit}字，每行列出1至4个支撑该行的不同证据编号。'
        '公司主体表覆盖scope中有证据的所有指定公司，每公司一行。风险表只列实际风险。'
        + size_instruction + risk_instruction + financing_instruction + scenario_instruction
        + schema,
        dict(chapter=chapter, columns=columns, scope=scope, verified_body=verified_body,
             evidence={k: r['quote'] for k, r in evidence.items()}), emit)
    data = []
    for row in reply.get('rows', []) if isinstance(reply.get('rows'), list) else []:
        if not isinstance(row, dict):
            continue
        cells, ids = row.get('cells'), row.get('evidence_ids')
        if (not isinstance(cells, list) or len(cells) not in (len(columns)-1, len(columns))
                or not isinstance(ids, list) or not ids or not all(isinstance(k, str) for k in ids)
                or not all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in cells)):
            continue
        ids = [SPACED_REF.sub(r'\1', k.strip()) for k in ids]
        if any(k not in evidence for k in ids):
            continue
        ids = list(dict.fromkeys(ids))[:4]
        refs = _source_refs(ids)
        if chapter == 14 and len(cells) == len(columns):
            note = _table_excerpt(REF.sub('', _clean(str(cells[-1]), evidence)), cell_limit)
            if note and not _unsupported_numbers(note + ' ' + refs, evidence):
                refs = note + ' ' + refs
        cells = [_table_excerpt(REF.sub('', _clean(str(v), evidence)), cell_limit) for v in cells[:len(columns)-1]]
        if columns[0] == '融资主体' and not _financing_entity(cells[0], ids, evidence):
            continue
        if columns[0] == '情景类型':
            cells[0] = re.sub(r'情景$', '', cells[0])
            if cells[0] not in _SCENARIO_TYPES:
                continue
        if columns[0] == '风险类别' and (not _RISK.search(' '.join(cells[1:]))
                                     or not all(_RISK.search(evidence[k]['quote']) for k in ids)):
            continue
        if columns[0] == '风险类别' and cells[0] not in (*_RISK_CATEGORIES, '商业化落地'):
            continue
        if columns[0] == '公司主体' and (scope or {}).get('named_companies') and (
                cells[0] not in scope['named_companies'] or any(
                    _single_company(evidence[k], scope['named_companies']) != cells[0] for k in ids)):
            continue
        if chapter == 14 and not _evaluation_supported(' | '.join([*cells, refs]), evidence):
            continue
        cells = [v if v not in _MISSING_CELLS and not _unsupported_numbers(v + ' ' + refs, evidence)
                 else _MISSING for v in cells]
        if chapter == 14 and _MISSING in cells:
            continue
        if cells[0] != _MISSING and any(v != _MISSING for v in cells[1:]):
            if cells + [refs] not in data:
                data.append(cells + [refs])
    return _markdown_table(table, data) if data else ''


def _market_row_supported(row, evidence):
    subject, period, value, _, refs = row
    measured = [metric for metric in (_MARKET_MULTIPLE, _MARKET_TRADE)
                if metric.search(' '.join((subject, period, value)))]
    months = {(int(y), int(m)) for y, m in _MARKET_MONTH.findall(period)}
    full_date = re.compile(r'(20\d{2})(?:年|[-/.])(0?[1-9]|1[0-2])(?:月|[-/.])(0?[1-9]|[12]\d|3[01])(?:日|(?!\d))')
    days = {tuple(map(int, parts)) for parts in full_date.findall(period)}
    metric_value = value if value not in _MISSING_CELLS else _MARKET_MONTH.sub('', full_date.sub('', period))
    if not measured or not months or not re.search(r'\d', metric_value):
        return False
    for eid in REF.findall(refs):
        quote = evidence.get(eid, {}).get('quote', '')
        clauses = _sentences(quote) if _MARKET_MULTIPLE in measured else (quote,)
        for clause in clauses:
            quote_months = {(int(y), int(m)) for y, m in _MARKET_MONTH.findall(clause)}
            quote_days = {tuple(map(int, parts)) for parts in full_date.findall(clause)}
            if (months & quote_months and days <= quote_days and all(metric.search(clause) for metric in measured)
                    and not _unsupported_numbers(metric_value + f' [{eid}]', {eid: {'quote': clause}})):
                return True
    return False


def _board_session_rows(rows, scope):
    industry = (scope or {}).get('industry_name', '')
    cutoff = str((scope or {}).get('as_of_date', ''))
    if not industry or not re.fullmatch(r'20\d{2}-\d{2}-\d{2}', cutoff):
        return []
    found = {}
    for row in rows:
        quote = row['quote']
        if industry not in row.get('source_title', ''):
            continue
        for item in _BOARD_SESSION.finditer(quote):
            day = item['day']
            if (day <= cutoff and (item['board'] or '板块' in quote[:item.start()])):
                found.setdefault(day, [f'{industry}概念板块', day + ' 板块' + item['metric'],
                    item['value'], '来源仅列部分交易日。不能用于推算区间收益或估值倍数。', f"[{row['evidence_id']}]"])
    return [found[day] for day in sorted(found, reverse=True)[:4]]


def _prefer_single_market_sessions(table_rows, sessions):
    if not sessions:
        return table_rows
    result = []
    for row in table_rows:
        values = re.findall(r'(?<![\d.])[+-]?\d+(?:\.\d+)?\s*[%％]', row[2])
        matching = [session for session in sessions if _normalized(row[0]) == _normalized(session[0])
                    and re.search(r'涨幅|跌幅|涨跌', row[1]) and set(REF.findall(session[-1])) <= set(REF.findall(row[-1]))]
        if values and all(any(value.replace('％', '%').strip() == session[2].replace('％', '%').strip()
                              for session in matching) for value in values):
            continue
        result.append(row)
    return [*result, *sessions]


_INDEX_MULTIPLE_SNAPSHOT = re.compile(
    r'(?:截至|日期[：:]?)?(?P<date>20\d{2}年\d{1,2}月\d{1,2}日)\s*[，,：:]?\s*'
    r'(?P<name>[\u4e00-\u9fffA-Za-z0-9]{2,24}指数)[（(](?P<code>\d{6})[）)](?P<values>[^。；;\n]+)')
_INDEX_MULTIPLE_VALUE = re.compile(r'(滚动市盈率|市净率|市销率)\s*(?:为|[:：])?\s*(\d+(?:\.\d+)?)\s*倍')


def _index_multiple_rows(rows, scope):
    cutoff = (scope or {}).get('as_of_date') or '9999-12-31'
    observations = {}
    for row in rows:
        if row.get('source_tier') not in ('company_official', 'authoritative_research'):
            continue
        for snapshot in _INDEX_MULTIPLE_SNAPSHOT.finditer(row['quote']):
            try:
                observed = date(*(int(value) for value in re.findall(r'\d+', snapshot['date']))).isoformat()
            except ValueError:
                continue
            if observed > cutoff:
                continue
            for metric, value in _INDEX_MULTIPLE_VALUE.findall(snapshot['values']):
                key = (snapshot['name'], snapshot['code'], observed, metric)
                observations.setdefault(key, {}).setdefault(value, row['evidence_id'])
    result = []
    for (name, code, observed, metric), values in observations.items():
        if len(values) != 1:
            continue
        value, eid = next(iter(values.items()))
        result.append([f'{name}（{code}）', f'{observed} {metric}', value + '倍',
                       '限该指数和披露日的成分及计算口径。', _source_refs([eid])])
    return result[:4]


def _founding_periods(text, firm):
    when = r'((?:19|20)\d{2}\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?)'
    name = re.escape(firm)
    forward = name + r'[^。；\n]{0,24}?' + when + r'[^。；\n]{0,18}?(?:成立|[创創]立|註冊成立)'
    backward = when + r'[^。；\n]{0,24}?(?:共同[创創]立|[创創]立了?)\s*' + name
    after_verb = name + r'[^。；\n]{0,16}?(?:成立|[创創]立)[于於时時]?\s*' + when
    return {re.sub(r'\s+', '', next(filter(None, match.groups())))
            for match in re.finditer(forward + '|' + backward + '|' + after_verb, text)}


def _verified_founding_notes(body, rows, named):
    notes = []
    for firm in named:
        if _founding_periods(body, firm):
            continue
        for row in rows:
            if row.get('source_tier') != 'company_official' or _named_matches(row, named) != [firm]:
                continue
            periods = _founding_periods(row['quote'], firm)
            if len(periods) == 1:
                period = next(iter(periods))
                notes.append(f"{firm}公开披露的成立时间为{period}。 [{row['evidence_id']}]")
                break
    return notes


_HOLDING_SNAPSHOT = re.compile(
    r'(?P<stock>[\u4e00-\u9fffA-Za-z0-9]{2,24})[（(](?P<code>\d{6})[）)]'
    r'\s*(?:截至|于)?(?P<year>20\d{2})年(?P<month>\d{1,2})月(?P<day>\d{1,2})日'
    r'[^。；\n]{0,12}(?:前十名|前10名)无限售条件股东持股(?:情况)?'
    r'\s*[（(]不含通过转融通出借股份[）)]\s*[:：](?P<holdings>[^。\n]+)')
_FUND_HOLDING = re.compile(
    r'(?:^|[，,；;])\s*(?P<fund>[\w·（）() -]{2,58}?(?:ETF|证券投资基金))'
    r'\s*持有\s*(?P<amount>\d{1,3}(?:,\d{3})+|\d+)\s*股')


def _institutional_positions(rows, scope):
    cutoff = (scope or {}).get('as_of_date') or '9999-12-31'
    positions = {}
    for row in rows:
        if row.get('source_tier') != 'company_official':
            continue
        for snapshot in _HOLDING_SNAPSHOT.finditer(row['quote']):
            try:
                day = date(*(int(snapshot[key]) for key in ('year', 'month', 'day'))).isoformat()
            except ValueError:
                continue
            if day > cutoff:
                continue
            for holding in _FUND_HOLDING.finditer(snapshot['holdings']):
                name = re.sub(r'\s+', '', holding['fund'])
                key = snapshot['stock'], snapshot['code'], name
                by_day = positions.setdefault(key, {}).setdefault(day, {})
                by_day.setdefault(int(holding['amount'].replace(',', '')), row['evidence_id'])
    lines = []
    for (stock, code, fund), positions_by_day in positions.items():
        if len(positions_by_day) < 2:
            continue
        before, after = sorted(positions_by_day)[-2:]
        if any(len(positions_by_day[day]) != 1 for day in (before, after)):
            continue
        old, first = next(iter(positions_by_day[before].items()))
        new, second = next(iter(positions_by_day[after].items()))
        movement = '增至' if new > old else '降至' if new < old else '保持不变，至'
        lines.append(f'{stock}（{code}）披露，{fund}的无限售流通股持股数量由'
                     f'{before}的{old:,}股{movement}{after}的{new:,}股 {_source_refs([first, second])}。')
        if len(lines) == 4:
            break
    return lines


def _dated_institutional_move(text):
    return (_INSTITUTIONAL_MOVE.search(text) and _MARKET_MONTH.search(text)
            and re.search(r'增持|减持|上调|下调|新覆盖|持股数|持仓比例', text))


def _oversized_row(row):
    return any(len(cell) > 350 for cell in row)


def _ensure_tables(body, tables, rows, scope=None, chapter=None, invoke=None, emit=None,
                   verified_evidence=None, force_synthesis=False):
    for t in tables:
        lines = body.splitlines()
        parsed = list(_markdown_tables(lines))
        expected = list(map(_normalized, t['columns']))
        valid = [(start, end, data) for start, end, header, data in parsed
                 if list(map(_normalized, header)) == expected]
        if not valid:
            for start, end, header, data in parsed:
                actual = list(map(_normalized, header))
                if (len(actual) == len(expected) and actual[0] == expected[0] and actual[-1] == expected[-1]
                        and sum(bool(a) and (a in b or b in a) for a, b in zip(actual, expected)) > len(expected) / 2):
                    lines[start] = '| ' + ' | '.join(t['columns']) + ' |'
                    body = '\n'.join(lines)
                    valid.append((start, end, data))
                    break
        missing = _MISSING_CELLS
        data = valid[0][2] if valid else []
        available = {r['evidence_id']: r for r in rows}
        known = available | (verified_evidence or {})
        named = (scope or {}).get('named_companies') or []
        company_table = t['columns'][0] == '公司主体'
        market_table = chapter == 9 and t['columns'][0] == '板块或标的'
        vendor_share = chapter == 6 and t['columns'][0] == '市场范围'
        source_rows = _company_table_rows(t, rows, named, scope) if company_table else []
        useful = [row for row in data if not _oversized_row(row)
                  and REF.search(row[-1]) and set(REF.findall(row[-1])) <= known.keys()
                  and any(cell not in missing for cell in row[:-1])]
        if company_table and named:
            useful = [row for row in useful if row[0] in named
                      and any(row[0] in _named_matches(known[k], named)
                              and not _COMPANY_OUTSIDE_BUSINESS.search(known[k]['quote']) for k in REF.findall(row[-1]))]
        financing_table = t['columns'][0] == '融资主体'
        if financing_table:
            useful = [row for row in useful if _financing_entity(row[0], REF.findall(row[-1]), known)]
        if market_table:
            useful = [row for row in useful if _market_row_supported(row, known)]
        if vendor_share:
            useful = [row for row in useful if _vendor_share_row(row, known, scope)]
        scenario_table = t['columns'][0] == '情景类型'
        comparable_scenarios = []
        if scenario_table:
            by_scenario = {re.sub(r'情景$', '', row[0]): row for row in useful}
            useful = [[key, *by_scenario[key][1:]] for key in _SCENARIO_TYPES if key in by_scenario]
            conditioned = _evidence_conditioned_scenarios(known.values())
            if conditioned and (len(useful) != len(_SCENARIO_TYPES) or any(
                    not (_AUTOMATED_EVALUATION.search(row[1]) and _OUTCOME_PRICING.search(row[1])
                         and _AUTOMATED_EVALUATION.search(row[3]) and re.search(r'验收', row[3]))
                    for row in useful)):
                comparable_scenarios = conditioned
                useful = conditioned
        sparse_risks = False
        risk_controls = {}
        if t['columns'][0] == '风险类别':
            grounded = _risk_control_rows(known.values())
            if len(grounded) >= 4:
                risk_controls = grounded
            useful = [r for r in useful if _RISK.search(' '.join(r[1:-1]))
                      and any(_RISK.search(available[k]['quote']) for k in REF.findall(r[-1]) if k in available)]
            by_risk = {}
            for row in useful:
                label = row[0] if row[0] in (*_RISK_CATEGORIES, '商业化落地') else _risk_category(row[0] + ' ' + row[1])
                name = '商业化经营' if label == '商业化落地' else label
                by_risk.setdefault(name, [label, *row[1:]])
            by_risk.update(risk_controls)
            useful = [by_risk[name] for name in _RISK_CATEGORIES if name in by_risk]
            if len(useful) < 4:
                risks = {_risk_category(s) for r in rows for s in _sentences(r['quote']) if _RISK.search(s)}
                sparse_risks = len(risks) > 1
        blanks = sum(cell in missing for row in data for cell in row[:-1])
        sourced_companies = {r[0] for r in source_rows}
        company_blanks = any(r[0] in sourced_companies and any(v in missing for v in r[1:-1]) for r in useful)
        needs_synthesis = (force_synthesis or any(_oversized_row(row) for row in data) or len(useful) < 2
                           or blanks >= 2 or company_blanks or sparse_risks
                           or (scenario_table and len(useful) < len(_SCENARIO_TYPES))
                           or (financing_table and len(useful) < len(data))
                           or (company_table and named and sourced_companies - {r[0] for r in useful}))
        output = [list(row) for row in useful]
        if market_table:
            output = _prefer_single_market_sessions(output, _board_session_rows(rows, scope))
            output.extend(_index_multiple_rows(known.values(), scope))
        if needs_synthesis and not comparable_scenarios and not risk_controls and (not market_table or len(output) < 2):
            prose = '\n'.join(line for line in lines if '|' not in line) if verified_evidence is not None else ''
            synthesis_rows = rows
            if market_table:
                synthesis_rows = [r for r in rows if _DATED_MARKET_FACT.search(r['quote'])
                                  and _MARKET_MONTH.search(r['quote'])]
            elif company_table:
                synthesis_rows = [r for r in rows if _company_business_quote(r['quote'], scope)]
            replacement = _synthesize_contract_table(chapter, t, synthesis_rows, scope, invoke, emit, prose)
            if replacement:
                generated = next(_markdown_tables(replacement.splitlines()))[3]
                # Retain established facts when the model fills only part of a row.
                for new in generated:
                    if vendor_share and not _vendor_share_row(new, known, scope):
                        continue
                    old = next((r for r in output if r[0] == new[0]), None)
                    if old is None:
                        output.append(new)
                    elif any(a in missing and b not in missing for a, b in zip(old[1:-1], new[1:-1])):
                        ids = list(dict.fromkeys(REF.findall(old[-1] + ' ' + new[-1])))
                        if len(ids) <= 4:
                            old[1:-1] = [b if a in missing else a for a, b in zip(old[1:-1], new[1:-1])]
                            old[-1] = _source_refs(ids)
        if company_table:
            grouped = {}
            for row in output + source_rows:
                cited = REF.findall(row[-1])
                ids = list(dict.fromkeys(cited))[:4]
                citations = _source_refs(ids)
                refs = row[-1] if ids == cited and len(row[-1]) <= 120 else citations
                cells = [_table_excerpt(cell, 120) or _MISSING for cell in row[1:-1]]
                for i, cell in enumerate(cells):
                    direct = [known[eid]['quote'] for eid in ids if eid in known and len(_normalized(cell)) > 12
                              and _normalized(cell) in _normalized(known[eid]['quote'])]
                    if (_PAGE_CONTROL.search(cell) or _shared_metric_chapter(cell) is not None
                            or (direct and not any(_company_business_quote(q, scope) for q in direct))
                            or _unsupported_numbers(cell + ' ' + citations, known)):
                        cells[i] = _MISSING
                if row[0] not in grouped:
                    grouped[row[0]] = [row[0], *cells, refs]
                    continue
                existing = grouped[row[0]]
                combined = list(dict.fromkeys([*REF.findall(existing[-1]), *ids]))
                if len(combined) <= 4 and any(a in missing and b not in missing for a, b in zip(existing[1:-1], cells)):
                    existing[1:-1] = [b if a in missing else a for a, b in zip(existing[1:-1], cells)]
                    existing[-1] = _source_refs(combined)
            output = [grouped[name] for name in dict.fromkeys(named or grouped) if name in grouped]
        if market_table:
            by_measure = {}
            for row in output:
                if _market_row_supported(row, known):
                    key = (tuple(sorted(REF.findall(row[-1]))), tuple(re.findall(r'\d+', row[1])),
                           tuple(re.findall(r'\d+(?:\.\d+)?', row[2])))
                    by_measure.setdefault(key, row)
            output = list(by_measure.values())
        if financing_table:
            for row in output:
                if row[1] in missing or _normalized(row[1]) != _normalized(row[2]):
                    continue
                quoted = ' '.join(statement for eid in REF.findall(row[-1])
                                  for statement in _sentences(known[eid]['quote'])
                                  if _normalized(row[0]) in _normalized(statement))
                round_types = set(re.findall(r'种子轮|天使轮|战略轮|(?<![A-Za-z])(?:Pre[- ]?)?[A-F]\d?[+＋]?轮', quoted, re.I))
                months = set(contracts.MONTH.findall(row[1])) & set(contracts.MONTH.findall(quoted))
                if len(round_types) == 1:
                    date_note = next(iter(months)) if len(months) == 1 else '日期未单列'
                    row[1] = f'{next(iter(round_types))}（{date_note}）'
                else:
                    row[1] = _MISSING
            disclosed = _disclosed_financing_rows(known.values(), scope)
            if (scope or {}).get('geography') in ('中国大陆', '中国内地') and len(disclosed) >= 3:
                output = [row for row in output if re.search(r'20\d{2}年\d{1,2}月', row[1])]
            for confirmed in disclosed:
                # Prefer a dated disclosure for the same company and round. Retain distinct rounds.
                name = _normalized(confirmed[0])
                tier = confirmed[1].split('（', 1)[0]
                if '单轮金额未单列' in confirmed[2]:
                    confirmed_ids = set(REF.findall(confirmed[-1]))
                    output = [row for row in output if not (_normalized(row[0]) == name
                              and tier not in row[1] and confirmed_ids.intersection(REF.findall(row[-1])))]
                matches = [i for i, row in enumerate(output) if _normalized(row[0]) == name
                           and (row[1] in missing or tier in row[1]
                                and ('日期未单列' in row[1] or contracts.MONTH.findall(row[1])
                                     == contracts.MONTH.findall(confirmed[1])))]
                if matches:
                    index = matches[0]
                    old = output[index]
                    ids = list(dict.fromkeys(REF.findall(confirmed[-1] + ' ' + old[-1])))[:4]
                    if confirmed[3] == '资金用途未单列' and old[3] not in missing:
                        confirmed[3] = old[3]
                        confirmed[-1] = _source_refs(ids)
                    output[index] = confirmed
                else:
                    output.append(confirmed)
            output = _label_financing_scope(output, scope)
        if market_table and not output:
            output = [['已核资料', '同一交易日或披露期', '未确认可比行情或估值',
                       '公司收入增速、业务表现和技术评级不作为股价或估值证据', '—']]
        if scenario_table:
            by_scenario = {row[0]: row for row in output}
            output = [by_scenario.get(key, [key, '尚缺可核验的前提', '待推演', '待获取可监测指标', '—'])
                      for key in _SCENARIO_TYPES]
        elif t['columns'][0] == '风险类别':
            by_risk = {'商业化经营' if row[0] == '商业化落地' else row[0]: row for row in output}
            output = [by_risk[name] for name in _RISK_CATEGORIES if name in by_risk]
        if output == data and data:
            continue
        if vendor_share:
            published = _explicit_vendor_shares(known, scope)
            has_cloud_infrastructure = any('全球云基础设施服务市场' in row[0] for row in published)
            if has_cloud_infrastructure:
                output = [row for row in output if not _GLOBAL_CLOUD_PROXY.fullmatch(row[0])]
            output.extend(row for row in published if not any(
                old[:3] == row[:3] and old[3][:5] == row[3][:5] for old in output))
            if not output:
                output = [['已核资料', '厂商份额', '未确认', '需统一产品、地域和统计期间', '—']]
        fallback = _markdown_table(t, output) if output else _table_body(t, rows, scope)
        if valid:
            start, end, _ = valid[0]
            lines[start:end] = fallback.splitlines()[2:]
            body = '\n'.join(lines)
        else:
            body += '\n\n' + fallback
    return body


def _extract_markdown_reply(reply):
    parsed = reply if isinstance(reply, dict) else parse_json_output(reply)
    if isinstance(parsed, dict):
        body = parsed.get('markdown')
        return body.strip() if isinstance(body, str) else ''
    if not isinstance(reply, str) or not reply.strip():
        return ''
    text = reply.strip().lstrip('\ufeff')
    fence = re.fullmatch(r'\x60{3}(?:markdown|md|json)?[ \t]*\r?\n([\s\S]*?)\r?\n?\x60{3}', text, re.I)
    if fence:
        text = fence[1].strip()
    match = re.search(r'"markdown"\s*:\s*"([\s\S]*?)"\s*(?:,\s*"\w+"\s*:|}\s*$|$)', text)
    if match:
        return re.sub(r'\\(?:["\\/nrt]|u[0-9a-fA-F]{4})',
                      lambda m: json.loads('"' + m[0] + '"'), match[1]).strip()
    return text if not text.startswith(('{', '[{')) else ''


_SECTION_ANCHOR_FIELDS = {
    2: ('chain_layers', 'key_bottlenecks', 'representative_companies'),
    5: ('development_stage', 'heat_drivers', 'commercialization_signals', 'milestone_events',
        'key_policy_titles', 'verified_market_figures'),
    6: ('development_stage', 'representative_companies', 'competition_findings', 'commercialization_signals',
        'tech_routes', 'policy_milestones', 'verified_market_figures', 'verified_growth_rates', 'milestone_events'),
    7: ('tech_routes', 'route_tradeoffs', 'tech_route_terms', 'key_bottlenecks', 'chain_layers'),
    8: ('financing_findings', 'representative_companies', 'market_sentiment'),
    9: ('market_sentiment', 'representative_companies', 'financing_findings'),
    10: ('opportunity_findings', 'tech_routes', 'route_tradeoffs', 'competition_findings', 'commercialization_signals'),
    11: ('opportunity_findings', 'key_drivers_constraints', 'tech_routes', 'risk_highlights'),
    12: ('representative_companies', 'competition_findings', 'commercialization_signals', 'tech_routes'),
    13: ('risk_highlights', 'regulatory_redlines', 'competition_findings', 'key_bottlenecks', 'policy_milestones'),
}


def _write_section(chapter, spec, h, pack, scope, anchors, invoke, emit, previous='', new_rows=None, earlier_sections=(),
                   defer_tables=False):
    rows = pack['subtopics'][h]
    evidence_first = (chapter == 9 and h in spec['subheadings'][:2]
                      or chapter == 12 and h == spec['subheadings'][0])
    if defer_tables and evidence_first and not rows:
        return BOUNDARY
    tables = _tables(spec, h, rows)
    instruction = ('仅写当前小节正文，以2–4段连贯的专业咨询分析综合不同来源。'
                   'requirements 为全章范围。当前只回答 heading 中的问题，围绕本节证据写具体主体、期间及适用条件。'
                   '解释机制如何作用、可比对象有何差异、结论适用范围及驱动条件。'
                   '每个事实段末及表格来源列自然使用所引 [E-...]。'
                   'already_covered_in_prior_chapters 中已详写内容不得大段复读或原句重述，'
                   '确需引用仅一句话带过并注明“（见第X章）”。'
                   '用本节特有的可核查事实、比较和影响推进分析。'
                   '行业及厂商横向落地率由行业热度章详写，概念板块市值和涨跌幅由二级市场章详写。'
                   '没有证据时自然说明比较边界，不编造事实。不要输出标题或内部审计用语。返回 JSON {markdown:"..."}。')
    section_context = []
    for body in earlier_sections:
        findings = _findings(body, 2)
        section_context.extend(finding[:140] for finding in findings)
    if section_context:
        instruction += 'earlier_section_findings 只用于避免同章复述。遇到相同公司或来源时，补充与本节问题直接有关的事实或比较。'
    if h == '本章小结':
        instruction += '小结限一个短段，写本章证据最终支持的判断和适用边界。不得换词重述每个小节，也不得新增数字、公司排名或行业展望。'
    if contracts.AGENT.search((scope or {}).get('industry_name', '')):
        instruction += _AGENT_CHAPTER_FOCUS.get(chapter, '')
    metrics = {}
    if chapter in (2, 4):
        metrics['prior_key_metrics'] = pack.get('prior_key_metrics', [])
        instruction += '对照 prior_key_metrics，同年份同指标有不同数值时，必须并列说明发布机构、统计口径与差异原因，引用台账引文。'
    elif 5 <= chapter <= 13:
        instruction += '宏观市场规模多机构对账已由第4章完成，本章严禁重复展开市场规模口径对比段落，聚焦本章专属主题，必要时最多一句话带过并注明（见第4章）。'
    instruction += ('仅输出 tables 中指定的专属 Markdown 表格，逐字使用 exact_header，单元格精炼概括。'
                    if tables else '本小节不输出任何 Markdown 表格，严禁复制原始资料中的通用对比表。')
    if chapter == 3:
        instruction += ('政策段按发布主体、发布日、施行日、适用范围组织。优先使用发布机关原文，'
                        '将工作草案、解读与生效文件分开；聚焦对政策适用范围和义务的影响。')
    if chapter == 9:
        instruction += ('区分股价、总市值、估值倍数和产品指标，注明行情及披露日期。'
                        '过期资料只作为历史样本，缺少近期证据时明确说明。'
                        '机构持仓和评级须给出机构、期间和变动，不能从产品热度推断。')
    if chapter == 6 and h == PLAYERS[3]:
        instruction += '用不同厂商公开披露的部署、客户续费或产品机制对比竞争壁垒，区分能力宣称、客户实际采用与可验证的切换成本。'
    if chapter == 12:
        instruction += ('必须围绕 scope 的 named_companies 逐家展开主体尽调，核对产品、商业化、定价和客户，严禁写泛泛行业综述。'
                        '前员工创建的独立公司与集团自营产品分开处理。历史持股数据须注明原始披露时间与统计口径。')
        if h == spec['subheadings'][0]:
            instruction += '按公司交代可核实的成立时间、持股或表决结构及披露日期，区分母公司、子公司和产品品牌，缺少资料写明边界。'
    fields = ('evidence_id', 'source_title', 'source_tier', 'quote', 'entities', 'companies', 'metrics')
    anchor_fields = _SECTION_ANCHOR_FIELDS.get(chapter)
    section_anchors = _chapter_anchors(chapter, anchors)
    if anchor_fields:
        section_anchors = {key: value for key, value in section_anchors.items()
                           if key in ('industry_name', 'sub_segments', 'supported_regions', *anchor_fields)}
    answer = model_reply(invoke, 'industry_targeted_rewrite' if previous else 'industry_section_draft',
                        instruction + ('基于新增证据补写，保留已证内容。' if previous else ''),
                        dict(chapter=chapter, heading=h, chapter_target_chars=spec['target_chars'],
                             requirements=spec['requirements'], scope=scope, anchors=section_anchors,
                             already_covered_in_prior_chapters=pack.get('already_covered_in_prior_chapters', ''),
                             earlier_section_findings=section_context,
                             **metrics,
                             tables=[dict(name=t['name'], exact_header='| ' + ' | '.join(t['columns']) + ' |') for t in tables],
                             previous=previous, evidence=[{k: r[k] for k in fields if k in r} for r in rows]), emit)
    body = _extract_markdown_reply(answer)
    if not body and invoke:
        body = previous or BOUNDARY
    if not body:
        paragraphs = []
        limit = spec['target_chars'][1] // len(spec['subheadings'])
        chars = 0
        for r in rows if new_rows is None else new_rows:
            if chars >= limit:
                break
            if GENERIC_TABLE.search(r['quote']) or r['quote'].lstrip().startswith('|'):
                continue
            paragraphs.append(r['quote'] + ' [' + r['evidence_id'] + ']')
            chars += len(r['quote'])
        body = '\n\n'.join(paragraphs) or BOUNDARY
        if previous:
            for t in tables:
                previous = re.sub(re.escape(t['name']) + r'\n+(?:\|[^\n]*\|(?:\n|$))+', '', previous)
            body = previous + '\n\n' + '\n\n'.join(p for p in paragraphs if p not in previous)
    body = _strip_editorial_noise('\n'.join(line for line in body.splitlines() if not line.startswith('#')))
    if h == PLAYERS[1] and not _has_concentration(rows):
        if SHARE_BOUNDARY not in body:
            body += '\n\n' + SHARE_BOUNDARY
    seen = [*pack.get('prior_table_signatures', ()), *_table_signatures(earlier_sections)]
    body = _strip_duplicate_tables(body, tables, seen)
    if pack.get('cross_chapter_ownership'):
        body = _cross_chapter_prose(body, pack['cross_chapter_ownership'])
    if defer_tables and invoke:
        return body or BOUNDARY
    if chapter == 12 and tables:
        rows = pack.get('company_table_rows', rows)
    known = pack['evidence_map'].keys() | {r['evidence_id'] for r in rows}
    return _ensure_tables(_normalize_refs(body or BOUNDARY, known), tables, rows, scope, chapter, invoke, emit)


def draft_chapter_markdown(chapter, spec, context_pack, *, scope, anchors, invoke, emit=None, defer_tables=False):
    sections = {}
    for h in spec['subheadings']:
        sections[h] = _write_section(chapter, spec, h, context_pack, scope, anchors, invoke, emit,
                                     earlier_sections=sections.values(), defer_tables=defer_tables)
    return dict(markdown=_assemble(chapter, spec, sections), sections=sections)


def _has_dated_acquisition_disclosure(rows):
    return any(r.get('source_tier') in ('company_official', 'primary_policy')
               and re.search(r'完成[^。]{0,24}(?:收购|并购|交割)|签署[^。]{0,24}(?:收购|合并)协议', r['quote'])
               and re.search(r'20\d{2}年\s*\d{1,2}月', r['quote'])
               for r in rows)


def _qualify_financing_sample(body, evidence):
    domestic_series = re.compile(r'(?:中国(?:大陆)?|国内|境内)[^。；\n]{0,50}'
                                 r'(?:融资总额|融资笔数|融资规模|融资事件|融资交易)[^。；\n]{0,16}'
                                 r'\d+(?:\.\d+)?\s*(?:起|笔|亿元|亿美元)')
    domestic_inference = re.compile(r'(?:资金|资本)[^。；\n]{0,28}(?:转向|倾斜|集中于)'
                                    r'|(?:地域分布|地区分布)[^。；\n]{0,48}(?:高地|占据主导|位居前列)'
                                    r'|(?:北京|上海|深圳)[^。；\n]{0,20}(?:占据主导|是核心高地|是核心区域)')
    revised = []
    has_domestic_series = False
    for line in body.splitlines():
        if line.lstrip().startswith(('|', '#', '!')):
            revised.append(line)
            continue
        kept = []
        for sentence in _sentences(line):
            checked = any(domestic_series.search(evidence.get(eid, {}).get('quote', ''))
                          for eid in REF.findall(sentence))
            has_domestic_series |= checked
            if (domestic_inference.search(sentence) and not checked
                    and re.search(r'中国|国内|境内|地域分布|地区分布|北京|上海|深圳|^资金|^资本', sentence)):
                continue
            kept.append(sentence)
        revised.append(' '.join(kept))
    result = re.sub(r'\n{3,}', '\n\n', '\n'.join(revised)).strip()
    if not has_domestic_series:
        note = ('本节的具名披露用于观察投资方向和轮次。已核资料不足以按统一口径统计境内融资总额、'
                '轮次占比及地区排名；全球统计须按各自样本解读。')
        table = next(((start, end, rows) for start, end, cols, rows in _markdown_tables(result.splitlines())
                      if cols[0] == '融资主体' and rows), None)
        if table:
            start, end, rows = table
            lines = result.splitlines()
            excerpts = []
            for eid in dict.fromkeys(REF.findall(body)):
                quote = evidence.get(eid, {}).get('quote', '')
                match = re.search(r'(20\d{2}年全球[^。；\n]{0,28}(?:投融资总额|融资总额)'
                                  r'[^。；\n]{0,14}?\d+(?:\.\d+)?\s*(?:亿美元|亿元))', quote)
                if match:
                    excerpts.append(f'所引机构的全球统计称，{match[1]} {_source_refs([eid])}。')
                    break
            labelled = [row for row in rows if '治理基础设施样本' in row[3] or '软硬件对照样本' in row[3]]
            if labelled:
                refs = _source_refs(dict.fromkeys(eid for row in labelled for eid in REF.findall(row[-1])))
                excerpts.append('表内案例涵盖治理基础设施与软硬件产品。两类项目的交付和资金用途不同，'
                                f'按轮次比较时应分别核对软件研发、硬件与部署支出 {refs}。')
            table_name = INDUSTRY_CHAPTER_SPECS[8]['required_tables'][0]['name']
            result = '\n\n'.join([*excerpts, table_name, '\n'.join(lines[start:end])])
        result = note + ('\n\n' + result if result else '')
    return result


def diagnose_chapter_gaps(chapter, spec, context_pack, draft_result, *, scope, anchors, invoke=None):
    gaps = []
    industry = scope.get('industry_name') or anchors.get('industry_name', '')
    def add(h, issue, terms, *, exact_subject=False):
        query = terms if exact_subject else (industry + ' ' + terms).strip()
        gaps.append(dict(chapter=chapter, heading=h, issue=issue, query=query))
    rows = list(context_pack['evidence_map'].values())
    selected_anchors = []
    if chapter == 3:
        primary_titles = {r.get('source_title', '').strip('《》 ') for r in rows
                          if r.get('source_tier') == 'primary_policy' and contracts.EFFECTIVE_ARTICLE.search(r['quote'])}
        dated_titles = dict.fromkeys((m['later_title'] or m['earlier_title'])[1:-1]
                                    for m in _EFFECTIVE_CLAIM.finditer(draft_result['markdown']))
        for title in [name for name in dated_titles if name not in primary_titles][:2]:
            add(contracts.POLICY[3], f'《{title}》的施行日期缺发布机关原文',
                f'"{title}" 发布机关 原文 起施行', exact_subject=True)
    if chapter == 7 and contracts.AGENT.search(industry):
        available = _agent_architecture_sources(rows)
        for label, (_, query) in _AGENT_ARCHITECTURE_EVIDENCE.items():
            if label not in available:
                add(spec['subheadings'][0], f'{label}缺论文或技术文档', query, exact_subject=True)
    if chapter == 8 and contracts.AGENT.search(industry):
        transactions = context_pack['subtopics'][spec['subheadings'][2]]
        if not _has_dated_acquisition_disclosure(transactions):
            add(spec['subheadings'][2], '缺少注明交易主体、公告或交割时间的并购交易', '软件智能体 收购 公告 交易双方 交割 对价')
    if chapter == 9:
        valuation, institutional = spec['subheadings'][:2]
        cutoff = scope.get('as_of_date') or ''
        try:
            as_of = date.fromisoformat(str(cutoff))
        except ValueError:
            as_of = None
        if as_of:
            start = as_of - timedelta(days=45)
            first_month = (start.year, start.month)
            recent_quotes = [r['quote'] for r in context_pack['subtopics'][valuation]
                             if any(first_month <= (int(y), int(m)) <= (as_of.year, as_of.month)
                                    for y, m in _MARKET_MONTH.findall(r['quote']))]
            if not all(any(metric.search(quote) for quote in recent_quotes)
                       for metric in (_MARKET_TRADE, _MARKET_MULTIPLE)):
                add(valuation, '近期走势和估值缺少同一时点的可比披露',
                    f'{start.isoformat()} 至 {as_of.isoformat()} 概念板块 指数涨跌 交易日 上市公司 PE TTM 市净率')
        institution_rows = context_pack['subtopics'][institutional]
        if not (any(_dated_institutional_move(r['quote']) for r in institution_rows)
                or _institutional_positions(institution_rows, scope)):
            add(institutional, '机构持仓或卖方评级缺少可核对的变动及期间',
                f'{cutoff} 前 最近一期 公告 机构持仓变动 评级上调 下调 覆盖 上市公司')
    if chapter == 12:
        heading = spec['subheadings'][0]
        for firm in (scope.get('named_companies') or [])[:3]:
            if not any(_named_matches(r, scope['named_companies']) == [firm]
                       and r.get('source_tier') == 'company_official' and _COMPANY_IDENTITY.search(r['quote'])
                       for r in context_pack['subtopics'][heading]):
                add(heading, firm + '缺少可核实的主体及股权披露',
                    firm + ' 年报 招股书 公司简介 主要股东 实际控制人 成立时间', exact_subject=True)
    if chapter == 6:
        firms = {}
        for firm in anchors.get('representative_companies', []):
            if is_company_name(firm.get('name')):
                firms.setdefault(firm['name'].casefold(), firm)
        selected_anchors = sorted(firms.values(), key=lambda firm: len({
            r['source_id'] for r in rows if firm['name'] in r['quote']}), reverse=True)[:3]
        for firm in selected_anchors:
            name = firm['name']
            local = '。'.join(clause for r in rows for clause in re.split(r'[。；\n]', r['quote']) if name in clause)
            for h, pattern, terms in [(PLAYERS[0], COMMERCIAL, '客户订单 商业化交付 年报'),
                                      (PLAYERS[1], SHARE_FACT, '市场份额 排名 统计口径')]:
                if not re.search(pattern, local):
                    add(h, name + '缺少' + terms.split()[0] + '披露', name + ' ' + terms)
        if not _has_concentration(rows):
            add(PLAYERS[1], '集中度缺少同口径统计', 'CR3 CR5 市场范围 统计年度 分母')
        for mechanism, pattern in [('供应商议价', r'供应商|上游.{0,8}议价'), ('客户议价', r'客户.{0,8}议价|采购谈判'),
                                   ('同业竞争', r'同业竞争|同质化|价格战'), ('替代品', '替代'), ('新进入者', '进入者|进入壁垒')]:
            if not any(re.search(pattern, r['quote']) for r in rows):
                add(PLAYERS[2], '缺少' + mechanism + '机制依据', mechanism + ' 行业调研')
    draft_sections = _sections(draft_result['markdown'], spec)
    for h in spec['subheadings'][:-1]:
        if draft_sections[h].strip() == BOUNDARY or len({r['source_id'] for r in context_pack['subtopics'][h]}) < 2:
            preference = {3: '政策原文 gov.cn 施行', 4: '市场规模 CAGR 统计口径 艾瑞 IDC 沙利文',
                          5: '标志性事件 商业化落地 融资逻辑', 7: '技术白皮书 同条件评测',
                          8: '融资公告 招股书 交易披露', 9: '行情日期 估值口径 持仓披露',
                          10: '细分赛道 订单 准入门槛', 11: '预测假设 触发条件 观测指标',
                          12: ' '.join(scope.get('named_companies', [])) + ' 年报 原始公告',
                          13: '风险因素 监管文件 经营披露'}.get(chapter, '原始披露')
            add(h, '独立来源覆盖偏薄', h + ' ' + preference)
    payload = dict(chapter=chapter, industry=str(industry)[:200],
                   anchors=_chapter_anchors(chapter, anchors),
                   segments=[str(v)[:60] for v in anchors.get('sub_segments', [])[:10]],
                   representative_companies=selected_anchors,
                   draft={h: _sentence_excerpt(body) for h, body in draft_sections.items()},
                   evidence={}, gaps=[g['issue'] for g in gaps])
    prompt_size = len(json.dumps(payload, ensure_ascii=False))
    for eid, row in context_pack['evidence_map'].items():
        quote = row['quote'][:240]
        prompt_size += len(json.dumps({eid: quote}, ensure_ascii=False))
        if prompt_size > 14500:
            break
        payload['evidence'][eid] = quote
    instruction = ('对照各小节摘要和原文摘录，补充具体未解问题。'
                   '节选省略号不是正文截断，严禁输出截断类缺口。返回 JSON {gaps:[{heading,issue,query}]}。')
    if chapter == 12:
        payload['named_companies'] = scope.get('named_companies', [])
        instruction += '公司主体和股权补证仅限 named_companies，其他企业只用于明确的可比交易。'
    answer = model_json(invoke, 'industry_gap_diagnosis', instruction,
                        payload)
    for g in answer.get('gaps', []) if isinstance(answer.get('gaps'), list) else []:
        if isinstance(g, dict) and g.get('heading') in spec['subheadings'] and all(
                isinstance(g.get(k), str) and g[k].strip() for k in ('issue', 'query')) and not META_GAP.search(g['issue']):
            gaps.append(dict(chapter=chapter, heading=g['heading'], issue=g['issue'], query=g['query'].strip()))
    unique = {g['query']: g for g in gaps}
    return dict(gaps=list(unique.values()), queries=list(unique))


_MASK = '（具体口径待核验）'
_SENTENCE_END = re.compile(r'(?:[。！？；!?;]+|\.(?=\s|$))\s*(?:\[\s*E-[A-Z0-9-]+\s*\]\s*)*')


def _sentences(line):
    start = 0
    for end in _SENTENCE_END.finditer(line):
        yield line[start:end.end()].strip()
        start = end.end()
    if line[start:].strip():
        yield line[start:].strip()


def _strip_editorial_noise(body):
    lines = []
    for line in body.splitlines():
        if _PAGE_CONTROL.search(line):
            if line.lstrip().startswith('|'):
                cells = [cell if not _PAGE_CONTROL.search(cell) else _MISSING for cell in _cells(line)]
                lines.append('| ' + ' | '.join(cells) + ' |')
            continue
        if _AUTHORING_GUIDANCE.search(line):
            line = ' '.join(s for s in _sentences(line) if not _AUTHORING_GUIDANCE.search(s))
        lines.append(line)
    return '\n'.join(lines).strip()


def _sentence_excerpt(body, limit=900):
    text = ' '.join(body.split())
    if len(text) <= limit:
        return text
    suffix = '…（节选）'
    end = max((m.end() for m in _SENTENCE_END.finditer(text, 0, limit - len(suffix))), default=0)
    return text[:end].rstrip() + suffix


def _remove_sentence(line, span):
    start = line.index(span)
    end = start + len(span)
    left, right = 0, len(line)
    for boundary in _SENTENCE_END.finditer(line):
        if boundary.end() <= start:
            left = boundary.end()
        elif boundary.end() >= end:
            right = boundary.end()
            break
    return line[:left] + line[right:]


def _clean_prose(text):
    blocks = []
    for block in re.split(r'\n[ \t]*\n', text):
        lines = []
        for line in block.splitlines():
            if line.lstrip().startswith('|'):
                line = line.replace(_MASK, '公开资料未单列')
                cells = _cells(line)
                if len(cells) > 1:
                    source = re.sub(r'([,，、])(?:\s*[,，、])+', r'\1', cells[-1])
                    source = source.strip(' ,，、\t')
                    if source != cells[-1]:
                        line = '| ' + ' | '.join([*cells[:-1], source]) + ' |'
            else:
                while _MASK in line:
                    line = _remove_sentence(line, _MASK)
                line = _LEADING_PUNCTUATION.sub('', line)
                line = re.sub(r'[,，、：:]+(?=[。！？；])|(?<=，)，+', '', line)
                line = re.sub(r'(?<=\S)[ \t]{2,}(?=\S)', ' ', line)
                line = re.sub(r'([。！？](?:[ \t]*\[E-[A-Z0-9-]+\])+)[ \t]*[；;]+[ \t]*', r'\1 ', line)
                line = re.sub(r'[；;](?=\s*(?:\[E-[A-Z0-9-]+\]\s*)*$)', '。', line)
                if not REF.sub('', line).strip(' ，、：:。；;()（）'):
                    continue
            if line.strip():
                lines.append(line.strip())
        blocks.append('\n'.join(lines) or BOUNDARY)
    return '\n\n'.join(blocks)


def _normalize_refs(text, evidence=()):
    text = UNPREFIXED_REF.sub(lambda m: '[E-' + m[1] + ']' if 'E-' + m[1] in evidence else m[0], text)
    return PSEUDO_REF.sub('', BARE_REF.sub(r'[\1]', SPACED_REF.sub(r'[\1]', text)))


def _clean(text, evidence=()):
    text = re.sub(r'!\[[^\]\r\n]*\]\([^\r\n)]*\)|<img\b[^>\r\n]*>', '', text, flags=re.I)
    text = _normalize_refs(text, evidence)
    cleaned = INTERNAL.sub('', sanitize_internal_leakage(strip_model_formatting(text)))
    return re.sub(r'\[\^?\d+(?:\s*[,，-]\s*\d+)*\](?!\()', '', cleaned)


def _unsupported_numbers(text, evidence):
    refs = REF.findall(text)
    original_quotes = [evidence[k]['quote'] for k in refs if k in evidence]
    # Standalone table values can inherit their units from the column heading.
    for cell in _cells(REF.sub('', text)):
        if re.fullmatch(r'[-+]?\d+(?:,\d{3})*(?:\.\d+)?', cell):
            number = cell.replace(',', '')
            if not any(re.search(r'(?<![\d.])' + re.escape(number) + r'(?![\d.])', quote.replace(',', ''))
                       for quote in original_quotes):
                return True
    def quantities(value):
        value = re.sub(r'^\s*(?:\d+[.)、](?!\d)|[（(]\d+[）)])\s*', '', value)
        # Preserve the measured value in labels such as CR3 and Qwen3 份额 20%。
        value = re.sub(r'第\s*\d+\s*[章节梯队名位层步个类项]|(?:CR[35]|TOP\s*\d+|GPT-\d+(?:\.\d+)?|Qwen\d+(?:\.\d+)?|[23]B|2C|ToB)(?![A-Za-z\d])|(?<![\d.])[1-9]\d?\s*[-–至]\s*[1-9]\d?\s*年',
                       '', value, flags=re.I)
        pattern = (r'(?<![A-Za-z\d.])(?:\d+(?:,\d{3})*(?:\.\d+)?\s*'
                   r'(?:[%％]|万亿元|亿元|万元|亿美元|万美元|美元|元|万台|万家|倍|万人|万套|万件|万吨|吨|台|家|套|件|人|个|单|笔|份(?!额))'
                   r'|20\d{2}(?![\d.]))')
        quantities = {re.sub(r'[\s,]', '', m).replace('％', '%') for m in re.findall(pattern, value)}
        for match in re.finditer(r'份额.{0,8}?(?P<after>[一二三四五六七八九])成(?!长|本|交)|'
                                 r'(?P<before>[一二三四五六七八九])成(?:以上|以下|左右)?(?:的)?(?:市场)?份额', value):
            digit = '一二三四五六七八九'.index(match['after'] or match['before']) + 1
            quantities.add(f'{digit * 10}%')
        for ratio in re.findall(r'(?<![A-Za-z])(?:P/?[EBS]|市盈率|市净率|市销率)(?:\s*[(（](?:TTM|静态|动态)[)）])?'
                                r'\s*(?:为|约为|[:：=])?\s*(\d+(?:\.\d+)?)', value, re.I):
            quantities.add(ratio + '倍')
        return quantities
    claim = quantities(REF.sub('', text))
    if not claim:
        return False
    original = set().union(*(quantities(quote) for quote in original_quotes))
    return bool(claim - original)


def _excerpt(quote, claim, limit):
    if len(quote) <= limit:
        return quote
    tokens = re.findall(r'\d+(?:\.\d+)?[%％]?|[\u4e00-\u9fff]{2,8}', REF.sub('', claim))
    pos = next((quote.find(t) for t in sorted(tokens, key=len, reverse=True) if t in quote), 0)
    start = max(0, min(pos - limit//3, len(quote)-limit))
    return quote[start:start+limit]


def _unsupported_number_spans(line, evidence):
    if not line.strip() or not _unsupported_numbers(line, evidence):
        return []
    # A paragraph-end reference can support several adjacent sentences.
    refs = ''.join('[' + k + ']' for k in REF.findall(line))
    parts = _cells(line) if line.lstrip().startswith('|') else _sentences(line)
    return [part.strip() for part in parts if _unsupported_numbers(part + refs, evidence)]


def _inspect(text, evidence, invoke, scope, emit, warnings):
    responses = []
    def excerpts(fragment, refs):
        ids = [k for k in dict.fromkeys(refs) if k in evidence]
        return {k: _excerpt(evidence[k]['quote'], fragment, min(1600, 9000//max(1,len(ids)))) for k in ids}

    if len(text) <= 5000:
        chunks = [(text, excerpts(text, REF.findall(text)))]
    else:
        chunks = []
        current = []
        current_chars = 0
        current_evidence = {}
        excerpt_separator = '\n[…]\n'
        for line in text.splitlines():
            if not line.strip():
                continue
            line_ids = [k for k in REF.findall(line) if k in evidence]
            line_evidence = {eid: [quote] for eid, quote in excerpts(line, line_ids).items()}
            combined = {eid: parts.copy() for eid, parts in current_evidence.items()}
            for eid, pieces in line_evidence.items():
                existing = combined.setdefault(eid, [])
                existing.extend(piece for piece in pieces if piece not in existing)
            evidence_chars = sum(sum(map(len, pieces)) + (len(pieces) - 1) * len(excerpt_separator)
                                 for pieces in combined.values())
            if current and (current_chars + len(line) + 1 > 5000 or evidence_chars > 9000):
                chunks.append(('\n'.join(current), {eid: excerpt_separator.join(parts)
                                                   for eid, parts in current_evidence.items()}))
                current, current_chars, current_evidence = [], 0, {}
                combined = line_evidence
            if len(line) > 5000:
                for pos in range(0, len(line), 5000):
                    segment = line[pos:pos+5000]
                    own = [k for k in REF.findall(segment) if k in evidence]
                    chunks.append((segment, excerpts(segment, own or line_ids)))
                continue
            current.append(line)
            current_chars += len(line) + (len(current) > 1)
            current_evidence = combined
        if current:
            chunks.append(('\n'.join(current), {eid: excerpt_separator.join(parts)
                                               for eid, parts in current_evidence.items()}))
    for chunk, quoted_evidence in chunks:
        response = model_json(invoke, 'industry_independent_verify',
            '独立核对正文及表格。仅标出无引文支撑的具体数字、百分比、金额、排名或份额，张冠李戴的机构或公司主体，'
            '与原文直接矛盾的断言或越界外推。基于已证事实的合理定性归纳、段落过渡句、适用边界说明不要误报。'
            '返回 JSON {issues:[{line,text,reason}]}，line 是完整原行，text 是行内越界句或表格单元格。无问题时返回空数组。',
            dict(markdown=chunk, scope=scope, evidence=quoted_evidence), emit)
        if invoke and not isinstance(response.get('issues'), list):
            warnings.append('独立核对未返回有效问题清单，已执行确定性核对')
        elif isinstance(response.get('issues'), list):
            responses.extend(response['issues'])
    issues = []
    for issue in responses:
        if isinstance(issue, dict) and isinstance(issue.get('text'), str):
            span = issue['text'].strip()
            if span and '\n' not in span and span in text:
                candidates = [line for line in text.splitlines() if span in line]
                line = issue.get('line')
                if line not in candidates and len(candidates) == 1:
                    line = candidates[0]
                if line in candidates:
                    issues.append((line, span, str(issue.get('reason', '引用边界不符'))))
    model_issues = tuple(issues)
    for line in text.splitlines():
        for part in _unsupported_number_spans(line, evidence):
            if not any(line == original and (span in part or part in span) for original, span, _ in model_issues):
                issues.append((line, part, '数字或单位超出引文'))
    return issues


_DEPENDENT = re.compile(
    r'^(?:其(?!他|余|实)|该(?:路径|指引|方案|模式|标准|机制|现象|趋势|意见|办法)|指引从|这种|这一|'
    r'上述|由此|因此|而|这意味着|这也|与此同时|二是|三是|四是|其次|此外|相比之下|相反|中层|下层)')


def _prose_fallback(line, issues):
    kept = []
    lost_lead = False
    for sentence in _sentences(_LEADING_PUNCTUATION.sub('', line)):
        if (any(span in sentence or sentence in span for span, _ in issues)
                or (lost_lead and _DEPENDENT.match(sentence))):
            lost_lead = True
        else:
            kept.append(sentence)
            lost_lead = False
    return ' '.join(kept)



def _drop_isolated_numeric_claim(line, issues, refs):
    if any(reason != '数字或单位超出引文' for _, reason in issues):
        return None
    kept = _prose_fallback(line, issues)
    if (kept and kept != line and REF.search(kept)
            and all(REF.search(sentence) and not _unsupported_numbers(sentence, refs)
                    for sentence in _sentences(kept))):
        return kept


def _repair_prose(line, issues, refs, repair_invoke, invoke, scope, emit, warnings):
    citations = _source_refs(refs)
    sentences = list(_sentences(line))
    span = issues[0][0]
    single = len(issues) == 1 and len(sentences) == 1
    role = 'industry_local_repair' if single else 'industry_paragraph_repair'
    instruction = ('仅收窄或删除列出的越界事实或数字，保留其余已证事实及所有已证引文。'
                   '重写完整段落并保持流畅连贯，段首不得出现无先行词的其、该路径、这种差异或而，避免括号重复拼接。'
                   '返回 JSON {replacement:"完整正文"}。')
    answer = model_json(repair_invoke, role, instruction, dict(text=span, line=line,
        issues=[dict(text=s, reason=r) for s, r in issues], scope=scope,
        evidence={k: _excerpt(r['quote'], line, 1200) for k, r in refs.items()}), emit)
    replacement = answer.get('replacement')
    if isinstance(replacement, str):
        replacement = _clean(SOURCE_NOISE.sub('', replacement)).strip()
        cited = set(REF.findall(replacement))
        if single and not cited and refs:
            replacement += ' ' + citations
        if (replacement and REF.sub('', replacement).strip() and '\n' not in replacement and '|' not in replacement
                and not _DEPENDENT.match(replacement) and _MASK not in replacement
                and len(replacement) <= max(115, len(line) * 2)
                and set(REF.findall(replacement)) == refs.keys()
                and not any(s in replacement for s, _ in issues)
                and not _unsupported_number_spans(replacement, refs)
                and not _inspect(replacement, refs, invoke, scope, emit, warnings)):
            return replacement
    revised = _prose_fallback(line, issues)
    if revised and refs and not REF.search(revised):
        revised += ' ' + citations
    return revised


_JOINT_ANNOUNCEMENT = re.compile(
    r'(?<![A-Za-z0-9])(?P<issuers>[A-Za-z][A-Za-z0-9]{1,23}\s*[与和、]\s*[A-Za-z][A-Za-z0-9]{1,23})'
    r'\s*联合发布(?P<subject>[\u4e00-\u9fff]{2,24}\s*[A-Za-z][A-Za-z0-9.-]{1,39})(?=[，,。；;\s]|$)')


def _repair_joined_announcement_subjects(body, evidence, seen, ledger, chapter, heading):
    lines = []
    for line in body.splitlines():
        if line.lstrip().startswith(('|', '!', '#')) or '联合发布' not in line:
            lines.append(line)
            continue
        revised = []
        for sentence in _sentences(line):
            repairs = {}
            for eid in REF.findall(sentence):
                row = evidence[eid]
                names = [name for name in row.get('companies', []) if len(name) >= 2]
                headline = row.get('source_title', '')
                statement, _, subject = sentence.partition('联合发布')
                # A fused headline can join the names of entities from separate stories.
                if not any(a != b and (a + b) in headline and (a + b) in statement
                           for a in names for b in names):
                    continue
                for announcement in _JOINT_ANNOUNCEMENT.finditer(row['quote']):
                    if subject.strip().removeprefix('的').lstrip().startswith(announcement['subject']):
                        repairs.setdefault(announcement[0], eid)
            if len(repairs) == 1:
                claim, eid = next(iter(repairs.items()))
                corrected = claim + ' ' + _source_refs([eid]) + '。' if claim not in seen else ''
                seen.add(claim)
                revised.append(corrected)
                ledger.append(dict(chapter=chapter, heading=heading, issue='新闻标题并列主体误归为联合发布方',
                                   original=sentence, replacement=corrected or '合并重复的发布事实'))
            else:
                revised.append(sentence)
        lines.append(' '.join(filter(None, revised)))
    return '\n'.join(lines)


def verify_and_repair_chapter(chapter, spec, markdown, context_pack, *, scope, invoke, emit=None, max_repairs_per_chapter=10):
    evidence = context_pack['evidence_map']
    company_rows = context_pack.get('company_table_rows', [])
    markdown = _normalize_refs(markdown, evidence.keys() | {r['evidence_id'] for r in company_rows})
    cited = REF.findall(markdown)
    supplied = set(cited)
    evidence.update((r['evidence_id'], r) for r in company_rows if r['evidence_id'] in supplied)
    dangling = sorted(set(cited) - evidence.keys())
    warnings = ['悬空引文 ' + k for k in dangling]
    sections = _sections(markdown, spec)
    seen = set(context_pack.get('prior_table_signatures', ()))
    ledger = []
    repair_count = 0
    corrected_announcements = set()
    for h, body in sections.items():
        rows = context_pack['subtopics'][h]
        tables = _tables(spec, h, rows)
        body = _strip_duplicate_tables(body, tables, seen)
        lines = body.splitlines()
        oversized = {
            start + 2 + i for start, _, header, data in _markdown_tables(lines)
            if any(len(header) == len(t['columns']) and _normalized(header[0]) == _normalized(t['columns'][0])
                   and _normalized(header[-1]) == _normalized(t['columns'][-1]) for t in tables)
            for i, row in enumerate(data) if _oversized_row(row)
        }
        if oversized:
            body = '\n'.join(line for i, line in enumerate(lines) if i not in oversized)
        body = _clean(SOURCE_NOISE.sub('', REF.sub(lambda m: m[0] if m[1] in evidence else '', body)), evidence)
        if chapter == 3:
            body = _align_policy_effective_dates(body, evidence)
        if chapter == 8:
            body = _attribute_financing_statistics(body, evidence)
        body = _repair_joined_announcement_subjects(body, evidence, corrected_announcements, ledger, chapter, h)
        if chapter == 12 and h != spec['subheadings'][2]:
            cleaned = []
            for line in body.splitlines():
                if line.startswith(('|', '!', '#')):
                    cleaned.append(line)
                    continue
                sentences = list(_sentences(line))
                keep = []
                for sentence in sentences:
                    sources = [evidence[eid]['quote'] for eid in REF.findall(sentence) if eid in evidence]
                    if (_COMPANY_OUTSIDE_BUSINESS.search(sentence)
                            or (sources and all(_COMPANY_OUTSIDE_BUSINESS.search(quote) for quote in sources))):
                        ledger.append(dict(chapter=chapter, heading=h, issue='独立主体不计入指定公司的经营事实',
                                           original=sentence, replacement='删除越界句'))
                        continue
                    keep.append(sentence)
                cleaned.append(line if len(keep) == len(sentences) else ' '.join(keep))
            body = '\n'.join(cleaned)
        local = {k: evidence[k] for k in REF.findall(body) if k in evidence}
        # A Markdown soft wrap, including after a citation, does not start a new paragraph.
        lines = []
        for line in body.splitlines():
            if (line.strip() and '|' not in line and not line.lstrip().startswith(('#', '!')) and lines and lines[-1].strip()
                    and '|' not in lines[-1]
                    and not lines[-1].lstrip().startswith(('#', '!'))):
                lines[-1] += ' ' + line.strip()
            else:
                lines.append(line)
        body = '\n'.join(lines)
        issues = _inspect(body, local, invoke, scope, emit, warnings)
        positions = {}
        for i, line in enumerate(lines):
            positions.setdefault(line, []).append(i)
        grouped = {}
        for original, span, reason in issues:
            item = (span, reason)
            if item not in grouped.setdefault(original, []):
                grouped[original].append(item)
        for line, items in grouped.items():
            refs = {k: local[k] for k in REF.findall(line) if k in local}
            is_table = '|' in line and len(_cells(line)) > 1
            cells = _cells(line) if is_table else []
            citations = _source_refs(refs)
            targets = {}
            if is_table:
                for span, reason in items:
                    for index, cell in enumerate(cells[:-1]):
                        if (span in cell or ('|' in span and cell in span
                                and _unsupported_numbers(cell + ' ' + citations, refs))):
                            targets.setdefault(index, reason)
                if not targets:
                    warnings.append('整行核对意见未定位到可收窄的单元格，保留行供复核')
            else:
                targets[None] = items[0][1]
            for index, reason in targets.items():
                if index is None and (deterministic := _drop_isolated_numeric_claim(line, items, refs)):
                    for span, issue in items:
                        ledger.append(dict(chapter=chapter, heading=h, issue=issue, original=span,
                                           replacement=deterministic))
                    for position in positions[line]:
                        lines[position] = deterministic
                    continue
                repair_invoke = invoke if repair_count < max_repairs_per_chapter else None
                capped = '（达到本章修复调用上限）' if invoke and not repair_invoke else ''
                if capped:
                    warnings.append('达到本章修复调用上限，已执行确定性收窄')
                if repair_invoke:
                    repair_count += 1
                if index is None:
                    revised = _repair_prose(line, items, refs, repair_invoke, invoke, scope, emit, warnings)
                    for span, issue in items:
                        ledger.append(dict(chapter=chapter, heading=h, issue=issue + capped, original=span,
                                           replacement=revised or '删除越界句'))
                else:
                    span = cells[index]
                    reply = model_json(repair_invoke, 'industry_local_repair',
                        '只收窄指出的一个表格单元格，保留已证事实。返回 JSON {replacement:"单元格正文"}。',
                        dict(text=span, line=line, reason=reason, scope=scope,
                             evidence={k: _excerpt(r['quote'], span, 1200) for k, r in refs.items()}), emit)
                    value = reply.get('replacement')
                    value = _clean(value, refs).strip() if isinstance(value, str) else ''
                    candidate = value + ' ' + citations
                    if (not value or value == span or _MASK in value or '\n' in value or '|' in value
                            or REF.search(value) or _unsupported_number_spans(candidate, refs)
                            or _inspect(candidate, refs, invoke, scope, emit, warnings)):
                        value = '公开资料未单列'
                    cells[index] = value
                    revised = '| ' + ' | '.join(cells) + ' |'
                    ledger.append(dict(chapter=chapter, heading=h, issue=reason + capped, original=span, replacement=value))
                for position in positions[line]:
                    lines[position] = revised
        original_lines = body.splitlines()
        paragraphs = [[]]
        removed_lead = False
        for original, revised in zip(original_lines, lines):
            if not original.strip():
                if paragraphs[-1]:
                    paragraphs.append([])
            else:
                if removed_lead and _DEPENDENT.match(revised):
                    sentences = list(_sentences(revised))
                    while sentences and _DEPENDENT.match(sentences[0]):
                        sentences.pop(0)
                    revised = ' '.join(sentences)
                removed_lead = not revised.strip()
                paragraphs[-1].append(revised)
        body = '\n\n'.join(_clean_prose('\n'.join(line for line in para if line.strip())) for para in paragraphs if para)
        body = re.sub(r'(' + re.escape(BOUNDARY) + r')(?:\s*\1)+', r'\1', body)
        body = re.sub(r'([^。！？\r\n|]{40,}[。！？])(?:[ \t]*\1)+', r'\1', body)
        blocks = re.split(r'\n[ \t]*\n+', body)
        body = '\n\n'.join(block for i, block in enumerate(blocks)
                           if i == 0 or block.strip() != blocks[i-1].strip()
                           or (len(block.strip()) < 40 and block.strip() != BOUNDARY))
        body = _strip_duplicate_tables(body, tables, seen)
        table_rows = rows
        if chapter == 12 and tables:
            table_rows = company_rows or list(evidence.values())
        elif chapter == 8 and tables:
            table_rows = list({row['evidence_id']: row
                               for row in [*rows, *context_pack.get('financing_table_rows', [])]}.values())
        elif chapter == 13 and tables:
            table_rows = list(evidence.values())
        sections[h] = _clean_prose(_ensure_tables(body or BOUNDARY, tables, table_rows, scope, chapter, invoke, emit,
                                                  verified_evidence=evidence, force_synthesis=bool(oversized)))
        if table_rows is not rows:
            ids = set(REF.findall(sections[h]))
            evidence.update((r['evidence_id'], r) for r in table_rows if r['evidence_id'] in ids)
        seen.update(_table_signatures((sections[h],)))
    if chapter == 4:
        _reconcile_enterprise_market(sections, evidence, spec)
    if chapter == 8:
        finance_table = spec['required_tables'][0]
        cases = _financing_table_cases(sections[finance_table['heading']])
        if cases:
            excluded_segments = (scope or {}).get('excluded_segments') or ()
            for heading, body in sections.items():
                distinct = _keep_section_financing_facts(body, (), cases)
                lines = []
                domestic = (scope or {}).get('geography') in ('中国大陆', '中国内地')
                named_deals = {name.casefold() for name, _ in cases}
                for line in distinct.splitlines():
                    if line.lstrip().startswith(('|', '#', '!', '图示来源')):
                        lines.append(line)
                        continue
                    retained = []
                    for sentence in _sentences(line):
                        if (any(segment in sentence for segment in excluded_segments)
                                and re.search(r'融资|上市|IPO|募资|并购', sentence, re.I)):
                            continue
                        private_deal = re.search(r'([A-Za-z][\w.-]+(?: [A-Za-z][\w.-]+)?)以'
                                                 r'[^。]{0,34}?轮[^。]{0,38}?估值[^。]{0,12}?融资', sentence)
                        if domestic and private_deal and private_deal[1].casefold() not in named_deals:
                            continue
                        retained.append(sentence)
                    if retained:
                        lines.append(' '.join(retained))
                    elif not line.strip():
                        lines.append(line)
                sections[heading] = re.sub(r'；(?=\n|$)', '。', '\n'.join(lines)).strip() or BOUNDARY
        _align_industry_ipo(sections, evidence, spec, scope, context_pack.get('ipo_rows', ()),
                            original=_sections(markdown, spec)[spec['subheadings'][1]])
    if chapter in (8, 10):
        _align_capital_mix(sections, evidence, chapter)
        if chapter == 10:
            ledger = [gap for gap in ledger if not _CAPITAL_MIX.search(gap.get('issue', ''))]
    if chapter == 6:
        heading = PLAYERS[3]
        portability = _portability_findings(evidence.values())
        if portability and not any(_PORTABILITY.search(line) and REF.search(line) for line in sections[heading].splitlines()):
            sections[heading] = '\n\n'.join([*([] if sections[heading] == BOUNDARY else [sections[heading]]), *portability])
        share_table = next((data for _, _, columns, data in _markdown_tables(sections[PLAYERS[1]].splitlines())
                            if columns[0] == '市场范围'), [])
        has_cloud_infrastructure = any(row[0] == '全球云基础设施服务市场' for row in share_table)
        no_comparable_concentration = not _has_concentration(list(evidence.values()))
        for title in spec['subheadings']:
            lines = []
            for line in sections[title].splitlines():
                if line.lstrip().startswith('|'):
                    lines.append(line)
                    continue
                lines.append(' '.join(sentence for sentence in _sentences(line)
                    if not (no_comparable_concentration and re.search(
                         r'智能体市场集中度呈现|行业集中度CR3/CR5的具体数值需结合二级市场|'
                         r'CR[35](?:\s*/\s*CR[35])?(?:\s*指标)?\s*(?:极高|高度集中|较高)|'
                         r'智能体市场[^。]{0,14}[“「]一超多强[”」]|'
                         r'五大(?:巨头|厂商)[^。]{0,8}占据半壁江山|'
                         r'(?:中国|国内|全行业)?(?:AI\s*)?智能体市场(?:整体)?(?:已|正)?(?:呈现|形成)'
                         r'(?:了)?(?:高度集中(?:的)?|明显(?:的)?)?寡头(?:竞争|格局)', sentence, re.I))
                    and not (has_cloud_infrastructure and re.search(
                         r'全球云(?:计算|服务)市场.{0,25}(?:前三|CR3).{0,35}[%％]', sentence))))
            sections[title] = '\n'.join(lines).strip() or SHARE_BOUNDARY
        if no_comparable_concentration and SHARE_BOUNDARY not in sections[PLAYERS[1]]:
            sections[PLAYERS[1]] += '\n\n' + SHARE_BOUNDARY
        _scope_financial_agent_share(sections, evidence)
    if chapter == 9:
        cutoff = (scope or {}).get('as_of_date') or '9999-12-31'
        for heading, body in sections.items():
            lines = []
            for line in body.splitlines():
                if line.lstrip().startswith('|'):
                    lines.append(line)
                    continue
                sentences = []
                for sentence in _sentences(line):
                    sentence = _separate_market_signals(sentence, evidence)
                    if not sentence:
                        continue
                    cores = REF.sub('', sentence)
                    if (_DATED_MARKET_FACT.search(cores) and re.search(r'\d+(?:\.\d+)?\s*(?:[%％]|倍|亿元|元)', cores)
                            and not _market_row_supported(('', cores, cores, '', sentence), evidence)):
                        continue
                    if re.search(r'(?:当前|目前)机构配置热度(?:虽高|仍高|较高)|上游算力及.{0,20}指数呈现.{0,10}低估值'
                                 r'|^该估值水平.{0,100}未注明是否为TTM', cores):
                        continue
                    if re.search(r'ETF.{0,110}净流入', cores, re.I):
                        head, split, _ = cores.partition('，显示资金')
                        if split:
                            head = re.sub(r'^机构配置热度方面[，,]', '', head).strip()
                            sentence = (head + ' ' + _source_refs(REF.findall(sentence))
                                        + '。该数据反映该ETF的资金流向。')
                    relative = re.match(
                        r'^(?:次日|翌日|下一交易日)(?:[（(]\s*(\d{1,2})月(\d{1,2})日\s*[）)])?'
                        r'\s*(?:单日)?(?:板块)?(?:继续)?(涨幅|跌幅|上涨|下跌)\s*(?:为|达)?'
                        r'\s*(\d+(?:\.\d+)?)\s*[%％]', sentence)
                    if relative and '板块' in line:
                        direction = {'上涨': '涨幅', '下跌': '跌幅'}.get(relative[3], relative[3])
                        stated_month_day = (f'{int(relative[1]):02d}-{int(relative[2]):02d}' if relative[1] else '')
                        dated = {match['day'] for eid in REF.findall(sentence) if eid in evidence
                                 for match in _BOARD_SESSION.finditer(evidence[eid]['quote'])
                                 if match['day'] <= cutoff and match['metric'] == direction
                                 and match['day'].endswith(stated_month_day)
                                 and (direction == '跌幅' or not match['value'].startswith(('-', '−')))
                                 and match['value'].strip(' +−-%％') == relative[4]}
                        if len(dated) == 1:
                            sentence = (f'{next(iter(dated))} {relative[3]}{relative[4]}%'
                                        + sentence[relative.end():])
                    sentences.append(sentence)
                lines.append(' '.join(sentences))
            sections[heading] = '\n'.join(lines).strip() or BOUNDARY
        valuation, heading, outlook = spec['subheadings'][:3]
        table = spec['required_tables'][0]
        observations = next((rows for _, _, columns, rows in _markdown_tables(sections[valuation].splitlines())
                             if columns[0] == table['columns'][0]), [])
        trades = [row for row in observations if _MARKET_TRADE.search(' '.join(row[:3]))]
        multiples = [row for row in observations if _MARKET_MULTIPLE.search(row[1])]
        if trades and multiples:
            trade_refs = _source_refs(eid for row in trades for eid in REF.findall(row[-1]))
            multiple_refs = _source_refs(eid for row in multiples for eid in REF.findall(row[-1]))
            sections[outlook] = (
                f'已披露的交易日涨幅可观察短期交易情绪 {trade_refs}。持续性要用同一板块的逐日涨跌、成交额和涨跌家数核验。'
                '若后续交易日的成交和上涨家数未同步延续，应暂缓判断情绪形成趋势。\n\n'
                f'关联指数估值可作为观察点 {multiple_refs}。核验是否发生估值重定价时，应在同一指数、'
                '同一倍数定义下对比多个日期，并把成分股权重及盈利预期的变动与行情分开记录。'
                '只有行情、盈利预期与持仓变化都能对到同一标的和观察期，才进一步检验基本面与市场预期是否背离。')
        cited_moves = [sentence for line in sections[heading].splitlines() for sentence in _sentences(line)
                       if _dated_institutional_move(sentence)
                       and any(_dated_institutional_move(evidence.get(eid, {}).get('quote', ''))
                               for eid in REF.findall(sentence))]
        paired_positions = _institutional_positions(evidence.values(), scope)
        if paired_positions:
            paired_positions.append('以上为同一标的的个别基金季末持股对照，采用前十名无限售条件股东口径，'
                                    '不含通过转融通出借股份。持股数量变化与ETF申赎、指数调整等因素可能相关，'
                                    '不能据此判断整个智能体板块的机构配置方向。')
            if not any(re.search(r'评级.{0,16}(?:上调|下调|新覆盖)|(?:上调|下调|新覆盖).{0,16}评级', line)
                       for line in cited_moves):
                paired_positions.append('已核资料尚未确认可比较的卖方评级变化。')
                ledger.append(dict(chapter=chapter, heading=heading, issue='尚缺可比较的卖方评级变动'))
                summary = spec['subheadings'][-1]
                sections[summary] = '\n\n'.join(
                    ' '.join(sentence for sentence in _sentences(block)
                             if not re.search(r'卖方(?:评级|覆盖)(?:重点|变化|主要)|机构配置热度正从', sentence))
                    for block in sections[summary].split('\n\n')).strip() or BOUNDARY
            summary = spec['subheadings'][-1]
            if not _DATED_MARKET_FACT.search(sections[summary]) and not _dated_institutional_move(sections[summary]):
                sections[summary] = ('概念板块的单日涨幅、关联指数的估值和个别标的基金持股分别对应不同样本与观察期。'
                                     '判断估值重定价仍需补齐同一标的、同一交易期的估值与走势序列，'
                                     '并核对基金持股变化的具体原因。')
        sections[heading] = ('\n\n'.join([*paired_positions, *cited_moves]) or
                             '已核资料未确认可比较的机构持仓变化或卖方评级调整，现阶段无法判断配置增减方向。')
    if chapter == 12:
        heading = spec['subheadings'][0]
        body = sections[heading]
        paragraphs = []
        named = (scope or {}).get('named_companies') or []
        for line in body.splitlines():
            sentences = list(_sentences(line))
            keep = []
            for sentence in sentences:
                claims = [pattern for pattern in (_COMPANY_GOVERNANCE, _COMPANY_STRUCTURE) if pattern.search(sentence)]
                names = [firm for firm in named if firm in sentence]
                cited_rows = [evidence[eid] for eid in REF.findall(sentence) if eid in evidence]
                if names and cited_rows and not all(any(firm in _named_matches(row, named) for row in cited_rows)
                                                    for firm in names):
                    continue
                official_rows = [row for row in cited_rows if row.get('source_tier') == 'company_official']
                founding = {firm: _founding_periods(sentence, firm) for firm in names}
                if any(not all(any(period.startswith(claim) for row in official_rows
                                   if _named_matches(row, named) == [firm]
                                   for period in _founding_periods(row['quote'], firm)) for claim in claims)
                       for firm, claims in founding.items()):
                    continue
                if not claims or all(any(pattern.search(row['quote']) and (not names or firm in _named_matches(row, named))
                                         for row in official_rows) for pattern in claims for firm in (names or [''])):
                    keep.append(sentence)
            if keep and sentences and keep[0] != sentences[0]:
                while keep and re.match(r'^(?:其|该公司|该集团|上述)', keep[0]) and not any(
                        firm in keep[0] for firm in named):
                    keep.pop(0)
            paragraphs.append(line if len(keep) == len(sentences) else ' '.join(keep))
        body = _strip_editorial_noise('\n'.join(paragraphs))
        verified_notes = _verified_founding_notes(body, context_pack['subtopics'][heading], named)
        sections[heading] = '\n\n'.join(filter(None, [*verified_notes, body])) or BOUNDARY
    if chapter in (5, 10, 11, 12) or 5 in context_pack.get('cross_chapter_ownership', {}).get('chapters', ()):
        _align_office_visits(sections, chapter, evidence)
    if chapter == 5:
        _align_landing_survey(sections, evidence, spec)
        _check_heat_table_dates(sections, spec, evidence)
    if chapter == 10:
        _qualify_vertical_investment_row(sections, evidence, spec['required_tables'][0])
    if chapter == 12:
        _fill_public_company_product_disclosures(sections, evidence, spec, (scope or {}).get('named_companies') or [],
                                                 company_rows)
        _align_alibaba_cloud_reporting(sections, evidence, spec, scope, company_rows)
        _align_platform_company_comparables(sections, evidence, spec, company_rows)
    if chapter == 7:
        _align_agent_architecture_comparison(sections, evidence, spec, scope)
    if chapter in (2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13):
        _scope_cost_survey(sections, chapter, evidence)
    if chapter == 13 and contracts.AGENT.search((scope or {}).get('industry_name', '')):
        _consolidate_risk_survey(sections, evidence)
    if context_pack.get('cross_chapter_ownership'):
        used_prose = set()
        for heading, body in sections.items():
            distinct = _cross_chapter_prose(_remove_stage_preamble(body), context_pack['cross_chapter_ownership'], used_prose)
            if distinct != body and not distinct:
                ledger.append(dict(chapter=chapter, heading=heading, issue='该节需要补充专属证据与分析'))
            sections[heading] = distinct or BOUNDARY
    if chapter == 8 and contracts.AGENT.search((scope or {}).get('industry_name', '')):
        financing_heading = spec['required_tables'][0]['heading']
        sections[financing_heading] = _qualify_financing_sample(sections[financing_heading], evidence)
        heading = spec['subheadings'][2]
        acquisition_sources = (evidence[eid] for eid in REF.findall(sections[heading]) if eid in evidence)
        if not _has_dated_acquisition_disclosure(acquisition_sources):
            sections[heading] = (
                '已核资料尚未确认符合本报告范围、且有原始公告支持的具名并购。'
                '本章列明的股权融资及公开发行可分别核对出资与募资，不能据此推断企业控制权变更或并购退出活跃度。'
                '对潜在交易，需取得载明买方、标的、时间及状态的公告；签署协议与完成交割应独立记录。')
            ledger.append(dict(chapter=chapter, heading=heading, issue='缺少可核对的境内软件智能体并购原始公告'))
        funding = sections[financing_heading]
        cases = _financing_table_cases(funding)
        if cases:
            refs = _source_refs(dict.fromkeys(eid for _, ids in cases for eid in ids))
            sections[spec['subheadings'][-1]] = (
                '这组具名融资案例适合比较投资方、轮次和资金用途。用累计融资金额比较单轮出资前，'
                '需要先确认各轮金额能否拆分；软硬件混合项目也要先确认资金分配，才能与纯软件项目比较 '
                + refs + '。')
    if contracts.AGENT.search((scope or {}).get('industry_name', '')):
        _align_formal_policy_notices(sections, context_pack.get('formal_policy_notices', ()), evidence)
        for heading, body in sections.items():
            if chapter in (10, 11):
                body = _qualify_agent_commercial_outlook(body, evidence, chapter)
            sections[heading] = _check_chapter_claim_ownership(
                body, evidence, scope, chapter=chapter, heading=heading) or BOUNDARY
    final = _strip_editorial_noise(_clean(_assemble(chapter, spec, sections), evidence))
    final = re.sub(r'\[\s*E-[^\]\r\n]+\]', lambda m: m[0] if (REF.fullmatch(m[0]) and REF.fullmatch(m[0])[1] in evidence) else '', final)
    final_refs = REF.findall(final)
    return dict(markdown=final, warnings=list(dict.fromkeys(warnings)), gap_ledger=ledger,
                citation_closure_rate=sum(k in evidence for k in final_refs) / len(final_refs) if final_refs else 1.0,
                draft_citation_closure_rate=sum(k in evidence for k in cited) / len(cited) if cited else 1.0,
                dangling_citations=dangling)


def _chain_stage_detail(clause, layer):
    detail = re.sub(r'^(?:产业链\s*)?' + layer + r'\s*[：:—\-、]*\s*', '', clause)
    detail = re.sub(r'^主要分为[两三四五\d]+个应用场景[，,]一是', '', detail)
    detail = re.sub(r'\s*工作内容\s*[:：]\s*', '，', detail).lstrip('，')
    detail = SOURCE_NOISE.sub('', detail).strip()
    if len(detail) <= 90:
        return detail
    # End at a clause boundary, with preference for the last complete clause that fits.
    ends = [m.start() for m in re.finditer(r'[，,；;。]', detail) if 40 <= m.start() <= 90]
    return detail[:ends[-1]] if ends else ''


_CHAIN_LAYER_HINTS = {
    '上游': re.compile(r'算力|芯片|GPU|服务器|云计算|云服务|基础设施|云底座'),
    '中游': re.compile(r'开发平台|智能体平台|基础模型|大模型底座|编排|框架|Agent\s*OS|生态平台|低代码|工作流|模型层', re.I),
    '下游': re.compile(r'办公|金融|工业|客服|医疗|营销|企业级应用|垂直场景|数字员工|行业应用|'
                      r'政务|电商|零售|SaaS|钉钉|飞书|企业服务|财税|代码|编程|应用层|政企|行业解决方案|垂直领域', re.I),
}


_CHAIN_PRODUCT_BRANDS = frozenset(('扣子', 'coze', '钉钉', '飞书', 'chatgpt'))
_CHAIN_BRAND_GROUPS = {
    '阿里': '阿里巴巴', '阿里云': '阿里巴巴', '阿里巴巴集团': '阿里巴巴',
    '百度智能云': '百度', '百度集团': '百度',
    '腾讯云': '腾讯', '腾讯控股': '腾讯',
}


def _chain_identity(name):
    return _CHAIN_BRAND_GROUPS.get(name, name.casefold())


def _chain_samples(layer, clauses, anchors, rows, excluded=()):
    identified_products = _CHAIN_PRODUCT_BRANDS | {
        name.casefold() for row in rows for name in product_names(row['quote'])}
    names = [firm['name'] for firm in anchors.get('representative_companies', [])
             if firm.get('layer') == layer and is_company_name(firm.get('name'))]
    excluded = {_chain_identity(name) for name in excluded} | identified_products
    other_layers = {firm['name'] for firm in anchors.get('representative_companies', [])
                    if firm.get('layer') in _CHAIN_LAYER_HINTS and firm['layer'] != layer}
    if layer == '上游':
        excluded.add('dify')
        excluded.update(_chain_identity(f['name']) for f in anchors.get('representative_companies', [])
                        if f.get('layer') == '中游')
    samples = {}
    upstream_offer = re.compile(r'提供|开发|生产|发布|推出|供应|运营|部署')

    def add(name, row):
        key = _chain_identity(name)
        if key in excluded or name.casefold() in identified_products:
            return
        existing = samples.get(key)
        if existing is None or len(name) > len(existing[0]):
            samples[key] = (name, row['evidence_id'])

    for clause in clauses:
        for row in rows:
            if clause not in row['quote']:
                continue
            candidates = [*names, *row.get('companies', [])]
            for name in candidates:
                if is_company_name(name) and name in clause:
                    add(name, row)
    if len(samples) < 2:
        for name in names:
            for row in rows:
                if any(name in clause and _CHAIN_LAYER_HINTS[layer].search(clause)
                       and (layer != '上游' or upstream_offer.search(clause))
                       for clause in re.split(r'[。；;\n]', row['quote'])):
                    add(name, row)
                    break
    if len(samples) < 2 and layer in _CHAIN_LAYER_HINTS:
        hint = _CHAIN_LAYER_HINTS[layer]
        for row in sorted(rows, key=lambda r: r.get('source_tier') != 'company_official'):
            for sentence in re.split(r'[。；;，,\n]', row['quote']):
                if not hint.search(sentence) or any(l in sentence for l in _CHAIN_LAYER_HINTS if l != layer):
                    continue
                if layer == '上游' and not upstream_offer.search(sentence):
                    continue
                candidates = row.get('companies', [])
                for name in candidates:
                    if is_company_name(name) and name not in other_layers and name in sentence:
                        add(name, row)
                        if len(samples) >= 2:
                            break
                if len(samples) >= 2:
                    break
            if len(samples) >= 2:
                break
    chosen = list(samples.values())[:5]
    return [name for name, _ in chosen], [eid for _, eid in chosen]


def _chain_diagram_data(rows, anchors, corpus_rows, scope=None):
    layers = ('上游', '中游', '下游')
    missing_layers = [layer for layer in layers if not anchors['chain_layers'].get(layer)]
    layer_rows = dict.fromkeys(layers, rows)
    fallback_rows = [r for r in corpus_rows
                     if not r.get('is_shell_noise') and r.get('source_tier') != 'toc_shell_low_value']
    if missing_layers:
        fallback = extract_chapter2_anchors(fallback_rows, '')
        for layer in missing_layers:
            if fallback['chain_layers'].get(layer):
                anchors['chain_layers'][layer] = fallback['chain_layers'][layer]
                layer_rows[layer] = fallback_rows
        anchors = contracts.merge_anchors(anchors, {'representative_companies': [
            firm for firm in fallback['representative_companies'] if firm['layer'] in missing_layers]})
    stages, ids = [], []
    assigned = {}
    for layer in ('中游', '上游', '下游'):
        clauses = anchors['chain_layers'].get(layer, [])
        excluded = [n for names, _ in assigned.values() for n in names]
        assigned[layer] = _chain_samples(layer, clauses, anchors, layer_rows[layer],
                                         excluded=excluded)
        if len(assigned[layer][0]) < 2:
            more = _chain_samples(layer, clauses, anchors, fallback_rows, excluded=excluded)
            if len(more[0]) > len(assigned[layer][0]):
                assigned[layer] = more
    local = {}
    if (scope or {}).get('geography') in ('中国大陆', '中国内地'):
        for row in fallback_rows:
            host = urlsplit(row.get('source_url', '')).hostname or ''
            if (row.get('source_tier') != 'primary_policy' or not host.endswith('.gov.cn')
                    or not re.search(r'开发|研发|发布|推出|上线', row['quote'])
                    or not re.search(r'(?:面向|服务|赋能|针对)[^。；\n]{0,24}(?:商户|门店|消费者|小老板|用户)', row['quote'])):
                continue
            for name in row.get('companies', []):
                if is_company_name(name) and name in row['quote']:
                    local.setdefault(name, row['evidence_id'])
        if local:
            local_names = [name for name in local if _chain_identity(name) not in {
                _chain_identity(other) for current in ('上游', '中游') for other in assigned[current][0]}][:3]
            if local_names:
                assigned['下游'] = local_names, [local[name] for name in local_names]
    for layer in layers:
        clauses = anchors['chain_layers'].get(layer, [])
        candidates = [(clause, _chain_stage_detail(clause, layer)) for clause in clauses]
        candidates = [(clause, detail) for clause, detail in candidates if detail and any(
            clause in row['quote'] for row in layer_rows[layer])]
        if candidates:
            clause, detail = max(candidates, key=lambda item: (
                not re.search(r'核心痛点|竞争壁垒|面临.{0,12}(?:约束|风险)|未来行业发展', item[1]),
                bool(_CHAIN_LAYER_HINTS[layer].search(item[1])), 40 <= len(item[1]) <= 90, len(item[1])))
            samples, sample_ids = assigned[layer]
            stage_id = next(r['evidence_id'] for r in layer_rows[layer] if clause in r['quote'])
            if layer == '下游' and samples and samples[0] in local:
                source = next(row for row in fallback_rows if row['evidence_id'] == local[samples[0]])
                usage = next((sentence.strip(' 。') for sentence in _sentences(source['quote'])
                              if samples[0] in sentence and _CHAIN_LAYER_HINTS['下游'].search(sentence)
                              and len(sentence) <= 90), '')
                if usage:
                    detail, stage_id = usage, source['evidence_id']
            stages.append(dict(label=layer, detail=detail, samples=samples, sample_evidence_ids=sample_ids,
                               stage_evidence_id=stage_id))
            ids.extend([stage_id, *sample_ids])
    return stages, ids, anchors



_CHAIN_MARGIN_CLAIM = re.compile(
    r'毛利率[^。；|\n]{0,18}(?:高于|较高|偏高|偏低|承压|收敛)|(?:中高|较高|头部大厂)毛利|垂直服务商[^。；|\n]{0,12}承压'
    r'|维持[^。；|\n]{0,12}较高毛利|毛利率[^。；|\n]{0,16}\d+(?:\.\d+)?\s*[%％]')


def _align_chain_table(sections, evidence, stages, spec):
    table = spec['required_tables'][0]
    heading = table['heading']
    lines = sections[heading].splitlines()
    by_layer = {stage['label']: stage for stage in stages if stage['samples']}

    def disclosed_margin(text):
        return any(re.search(r'毛利率[^。；\n]{0,18}\d+(?:\.\d+)?\s*[%％]', evidence.get(eid, {}).get('quote', ''))
                   for eid in REF.findall(text))

    def complete(rows):
        represented = set()
        for cells in rows:
            if stage := next((by_layer[layer] for layer in by_layer if cells[0].startswith(layer)), None):
                represented.add(stage['label'])
                cells[2] = '、'.join(stage['samples'])
                old = REF.findall(cells[-1])
                cells[-1] = '样本及环节依据 ' + _source_refs([*old, *stage['sample_evidence_ids']])
            if _CHAIN_MARGIN_CLAIM.search(cells[3]) and not disclosed_margin(cells[-1]):
                cells[3] = '同口径毛利率待核。按该环节收入、交付及持续运维成本分别核算。'
        for layer, stage in by_layer.items():
            if layer not in represented:
                refs = _source_refs([stage['stage_evidence_id'], *stage['sample_evidence_ids']])
                rows.append([layer, stage['detail'], '、'.join(stage['samples']), '同口径毛利率待核。',
                             '样本及环节依据 ' + refs])
        return rows

    for start, end, columns, rows in _markdown_tables(lines):
        if list(map(_normalized, columns)) == list(map(_normalized, table['columns'])):
            lines[start:end] = _markdown_table(table, complete(rows)).splitlines()[2:]
            break
    else:
        if by_layer:
            lines.extend(['', *_markdown_table(table, complete([])).splitlines()])
    sections[heading] = '\n'.join(
        line if line.lstrip().startswith(('|', '#', '!', '图示来源')) else ' '.join(
            sentence for sentence in _sentences(line)
            if not _CHAIN_MARGIN_CLAIM.search(sentence) or disclosed_margin(sentence))
        for line in lines)

def _source_refs(ids):
    return ' '.join(f'[{eid}]' for eid in dict.fromkeys(ids))


def _compact_timeline_policy_label(event):
    titled = re.findall(r'《[^》]+》', event)
    consultation = next((title for title in reversed(titled) if '征求意见稿' in title), '')
    if consultation and re.search(r'征求意见|发布', re.sub(r'《[^》]+》', '', event)) and len(event) > 66:
        issuer = 'TC260' if re.search(r'TC260|全国(?:网络安全|网安)标', event) else ''
        return f'{issuer}就{consultation}公开征求意见'
    if len(titled) == 1 and len(event) > 66:
        return contracts._compact_policy_event(event, titled)
    return event


def _timeline_events(events, policy, prior_policy=(), official_ids=()):
    cleaned = []
    for e in events:
        event = strip_model_formatting(e['event']).strip()
        if not policy:
            event = contracts.clean_milestone_event(event, e['date'])
        if event and not re.search(r'^\s*\||\|\s*:?-{3,}:?\s*\|', event):
            cleaned.append(dict(e, event=event))

    accepted = {}
    for index in sorted(range(len(cleaned)), key=lambda i: (
            cleaned[i]['evidence_id'] not in official_ids, -len(cleaned[i]['event']))):
        item = cleaned[index]
        event = item['event']
        titles = {_normalized(title) for title in re.findall(r'《[^》]+》', event)} - {''}
        chars = _normalized(event)
        grams = set(zip(chars, chars[1:]))
        same_month = accepted.setdefault(item['date'], [])
        if any(event == other or titles & other_titles or
               (grams and other_grams and len(grams & other_grams) / len(grams | other_grams) >= 0.6)
               for _, other, other_titles, other_grams in same_month):
            continue
        same_month.append((index, event, titles, grams))

    kept = sorted(index for month in accepted.values() for index, *_ in month)
    selected = sorted((cleaned[i] for i in kept), key=lambda e: tuple(map(int, re.findall(r'\d+', e['date']))))
    if policy:
        selected.sort(key=lambda item: item['evidence_id'] not in official_ids)
        selected = sorted(selected[:10], key=lambda item: item['date'])
        return [dict(item, event=_compact_timeline_policy_label(item['event'])) for item in selected]
    if prior_policy:
        prior_titles = {(item['date'], _normalized(title)) for item in prior_policy
                        for title in re.findall(r'《[^》]+》', item['event'])}
        market = [item for item in selected if not any((item['date'], _normalized(title)) in prior_titles
                  for title in re.findall(r'《[^》]+》', item['event']))]
        if len(market) >= 3:
            selected = market
    return selected[:10]


def _market_timeline_events(anchors, evidence, prior_policy, scope):
    events = anchors['milestone_events']
    selected = _timeline_events(events, False, prior_policy)
    if not contracts.AGENT.search((scope or {}).get('industry_name', '')):
        return selected
    if len(selected) < 3:
        selected = _add_official_market_milestones(events, evidence, prior_policy, scope)
    for item in selected:
        label = item['event']
        report = re.search(r'《[^》]+》', label)
        if report and re.search(r'落地(?:成功)?率.{0,15}\d+\s*%', label):
            item['event'] = report[0] + '披露落地率样本，分母与范围需核验'
        elif _OFFICE_VISITS.search(label):
            item['event'] = '桌面端办公智能体头部产品月访问量统计'
        elif re.search(r'融资', label):
            item['event'] = re.sub(r'(?:数千万元|数亿元|近亿元|[\d.]+\s*(?:万元|亿元))(?:人民币)?'
                                   r'(?:的)?(?:Pre[- ]?)?[A-G]\d?[+＋]*轮(?=融资)', '', label, flags=re.I)
            item['event'] = re.sub(r'^报道[，,]\s*', '', item['event'])
    return selected


def _check_heat_table_dates(sections, spec, evidence):
    heading = spec['subheadings'][0]
    lines = sections[heading].splitlines()
    for start, end, header, rows in _markdown_tables(lines):
        if header[0] != '时间节点':
            continue
        retained = []
        for row in rows:
            if re.fullmatch(r'20\d{2}年\d{1,2}月(?:\d{1,2}日)?(?:[（(][^（）()]{1,12}[）)])?', row[0]):
                retained.append(row)
                continue
            for eid in REF.findall(row[-1]):
                source = evidence.get(eid, {})
                date = re.search(r'/(20\d{2})(\d{2})/|/(20\d{2})/(\d{2})/', source.get('source_url', ''))
                if not date or not re.search(r'新闻发布会|机构集中研报', source.get('source_title', '')):
                    continue
                year, month = date.groups()[:2] if date[1] else date.groups()[2:]
                row[0] = f'{year}年{int(month)}月（披露）'
                retained.append(row)
                break
        if retained:
            lines[start:end] = _markdown_table({'name': '', 'columns': header}, retained).splitlines()[2:]
            sections[heading] = '\n'.join(lines)
        break


def _add_official_market_milestones(events, evidence, prior_policy, scope):
    official = []
    cutoff = (scope or {}).get('as_of_date', '')
    records = [row for row in evidence.values()
               if row.get('source_tier') == 'company_official' and not row.get('is_shell_noise')]
    relevant_sources = {row['source_id'] for row in records if contracts.AGENT.search(row['source_title'] + ' ' + row['quote'])}
    for row in records:
        quote = row['quote']
        dates = set(contracts.MONTH.findall(quote))
        if len(dates) != 1 or row['source_id'] not in relevant_sources:
            continue
        month = dates.pop()
        label = f'{month[:5]}{int(month[5:-1]):02d}月'
        if cutoff and label.replace('年', '-').rstrip('月') > cutoff[:7]:
            continue
        for sentence in _sentences(quote):
            event = contracts.clean_milestone_event(sentence, label).strip('。')
            if re.search(r'正式发布|正式上线|签约|交付', event) and 5 <= len(event) <= 85:
                official.append(dict(date=label, event=event, evidence_id=row['evidence_id']))
                break
    return _timeline_events([*events, *official], False, prior_policy,
                            official_ids={item['evidence_id'] for item in official})


def _policy_timeline_events(anchors, corpus_evidence, scope):
    cutoff = (scope or {}).get('as_of_date', '')
    industry = (scope or {}).get('industry_name', '')
    focus = ('智能体', '生成式人工智能', '人工智能+制造') if re.search(r'智能体|\bAgent\b', industry, re.I) else (industry,)
    primary = {eid: row for eid, row in corpus_evidence.items()
               if row.get('source_tier') == 'primary_policy' and any(
                       term and term in row.get('source_title', '') for term in focus)}
    primary_events = contracts.extract_chapter3_anchors(primary.values(), '')['policy_milestones']
    events = [item for item in [*anchors['policy_milestones'], *primary_events]
              if not cutoff or item['date'].replace('年', '-').rstrip('月') <= cutoff[:7]]
    unique = {}
    anonymous_titles = {'《实施意见》', '《若干措施》', '《通知》', '《方案》', '《办法》'}
    for item in events:
        row = corpus_evidence[item['evidence_id']]
        label = item['event']
        all_titles = set(re.findall(r'《[^》]+》', label))
        titles = all_titles - anonymous_titles
        if all_titles and not titles:
            continue
        main = next((title for title in sorted(titles, key=len, reverse=True)
                     if any(term and term in title for term in focus)), None)
        if not main:
            unique.setdefault((item['date'], label), (item, ()))
            continue
        outside = label.replace(main, '')
        phase = ('施行' if re.search(r'起施行|正式施行|正式实施|起实施|生效', outside) else
                 '征求意见' if '征求意见稿' in main or '征求意见' in outside else '公布')
        key = (_normalized(main), phase)
        official = item['evidence_id'] in primary and main.strip('《》') in row.get('source_title', '')
        precedence = (not official, item['date'], len(label))
        if key not in unique or precedence < unique[key][1]:
            unique[key] = item, precedence
    def event_day(item):
        row = corpus_evidence[item['evidence_id']]
        for text in (item['event'], row['quote']):
            for match in re.finditer(r'(20\d{2})年\s*(\d{1,2})月\s*(\d{1,2})日', text):
                if f'{match[1]}年{int(match[2]):02d}月' == item['date']:
                    return int(match[3])
        return 32

    ordered = sorted((item for item, _ in unique.values()), key=lambda item: (item['date'], event_day(item)))
    return _timeline_events(ordered, True, official_ids=primary)


_POLICY_EXCERPT = re.compile(
    r'(?:本(?:办法|规定|意见|措施)适用于|适用于|支持|鼓励|推动|明确|要求|应当|不得|加强|实行)'
    r'[^。，、；！？\n《》|]{6,27}(?=[。；！？、，\n]|$)')


def _refresh_policy_excerpt_table(body, events, records, table):
    excerpts = {}
    for item in events:
        row = records[item['evidence_id']]
        titles = re.findall(r'《[^》]+》', item['event'])
        if row['source_tier'] != 'primary_policy' or len(titles) != 1 or '政策解读' in item['event']:
            continue
        title = titles[0]
        if title[1:-1] not in row['source_title']:
            continue
        if '起施行' in item['event']:
            if title in excerpts:
                effective = item['event'].split(title, 1)[1]
                excerpts[title][2] += '；' + effective
                excerpts[title][-1] = _source_refs([*REF.findall(excerpts[title][-1]), item['evidence_id']])
            continue
        lead = item['event'].split(title, 1)[0]
        action = re.search(r'公布|发布|印发|公开征求|就$', lead)
        issuer = re.sub(r'(?:联合|就)$', '', lead[:action.start()]).strip() if action else ''
        if not issuer or len(issuer) > 38:
            continue
        status = '征求意见' if '征求意见稿' in title else '印发' if action[0] == '印发' else '公开发布'
        day = next((match[0] for match in re.finditer(r'(20\d{2})年\s*(\d{1,2})月\s*\d{1,2}日', row['quote'])
                    if f'{match[1]}年{int(match[2]):02d}月' == item['date']), item['date'])
        excerpt = next(((source['evidence_id'], match[0]) for source in records.values()
                        if source['source_id'] == row['source_id']
                        for match in _POLICY_EXCERPT.finditer(re.sub(r'《[^》]+》', '', source['quote']))), None)
        if not excerpt:
            continue
        eid, phrase = excerpt
        excerpts[title] = [issuer, title, day + '（' + status + '）', '条文摘编：“' + phrase + '”',
                           _source_refs([item['evidence_id'], eid])]
    def policy_key(row):
        issuer, title = row[:2]
        title = title.strip('《》 ')
        city = re.match(r'([\u4e00-\u9fff]{2,8}?市)关于', title) or re.match(r'([\u4e00-\u9fff]{2,8}?市)', issuer)
        if city and title.startswith(city[1] + '关于'):
            title = title[len(city[1]):]
        title = re.sub(r'(若干措施)政策$', r'\1', title)
        title = re.sub(r'^网络安全标准实践指南[—–-]+', '', title)
        return (city[1] if city else '', _normalized(title))

    def policy_details(row):
        empty = (BOUNDARY, '公开资料未单列', '未单独披露', '待核验')
        return sum(text not in empty for cell in row[2:4] if (text := REF.sub('', cell).strip()))

    lines = body.splitlines()
    for start, end, header, rows in _markdown_tables(lines):
        if list(map(_normalized, header)) != list(map(_normalized, table['columns'])):
            continue
        official_keys = {policy_key(row) for row in excerpts.values()}
        retained = {}
        for row in rows:
            key = policy_key(row)
            if key in official_keys:
                continue
            previous = retained.get(key)
            if previous is None or policy_details(row) > policy_details(previous):
                if '征求意见稿' in row[1]:
                    row = row.copy()
                    row[2] = re.sub(r'(?<=日)发布$', '公开征求意见', row[2])
                retained[key] = row
        lines[start:end] = _markdown_table(table, [*excerpts.values(), *retained.values()]).splitlines()[2:]
        return '\n'.join(line for line in lines if line.strip() != BOUNDARY).strip()
    return ('\n\n'.join(filter(None, [body.strip() if body != BOUNDARY else '', _markdown_table(table, list(excerpts.values()))]))
            if excerpts else body)


_ENTERPRISE_FORECAST_POINT = re.compile(
    r'(20\d{2})年\s*(估计为|预计达到|预测可突破)\s*(\d+(?:\.\d+)?)\s*亿元')


def _publisher_market_estimate(rows):
    for row in rows:
        title = row.get('source_title', '')
        publisher = re.match(r'([A-Z]{3,8})联合发布', title)
        domain = row.get('source_url', '').split('/')[2:3]
        if (row.get('source_tier') != 'authoritative_research' or not publisher or not domain
                or publisher[1].lower() not in domain[0].lower().split('.')
                or '中国企业级AI智能体市场规模' not in row['quote']):
            continue
        points = _ENTERPRISE_FORECAST_POINT.findall(row['quote'])
        if len(points) < 3 or len({year for year, _, _ in points}) != len(points):
            continue
        labels = {'估计为': '历史估计', '预计达到': '预测', '预测可突破': '预测门槛'}
        bars = [dict(year=year, label=f'{year}年 · {labels[status]}', value=float(value),
                     display=('>' if status == '预测可突破' else '') + value + '亿元', evidence_id=row['evidence_id'])
                for year, status, value in points]
        return row, bars
    return None, []


_CAPITAL_MIX = re.compile(r'(?:地方)?国资.{0,40}(?:CVC|产业资本).{0,30}(?:出资|投资).{0,15}占比(?:过半|超过一半|超\s*50\s*[%％])', re.I)
_BROAD_AI_CAPITAL_MIX = re.compile(r'在\s*AI\s*投资中\s*的?\s*出\s*资占比过半', re.I)


def _align_capital_mix(sections, evidence, chapter):
    disclosed = False
    for heading, body in sections.items():
        revised = []
        for line in body.splitlines():
            if not _CAPITAL_MIX.search(line) or line.lstrip().startswith('|'):
                revised.append(line)
                continue
            kept = []
            for sentence in _sentences(line):
                if not _CAPITAL_MIX.search(sentence):
                    kept.append(sentence)
                    continue
                if chapter == 10 and not disclosed:
                    kept.append('对依赖地方产业资源的项目，尽调时应拆分股权出资、补贴与客户采购承诺，查验客户合同的付款和验收条件，并核对补贴退出后续费能否覆盖交付成本。')
                    disclosed = True
                    continue
                broad_source = next((eid for eid in REF.findall(sentence)
                                     if _BROAD_AI_CAPITAL_MIX.search(evidence.get(eid, {}).get('quote', ''))), None)
                if chapter == 8 and broad_source and not disclosed:
                    kept.append('白皮书称地方国资基金与产业CVC在广义AI投资中的出资占比过半，公开材料尚未单列软件智能体融资的同口径占比 '
                                + _source_refs([broad_source]) + '。')
                    disclosed = True
            revised.append(' '.join(kept))
        sections[heading] = '\n'.join(revised).strip() or BOUNDARY


def _qualify_vertical_investment_row(sections, evidence, table):
    heading = table['heading']
    lines = sections[heading].splitlines()
    for start, end, header, rows in _markdown_tables(lines):
        if list(map(_normalized, header)) != list(map(_normalized, table['columns'])):
            continue
        if any(cells[0] not in ('智能体', 'AI智能体') for cells in rows):
            rows = [cells for cells in rows if cells[0] not in ('智能体', 'AI智能体')]
        for cells in rows:
            if re.search(r'客服|客户经营', cells[0]) and re.search(r'渗透率最高|独立解决率超', cells[1]):
                cells[1] = '用同一批会话核对任务是否解决、是否转人工及是否重复来访，再评估可付费的改进。'
            if cells[1] in _MISSING_CELLS and re.search(r'企业服务|县域|中小企业', cells[0]):
                cells[1] = ('核对单店使用频率、实付价格和属地交付成本，再判断客户能否续约。'
                            if re.search(r'县域|中小企业', cells[0])
                            else '按客户验收及续费记录验证需求，比较每个已验收任务的持续交付成本。')
            if re.search(r'软件开发|编程', cells[0]) and cells[1] in _MISSING_CELLS:
                cells[1] = '验证代码生成和测试能否减少人工返工与审查时间，再判断客户是否会付费扩大使用。'
            if re.search(r'算力基础设施|服务器', cells[0]):
                if re.search(r'指数级|带动.+升级', cells[1]):
                    cells[1] = '按实际任务量测算推理负载及设备利用率，再核查是否新增容量。'
                if cells[3] in _MISSING_CELLS:
                    cells[3] = '按实际负载核查单位推理成本、能耗和设备利用率，并核对客户采购与续用。'
            if not re.search(r'垂直|金融|政务', cells[0]) or cells[2] not in _MISSING_CELLS:
                continue
            base = next((source for eid in REF.findall(cells[-1]) if (source := evidence.get(eid))
                         and '续费率' in source['quote'] and '单位经济' in source['quote']), None)
            if base:
                cells[1] = '研究将部署、续费和单位经济性列为观察指标；不同垂直场景的商业化进度需分别确认。'
                cells[2] = '查验生产部署和付费续约，按每个已验收任务核算费用，核对结果能否归因以及买方是否按合同付款。'
                cells[3] = '用客户真实系统完成权限、异常接管和人工复核验收，核对集成与持续运维是否侵蚀毛利。'
        lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
        sections[heading] = '\n'.join(lines)
        break


_DEPLOYMENT_SAMPLE_RATIO = re.compile(r'80\s*%.{0,65}31\s*%.{0,45}18\s*%')


def _consolidate_risk_survey(sections, evidence):
    used = False
    for heading, body in sections.items():
        lines = []
        for line in body.splitlines():
            if line.lstrip().startswith(('|', '!', '#')):
                lines.append(line)
                continue
            sentences = list(_sentences(line))
            revised = []
            for sentence in sentences:
                if _DEPLOYMENT_SAMPLE_RATIO.search(sentence):
                    source = next((eid for eid in REF.findall(sentence)
                                   if _DEPLOYMENT_SAMPLE_RATIO.search(evidence.get(eid, {}).get('quote', ''))), None)
                    if source and not used:
                        revised.append('所引材料列出 80% 嵌入应用、31% 在生产运行、18% 纳入核心流程。'
                                       '样本和分母尚未核清；三项只用于提示部署与实际验收需要分别核对 '
                                       + _source_refs([source]) + '。')
                        used = True
                    continue
                if heading == '本章小结' and all(re.search(rf'(?<!\d){ratio}\s*%', sentence)
                                             for ratio in (40, 28, 32)):
                    continue
                revised.append(sentence)
            lines.append(line if revised == sentences else ' '.join(revised))
        sections[heading] = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip() or BOUNDARY


_AGENT_ARCHITECTURE_EVIDENCE = {
    '模型架构': (r'\bMoE\b.{0,45}(?:专家|experts?)|混合专家.{0,20}(?:模型|架构)',
                 'MoE mixture of experts 模型架构 专家路由 技术文档'),
    '任务框架': (r'\bReAct\b.{0,80}(?:推理.{0,12}(?:行动|工具)|reasoning.{0,35}actions?)',
                 'ReAct Synergizing Reasoning Acting 2210.03629 论文 智能体'),
    '工作流': (r'(?:预设|预定义|固定).{0,12}(?:路径|流程).{0,55}(?:动态|自主).{0,20}(?:决定|选择|工具)|predefined code paths',
               'Building effective agents predefined workflows workflows agents Anthropic'),
}


def _agent_architecture_sources(rows):
    selected = {}
    for label, (pattern, _) in _AGENT_ARCHITECTURE_EVIDENCE.items():
        for row in rows:
            if (row['source_tier'] in ('company_official', 'authoritative_research')
                    or re.match(r'https://arxiv\.org/(?:abs|pdf)/', row.get('source_url', ''))
                    ) and re.search(pattern, row['quote'], re.I):
                selected[label] = row['evidence_id']
                break
    return selected


def _align_agent_architecture_comparison(sections, evidence, spec, scope):
    if not contracts.AGENT.search((scope or {}).get('industry_name', '')):
        return
    selected = _agent_architecture_sources(evidence.values())
    heading, comparison, *_, summary = spec['subheadings']
    if '模型架构' in selected and '任务框架' in selected:
        premise = ('MoE（混合专家）属于模型架构，路由器可以按输入激活部分专家。 '
                   'ReAct 属于任务控制框架，将推理与行动交替执行，并用外部反馈调整后续步骤。 '
                   '两者可以组合使用，云端、本地或混合部署另由数据边界、计算资源和运行责任决定 '
                   + _source_refs([selected['模型架构'], selected['任务框架']]) + '。')
        body = []
        def mixes_layers(text):
            return bool(re.search(r'(?<![A-Za-z])MoE(?![A-Za-z])', text, re.I)
                        and re.search(r'(?<![A-Za-z])ReAct(?![A-Za-z])', text, re.I))

        for line in sections[heading].removeprefix(premise).strip().splitlines():
            if mixes_layers(line):
                body.append(' '.join(s for s in _sentences(line) if not mixes_layers(s)))
            else:
                body.append(line)
        remainder = '\n'.join(body).strip()
        sections[heading] = premise + ('\n\n' + remainder if remainder and remainder != BOUNDARY else '')
    if '工作流' not in selected or '任务框架' not in selected:
        return
    table = spec['required_tables'][0]
    workflow, react = (selected[label] for label in ('工作流', '任务框架'))
    rows = [
        ['固定工作流', '按预设路径编排模型、工具与校验步骤', '流程清楚，可定位单步失败',
         '例外路径、重试和人工复核需要预先定义', '先量同类任务的通过率、单次成本与异常处理时间', _source_refs([workflow])],
        ['自主规划型 Agent', '依据任务目标和反馈动态选择后续动作', '适合步骤难以事先穷举的任务',
         '工具失败或误判可能传递到后续步骤，需限定权限和运行轮次', '按任务完成率、总工具调用量和人工接管率验证', _source_refs([workflow, react])],
        ['固定流程加受限规划', '固定关键步骤，在有限权限内交给 Agent 处理例外', '关键节点可审计，同时允许低风险例外动态处理',
         '需要定义从自动执行转为人工处理的触发点', '让相同任务经历正常、边界、失败三个样本组，再比较验收成本', _source_refs([workflow, react])],
    ]
    lines = sections[comparison].splitlines()
    for start, end, cols, _ in _markdown_tables(lines):
        if list(map(_normalized, cols)) == list(map(_normalized, table['columns'])):
            lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
            sections[comparison] = '\n'.join(lines)
            break
    else:
        sections[comparison] = '\n\n'.join(filter(None, [sections[comparison] if sections[comparison] != BOUNDARY else '',
                                                         _markdown_table(table, rows)]))
    sections[summary] = ('先确定任务的输入、预期输出和人工复核边界。步骤稳定的流程可从固定编排开始；步骤难以穷举时，'
                         '再在低权限范围内验证自主规划。若两类任务并存，保留固定的验收与阻断步骤，只将明确可回退的例外交给智能体 '
                         + _source_refs([workflow, react]) + '。\n\n'
                         '比较技术路线时应使用同一批真实任务，记录端到端验收率、人工接管率、权限阻断、响应时延和每个已验收任务的总成本。'
                         '只有在相同任务和权限条件下，才可比较固定编排、自主规划或混合方案的得失。')


_ANONYMOUS_MARKET_FORECAST = re.compile(r'(?:^|[。！？\n])\s*(?:有)?机构(?:预测|预计)[，,:：]([^。！？\n]+)')
_MARKET_AMOUNT = re.compile(r'\d[\d,]*(?:\.\d+)?\s*(?:万亿元|亿美元|亿元)')


def _anonymous_market_forecast(sentence, evidence):
    amounts = _MARKET_AMOUNT.findall(sentence)
    if not amounts or not ('市场规模' in sentence or re.search(r'(?:达到|突破|超过).{0,15}元规模', sentence)):
        return False
    quotes = [evidence[eid]['quote'] for eid in REF.findall(sentence) if eid in evidence]
    for amount in amounts:
        supporting = [quote for quote in quotes if amount in quote]
        if supporting and all(any(amount in claim for claim in _ANONYMOUS_MARKET_FORECAST.findall(quote))
                              for quote in supporting):
            return True
    return False


def _reconcile_enterprise_market(sections, evidence, spec):
    source, bars = _publisher_market_estimate(evidence.values())
    publisher = source['source_title'].split('联合发布')[0] if bars else ''
    superseded = {eid for eid, row in evidence.items() if eid != source['evidence_id']
                  and publisher in row.get('source_title', '') and '中国企业级AI智能体市场' in row['quote']} if bars else set()
    wrong_start = re.compile(r'(?:120|240)\s*亿元|同比(?:增长)?\s*100\s*%')
    broad = {eid for eid, row in evidence.items() if '整体市场规模' in row['quote'] and '机器人智能体' in row['quote']} if bars else set()
    for heading, body in sections.items():
        clean = []
        for line in body.splitlines():
            if line.lstrip().startswith(('|', '!', '图示来源')):
                clean.append(line)
                continue
            sentences = list(_sentences(line))
            retained = []
            for sentence in sentences:
                refs = set(REF.findall(sentence))
                if re.search(r'蚂蚁数科(?:预测|预计)[^。；]{0,45}(?:76\.5|259\.6)\s*%', sentence) and any(
                        re.search(r'据爱分析预测[^。；]{0,80}76\.5%', evidence.get(eid, {}).get('quote', '')) for eid in refs):
                    sentence = re.sub(r'蚂蚁数科(?:预测|预计)', '所引材料转述爱分析预测', sentence, count=1)
                if _anonymous_market_forecast(sentence, evidence):
                    continue
                if bars and publisher in sentence and wrong_start.search(sentence):
                    continue
                if refs and refs <= superseded and re.search('市场规模|复合增速|增长87|渗透率不足20%', sentence):
                    continue
                if refs and refs <= broad and re.search(r'(?:市场规模|整体规模).{0,40}\d+\s*亿元', sentence):
                    continue
                retained.append(sentence)
            clean.append(line if retained == sentences else ' '.join(retained))
        sections[heading] = '\n'.join(clean).strip() or BOUNDARY
    if not bars:
        return
    table = spec['required_tables'][0]
    heading = table['heading']
    lines = sections[heading].splitlines()
    estimate = [publisher + '等联合发布白皮书', '中国企业级AI智能体市场',
                ' / '.join(p['year'] for p in bars), ' / '.join(p['display'] for p in bars),
                '首项为历史估计，其余为预测。大于号标示预测门槛。', _source_refs([source['evidence_id']])]
    cagr = re.search(r'(?P<rate>\d+(?:\.\d+)?%)年均复合增长率对应(?P<period>20\d{2}[—–-]20\d{2}年)',
                     source['quote'])
    if cagr:
        estimate[-2] += f"发布方披露的{cagr['rate']} CAGR 对应{cagr['period']}。"
    for start, end, cols, rows in _markdown_tables(lines):
        if list(map(_normalized, cols)) != list(map(_normalized, table['columns'])):
            continue
        retained = [row for row in rows if not set(REF.findall(row[-1])) & (superseded | {source['evidence_id']})]
        for row in retained:
            if set(REF.findall(row[-1])) & broad:
                row[-2] = '广义统计含消费级和机器人智能体，仅供口径对照。'
        lines[start:end] = _markdown_table(table, [*retained, estimate]).splitlines()[2:]
        sections[heading] = '\n'.join(lines)
        return
    sections[heading] += '\n\n' + _markdown_table(table, [estimate])


def _market_series(figures, eligible_ids=None):
    groups = {}
    for f in figures:
        if f['geography'] and f['source_id']:
            key = (f['source_id'], f['basis'], f['geography'], f['unit'], f.get('section_heading', ''))
            groups.setdefault(key, []).append(f)
    for group in sorted(groups.values(), key=len, reverse=True):
        years = {f['year']: f for f in group}
        if any((f['value'], f['is_forecast']) != (years[f['year']]['value'], years[f['year']]['is_forecast'])
               for f in group):
            continue
        admitted = {f['year']: f for f in group if eligible_ids is None or f['evidence_id'] in eligible_ids}
        if len(admitted) >= 3:
            return sorted(admitted.values(), key=lambda f: f['year'])
    return []


def _comparison_bars(figures, evidence, records=()):
    available = {r['evidence_id']: r for r in records}
    available.update(evidence)
    observations = {}
    for f in figures:
        key = (f['unit'], f['source_id'], f['section_heading'], f['basis'], f['year'])
        observations.setdefault(key, []).append(f)
    groups = {}
    for key, entries in observations.items():
        if len({f['value'] for f in entries}) != 1:
            continue
        f = next((f for f in entries if f['evidence_id'] in evidence),
                 next((f for f in entries if f['evidence_id'] in available), None))
        if not f:
            continue
        record = available[f['evidence_id']]
        title = clean_chart_label(strip_model_formatting(record['source_title'])) or f['source_id']
        scope = re.sub(r'(?:由|从|增至|升至|降至|达到|为)?(?:年度的?)?'
                       r'数值(?:万亿元|亿美元|亿元|万元|万美元|元)', '', f['basis'])
        scope = clean_chart_label(strip_model_formatting(scope.replace('年度', ''))).strip(' ，、：为')
        heading = clean_chart_label(strip_model_formatting(f['section_heading']))
        title = title[:25] + '…' if len(title) > 26 else title
        label = ' · '.join(filter(None, [f['year']+'年', title, scope, heading]))
        label = label[:55].rstrip(' ·，、：') + '…' if len(label) > 56 else label
        groups.setdefault(key[0], []).append(dict(label=label, value=f['value'],
            display=f.get('display') or f"{f['value']:g}{f['unit']}", evidence_id=f['evidence_id']))
    bars = max(groups.values(), key=len, default=[])
    bars.sort(key=lambda bar: bar['evidence_id'] not in evidence)
    return bars[:8] if len(bars) >= 3 else []



_CLOUD_ROLE_TITLE = '独立云与训推平台'
_VERTICAL_ROLE = re.compile(r'垂直|腰部(?:集成商|平台|力量)|行业应用|岗位智能体|初创|新锐')


def _ground_agent_competition_table(sections, evidence, spec):
    disclosed = (
        ('阿里云', 'aliyun.com', ('百炼', '知识库')),
        ('百度智能云', 'baidu.com', ('千帆AppBuilder', '工作流')),
        ('火山引擎', 'volcengine.com', ('扣子平台', '飞连')),
        ('华为云', 'huaweicloud.com', ('Versatile', '知识库')),
        ('金山云', 'hkexnews.hk', ('金山云', '模型服务', '智能体托管')),
        ('跃盟科技', 'suzhou.gov.cn', ('跃盟科技', '岗位智能体')),
        ('亿格云', 'eaglecloud.com', ('亿格云', '智能体治理平台')),
    )
    supported = {}
    for company, domain, terms in disclosed:
        for row in evidence.values():
            host = urlsplit(row.get('source_url', '')).hostname or ''
            if (row.get('source_tier') in ('company_official', 'primary_policy')
                    and (host == domain or host.endswith('.' + domain))
                    and all(term in row['quote'] for term in terms)):
                supported[company] = row['evidence_id']
                break
    platforms = [company for company, _, _ in disclosed[:4] if company in supported]
    if len(platforms) < 2:
        return None
    roles = [
        ('开发和部署平台', platforms, '智能体创建、编排或向业务系统发布',
         '逐个平台核对接入条件、权限管理和部署范围'),
        ('独立云与训推平台', ['金山云'], '训练、模型服务及智能体托管',
         '用同一工作量核对服务约定、算力费用与切换成本'),
        ('垂直与岗位应用', ['跃盟科技'], '面向企业的岗位智能体与开发工具',
         '核验岗位任务通过率、例外处理及客户复购'),
        ('智能体治理平台', ['亿格云'], '面向企业的智能体治理平台',
         '核验治理接入范围、权限覆盖与生产部署记录'),
    ]
    rows, groups, ids = [], [], []
    for role, companies, positioning, verification in roles:
        names = [company for company in companies if company in supported]
        if names:
            refs = [supported[company] for company in names]
            rows.append([role, '、'.join(names), positioning, '已披露产品能力',
                         verification, _source_refs(refs)])
            groups.append(dict(role=role, companies=names))
            ids.extend(refs)
    if len(groups) < 3:
        return None
    table = spec['required_tables'][0]
    heading = table['heading']
    lines = sections[heading].splitlines()
    for start, end, columns, _ in _markdown_tables(lines):
        if list(map(_normalized, columns)) == list(map(_normalized, table['columns'])):
            lines[start:end] = _markdown_table(table, rows).splitlines()[2:]
            body = '\n'.join(lines)
            first, sep, rest = body.partition('\n\n')
            if sep and not first.lstrip().startswith('|'):
                body = ('以下代表企业按已公开的产品和服务归类。部署平台、云与训推服务、岗位应用及治理工具可以在同一项目中配合使用。'
                        '比较供应商时，应按本项目的部署方式与工作量核验 ' + _source_refs(ids) + '。\n\n' + rest)
            sections[heading] = body
            return groups, ids
    return None


def _support_competition_roles(sections, evidence, spec):
    table = spec['required_tables'][0]
    heading = table['heading']
    lines = sections[heading].splitlines()
    for start, end, columns, rows in _markdown_tables(lines):
        if list(map(_normalized, columns)) != list(map(_normalized, table['columns'])):
            continue
        result, cloud_disclosures = [], {}
        for record in evidence.values():
            if record.get('source_tier') != 'company_official':
                continue
            for sentence in _sentences(record['quote']):
                match = re.match(r'(?P<name>[\u4e00-\u9fffA-Za-z0-9·]{2,24}?)(?:的)?'
                                 r'(?:产品(?:由|包括|涵盖)|提供)', sentence)
                if (match and is_company_name(match['name']) and match['name'] in record.get('source_title', '')
                        and re.search(r'训练|训推', sentence) and '模型服务' in sentence
                        and re.search(r'智能体托管|AgentKit', sentence, re.I)):
                    cloud_disclosures.setdefault(match['name'], record)
        for cells in rows:
            if not _VERTICAL_ROLE.search(cells[0]):
                result.append(cells)
                continue
            names = [name.strip() for name in re.split(r'[、，,/；]', cells[1]) if is_company_name(name.strip())]
            governance = {}
            for name in names:
                record = next((row for row in evidence.values() if row.get('source_tier') == 'company_official'
                               and name in row.get('source_title', '') and name in row['quote']
                               and re.search(r'业务聚焦[^。]{0,24}智能体治理平台', row['quote'])), None)
                if record:
                    governance[name] = record
            independent = {}
            for name in names:
                record = next((row for row in evidence.values()
                               if row.get('source_tier') == 'company_official' and name in row.get('source_title', '')
                               and name in row['quote'] and re.search(r'训练|训推', row['quote'])
                               and '模型服务' in row['quote'] and re.search(r'智能体托管|AgentKit', row['quote'], re.I)), None)
                if record:
                    independent[name] = record
            if not independent and not governance:
                result.append(cells)
                continue
            remainder = [name for name in names if name not in independent and name not in governance]
            vertical = {}
            for name in remainder:
                record = next((row for row in evidence.values()
                               if name in row['quote'] and (
                                   (re.search(r'岗位智能体|行业专属智能体|垂直(?:行业|场景)', row['quote'])
                                    and (name in row.get('source_title', '') or name in row.get('companies', [])))
                                   or re.search(re.escape(name) + r'(?:是|为|这类|等)垂直(?:业务|行业)智能体服务商', row['quote'])
                                   or (row.get('source_tier') in ('company_official', 'primary_policy')
                                       and re.search(re.escape(name) + r'[^。；\n]{0,26}研发的[^。；\n]{0,20}智能体',
                                                     row['quote'])))), None)
                if record:
                    vertical[name] = record
            if vertical:
                summary = ['垂直与岗位应用', '、'.join(vertical), '面向岗位或垂直行业的智能体应用',
                           '产品或商业进展以所列企业披露为界',
                           '用客户流程、部署验收和续费判断跨场景复制能力',
                           _source_refs(row['evidence_id'] for row in vertical.values())]
                existing = next((item for item in result if item[0] == summary[0] and item[2:5] == summary[2:5]), None)
                if existing:
                    existing[1] = '、'.join(dict.fromkeys([*existing[1].split('、'), *vertical]))
                    existing[-1] = _source_refs(dict.fromkeys(REF.findall(existing[-1] + summary[-1])))
                else:
                    result.append(summary)
            if governance:
                result.append(['智能体治理平台', '、'.join(governance), '面向企业的智能体治理平台',
                               '产品方向见企业披露', '核验权限覆盖、治理接入范围及实际部署',
                               _source_refs(row['evidence_id'] for row in governance.values())])
            cloud_disclosures.update(independent)
        if cloud_disclosures:
            grouped = {name.strip() for cells in result for name in re.split(r'[、，,/；]', cells[1])}
            added = {name: row for name, row in cloud_disclosures.items() if name not in grouped}
            if added:
                result.append([_CLOUD_ROLE_TITLE, '、'.join(added),
                               '训练、模型服务及智能体托管平台', '产品能力见原始披露',
                               '评估客户部署时核验接口依赖、服务约定与切换成本',
                               _source_refs(row['evidence_id'] for row in added.values())])
            result = [cells for cells in result if cells[1].strip() not in _MISSING_CELLS]
            for cells in result:
                cells[0] = re.sub(r'^第[一二三四五\d]+梯队[：:]\s*', '', cells[0])
        lines[start:end] = _markdown_table(table, result).splitlines()[2:]
        sections[heading] = '\n'.join(lines)
        break


def _landscape_groups(rows, markdown, anchors):
    candidates = sorted({c['name'] for c in anchors.get('representative_companies', []) if is_company_name(c.get('name'))})
    groups, ids = {}, []
    roles = contracts.COMPETITION_ROLE
    cited = set(REF.findall(markdown))
    source_groups = {}
    company_link = r'\s*(?:、|以及|和|及|与|，|,)\s*'
    for r in sorted(rows, key=lambda row: row['evidence_id'] not in cited):
        eid = r['evidence_id']
        names = [n for n in dict.fromkeys([*r.get('companies', []), *candidates])
                 if is_company_name(n) and n in r['quote']]
        if not names:
            continue
        alternatives = '(?:' + '|'.join(map(re.escape, sorted(names, key=len, reverse=True))) + ')'
        listing = alternatives + '(?:' + company_link + alternatives + ')*'
        for line in r['quote'].splitlines():
            cells = _cells(strip_model_formatting(line))
            if len(cells) >= 2 and roles.fullmatch(cells[0]) and not re.search('不属于|未进入|并非', cells[1]):
                matched = [n for n in names if n in cells[1]]
                if matched:
                    source_groups.setdefault((cells[0], eid), []).extend(matched)
        for clause in re.split(r'[。；;\n]|[，,]\s*(?=(?:' + roles.pattern + r'))', strip_model_formatting(r['quote'])):
            matches = list(dict.fromkeys(roles.findall(clause)))
            if len(matches) != 1 or re.search(r'并非|不属于|尚未|未进入|不提供|采购|依赖|计划|拟进入|可能', clause):
                continue
            role = re.escape(matches[0])
            lists = re.findall(r'(' + listing + r')\s*(?:公司)?(?:主要|自主|自研|定位为|提供|运营|属于|聚焦|开发|布局|主攻|专注于?|均|是|为|[：:—-]){1,3}\s*'
                               + role + '|' + role + r'(?:的)?(?:代表(?:企业|厂商)?|包括|有|为|[：:—-]){1,3}\s*('
                               + listing + ')', clause)
            for left, right in lists:
                source_groups.setdefault((matches[0], eid), []).extend(re.split(company_link, left or right))
    for (role, eid), names in source_groups.items():
        group = groups.setdefault(role, [])
        group.extend(n for n in dict.fromkeys(names) if n not in group)
        ids.append(eid)
    # Also admit verified Ch6 competition-tier table rows whose companies appear verbatim in their cited evidence.
    by_id = {r['evidence_id']: r for r in rows}
    header = INDUSTRY_CHAPTER_SPECS[6]['required_tables'][0]['columns']
    table_rows = [row for _, _, columns, data in _markdown_tables(markdown.splitlines())
                  if list(map(_normalized, columns)) == list(map(_normalized, header)) for row in data]
    verified, verified_ids = {}, []
    for row in table_rows:
        cells = [strip_model_formatting(c) for c in row]
        if (not re.fullmatch(r'[\w /+·&、：:（）()—-]{2,16}', cells[0])
                or not re.search(r'[A-Za-z\u4e00-\u9fff]', cells[0]) or cells[0] in header
                or re.search('未披露|未单列|未单独|未指明|未明确|不详|未知|待核验|暂无', cells[0])):
            continue
        row_eids = [eid for eid in REF.findall(cells[-1]) if eid in by_id]
        if not row_eids:
            continue
        raw_names = [re.sub(r'[（(][^）)]*[）)]', '', item).strip()
                     for item in re.split(r'[、,，/；;]|以及', cells[1])]
        raw_names.extend(n for eid in row_eids for n in by_id[eid].get('companies', []) if n in cells[1])
        matched = [n for n in raw_names if is_company_name(n) and any(n in by_id[eid]['quote'] for eid in row_eids) and n not in
                   ('未披露', '未单独披露', '公开资料未单列', '代表企业')]
        if matched:
            group = verified.setdefault(cells[0], [])
            group.extend(n for n in dict.fromkeys(matched) if n not in group)
            verified_ids.extend(eid for eid in row_eids if any(n in by_id[eid]['quote'] for n in matched))
    if len(verified) >= 3 and len({n for names in verified.values() for n in names}) >= 3:
        groups, ids = verified, verified_ids
    else:
        for role, names in verified.items():
            group = groups.setdefault(role, [])
            group.extend(n for n in names if n not in group)
        ids.extend(verified_ids)
    for role, names in groups.items():
        unique = {}
        for name in names:
            unique.setdefault(name.casefold(), name)
        groups[role] = [name for key, name in unique.items()
                        if not any(len(key) < len(other) and key in other for other in unique)]
    if len({n for names in groups.values() for n in names}) < 3:
        return [], []
    return [dict(role=k, companies=v) for k, v in groups.items() if v], list(dict.fromkeys(ids))


def run_rolling_chapter(chapter, *, store, sources, scope, anchors, invoke, search_fn=None, emit=None,
                        asset_dir=None, initial_corpus_llm=True, incremental_corpus_llm=True,
                        max_repairs_per_chapter=10, max_rewrites_per_round=3, max_calls_per_chapter=None,
                        prior_chapters=None, _corpus_chapters=None):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    budget = spec['search_budget']
    library = {source_id(s): s for s in sources}
    targets = _corpus_chapters or [chapter]
    calls = 0
    transport = invoke
    def budgeted(role, prompt, emit=None):
        nonlocal calls
        if max_calls_per_chapter is not None and calls >= max_calls_per_chapter:
            return {}
        calls += 1
        return call_model(transport, role, prompt, emit)
    invoke = budgeted if transport else None
    scope_note = _scope_note(chapter, scope)
    if scope_note or chapter in (1, 14, 15, 16):
        store = store if store is not None else IndustryCorpusStore()
        markdown, warnings = _closing_chapter(chapter, scope_note, prior_chapters or {}, anchors, store, scope, invoke, emit)
        return dict(chapter=chapter, markdown=markdown, scope_skipped=bool(scope_note), warnings=warnings, gap_ledger=[],
                    store=store, sources=list(library.values()), anchors=anchors, assets=[], queries=[], incremental_reviews=[],
                    review_stats={}, context_pack=dict(evidence_map={}, subtopics={}), model_calls=calls,
                    citation_closure_rate=1.0, budget_exhausted=max_calls_per_chapter is not None and calls >= max_calls_per_chapter)
    initial = review_sources_incremental(library.values(), scope=scope, store=store, invoke=invoke, emit=emit,
                                         target_chapters=targets, llm_review=initial_corpus_llm,
                                         max_windows_per_source=36 if len(targets) > 1 or not initial_corpus_llm else 24)
    store = initial['store']
    pack = build_chapter_context_pack(store, chapter, anchors=anchors, scope=scope,
                                          prior_chapters=prior_chapters, report_chapters=targets)
    draft = draft_chapter_markdown(chapter, spec, pack, scope=scope, anchors=anchors, invoke=invoke, emit=emit,
                                   defer_tables=True)
    diagnosis = diagnose_chapter_gaps(chapter, spec, pack, draft, scope=scope, anchors=anchors, invoke=invoke)
    queries, rounds, added = [], [], 0
    for _ in range(budget['max_rounds']):
        if max_calls_per_chapter is not None and calls >= max_calls_per_chapter:
            break
        pending = [q for q in diagnosis['queries'] if q not in queries]
        limit = min(budget['max_queries_per_round'], 6 - len(queries))
        if not search_fn or not pending or limit <= 0 or added >= budget['max_new_sources']:
            break
        fresh = {}
        for query in pending[:limit]:
            queries.append(query)
            for source in search_fn(query) or []:
                sid = source_id(source)
                if sid in library or sid in fresh or classify_source_tier(source)['is_shell']:
                    continue
                fresh[sid] = source
                if added + len(fresh) >= budget['max_new_sources']:
                    break
            if added + len(fresh) >= budget['max_new_sources']:
                break
        if not fresh:
            continue
        update = review_sources_incremental(fresh.values(), scope=scope, store=store, invoke=invoke, emit=emit,
                                            target_chapters=targets, llm_review=incremental_corpus_llm)
        rounds.append(update['stats'])
        library.update(fresh)
        added += len(fresh)
        previous = pack
        pack = build_chapter_context_pack(store, chapter, anchors=anchors, scope=scope,
                                          prior_chapters=prior_chapters, report_chapters=targets)
        changed = {}
        for h in spec['subheadings']:
            old = {r['evidence_id'] for r in previous['subtopics'][h]}
            new_rows = [r for r in pack['subtopics'][h] if r['evidence_id'] not in old]
            if new_rows:
                changed[h] = new_rows
        ranked = sorted(changed, key=lambda h: (h != '本章小结', len(changed[h])), reverse=True)
        for h in ranked[:max(0, max_rewrites_per_round)]:
            draft['sections'][h] = _write_section(chapter, spec, h, pack, scope, anchors, invoke, emit,
                draft['sections'][h], changed[h],
                earlier_sections=(draft['sections'][earlier]
                                  for earlier in spec['subheadings'][:spec['subheadings'].index(h)]), defer_tables=True)
        draft['markdown'] = _assemble(chapter, spec, draft['sections'])
        # A newly ranked window may displace an earlier, still cited premise.
        # Retain its locator for the verifier without resending it to every writer.
        for eid in REF.findall(_normalize_refs(draft['markdown'])):
            if eid in previous['evidence_map']:
                pack['evidence_map'].setdefault(eid, previous['evidence_map'][eid])
        diagnosis = diagnose_chapter_gaps(chapter, spec, pack, draft, scope=scope, anchors=anchors, invoke=invoke)
    corpus_evidence = {row['evidence_id']: row for row in store.records}
    draft['markdown'] = _normalize_refs(draft['markdown'], corpus_evidence)
    for eid in dict.fromkeys(REF.findall(draft['markdown'])):
        if eid in corpus_evidence:
            pack['evidence_map'].setdefault(eid, corpus_evidence[eid])
    result = verify_and_repair_chapter(chapter, spec, draft['markdown'], pack, scope=scope, invoke=invoke, emit=emit,
                                       max_repairs_per_chapter=max_repairs_per_chapter)
    result['gap_ledger'].extend(diagnosis['gaps'])
    assets = []
    rows = list(pack['evidence_map'].values())
    png = None
    if chapter == 7:
        anchors = contracts.extract_chapter7_anchors(rows, result['markdown'], invoke)
    if chapter in (6, 8, 9, 10, 13):
        key = {6: 'competition_findings', 8: 'financing_findings', 9: 'market_sentiment',
               10: 'opportunity_findings', 13: 'risk_highlights'}[chapter]
        text = result['markdown']
        if chapter == 13:
            risk_lines = [line for line in text.splitlines() if re.search('风险|制约|瓶颈|约束|短缺|限制|违规|不确定', line)]
            text = '\n'.join(risk_lines)
        anchors = contracts.merge_anchors(anchors, {key: _findings(text, 6)})
    if chapter == 2:
        anchors = extract_chapter2_anchors(rows, result['markdown'], invoke)
        anchors['industry_name'] = scope.get('industry_name') or anchors['industry_name']
        stages, ids, anchors = _chain_diagram_data(rows, anchors, corpus_evidence.values(), scope)
        if stages:
            pack['evidence_map'].update((eid, corpus_evidence[eid]) for eid in ids)
            sections = _sections(result['markdown'], spec)
            _align_chain_table(sections, pack['evidence_map'], stages, spec)
            result['markdown'] = _assemble(chapter, spec, sections)
        if len(stages) == 3:
            png = render_industry_chain_diagram(dict(title='产业链全景', stages=stages, sources=_source_refs(ids)))
            prefix, title, heading = 'industry-chain', '产业链全景', CHAIN[2]
            if not png:
                result['warnings'].append('产业链图渲染失败')
    elif chapter == 6:
        sections = _sections(result['markdown'], spec)
        grounded_roles = (_ground_agent_competition_table(sections, corpus_evidence, spec)
                          if contracts.AGENT.search((scope or {}).get('industry_name', '')) else None)
        if not grounded_roles:
            _support_competition_roles(sections, corpus_evidence, spec)
        result['markdown'] = _assemble(chapter, spec, sections)
        evidence_ids = set(REF.findall(sections[PLAYERS[0]]))
        pack['evidence_map'].update((eid, corpus_evidence[eid]) for eid in evidence_ids if eid in corpus_evidence)
        groups, ids = grounded_roles or _landscape_groups(list(pack['evidence_map'].values()), result['markdown'], anchors)
        prefix, title, heading = 'competition-landscape', '竞争梯队与生态定位', PLAYERS[0]
        if groups:
            png = render_competition_landscape(dict(title=title, subtitle='按已披露的业务角色归类',
                groups=groups, sources=_source_refs(ids)))
    elif chapter in (3, 4, 5):
        extractor = {3: contracts.extract_chapter3_anchors, 4: contracts.extract_chapter4_anchors,
                     5: contracts.extract_chapter5_anchors}[chapter]
        prior_policy = anchors.get('policy_milestones', [])
        anchors = extractor(rows, result['markdown'], invoke, scope=scope) if chapter == 4 else extractor(rows, result['markdown'], invoke)
        if chapter == 4:
            # A fourth, conflicting record can fall outside a subsection's quota.
            all_figures = contracts.extract_chapter4_anchors(store.records, '', scope=scope)['verified_market_figures']
            publisher, bars = _publisher_market_estimate(rows)
            points = [] if bars else _market_series(all_figures, pack['evidence_map'])
            ids = [p['evidence_id'] for p in points]
            prefix, title, heading = 'market-trend', '市场规模趋势', spec['subheadings'][1]
            if points:
                clean_title = re.sub(r'[#*_~\x60\[\]>]', '', strip_model_formatting(
                    scope.get('industry_name') or '行业')).strip()
                subtitle = f"{clean_title} · {points[0]['geography']}市场规模（{points[0]['unit']}）"
                png = render_market_trend_chart(dict(title=title, subtitle=subtitle, points=points,
                                                     sources=_source_refs(ids)))
            elif bars:
                prefix, title = 'market-scale-compare', '中国企业级AI智能体市场规模'
                ids = [publisher['evidence_id']]
                png = render_market_scale_comparison(dict(title=title, bars=bars, sources=
                    '历史估计与预测分列，大于号标示预测门槛。 ' + _source_refs(ids)))
            else:
                bars = _comparison_bars(all_figures, pack['evidence_map'], store.records)
                if bars:
                    prefix, title = 'market-scale-compare', '市场规模多口径对比'
                    ids = [b['evidence_id'] for b in bars]
                    png = render_market_scale_comparison(dict(title=title, bars=bars, sources=
                        '各项采用所列来源的统计口径，不能据此计算跨项增速。 ' + _source_refs(ids)))
                    if png:
                        pack['evidence_map'].update({r['evidence_id']: r for r in store.records if r['evidence_id'] in ids})
        else:
            policy = chapter == 3
            events = (_policy_timeline_events(anchors, corpus_evidence, scope) if policy else
                      _market_timeline_events(anchors, corpus_evidence, prior_policy, scope))
            pack['evidence_map'].update({event['evidence_id']: corpus_evidence[event['evidence_id']]
                                         for event in events if event['evidence_id'] not in pack['evidence_map']})
            if policy:
                anchors['policy_milestones'] = events
                table = spec['required_tables'][0]
                sections = _sections(result['markdown'], spec)
                heading = table['heading']
                sections[heading] = _refresh_policy_excerpt_table(sections[heading], events, corpus_evidence, table)
                pack['evidence_map'].update({eid: corpus_evidence[eid] for eid in REF.findall(sections[heading])
                                             if eid in corpus_evidence and eid not in pack['evidence_map']})
                result['markdown'] = _assemble(chapter, spec, sections)
            ids = [e['evidence_id'] for e in events]
            prefix, title = ('policy-timeline', '重点政策时间线') if policy else ('heat-timeline', '行业热度里程碑')
            heading = spec['subheadings'][3 if policy else 0]
            if len(events) >= 3:
                png = render_timeline_diagram(dict(title=title, events=events, sources=_source_refs(ids)))
        if not png:
            enough = bool(points or bars) if chapter == 4 else len(events) >= 3
            issue = title + ('渲染未完成' if enough else
                             ('缺少三个可比且无冲突的年度点' if chapter == 4 else '缺少三个带明确年月的事件'))
            result['warnings'].append(issue)
            result['gap_ledger'].append(dict(chapter=chapter, heading=heading, issue=issue))
    if png:
        ids = list(dict.fromkeys(ids))
        filename = prefix + '-' + hashlib.sha256(png).hexdigest()[:16] + '.png'
        if asset_dir:
            path = Path(asset_dir) / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(png)
            assets.append(dict(path=str(path), evidence_ids=ids))
        else:
            assets.append(dict(filename=filename, png=png, evidence_ids=ids))
        refs = _source_refs(ids)
        sections = _sections(result['markdown'], spec)
        sections[heading] += '\n\n![' + title + '](' + filename + ')\n\n图示来源 ' + refs
        result['markdown'] = _assemble(chapter, spec, sections)
    return dict(**result, chapter=chapter, store=store, sources=list(library.values()), context_pack=pack,
                model_calls=calls, budget_exhausted=max_calls_per_chapter is not None and calls >= max_calls_per_chapter,
                anchors=anchors, assets=assets, review_stats=initial['stats'], incremental_reviews=rounds, queries=queries)


def run_rolling_chapters(chapters, *, sources, scope, invoke, search_fn=None, emit=None, asset_dir=None, store=None,
                         initial_corpus_llm=True, incremental_corpus_llm=True, max_repairs_per_chapter=10,
                         max_rewrites_per_round=3, max_calls_per_chapter=None):
    store = store if store is not None else IndustryCorpusStore()
    anchors, results, ledger = {}, {}, []
    requested = list(dict.fromkeys(chapters))
    closing = (14, 1, 15, 16)
    chapters = [c for c in requested if c not in closing] + [c for c in closing if c in requested]
    targets = [c for c in chapters if c not in closing and not _scope_note(c, scope)]
    for chapter in chapters:
        result = run_rolling_chapter(chapter, store=store, sources=sources, scope=scope, anchors=anchors,
                                     invoke=invoke, search_fn=search_fn, emit=emit, asset_dir=asset_dir,
                                     initial_corpus_llm=initial_corpus_llm, _corpus_chapters=targets, prior_chapters=results,
                                     incremental_corpus_llm=incremental_corpus_llm, max_repairs_per_chapter=max_repairs_per_chapter,
                                     max_rewrites_per_round=max_rewrites_per_round, max_calls_per_chapter=max_calls_per_chapter)
        sources, anchors = result['sources'], contracts.merge_anchors(anchors, result['anchors'])
        result['anchors'] = anchors
        results[chapter] = result
        ledger.extend(result['gap_ledger'])
    return dict(chapters=results, anchors=anchors, store=store, sources=sources, gap_ledger=ledger)


def _scope_note(chapter, scope):
    if chapter in (8, 9) and scope.get('capital_market') == 'none':
        subject = '融资规模、IPO 与并购交易' if chapter == 8 else '股价走势、估值与机构配置'
        return f'本次研究聚焦产业与经营，资本市场深度分析未纳入研究范围。{subject}需结合交易日期、市场样本与可比口径另行研究。'
    if chapter == 12 and not scope.get('named_companies'):
        return '本次研究未指定单一核心公司主体。代表企业的产业链位置见第 2 章，产品定位与竞争梯队见第 6 章。'
    return ''


def _findings(markdown, count):
    # Start with the chapter conclusion, then sample cited observations from the body.
    parts = markdown.rsplit('### 本章小结', 1)
    ordered = [parts[-1], parts[0]] if len(parts) == 2 else parts
    chosen = []
    for block in ordered:
        for line in block.splitlines():
            line = _normalize_refs(line.strip())
            refs = REF.findall(line)
            if not refs or line.startswith(('|', '#', '!', '图示来源')):
                continue
            # Keep the text next to its own reference. Do not attribute the
            # opening sentence to every source cited later in a long paragraph.
            for match in re.finditer(r'([^。！？\[\]\n]+[。！？]?)\s*((?:\s*\[E-[A-Z0-9-]+\])+)', line):
                sentence = _LEADING_PUNCTUATION.sub('', match[1]).rstrip('。，,；;：: ')
                if (not sentence or len(sentence) > 420 or sentence.endswith(('…', '...'))
                        or re.search(r'现有披露的范围有限|进一步比较需要相同期间', sentence)):
                    continue
                if not sentence.endswith(('！', '？')):
                    sentence += '。'
                finding = sentence + ' ' + _source_refs(REF.findall(match[2]))
                if finding not in chosen:
                    chosen.append(finding)
                if len(chosen) == count:
                    return chosen
    return chosen


def _markdown_table(table, rows):
    def line(cells):
        return '| ' + ' | '.join(str(v).replace('|', '／').replace('\n', ' ').strip() for v in cells) + ' |'
    cols = table['columns']
    return '\n'.join([table['name'], '', line(cols), line(['---'] * len(cols)), *(line(r) for r in rows)])


def _source_index(prior, store):
    known = {r['evidence_id']: r for r in store.records}
    used = {}
    for chapter in sorted(prior):
        if chapter != 15:
            for eid in dict.fromkeys(REF.findall(_normalize_refs(prior[chapter]['markdown'], known))):
                used.setdefault(eid, []).append(chapter)
    rows, missing = [], []
    for eid, chapters in used.items():
        if eid not in known:
            missing.append(eid)
            continue
        r = known[eid]
        rows.append(['['+eid+']', r['source_title'], r['source_tier'], r['source_url'] or r['source_id'],
                     '、'.join(map(str, chapters))])
    return rows, missing


_AGENT_RESEARCH_TOPICS = (
    (2, '中', r'价值分配|毛利率|成本与低回报', '产业链各环节的收入与交付毛利能否在同一业务口径下单列？',
     '查财报分部和项目验收材料，分开记录基础设施、平台订阅及项目交付收入和毛利。'),
    (4, '中', r'历史市场规模|CAGR|规模.{0,12}口径|历史数据', '企业级软件智能体是否有三年以上的同口径历史序列？',
     '向发布方查统计原表和样本边界，统一地域、币种与软硬件范围后再算增速。'),
    (4, '中', r'预测|渗透率|天花板', '长期预测对付费企业数、采购单价及部署节奏有多敏感？',
     '查预测模型假设或分行业采购数据，按金融、政务、工业分别做情景测算。'),
    (5, '中', r'落地率|采购|订单|商业化进展', '已试点企业有多少进入正式部署并续约？',
     '按同一批项目跟踪试点、上线验收与续费，分别登记样本分母、流失原因和观察期。'),
    (6, '中', r'集中度|CR3|CR5|市场份额', '企业级智能体应用能否计算同口径的市场集中度？',
     '收集同地区、同期间、同业务范围的厂商份额，模型服务和云基础设施分开核算。'),
    (7, '中', r'延迟|准确率|性能|运维人力|成本结构|同条件', '固定工作流、自主规划与混合方案在同类任务上的验收成本如何比较？',
     '用相同输入、工具和权限重复执行，记录验收率、人工接管、延迟及总成本。'),
    (8, '中', r'并购|交易', '哪些交易已经公告、交割，且标的属于软件智能体？',
     '查交易双方公告与监管披露，分别核对标的业务、对价、交割日期和交易性质。'),
    (9, '中', r'评级|持仓', '核心标的是否出现可核实的评级或机构配置变化？',
     '对同一标的按期对比基金和公司披露，另查卖方评级发布日期、前后评级及覆盖机构。'),
    (9, '中', r'市盈率|市净率|估值水平|PE/PB/PS', '概念板块与关联指数的估值能否各自形成连续可比序列？',
     '分别下载成分、权重、同日 PE/PB/PS，确认 TTM 或预测口径及负值处理规则。'),
    (10, '高', r'单位经济|部署成本|ROI|标的评估|客户.{0,12}付费', '试点能否形成可续约订单，并覆盖交付和人工复核成本？',
     '核对客户验收、付费续约和回款记录，按单个已验收任务分摊算力、集成和复核成本。'),
    (11, '中', r'任务结果收费|结果计费|单位经济', '结果计费能否在其他垂直行业复制？',
     '查同类合同的结果归因、争议处理与结算周期，和按量或订阅对照单位成本及回款。'),
    (12, '高', r'股权|营收|ARR|客户|供应商|复购', '指定公司能否单列智能体业务收入、续费与客户结构？其股权结论对应哪个法人和日期？',
     '逐一核对官方财报、主体登记与付费客户披露；合同收入、试用权益及集团营收各自记录。'),
    (13, '高', r'权限|监管|安全|合规|影子智能体', '高权限动作能否按场景执行授权、撤回与异常阻断？',
     '核对适用法域和企业权限记录，复验逐次授权、人工接管与操作审计。'),
    (13, '高', r'回款|续融资|资本|供应链|算力成本|预算超支', '预算超支、回款延期或算力涨价时，项目还能维持现有交付多久？',
     '用已签客户合同、应收账款、算力账单和现金余额重算履约期限及暂停条件。'),
)


def _agent_open_gaps(prior, rows):
    manuscript = {ch: result.get('markdown', '') for ch, result in prior.items()}
    open_issues = {}
    for _, ch, question, _ in rows:
        issue = re.sub(r'^.*?：', '', question, count=1)
        if issue in ('独立来源覆盖偏薄', '该节需要补充专属证据与分析'):
            continue
        open_issues.setdefault(ch, []).append(question)
    result = [[priority, chapter, question, method]
              for chapter, priority, pattern, question, method in _AGENT_RESEARCH_TOPICS
              if manuscript.get(chapter) and any(re.search(pattern, issue, re.I) for issue in open_issues.get(chapter, []))]
    if '征求意见稿' in manuscript.get(3, ''):
        result.append(['中', 3, '已列征求意见稿是否形成正式发布文本，生效对象与日期是否变化？',
                       '查发布机关版本公告和正式文本，逐项记录文件状态、适用主体、适用地区及日期。'])
    return result


def _open_gaps(prior, scope=None):
    rows = {}
    for ch, result in prior.items():
        for gap in result.get('gap_ledger', []):
            if gap.get('replacement') or gap.get('status') in ('closed', 'resolved'):
                continue
            issue = REF.sub('', gap.get('issue', '')).strip()
            if not issue or '渲染' in issue:
                continue
            heading = gap.get('heading', '')
            question = f'{heading}：{issue}' if heading else issue
            if META_GAP.search(question) or INTERNAL_KEY.search(question):
                continue
            priority = ('高' if re.search('合规|禁止|监管|风险|安全', question)
                        else '低' if re.search('绘制|时间线|明确年月|观察信号', question) else '中')
            method = {3: '查发布机关原文与施行细则，核对适用地区和主体。', 4: '查机构统计原表，逐项核对年度、分母和单位。',
                      7: '查技术白皮书与同条件测试，复核性能及成本。', 13: '查监管文件与企业披露，交叉验证风险触发条件。'}.get(
                          ch, '核对原始披露的主体与期间，再用独立来源交叉验证。')
            rows[(ch, question)] = [priority, ch, question, method]
    public = list(rows.values())
    if contracts.AGENT.search((scope or {}).get('industry_name', '')) and set(range(2, 14)).issubset(prior):
        public = _agent_open_gaps(prior, public)
    return sorted(public, key=lambda row: ('高中低'.index(row[0]), row[1], row[2]))


def _chapter_enterprise_market(prior, evidence):
    market_notes = [evidence[eid] for eid in dict.fromkeys(REF.findall(prior.get(4, {}).get('markdown', '')))
                    if eid in evidence]
    enterprise, _ = _publisher_market_estimate(market_notes)
    if not enterprise:
        enterprise = next((row for row in market_notes if re.search(r'中国企业级.{0,14}市场规模', row['quote'])
                           and re.search(r'预计(?:会)?达到|预计.{0,14}亿元', row['quote'])), None)
    return market_notes, enterprise


def _summary_decision_sections(prior, evidence):
    risks = _risk_control_rows(evidence.values())
    if len(risks) < 4 or not all(label in prior.get(13, {}).get('markdown', '') for label in risks):
        return {}
    assessment = prior.get(14, {}).get('markdown', '')
    directions = next((rows for _, _, cols, rows in _markdown_tables(assessment.splitlines())
                       if cols[0] == '重点方向'), [])
    directions = {row[0]: row for row in directions}
    signals = (
        ('商业化经营', '看单笔已验收任务的完整成本、预算偏差和回款，防止定制与运维支出吃掉毛利'),
        ('技术工程', '看真实业务流程的接口失败率和人工接管记录，演示通过后仍需做生产验收'),
        ('合规安全', '核对敏感动作的授权留痕、权限撤回和异常阻断记录'),
        ('资本供应链', '看下一笔资金到账时点及现金可用期，验证融资延期后还能否履约'),
    )
    risk_text = '\n\n'.join(f'**{label}**。{signal} {risks[label][-1]}。' for label, signal in signals)
    reference_ids = list(dict.fromkeys(eid for row in directions.values() for eid in REF.findall(row[-1]) if eid in evidence))
    if not reference_ids:
        reference_ids = list(dict.fromkeys(eid for row in risks.values() for eid in REF.findall(row[-1])))
    refs = _source_refs(reference_ids[:4])
    decision = (
        f'目前宜继续核验能明确验收的单一业务流程。先确认业务责任人、对照基线和人工接管方式，'
        f'再用同一批任务验证准确性、交付成本和付款条件 {refs}。\n\n'
        f'只有通过预先约定的验收、授权撤回和异常接管测试，且单位任务成本与合同回款可以核对，才考虑扩大部署。'
        f'若结果无法归因、高风险操作无法阻断，或融资延迟后无法履约，暂停扩围并复核前提'
        f' {_source_refs(list(dict.fromkeys([*reference_ids[:3], *REF.findall(risks["资本供应链"][-1])])))}。')
    summary = {'需关注的核心风险与信号': risk_text, '总体评估与建议': decision}
    _, enterprise = _chapter_enterprise_market(prior, evidence)
    if enterprise:
        summary['核心研究发现'] = (
            '中国企业级智能体市场的预测显示增长空间。判断需求能否兑现，应查同一批买方从试点转到正式验收、'
            f'连续使用及付款的记录 {_source_refs([enterprise["evidence_id"]])}。')
    portability = _portability_findings(evidence.values())
    if portability:
        summary['赛道竞争格局与商业化速览'] = (
            '厂商在配置复用、知识库和接口接入方面的公开能力可以逐项比对。'
            '判断企业级应用市场份额需要统一分母，采购决策可先用同一正常流程及异常样本比较上线和接管条件 '
            + _source_refs(eid for line in portability[:-1] for eid in REF.findall(line)) + '。')
    return summary


def _closing_analysis_sections(prior, evidence, scope):
    assessment = _grounded_evaluation_rows(True, evidence)
    directions = _grounded_evaluation_rows(False, evidence)
    portability = _portability_findings(evidence.values())
    if not assessment or not directions or not portability:
        return {}
    market_notes, enterprise = _chapter_enterprise_market(prior, evidence)
    broad = next((row for row in market_notes if re.search(r'整体市场规模', row['quote'])
                  and re.search(r'消费级', row['quote'])), None)
    if not enterprise:
        return {}
    market_refs = _source_refs(row['evidence_id'] for row in (broad, enterprise) if row)
    demand = ('第4章的广义市场统计包含消费等应用，企业级预测针对较窄的支出范围。'
              if broad and broad['source_id'] != enterprise['source_id'] else
              '第4章的企业级市场规模预测对应特定支出范围。')
    competition_refs = _source_refs(REF.findall(assessment[0][-1] + ''.join(portability[:-1])))
    outcome_ref = _source_refs(REF.findall(assessment[1][-1]))
    delivery_refs = _source_refs(REF.findall(assessment[2][-1]))
    control_refs = _source_refs(list(dict.fromkeys(eid for row in directions for eid in REF.findall(row[-1]))))
    boundary = f"报告范围为{scope.get('geography') or '正文界定区域'}{scope.get('industry_name') or '所研究行业'}"
    if scope.get('excluded_segments'):
        boundary += '，范围排除' + '、'.join(scope['excluded_segments'])
    if scope.get('as_of_date'):
        boundary += '，材料截至' + scope['as_of_date']
    return dict(zip(INDUSTRY_CHAPTER_SPECS[14]['subheadings'], [
        f'行业有继续验证的商业空间，近期判断宜落在目标客户有没有可重复、可收费的业务任务。'
        f'{demand}预算评估应使用目标客户群的采购数据，市场预测可作为情景输入 {market_refs}。\n\n'
        f'优先筛选高频、结果可量化并且已有业务记录可作对照的流程。记录试点前的人工处理量和成本，'
        f'再比较上线后的任务完成、人工复核和实际付费。若只有流量或试用增长，商业吸引力仍待客户验收和付款验证；'
        f'若同一流程能跨周期稳定交付，并按预先约定的结果结算，才有依据评估复制空间 {outcome_ref}。',
        f'供应商比较应分别考察模型服务能力和企业流程交付能力。应用侧还取决于知识库、接口、权限和客户流程能否接入。'
        f'公开文档显示，导入工作流或复用应用配置后，仍可能需要重配部分依赖。'
        f'选型时可让候选方处理同一流程和异常样本，同时记录首次上线及切换时的重配工时，据此比较持续交付能力 {competition_refs}。\n\n'
        f'合同中应列出知识库、工作流定义、接口凭据和日志的责任归属，以及退出时可交接的材料。'
        f'交接文件可导出之后，还要校验接手方能否重建权限及回滚路径。'
        f'当两个供应商都能给出正常结果时，真实环境里的异常恢复和人工接管才有助于识别差异 {delivery_refs}。',
        f'建议按业务影响分阶段放开权限。先验证输入与结果可追溯的单一流程，在低权限环境中和现有流程并行比对；'
        f'接口失效时应能停止执行并由指定人员接手。任务完成只是第一道验收，'
        f'还需检查错误结果能否追回，以及授权撤销后是否仍会触发外部动作。'
        f'扩围前再结合合同验证成本、回款和履约资源，避免把试点效果直接外推到其他流程 {control_refs}。\n\n'
        f'对需要按结果收费的服务，在试点前约定哪些结果可以归因、谁负责确认及何时付款。'
        f'如试点依赖临时人工补救或难以分清服务贡献，继续保留原流程，待新的验收记录支持后再讨论扩张 {outcome_ref}。\n\n'
        f'签订正式合同时，应在验收表把任务技术完成、客户业务确认与应收到账分为三个时点，分别记下责任人。'
        f'把人工兜底、返工及复核工时计入已验收任务的成本，再与实际回款比较。'
        f'未达约定的结果应记录争议原因和补救期限，明确重测、延期结算及中止的条件 {outcome_ref}。',
        f'{boundary}。广义市场规模、企业级需求预测和MaaS份额各有统计分母，'
        f'不宜据此给全部智能体厂商排名或计算统一CR3/CR5。'
        f'本章以目标需求、可复用交付和可验证的风险控制作定性判断。'
        f'缺少同一流程的迁移工时、验收记录和合同结算数据时，推进优先级应按所列条件重新确认 {market_refs} {competition_refs}。',
        f'先用可回退的生产试点验证任务完成、异常接管和单位任务成本，再决定是否增加流程范围。'
        f'通过同一口径的业务验收、授权测试和结算核对，才支持进一步推广。'
        f'结果不能归因、风险动作不能阻断或团队无法保障持续履约时，应暂停扩围并明确需要重新验证的环节 {control_refs}。',
    ]))


def _closing_chapter(chapter, scope_note, prior, anchors, store, scope, invoke, emit):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    if scope_note:
        return f"## {chapter}. {spec['title']}\n\n### 本章小结\n\n{scope_note}", []
    warnings = []
    if chapter in (15, 16):
        if chapter == 15:
            rows, missing = _source_index(prior, store)
            warnings = ['来源索引缺少 ' + k for k in missing]
        else:
            rows = _open_gaps(prior, scope)
        table = spec['required_tables'][0]
        body = _markdown_table(table, rows)
        if not rows:
            body += '\n\n' + ('已成稿章节尚无可列示引文。' if chapter == 15 else '现有章节未登记尚待核验的研究问题。')
        return _assemble(chapter, spec, {table['heading']: body}), warnings

    digests = {ch: _findings(c['markdown'], 5 if chapter == 14 else 3) or [(_scope_note(ch, scope) or BOUNDARY)]
               for ch, c in sorted(prior.items()) if 2 <= ch <= (14 if chapter == 1 else 13)}
    known = {r['evidence_id']: r for r in store.records}
    prior_all_cited = {eid for _, body in _prior_bodies(prior) for eid in REF.findall(_normalize_refs(body, known))}
    store_evidence = {eid: row for eid, row in known.items() if eid in prior_all_cited}
    cited = {eid for items in digests.values() for item in items for eid in REF.findall(item)}
    digest_evidence = {eid: row for eid, row in known.items() if eid in cited}
    evidence = store_evidence | digest_evidence
    tables = {t['heading']: t for t in spec['required_tables']}
    decision_sections = _summary_decision_sections(prior, evidence) if chapter == 1 else {}
    evaluation_request = ('全章正文2200–3200字，围绕事实、机制、制约和推进条件展开。'
                          '按 tables 的位置、名称和列定义输出两张标准四列 Markdown 表格，含表头、分隔行和数据行。'
                          '每表3–5行，单元格最多60字，末列附方括号格式证据编号 [E-...]。'
                          '第一张按评价维度给判断；第二张按具体应用方向列可执行的核验条件，每行条件不同。'
                          '不同统计范围的市场份额不得概括成全行业集中度。'
                          if chapter == 14 else
                          '核心研究发现提炼证据对商业验证的意义，不复述章节原句或罗列政策名称、数字。'
                          '风险小节概括第13章中主要风险及各自可监测信号。建议小节给出优先动作及继续或停止的核验条件，'
                          '以第10、11、14章的证据为约束。行业概况与竞争格局已在前面小节覆盖。')
    instruction = ('按 headings 原样返回 JSON {sections:{小节标题:正文}}。综合前序各章，保留结论依据、适用范围与句末引文。'
                   '不补造评分、数字或新事实。仅引用 evidence 中的编号。资本市场与企业分析遵循 scope。'
                   '正文不出现字段名称、内部校验声明或其他占位标记。')
    payload = dict(chapter=chapter, headings=spec['subheadings'], tables=tables, scope=scope, chapters=digests,
                   anchors=_chapter_anchors(chapter, anchors),
                   evidence={eid: r['quote'][:420] for eid, r in digest_evidence.items()},
                   source_titles={eid: r.get('source_title', '')[:100] for eid, r in digest_evidence.items()})
    closing_analysis = _closing_analysis_sections(prior, evidence, scope) if chapter == 14 else {}
    reply = ({'sections': closing_analysis} if closing_analysis else
             model_json(invoke, 'industry_report_summary', evaluation_request + instruction, payload, emit))
    proposed = reply.get('sections', {})
    proposed = ({h: proposed[h] for h in spec['subheadings'] if isinstance(proposed.get(h), str) and proposed[h].strip()}
                if isinstance(proposed, dict) else {})
    if chapter == 14 and len(spec['subheadings']) - len(proposed) >= 2:
        compact = dict(payload, tables={}, evidence={eid: quote[:260] for eid, quote in payload['evidence'].items()})
        revised = model_json(invoke, 'industry_report_summary',
            '只写各节正文，共1800–2600字，不输出表格。' + instruction, compact, emit).get('sections', {})
        if isinstance(revised, dict):
            proposed.update({h: revised[h] for h in spec['subheadings']
                             if isinstance(revised.get(h), str) and revised[h].strip()})
    sections = {}
    financing = prior.get(8, {}).get('markdown', '')
    financing_cases = _financing_table_cases(financing)
    prior_financing = [series for line in financing.splitlines()
                       for sentence in _sentences(line) if (series := _financing_series(sentence))]
    fallback_headings = set()
    matrix_facts = set()
    seen_tables = set(_table_signatures(body for _, body in _prior_bodies(prior)))
    preferences = ([(4, 5, 8, 9), (2, 6, 7), (13, 3, 12), (), (10, 11)] if chapter == 14
                   else [(), (4, 5, 7), (6, 2), (13, 3, 11), (14, 10, 11)])
    for h, preferred in zip(spec['subheadings'], preferences):
        body = _clean(decision_sections.get(h, proposed.get(h, '')), evidence).strip()
        body = re.sub(r'\[(?:scope|evidence|source)\]', '', body, flags=re.I)
        body = re.sub(r'[^。！？\n|]*未编造(?:任何)?(?:新事实|数据|评分)[^。！？\n|]*[。！？]?', '', body)
        body = _strip_duplicate_tables(body, [tables[h]] if h in tables else [], seen_tables)
        if chapter == 14:
            # Reject only the offending paragraph or table row; keep the rest of the synthesis.
            body = '\n\n'.join('\n'.join(line for line in block.splitlines() if _evaluation_supported(line, evidence))
                               if '|' in block else block for block in re.split(r'\n\s*\n', body)
                               if '|' in block or _evaluation_supported(block, evidence)).strip()
        else:
            paragraphs = []
            for block in re.split(r'\n\s*\n', body):
                sentences = list(_sentences(block))
                supported = [s for s in sentences if not _unsupported_numbers(s, evidence)
                             and _shared_metric_chapter(s) not in ({5, 6} & prior.keys())
                             and set(REF.findall(s)) <= evidence.keys()]
                if supported:
                    paragraphs.append(block if len(supported) == len(sentences) else ' '.join(supported))
            body = '\n\n'.join(paragraphs)
        if (not body or re.search(r'(?m)^#', body) or not REF.search(body)
                or set(REF.findall(body)) - evidence.keys()
                or (chapter == 14 and any(_unsupported_numbers(line, evidence) for line in body.splitlines()))):
            fallback_headings.add(h)
            if preferred:
                candidates = {}
                for ch in preferred:
                    eligible = [item for item in digests.get(ch, []) if REF.search(item)
                                and set(REF.findall(item)) <= evidence.keys()
                                and (h != '需关注的核心风险与信号' or _RISK.search(item))
                                and _shared_metric_chapter(item) not in ({5, 6} & prior.keys())
                                and (chapter != 14 or _evaluation_supported(item, evidence))]
                    candidates.update(dict.fromkeys(eligible[:5 if chapter == 14 else 1]))
                body = ''
                for item in candidates:
                    if len(body) + len(item) <= (680 if chapter == 14 else 1200):
                        body += ('\n\n' if body else '') + item
                body = body or BOUNDARY
            elif chapter == 1:
                body = '本报告围绕' + str(scope.get('industry_name') or '本行业') + '，梳理产业链、需求、竞争与风险，结论适用于各章列明的地区与期间。'
            else:
                body = '行业判断以各章引用的统计范围和披露期间为界。缺少统一样本与评分权重时，仅作定性评价。'
        if chapter == 14 and h == spec['subheadings'][3]:
            body = re.sub(r'行业集中度CR3/CR5的具体数值需结合二级市场表现综合研判[^。]*。(?:\s*' + REF.pattern + r')*',
                          SHARE_BOUNDARY, body)
        if h in tables:
            matrix_invoke = None if closing_analysis else invoke
            body = _evaluation_table(body, tables[h], digests, evidence, matrix_facts, matrix_invoke, emit, scope)
        if prior_financing or financing_cases:
            distinct = _keep_section_financing_facts(body, prior_financing, financing_cases)
            if distinct != body:
                body = distinct or '一级市场融资统计及期间口径见第8章。'
        if chapter == 1:
            body = _remove_stage_preamble(body)
        sections[h] = _clean_prose(REF.sub(lambda m: m[0] if m[1] in evidence else '', body))
        seen_tables.update(_table_signatures((sections[h],)))
    if 5 in prior:
        _align_office_visits(sections, chapter, evidence)
    _scope_cost_survey(sections, chapter, evidence)
    markdown = _assemble(chapter, spec, sections)
    if chapter == 14:
        # Reduce at paragraph boundaries; a citation and its statement stay together.
        while len(markdown) > 4000:
            removable = []
            for h, text in sections.items():
                paragraphs = text.split('\n\n')
                prose = [(len(p), h, i) for i, p in enumerate(paragraphs)
                         if '|' not in p and not any(t['name'] in p for t in tables.values())]
                if len(prose) > 1:
                    removable.extend(prose)
            if not removable:
                shorter = []
                for h, text in sections.items():
                    for i, paragraph in enumerate(text.split('\n\n')):
                        if '|' in paragraph or any(t['name'] in paragraph for t in tables.values()):
                            continue
                        sentences = list(_sentences(paragraph))
                        reduced = ' '.join(sentences[:-1])
                        if len(reduced) >= 140 and REF.search(reduced):
                            shorter.append((len(paragraph), h, i, reduced))
                if not shorter:
                    break
                _, h, i, reduced = max(shorter)
                paragraphs = sections[h].split('\n\n')
                paragraphs[i] = reduced
            else:
                _, h, i = max(removable)
                paragraphs = sections[h].split('\n\n')
                paragraphs.pop(i)
            sections[h] = '\n\n'.join(paragraphs)
            markdown = _assemble(chapter, spec, sections)
    if chapter == 14 and len(markdown) < 2500:
        for h, preferred in zip(spec['subheadings'], preferences):
            if h not in fallback_headings:
                continue
            for ch in preferred:
                for finding in digests.get(ch, []):
                    if (len(markdown) < 2500 and finding not in markdown and REF.search(finding)
                            and set(REF.findall(finding)) <= evidence.keys() and _evaluation_supported(finding, evidence)):
                        sections[h] += '\n\n' + finding
                        markdown = _assemble(chapter, spec, sections)
    if chapter == 14 and not 2500 <= len(markdown) <= 4000:
        warnings.append(f'综合评估篇幅为{len(markdown)}字符，目标2500–4000；保留可核验内容。')
    return _clean(markdown, evidence), warnings


def _evaluation_supported(body, evidence):
    for line in body.splitlines():
        claim = REF.sub('', line)
        if re.search(r'\[\s*E-', claim, re.I):
            return False
        ids = set(REF.findall(line))
        if (_unsupported_numbers(line, evidence) or ids - evidence.keys()
                or _shared_metric_chapter(line) in (5, 6)):
            return False
        if SHARE_FACT.search(claim) and any(_shared_metric_chapter(evidence[eid]['quote']) == 6 for eid in ids):
            return False
        if re.search(r'(?:综合评分|吸引力评分|星级评级)\s*(?:为|[：:]|达|\d)|(?:[一二三四五1-5]星级|[★☆]{2,})', claim):
            return False
    return True


def _evaluation_dimension(label):
    for name, terms in (
        ('市场成长性', r'规模|成长|增长|渗透'),
        ('竞争格局', r'供给|竞争|格局|集中|迁移壁垒'),
        ('交付与治理', r'技术|工程|交付|合规|治理|风险'),
        ('商业化进程', r'商业化|商业模式|计费|变现'),
    ):
        if re.search(terms, label):
            return name
    return _normalized(label)


def _grounded_evaluation_rows(assessment, evidence):
    controls = _risk_control_rows(evidence.values())
    outcomes = next((record for record in evidence.values()
                     if _OUTCOME_PRICING.search(record['quote'])
                     and re.search(r'效果归因|贡献.{0,6}衡量|结果.{0,6}量化', record['quote'])), None)
    if not outcomes or not all(label in controls for label in ('技术工程', '合规安全')):
        return []
    outcome_ref = _source_refs([outcomes['evidence_id']])
    engineering, governance = controls['技术工程'], controls['合规安全']
    if assessment:
        market = next((row for row in _explicit_vendor_shares(evidence)
                       if re.search('中国.*MaaS', row[0], re.I)), None)
        if market:
            competition = ['竞争格局', '国内模型即服务有明确的头部厂商份额统计',
                           '模型服务与最终智能体应用属于不同市场，厂商覆盖范围也不同',
                           '用相同地区、期间和应用收入核对厂商份额 ' + market[-1]]
        else:
            portability = _portability_findings(evidence.values())
            if not portability:
                return []
            competition = ['竞争格局', '公开产品说明可用于比较配置复用和外部依赖',
                           '可导出的配置范围和真实任务的切换工作量需要分别验证',
                           '按同一业务流程比较交接资料、重配工时与重复验收 ' + _source_refs(
                               eid for line in portability[:-1] for eid in REF.findall(line))]
        return [
            competition,
            ['商业化进程', '按结果计费先适用于容易衡量服务贡献的场景',
             '效果归因与验收口径尚未统一，收入兑现取决于双方认可的业务结果',
             '核对合同的归因基线、验收记录和回款 ' + outcome_ref],
            ['交付与治理', '生产验收需同时确认多系统适配与高权限动作控制',
             '系统适配差异和授权边界决定复杂流程能否稳定执行',
             '核验真实工作流的异常接管和权限撤回 ' + _source_refs(REF.findall(engineering[-1] + governance[-1]))],
        ]
    return [
        ['跨系统业务自动化', '优先在能核查数据和接口责任的单一流程做生产试点',
         '演示环境的适配表现不能推知真实链路中各系统的异常处理效果',
         '按同一任务回放验证接口失败、数据一致性和人工接管 ' + engineering[-1]],
        ['结果计费服务', '先验证结果可以明确归因、业务量可以持续观察的服务',
         '基线不清或服务商承担较多前期投入时，合同收益与回款可能不一致',
         '试点合同先约定归因基线、结果验收方法和争议处理 ' + outcome_ref],
        ['高权限业务流程', '试点权限范围与审计范围应先于自动执行范围扩张',
         '涉及敏感数据与外部写入时，越权影响会传递到下游业务系统',
         '测试逐次授权、权限撤销和异常阻断，复核可回溯的操作日志 ' + governance[-1]],
    ]


def _evaluation_table(body, table, digests, evidence, used=None, invoke=None, emit=None, scope=None):
    used = set() if used is None else used
    body = _normalize_refs(body, evidence)
    lines = body.splitlines()
    cols = table['columns']
    prose = '\n'.join(line for line in lines if not line.strip().startswith('|') and table['name'] not in line).strip()
    assessment = cols[0] == '评估维度'
    grounded = _grounded_evaluation_rows(assessment, evidence)
    chapters = (4, 6, 7, 13, 5) if assessment else (10, 12, 5, 7, 6)
    for attempt in range(2 if invoke else 1):
        if attempt:
            excerpts = [prose, *(finding for ch in chapters for finding in digests.get(ch, ()))]
            preferred = list(dict.fromkeys(eid for text in excerpts for eid in REF.findall(text) if eid in evidence))
            ordered = list(dict.fromkeys([*preferred, *evidence]))[:16]
            selected = [dict(evidence[eid], quote=evidence[eid]['quote'][:720]) for eid in ordered]
            generated = _synthesize_contract_table(14, table, selected, scope, invoke, emit, verified_body=prose)
            lines = (prose + '\n\n' + generated).strip().splitlines()
        for start, _, header, data in _markdown_tables(lines):
            if [c.strip('*').strip() for c in header] != cols or not data or len(data) > 5:
                continue
            facts = {_normalized(cell) for row in data for cell in row[1:3]}
            labels = {_evaluation_dimension(row[0]) if assessment else _normalized(row[0]) for row in data}
            checks = {_normalized(REF.sub('', row[-1])) for row in data}
            if (len(labels) != len(data) or any(len(label) > 34 for label in labels)
                    or len(data) > 1 and len(checks) != len(data)
                    or grounded and (len(data) < 3 or any(len(check) < 8 for check in checks))):
                continue
            if not facts & used and all(REF.search(row[-1]) and _evaluation_supported(' | '.join(row), evidence)
                                        and not re.search(r'扩展条件仍需单独验证|驱动强度仍待同口径验证', row[2]) for row in data):
                used.update(facts)
                if table['name'] not in lines:
                    lines[start:start] = [table['name'], '']
                return '\n'.join(lines)
    if grounded:
        used.update(_normalized(cell) for row in grounded for cell in row[1:3])
        return prose + '\n\n' + _markdown_table(table, grounded)
    dimensions = [('风险敞口', r'风险|监管|断供|违规'), ('市场成长性', r'市场规模|增长率|渗透率|增速'),
                  ('竞争格局', r'竞争|份额|集中度|梯队'), ('技术成熟度', r'研发|技术|工程|模型|良率'),
                  ('商业化进程', r'订单|商业化|签约|交付|客户|收入|验收|收费')]
    rows = []
    labels = set()
    for ch in chapters:
        findings = [s for s in digests.get(ch, []) if REF.search(s) and set(REF.findall(s)) <= evidence.keys()
                    and _normalized(s) not in used and _evaluation_supported(s, evidence)]
        if not assessment:
            findings = [s for s in findings if re.search(r'落地|商业化|交付|客户|定价|验收|收费|订单|签约|试点|部署|产品', s)]
        if not findings:
            continue
        for fact in findings:
            if assessment:
                label = next((name for name, pattern in dimensions if re.search(pattern, fact)), '行业发展条件')
            else:
                label = next((name for k in REF.findall(fact) for name in
                              [*evidence[k].get('segments', []), *evidence[k].get('companies', [])] if name in fact),
                             {5: '产品落地', 6: '竞争定位', 7: '技术应用', 10: '细分赛道拓展', 12: '重点企业业务'}[ch])
            if label not in labels:
                break
        else:
            continue
        refs = ' '.join('['+k+']' for k in REF.findall(fact))
        pattern = r'驱动|需求|制约|瓶颈|价格|成本' if assessment else r'尚需|风险|限制|瓶颈|依赖|约束'
        detail = next((s for s in findings if s != fact and re.search(pattern, s)
                       and set(REF.findall(s)).intersection(REF.findall(fact))), '')
        if detail:
            refs = ' '.join('['+k+']' for k in dict.fromkeys(REF.findall(fact + detail)))
        else:
            detail = '驱动强度仍待同口径验证' if assessment else '扩展条件仍需单独验证'
        boundary = '限于所引主体、业务范围与披露期间' if assessment else '推广前需核实同场景订单与验收条件'
        rows.append([label, _table_excerpt(_LEADING_PUNCTUATION.sub('', REF.sub('', fact)).strip(), 60),
                     _table_excerpt(_LEADING_PUNCTUATION.sub('', REF.sub('', detail)).strip(), 60), boundary + ' ' + refs])
        if len(rows) > 1 and len(_markdown_table(table, rows)) > 950:
            rows.pop()
            break
        labels.add(label)
        used.update(_normalized(s) for s in (fact, detail))
    if not rows:
        refs = [k for ch in chapters for fact in digests.get(ch, []) for k in REF.findall(fact) if k in evidence]
        limits = (['研究范围', '缺少可比事实', '驱动强度有待验证', '取得同范围原始披露后再作判断']
                  if assessment else ['商业化推广', '缺少独立可比的进度披露', '优先级有待验证', '核对同一产品范围的订单与验收期间'])
        limits[-1] = (limits[-1] + ' ' + _source_refs(refs[:1])).strip()
        rows.append(limits)
    return prose + '\n\n' + _markdown_table(table, rows)


def assemble_full_rolling_report(rolling_result, *, scope=None):
    try:
        from .report_agents.industry_template import validate_report_template
    except ImportError:
        from report_agents.industry_template import validate_report_template
    chapters = rolling_result['chapters']
    missing = [ch for ch in range(1, 17) if ch not in chapters]
    if missing:
        raise ValueError(f'缺少待装配章节 {missing}')
    texts = {ch: chapters[ch]['markdown'].strip() for ch in range(1, 17)}
    markdown = '\n\n'.join(texts.values())
    validation = validate_report_template(markdown, scope=scope)
    refs = [eid for ch, body in texts.items() if ch != 15 for eid in SPACED_REF.findall(body)]
    indexed = set(re.findall(r'(?m)^\|\s*\[(E-[A-Z0-9-]+)\]\s*\|', texts[15]))
    known = {r['evidence_id'] for r in rolling_result['store'].records}
    valid = known & indexed
    images = re.findall(r'!\[[^\]\n]*\]\(([^)\n]+)\)', markdown)
    return dict(markdown=markdown, validation=validation, structure_passed=validation['structure_passed'],
                total_chars=len(markdown), chapter_chars={ch: len(v) for ch, v in texts.items()},
                table_count=len(re.findall(r'(?m)^\s*\|(?:\s*:?-{3,}:?\s*\|)+\s*$', markdown)),
                images=images, citation_closure_rate=sum(eid in valid for eid in refs)/len(refs) if refs else 1.0,
                missing_evidence_ids=sorted(set(refs)-valid), total_calls=sum(c['model_calls'] for c in chapters.values()))
