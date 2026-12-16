"""Chapter research contracts and evidence-backed supply-chain anchors."""
import re

try:
    from .report_agents.industry_template import INDUSTRY_REPORT_OUTLINE
except ImportError:
    from report_agents.industry_template import INDUSTRY_REPORT_OUTLINE


def _table(name, heading, columns, condition=None):
    return dict(name=name, heading=heading, columns=columns.split('｜'), condition=condition)


INDUSTRY_CHAPTER_SPECS = {
    i: dict(chapter=i, title=title, requirements=list(requirements),
            subheadings=[title, '本章小结'], required_tables=[], optional_visuals=[],
            anchor_role=None, target_chars=(3000, 6000), patterns={},
            search_budget=dict(max_rounds=1, max_queries_per_round=3, max_new_sources=8))
    for i, (title, requirements) in enumerate(INDUSTRY_REPORT_OUTLINE, 1)
}

CHAIN = ['行业分类、定义内涵与核心边界', '代表产品形态与核心应用领域', '产业链上下游全景图谱与结构剖析',
         '产业链各环节代表企业、价值分配与毛利率水平', '产业链核心瓶颈环节研判', '本章小结']
PLAYERS = ['玩家分层与竞争梯队全景', '市场集中度（CR3/CR5）与份额格局核验', '波特五力竞争机制剖析',
           '行业核心竞争力与护城河研判', '本章小结']
SHARE = r'份额|市占率|排名|CR[35]|集中度'
COMPETITION_ROLE = re.compile(
    r'基础模型与算力底座|平台型生态入口|垂直场景应用|基础模型|算力底座|开发平台|应用平台|生态入口|'
    r'垂直应用|头部链主|头部厂商|腰部专业(?:厂商)?|腰部厂商|初创创新(?:企业)?|初创企业|海外巨头')
INDUSTRY_CHAPTER_SPECS[2].update(
    subheadings=CHAIN, anchor_role='producer', optional_visuals=['industry_chain_diagram'],
    search_budget=dict(max_rounds=1, max_queries_per_round=5, max_new_sources=12),
    patterns=dict(zip(CHAIN, [r'定义|分类|边界|是指|细分', r'产品|应用|用于|面向',
                              r'上游|中游|下游', r'公司|企业|厂商|毛利率|价值分配', r'瓶颈|短缺|受制|约束'])),
    required_tables=[_table('产业链环节与代表企业对照表', CHAIN[3],
                            '产业链环节｜核心产品/功能｜代表企业｜价值分配/毛利率水平｜核验边界与来源')])
INDUSTRY_CHAPTER_SPECS[6].update(
    subheadings=PLAYERS, anchor_role='consumer',
    search_budget=dict(max_rounds=2, max_queries_per_round=4, max_new_sources=15),
    patterns=dict(zip(PLAYERS, [r'企业|公司|厂商|梯队|玩家|客户|订单|交付|商业化|' + COMPETITION_ROLE.pattern, SHARE,
                                r'议价|竞争|替代|进入者|供应商|采购', r'壁垒|专利|优势|成本|护城河|认证'])),
    required_tables=[_table('玩家分层与竞争梯队矩阵表', PLAYERS[0],
                            '竞争梯队｜代表企业｜核心产品/平台定位｜客户与商业化进展｜核心优劣势｜来源'),
                     _table('市场集中度与份额核验表', PLAYERS[1],
                            '市场范围｜企业/指标｜份额或排名｜统计口径与期间｜来源', 'share')])


def extract_chapter2_anchors(records, draft_markdown, invoke=None):
    try:
        from .industry_corpus import is_company_name, model_json
    except ImportError:
        from industry_corpus import is_company_name, model_json
    records = [r for r in records if not r.get('is_shell_noise') and r.get('source_tier') != 'toc_shell_low_value']
    layers, companies, segments, routes, bottlenecks = {}, {}, [], [], []
    name = next((r['industry_name'] for r in records if r.get('industry_name')), '')
    for r in records:
        if not name:
            definition = re.search(r'(?:^|[。；\n])([\w-]{2,24}?)行业(?:是指|指的是|包括)', r['quote'])
            if definition:
                name = definition[1]
        for clause in re.split(r'[；;。！？\n]|[，,、]\s*(?=(?:上游|中游|下游)\s*[:：—-])', r['quote']):
            clause = clause.strip()
            if not clause:
                continue
            position = re.match(r'(?:产业链\s*)?(上游|中游|下游)(?!的)', clause)
            layer = position[1] if position else ''
            if layer:
                layers.setdefault(layer, []).append(clause)
            local = [s for s in r.get('segments', []) if s in clause]
            local += re.findall(r'(?:细分赛道|细分领域|细分环节)[为是：:]\s*([\w-]{2,20})', clause)
            enumerated = re.search(r'(?:细分为|可分为|细分赛道包括)([\w、和及与-]{2,80})', clause)
            if enumerated:
                local.extend(s for s in re.split('[、和及与]', enumerated[1]) if 1 < len(s) <= 20)
            segments.extend(local)
            routes.extend(re.findall(r'(?:技术路线[为：:]|采用)([\w-]{2,20}?)(?:路线|工艺|技术)', clause))
            if re.search(r'瓶颈|受制|短缺', clause):
                bottlenecks.append(clause)
            for entity in r.get('companies', r.get('entities', [])):
                if is_company_name(entity) and entity in clause:
                    tier = re.search(r'头部|腰部|初创|海外巨头', clause)
                    key = (entity, layer)
                    companies.setdefault(key, dict(name=entity, layer=layer, segment=next(iter(local), ''),
                                                   tier_hint=tier[0] if tier else ''))
    anchors = dict(industry_name=name, sub_segments=list(dict.fromkeys(segments)), chain_layers=layers,
                   representative_companies=list(companies.values()), key_bottlenecks=list(dict.fromkeys(bottlenecks)),
                   tech_route_terms=list(dict.fromkeys(routes)))
    if invoke and records:
        brief_anchors = dict(
            industry_name=anchors['industry_name'],
            sub_segments=anchors['sub_segments'][:12],
            representative_companies=anchors['representative_companies'][:15],
            key_bottlenecks=[b[:140] for b in anchors['key_bottlenecks'][:8]],
            tech_route_terms=anchors['tech_route_terms'][:10],
        )
        quote_budget, quotes = 0, []
        for r in records:
            q = r['quote'][:280]
            if quote_budget + len(q) > 7500:
                break
            quotes.append(q)
            quote_budget += len(q)
        answer = model_json(invoke, 'industry_chapter2_anchors',
                            '提炼产业链锚点，可结合多句原文及产业链上下文。沿用结构，企业或品牌名称必须逐字出现在原文。',
                            dict(anchors=brief_anchors, draft=draft_markdown[:5000], quotes=quotes))
        for key in ('sub_segments', 'key_bottlenecks', 'tech_route_terms'):
            for term in answer.get(key, []) if isinstance(answer.get(key), list) else []:
                if isinstance(term, str) and term and any(term in r['quote'] for r in records) and term not in anchors[key]:
                    anchors[key].append(term)
        for item in answer.get('representative_companies', []) if isinstance(answer.get('representative_companies'), list) else []:
            if not isinstance(item, dict) or not item.get('name'):
                continue
            fields = {k: item.get(k, '') for k in ('name', 'layer', 'segment', 'tier_hint')}
            if (all(isinstance(x, str) for x in fields.values()) and is_company_name(fields['name'])
                    and fields['layer'] in ('', '上游', '中游', '下游')
                    and any(fields['name'] in r['quote'] for r in records)):
                for key in ('segment', 'tier_hint'):
                    supported = fields[key] in draft_markdown or any(fields[key] in r['quote'] for r in records)
                    if not supported:
                        fields[key] = ''
                companies[(fields['name'], fields['layer'])] = fields
        anchors['representative_companies'] = list(companies.values())
    return anchors


POLICY = ['国家级顶层规划、专项行动与行业标准体系', '重点省市产业规划、补贴准入与园区基金支持',
          '政策风险识别（监管收紧、出口管制与合规边界）', '近期行业重点政策文件原文摘编', '政策基调与监管方向综合研判', '本章小结']
MARKET = ['近3-5年历史市场规模与CAGR增速核验', '未来5-10年市场规模分场景预测与多机构口径对比',
          '行业增长核心驱动因素与制约因素剖析', '行业天花板与发展阶段研判', '本章小结']
HEAT = ['市场环境催化与关键里程碑事件复盘', '商业化进展、终端需求变化与景气度趋势',
        '政策驱动逻辑（顶层设计、监管突破与地方配套）', '资本关注核心逻辑与赛道热度可持续性研判', '本章小结']

for chapter, headings, patterns, table in [
    (3, POLICY, [r'顶层|专项行动|国家|规划|意见|标准', r'省|市|地方|园区|基金|补贴', r'风险|监管|管制|合规|审查|安全',
                 r'《[^》]+》|印发|施行|摘录', r'政策基调|监管方向|趋严|鼓励|规范发展'],
     _table('重点政策文件汇总与摘编表', POLICY[3], '发布机构｜政策文件名称｜发布/施行日期｜核心条款/支持或约束要点｜适用范围与来源')),
    (4, MARKET, [r'市场规模|CAGR|复合增速|历史规模', r'未来|预计|预测|情景', r'驱动|催化|降本|需求|制约|瓶颈',
                 r'天花板|渗透率|验证|量产|规模化商用'],
     _table('多机构市场规模与增长预测口径对照表', MARKET[1], '发布机构/来源｜统计范围与地域｜基准年/目标年份｜规模数值与增速(CAGR)｜性质(历史/预测)与核验边界｜来源')),
    (5, HEAT, [r'里程碑|发布|突破|标志性|签约|投产', r'商业化|订单|交付|落地|需求|景气', r'政策|顶层设计|试点|地方配套',
               r'融资|估值|资本|可持续|过热'],
     _table('行业热度催化里程碑与驱动因素核验表', HEAT[0], '时间节点｜催化维度｜核心事件/进展｜热度传导机制与影响｜来源'))]:
    INDUSTRY_CHAPTER_SPECS[chapter].update(subheadings=headings, patterns=dict(zip(headings, patterns)),
        required_tables=[table], optional_visuals=['market_trend_chart' if chapter == 4 else 'timeline_diagram'],
        anchor_role='consumer_producer' if chapter == 5 else 'producer',
        search_budget=dict(max_rounds=1, max_queries_per_round=4, max_new_sources=10))


def merge_anchors(existing_anchors, chapter_anchors):
    from copy import deepcopy
    result = deepcopy(existing_anchors or {})
    for key, value in chapter_anchors.items():
        if isinstance(value, dict):
            result[key] = merge_anchors(result.get(key), value)
        elif isinstance(value, list):
            items = result.setdefault(key, [])
            for item in value:
                if item not in items:
                    items.append(deepcopy(item))
        elif value or key not in result:
            result[key] = value
    return result


def _clauses(records):
    for row in records:
        if row.get('is_shell_noise') or row.get('source_tier') == 'toc_shell_low_value':
            continue
        for text in re.split(r'[。；;\n]', row['quote']):
            if text.strip():
                yield row, text.strip()


MONTH = re.compile(r'(?<!\d)20\d{2}年(?:0?[1-9]|1[0-2])月')
POLICY_DATE = r'20\d{2}年\s*\d{1,2}月(?:\s*\d{1,2}日)?'
EFFECTIVE_ARTICLE = re.compile(
    r'第[一二三四五六七八九十百零\d]+条\s*本(?:规定|办法|条例|细则|法)自\s*('
    + POLICY_DATE + r')起(?:施行|实施|生效)')


def _milestone(row, text):
    dates = {f'{m[:5]}{int(m[5:-1]):02d}月' for m in MONTH.findall(text)}
    if not dates:
        if not re.search(r'发布|公布|印发|颁布|出台|通过|征求意见', text):
            return None
        metadata = ' '.join([row.get('source_title') or '', row.get('source_url') or ''])
        dates = {f'{year}年{int(month):02d}月' for year, month in re.findall(
            r'(?<!\d)(20\d{2})(?:年|[-/])?(0[1-9]|1[0-2]|[1-9](?=月))(?:月|(?!\d))', metadata)}
        years = set(re.findall(r'(20\d{2})年', text))
        if years and {date[:4] for date in dates} != years:
            return None
    if len(dates) == 1 and len(text) <= 240:
        date = dates.pop()
        return dict(date=date, event=clean_milestone_event(text, date), evidence_id=row['evidence_id'])


_POLICY_TITLE = re.compile(r'《[^》]+》')
_POLICY_ISSUER = re.compile(
    r'国务院|网信办|工信部|工业和信息化部|发改委|发展和改革委员会|国家数据局|标委|TC260|'
    r'政府|经信委|管理局|中国互联网协会|标准化(?:管理委员会|技术委员会|组织)', re.I)
_POLICY_ACTION = re.compile(r'发布|公布|印发|颁布|实施|施行|出台|立项|审议通过|起草|公开征求意见')
_POLICY_DOC_KEYWORD = re.compile(r'办法|意见|条例|规划|方案|措施|指引|指南|通知|标准|框架|行动|纲要|规定|规范|细则|规则|法律|法案|\bAct\b', re.I | re.ASCII)
_NON_POLICY_REPORT = re.compile(
    r'白皮书|研究报告|市场概览|市场份额|调研报告|榜单|排行榜|\bTOP\s*\d+\b|\bIDC\b|\bGartner\b|'
    r'赛迪|中研普华|智研咨询|爱分析|麦肯锡|沙利文', re.I | re.ASCII)
_UNRELATED_SECURITIES_RULE = re.compile(r'股东减持|董事、监事|内幕交易|证券期货投资者适当性|分析师执业')


def _is_policy_event(text, titles):
    if _UNRELATED_SECURITIES_RULE.search(text):
        return False
    outside_titles = _POLICY_TITLE.sub('', text)
    action = _POLICY_ACTION.search(outside_titles)
    if not action:
        return False
    if any(_POLICY_DOC_KEYWORD.search(title) for title in titles):
        return bool(_POLICY_ISSUER.search(outside_titles) or not _NON_POLICY_REPORT.search(text))
    return bool(_POLICY_ISSUER.search(outside_titles[:action.start()])
                and (titles or _POLICY_DOC_KEYWORD.search(outside_titles[action.end():])))


def _compact_policy_event(text, titles):
    if not titles:
        return text
    # Prefer the dated policy clause over collective or market commentary around it.
    for clause in re.split(r'[:：]|[，,](?=\s*(?:旨在|明确|提出|要求|鼓励|进一步|标志着|由\S{2,80}(?:起草|编制)))', text):
        clause = clause.strip(' ，,')
        if (all(title in clause for title in titles) and set(MONTH.findall(clause)) == set(MONTH.findall(text))
                and _is_policy_event(clause, titles)):
            return clause
    return text


def extract_chapter3_anchors(records, draft_markdown, invoke=None):
    result = dict(policy_milestones=[], key_policy_titles=[], regulatory_redlines=[], supported_regions=[])
    for row, text in _clauses(records):
        titles = _POLICY_TITLE.findall(text)
        effective = EFFECTIVE_ARTICLE.search(text) if row.get('source_tier') == 'primary_policy' else None
        title = row.get('source_title', '').strip('《》 ')
        if effective and re.fullmatch(r'[^《》。]{1,56}(?:办法|规定|条例|细则|法)', title):
            event = _milestone(row, '《' + title + '》自' + re.sub(r'\s+', '', effective[1]) + '起施行')
            if event:
                result['policy_milestones'].append(event)
                result['key_policy_titles'].append('《' + title + '》')
        is_policy_event = _is_policy_event(text, titles)
        if is_policy_event:
            event = _milestone(row, _compact_policy_event(text, titles))
            if event:
                result['policy_milestones'].append(event)
        if not is_policy_event and not re.search('政策|规划|办法|通知|标准|意见|监管|管制|条例|印发|施行|补贴', text):
            continue
        result['key_policy_titles'].extend(titles)
        if re.search('禁止|不得|限制|管制|须经|审查', text):
            result['regulatory_redlines'].append(text)
        result['supported_regions'].extend(re.findall(r'北京|上海|天津|重庆|[\u4e00-\u9fff]{2,3}(?:省|市)(?=政府|发布|印发|出台|支持|实施|补贴)', text))
    if invoke and result['policy_milestones']:
        try:
            from .industry_corpus import model_json
        except ImportError:
            from industry_corpus import model_json
        events = result['policy_milestones']
        clipped_events, ev_budget = [], 0
        for e in events[:24]:
            text = e['event'][:240]
            if ev_budget + len(text) > 8000:
                break
            clipped_events.append(text)
            ev_budget += len(text)
        reply = model_json(invoke, 'industry_policy_anchors', '精简政策事件。返回 {events:[{index,event}]}，摘要须为原句连续片段并保留文件名称和动作。',
                           dict(events=clipped_events))
        for item in reply.get('events', []) if isinstance(reply.get('events'), list) else []:
            if isinstance(item, dict) and type(item.get('index')) is int and 0 <= item['index'] < min(24, len(events)):
                event = events[item['index']]
                phrase = item.get('event')
                titles = _POLICY_TITLE.findall(event['event'])
                if (isinstance(phrase, str) and phrase in event['event'] and all(t in phrase for t in titles)
                        and _is_policy_event(phrase, titles)):
                    event['event'] = phrase
    return merge_anchors({}, result)


FULL_RESEARCH_ORDER = [*range(2, 15), 1, 15, 16]

def _research_contract(chapter, headings, patterns, table=None, budget=(4, 10), role='consumer'):
    spec = INDUSTRY_CHAPTER_SPECS[chapter]
    spec.update(subheadings=headings, patterns=dict(zip(headings, patterns)), anchor_role=role,
                required_tables=[_table(table[0], headings[table[1]], table[2])] if table else [],
                search_budget=dict(max_rounds=int(bool(budget[0])), max_queries_per_round=budget[0], max_new_sources=budget[1]))


_research_contract(7, ['主流技术路线全景与架构差异', '各技术路线核心优劣势与适用场景对比', '落地难度、成本结构与迭代成熟度评估',
                      '技术演进趋势与关键突破方向', '本章小结'],
                   ['技术路线|架构|工艺|技术路径', '优势|局限|适用场景|权衡', '成本|成熟度|迭代|量产', '演进|突破|研发'],
                   ('主流技术路线多维对比矩阵表', 1, '技术路线｜核心架构/机制｜核心优势｜主要局限与落地难度｜成本与商业化成熟度｜来源'),
                   role='consumer_producer')
_research_contract(8, ['一级市场融资规模、阶段与地域分布', 'IPO进度、已上市标的与估值区间', '产业并购案例与产业资本战略布局', '本章小结'],
                   ['融资|天使轮|创投', 'IPO|上市|估值', '并购|产业资本|战略投资'],
                   ('近年重点投融资与产业资本布局表', 0, '融资主体｜轮次与时间｜融资金额与投资方｜产业布局与核验边界｜来源'))
_research_contract(9, ['板块近期走势与估值水平（PE/PB/PS）', '机构配置热度与卖方评级动态', '市场情绪综合研判与预期差', '本章小结'],
                   ['板块|市盈率|市净率|估值|PE/PB/PS', '机构配置|持仓|评级', '情绪|预期差|成交'],
                   ('二级市场估值与情绪指标核验表', 0, '板块或标的｜指标与期间｜估值或走势｜可比口径与边界｜来源'))
_research_contract(10, ['高景气细分赛道筛选与优先级研判', '核心能力筛选标准与标的评估框架', '产业整合路径与资本配置方向',
                       '重点关注标的类型与落地条件', '本章小结'],
                   ['细分|景气|渗透率', '筛选|壁垒|核心能力', '整合|资本配置|并购', '标的|落地|订单'],
                   ('细分赛道投资机会与标的筛选矩阵表', 0, '细分赛道｜核心催化与增长逻辑｜标的筛选标准｜关键风险与验证条件｜来源'), (3, 8))
_research_contract(11, ['未来3-5年核心发展趋势研判', '影响行业走向的关键变量与驱动条件', '多情景路径推演（基准/乐观/谨慎）',
                       '可跟踪触发信号与观测指标', '本章小结'],
                   ['趋势|未来|展望', '变量|驱动|制约', '情景|乐观|谨慎|基准|假设', '触发|观测|指标|跟踪'],
                   ('未来3-5年多情景路径与触发条件对照表', 2, '情景类型｜核心前提假设｜发展路径与形态｜可跟踪触发信号｜来源'), (3, 8))
_research_contract(12, ['企业基本信息、股权结构与发展沿革', '核心业务经营与研发商业化进展', '竞品及可比交易对标',
                       '经营渠道、客户与供应商分析', '本章小结'],
                   ['股东|注册|成立|股权', '研发|业务|收入|产品|商业化|定价|交付', '竞品|可比|交易|估值|对标', '供应商|渠道|客户|定价'])
INDUSTRY_CHAPTER_SPECS[12]['required_tables'] = [
    _table('行业核心公司主体尽调对比表', '核心业务经营与研发商业化进展',
           '公司主体｜业务定位与代表产品｜核心研发与商业化进展｜客户结构与定价/渠道特征｜核验边界与来源'),
    _table('核心公司竞品及可比业务对标表', '竞品及可比交易对标',
           '公司主体｜对标维度与核心优势｜主要短板与瓶颈｜差异化竞争策略｜来源'),
]
_research_contract(13, ['行业层面系统性风险', '商业化落地与经营风险', '技术研发与工程化风险', '合规、数据安全与法律风险',
                       '资本、估值与外部供应链风险', '本章小结'],
                   ['行业风险|系统性|周期|政策风险', '商业化|经营风险|回款', '研发|工程化|良率', '合规|安全|法律',
                    '资本|估值|断供|供应链'],
                   ('行业多维风险分级核查表', 0, '风险类别｜具体风险事项｜触发情景与传导机制｜影响程度与应对建议｜来源'),
                   role='consumer_producer')
_research_contract(14, ['行业吸引力与成长性综合评价', '产业链与竞争格局核心结论', '关键风险与推进前提条件',
                       '核验边界与评分口径说明', '本章小结'], [], budget=(0, 0))
_research_contract(1, ['报告概述与研究边界', '核心研究发现', '赛道竞争格局与商业化速览', '需关注的核心风险与信号',
                      '总体评估与建议'], [], budget=(0, 0))
_evaluation = INDUSTRY_CHAPTER_SPECS[14]
_evaluation.update(target_chars=(2500, 4000), required_tables=[
    _table('行业多维综合评估矩阵表', _evaluation['subheadings'][0],
           '评估维度｜核心结论与事实依据｜关键驱动或制约因素｜核验边界与来源'),
    _table('重点方向商业化与推进前提对照表', _evaluation['subheadings'][2],
           '重点方向｜商业化进度与优先级｜核心风险与约束｜推进前提与来源')])
_research_contract(15, ['实际引用资料与支持章节'], [], ('报告引用来源表', 0, '证据编号｜来源标题｜来源层级｜网址/出处｜支持章节'), (0, 0))
_research_contract(16, ['待确认信息点与深度研究方向'], [], ('待确认信息点与深度研究方向表', 0, '优先级｜所属章节｜待核验问题/缺口｜建议数据源与核验方法'), (0, 0))

for chapter, requirement in {
    3: '以发布机关的政策原文核对文件名称、发布年月、施行日期及适用范围。',
    8: '以公司融资公告、交易所披露或招股书核对每笔融资的金额、币种、轮次、日期与投资方明细。',
    9: '以交易所行情、定期财报和券商原始研报核对上市标的 PE/PB/PS 估值基准日、口径、评级机构及日期。',
    12: '逐家查指定公司最新年报、季报及交易所公告，核对主营业务拆分、股权结构、AI 商业化收入、订单与付费客户。',
}.items():
    INDUSTRY_CHAPTER_SPECS[chapter]['requirements'].append(requirement)


def extract_chapter7_anchors(records, draft_markdown, invoke=None):
    try:
        from .industry_corpus import model_json
    except ImportError:
        from industry_corpus import model_json
    clauses = [text for _, text in _clauses(records)]
    result = dict(tech_routes=[], route_tradeoffs=[])
    for text in clauses:
        result['tech_routes'].extend(re.findall(r'(?:采用|路线为|架构为)([\w-]{2,24}?)(?:路线|架构|工艺)', text))
        result['tech_routes'].extend(re.findall(r'(?:技术路线|技术路径)[：:]\s*([\w-]{2,24})', text))
        result['tech_routes'].extend(re.findall(r'(?<![A-Za-z])(?:RAG|MoE|Transformer|LoRA)(?![A-Za-z])', text, re.I))
        if re.search('权衡|优势|局限|代价|成本|取舍', text):
            result['route_tradeoffs'].append(text)
    if clauses and invoke:
        answer = model_json(invoke, 'industry_tech_anchors', '提取路线名称及取舍，返回 tech_routes 和 route_tradeoffs 字符串数组，仅用所给原文连续片段。',
                            dict(quotes=[s[:500] for s in clauses[:24]]))
        for key in result:
            for value in answer.get(key, []) if isinstance(answer.get(key), list) else []:
                if isinstance(value, str) and value.strip() and any(value in q for q in clauses):
                    result[key].append(value)
    return merge_anchors({}, result)



MARKET_AMOUNT = re.compile(r'(?<![\d,])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(万亿元|亿美元|亿元|万元|万美元|元)')
METRIC_PERCENT = re.compile(r'(?<![\d,])(\d+(?:,\d{3})*(?:\.\d+)?)\s*([%％])')
MARKET_YEAR = re.compile(r'(?<!\d)(20\d{2})年')
REGION = re.compile(r'全球|中国大陆|中国|全国|美国|欧洲|亚太')
AGENT = re.compile(r'智能体|(?<![A-Za-z])agent(?:s|ic)?(?![A-Za-z])', re.I)
OTHER_MARKET = re.compile(r'(隐私计算|边缘\s*AI\s*芯片|AI\s*芯片|工业软件|云服务)'
                          r'[^，,。；;：:\n]{0,18}市场规模', re.I)


def off_topic_market(text, scope=None):
    name = (scope or {}).get('industry_name') or ''
    if name and not AGENT.search(name):
        return False
    return any(not AGENT.search(match[0]) for match in OTHER_MARKET.finditer(text))


def market_values(text, amounts, reuse_year=False):
    """Pair each stated value with its year, without crossing another value."""
    years = list(MARKET_YEAR.finditer(text))
    values = list(amounts.finditer(text))
    pairs = []
    for i, value in enumerate(values):
        start = values[i - 1].end() if i else 0
        end = values[i + 1].start() if i + 1 < len(values) else len(text)
        before = [year for year in years if start <= year.start() < value.start()]
        after = [year for year in years if value.end() <= year.start() < end
                 and re.fullmatch(r'\s*[（(]?\s*', text[value.end():year.start()])]
        year = before[-1] if before else next(iter(after), years[0] if reuse_year and len(years) == 1 else None)
        prefix = text[start:value.start()]
        bound = re.search(r'(?:超过|不足|至少|至多|不超过|高于|低于|约为|[<>≥≤~～–]|(?<!增)(?<!升)(?<!降)至|-)\s*$', prefix)
        range_end = re.match(r'\s*[-~～–至]\s*\d+(?:,\d{3})*(?:\.\d+)?\s*' + re.escape(value[2]), text[value.end():])
        if not year or bound or range_end:
            continue
        region = REGION.findall(prefix)
        pairs.append(dict(year=year[1], value=float(value[1].replace(',', '')), unit=value[2].replace('％', '%'),
                          display=value[1] + value[2], geography=region[-1] if region else '', position=value.start(),
                          is_forecast=bool(re.search('预测|预计|有望', prefix))))
    return pairs


def extract_chapter4_anchors(records, draft_markdown, invoke=None, scope=None):
    result = dict(verified_market_figures=[], verified_growth_rates=[], development_stage='', key_drivers_constraints=[])
    for row, text in _clauses(records):
        if off_topic_market(text, scope or row):
            continue
        base = dict(quote=text, evidence_id=row['evidence_id'], source_id=row.get('source_id', ''))
        if '市场规模' in text:
            # Keep the full statistical wording (including qualifiers after the value).
            # Only year and measured amount may vary within a plotted series.
            basis = MARKET_AMOUNT.sub(r'数值\2', MARKET_YEAR.sub('年度', text))
            geography = list(dict.fromkeys(REGION.findall(text)))
            for point in market_values(text, MARKET_AMOUNT):
                prefix = text[:point.pop('position')]
                indicators = list(re.finditer(r'市场规模|融资金额|融资规模|投资金额|营收|营业收入|定价|单价', prefix))
                if indicators and indicators[-1][0] != '市场规模':
                    continue
                point['geography'] = point['geography'] or (geography[0] if len(geography) == 1 else '')
                result['verified_market_figures'].append(dict(**base, **point, basis=basis,
                    section_heading=row.get('section_heading', '')))
        if re.search('CAGR|复合增|同比增', text, re.I) and re.search(r'\d[%％]', text):
            result['verified_growth_rates'].append(base)
        stage = re.search('规模化商用|小批量量产|原型验证|实验室阶段', text)
        if stage and not re.search('尚未|预计|有望|目标|未达到', text):
            result['development_stage'] = text
        if re.search('驱动|制约|瓶颈|需求|降本', text):
            result['key_drivers_constraints'].append(text)
    return merge_anchors({}, result)


def clean_milestone_event(text, date=''):
    text = re.sub(r'\*{1,3}|`', '', str(text or ''))
    text = ' '.join(text.split())
    prefix = r'^(?:(?:第?[一二三四五六七八九十百]+[、.．]|\d{1,2}[、.．\s]+)\s*[^：:]{0,24}[：:]\s*)'
    while text:
        clean = re.sub(prefix, '', text)
        month = MONTH.match(clean)
        if month and (not date or int(month[0][5:-1]) == int(date[5:-1]) and month[0][:4] == date[:4]):
            clean = clean[month.end():]
            clean = re.sub(r'^\s*\d{1,2}日', '', clean).lstrip(' ，,、：:—-')
        if clean == text:
            return clean
        text = clean
    return text


def extract_chapter5_anchors(records, draft_markdown, invoke=None):
    result = dict(milestone_events=[], heat_drivers=[], commercialization_signals=[])
    for row, text in _clauses(records):
        dates = list(dict.fromkeys(f'{date[:5]}{int(date[5:-1]):02d}月' for date in MONTH.findall(text)))
        if len(dates) == 1:
            event = clean_milestone_event(text, dates[0])
            if len(event) <= 240 and re.search('发布|签约|投产|落地|融资|交付|上线|突破|试点', event):
                result['milestone_events'].append(dict(date=dates[0], event=event, evidence_id=row['evidence_id']))
        if re.search('融资|政策|资本|需求|催化', text):
            result['heat_drivers'].append(text)
        if re.search('订单|付费|签约|交付|商业化|落地', text):
            result['commercialization_signals'].append(text)
    return merge_anchors({}, result)
