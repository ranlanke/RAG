"""Industry reader budgets and compact review views over unchanged audit data."""
from collections import defaultdict
import re

VERSION = 'industry-reader-v3-concise-research-reading'


def question_writing_profile(facts, question):
    """Guide the actual retained question packet, not the whole source pool."""
    statements = {f.get('fact_contract',{}).get('statement') for f in facts}
    statements.discard(None);statements.discard('')
    documents = {f.get('source_document_key') or f.get('source_url') for f in facts}
    documents.discard(None);documents.discard('')
    n = len(statements)
    tier = 'rich' if n>=4 and len(documents)>=2 else 'standard' if n>=2 else 'sparse'
    low,high = {'rich':(220,380),'standard':(160,300),'sparse':(80,180)}[tier]
    if question == '指定企业原始披露':
        return {'material_tier':tier, 'distinct_premises':n, 'target_analysis_characters':[25,60],
                'finding_guidance':'结论一次写明三家在同一业务维度的区别；分析只给一条有证据边界的选型含义。',
                'targets_are_guidance_not_permission_to_invent':True}
    return {'material_tier':tier,'distinct_premises':n,
        'target_analysis_characters':[low,high],
        'finding_guidance':'用1至3句说明判断、依据及必要限制；单点发现不扩写成多段材料解释。',
        'development_focus': ('风险触发情景、影响对象、作用机制与业务关注点；未发生的影响明确作为条件分析。'
            if re.search(r'风险|监管义务',question) else
            '解释具体前提之间的联系、比较维度、业务含义与成立条件；不重复结论或逐卡复述。'),
        'targets_are_guidance_not_permission_to_invent':True}


def analysis_paragraphs(text):
    """Separate long prose at whole sentences without cutting quoted passages."""
    if not text or len(text)<=360:
        return [text] if text else []
    paragraphs=[];start=0;closing=[]
    pairs={'《':'》','“':'”','「':'」','『':'』'}
    for i,char in enumerate(text):
        if char in pairs:closing.append(pairs[char])
        elif closing and char==closing[-1]:closing.pop()
        if char in '。！？' and not closing and i+1-start>=220:
            paragraphs.append(text[start:i+1]);start=i+1
    tail=text[start:]
    if tail:
        if paragraphs and len(tail)<80:paragraphs[-1]+=tail
        else:paragraphs.append(tail)
    return paragraphs


def writing_profile(package, chapter, ids=None):
    from industry_fact_contracts import chapter_admitted, chapter_coverage
    cards = [f for f in package.get('facts', []) if chapter_admitted(f, chapter)
             and (ids is None or f.get('evidence_id') in ids)]
    selected = [f['evidence_id'] for f in cards]
    coverage = chapter_coverage(package, chapter, selected)
    direct = [q['question'] for q in coverage if q['evidence_ids']]
    documents = {f.get('source_document_key') or f.get('source_url') for f in cards}
    documents.discard(None); documents.discard('')
    # Richness means suitable question material, not the total retrieval count.
    # Samples and opinions remain labelled in the writer's unchanged cards.
    rich = len(direct) >= 3 and len(cards) >= 4 and len(documents) >= 2
    tier = 'rich' if rich else 'standard' if len(direct) >= 2 else 'sparse'
    limits = {'rich': (1100, 1800, '5至6', '180至320'),
              'standard': (600, 1100, '3至5', '150至280'),
              'sparse': (200, 500, '1至3', '100至220')}
    low, high, count, paragraph = limits[tier]
    if chapter==14:
        # Synthesis has its own bounded 3-4 short-judgment contract, rather
        # than the detailed chapter's 1100-1800-character expansion target.
        low,high,count,paragraph=240,640,'3至4','60至160'
    return {'version': VERSION, 'tier': tier, 'suitable_fact_count': len(cards),
        'document_count': len(documents), 'questions_with_direct_material': direct,
        'target_analysis_characters': [low, high], 'suggested_paragraphs': count,
        'suggested_paragraph_characters': paragraph,
        'targets_are_guidance_not_permission_to_invent': True}


def writing_instruction(profile):
    low, high = profile['target_analysis_characters']
    return (f'本章按适用材料量分配正文，当前为{profile["tier"]}：优先写{profile["suggested_paragraphs"]}段分析，'
        f'每段约{profile["suggested_paragraph_characters"]}字，研究分析合计建议{low}至{high}字，最多6段。'
        '这些是展开程度提示，不是硬凑字数的要求。已有相应材料的问题，先直接回答能得出什么判断，'
        '再组织事实之间的联系、差异、条件及其他可能解释；有多项可比材料时比较，有机制前提时作有边界推论。'
        '每段先交代具体发现，再说明依据和含义。用短句，优先称呼原发布方或企业名；同段的样本边界交代一次即可。不要照抄整段原文。'
        '未覆盖的问题保留简短缺口说明，完整核验动作由程序安排；不要把补证清单写成长篇正文。'
        '资料只有单点、观点或企业样本时缩短相应分析，不能扩成趋势、实际盈利或行业整体判断。')



def structure_report_chapters(report, plans):
    """Organize checked paragraphs by research topic and keep distinct evidence."""
    from industry_fact_contracts import statement_markdown
    from industry_review_fixes import reading_paragraphs

    titles = {
        '行业定义、产品及应用': '行业定义与适用范围',
        '产业链主体和分层关系': '产业链分工与代表企业',
        '各环节价值分配及毛利率': '各环节的价值分配',
        '产品业务毛利率样本': '企业毛利率样本',
        '核心瓶颈': '产业链瓶颈',
        '指定企业原始披露': '三家公司的产品与场景',
        '盈利及收入成本材料': '收入、毛利与交付成本',
    }
    evidence_titles = {3: '补充政策原文', 4: '市场规模与预测数据', 11: '预测指标与补充资料'}

    def evidence_ids(text):
        return set(re.findall(r'\bE-[A-F0-9]{12}\b', text))

    def format_chapter(match):
        chapter = int(match[2])
        body = match[3]
        if chapter == 9 and '### 本章初步结论' in body:
            return match[1] + body.replace('### 本章初步结论', '### 板块与基准表现', 1).replace(
                '### 关键依据', '### 行情对照与样本范围', 1)
        if chapter not in range(2, 14):
            return match[0]

        plan = plans.get(chapter) or plans.get(str(chapter)) or {}
        claims = plan.get('analysis_claims') or []
        area = re.search(r'(?ms)^### 研究分析\n\n(.*?)(?=^### |\Z)', body)
        if not area or not claims:
            return match[0]

        by_text = {}
        by_refs = {}
        for row in reading_paragraphs(claims):
            topic = row['question']
            if topic:
                by_text[statement_markdown(row['text'])] = topic
                by_refs.setdefault(frozenset(row['refs']), set()).add(topic)

        topics = {}
        figures = []
        for paragraph in re.split(r'\n{2,}', area[1].strip()):
            if paragraph.startswith(('<!-- optional-visual -->', '![', '图表来源：')):
                figures.append(paragraph)
                continue
            text = re.sub(r'(?:\s*\[E-[A-F0-9]{12}\])+\s*$', '', paragraph).strip()
            possible = by_refs.get(frozenset(evidence_ids(paragraph)), ())
            topic = by_text.get(text) or (next(iter(possible)) if len(possible) == 1 else '其他研究发现')
            heading = titles.get(topic, topic)
            topics.setdefault(heading, []).append(paragraph)

        if chapter == 2:
            order = ['行业定义与适用范围', '产业链分工与代表企业', '各环节的价值分配', '企业毛利率样本', '产业链瓶颈']
            topics = dict(sorted(topics.items(), key=lambda item: order.index(item[0]) if item[0] in order else len(order)))
            if figures and '产业链分工与代表企业' in topics:
                topics['产业链分工与代表企业'].extend(figures)
                figures = []

        blocks = ['### ' + title + '\n\n' + '\n\n'.join(paragraphs) for title, paragraphs in topics.items()]
        body = body[:area.start()] + '\n\n'.join([*blocks, *figures]) + '\n\n' + body[area.end():]
        evidence = re.search(r'(?ms)^### 关键依据\n\n(.*?)(?=^### |\Z)', body)
        if evidence:
            used = evidence_ids(body[:evidence.start()] + body[evidence.end():])
            retained = []
            for block in re.split(r'\n{2,}', evidence[1].strip()):
                ids = evidence_ids(block)
                # Tables and unique quoted material carry information beyond a paragraph citation.
                if not block.startswith('- ') or not ids or not ids <= used:
                    retained.append(block)
            replacement = ('### ' + evidence_titles.get(chapter, '补充披露') + '\n\n' +
                           '\n\n'.join(retained) + '\n\n') if retained else ''
            body = body[:evidence.start()] + replacement + body[evidence.end():]
        return match[1] + body

    return re.sub(r'(?ms)^(## (\d+)\.[^\n]*\n)(.*?)(?=^## |\Z)', format_chapter, report)

def analysis_balance(package, chapter, ids, claims):
    profile = writing_profile(package, chapter, ids)
    substantive = [c for c in claims if c.get('claim_kind') != 'limitation' and c.get('analysis_role') != 'material_limitation'
                   and not c.get('source_observation_only')]
    chars = sum(len(re.sub(r'\s+', '', c.get('text', ''))) for c in substantive)
    return {**profile, 'substantive_analysis_paragraphs': len(substantive),
        'substantive_analysis_characters': chars,
        'explicit_conclusion_count': sum(bool(c.get('conclusion')) for c in substantive),
        'source_observation_paragraphs':sum(bool(c.get('source_observation_only')) for c in claims),
        'inference_or_conditional_paragraphs': sum(c.get('claim_kind') in {'inference', 'conditional'} for c in substantive),
        'limitation_paragraphs': sum(c.get('claim_kind')=='limitation' or c.get('analysis_role')=='material_limitation' for c in claims),
        'expansion_review_needed': profile['tier'] in {'rich', 'standard'} and chars < profile['target_analysis_characters'][0],
        'metric_is_not_semantic_or_quality_proof': True}


def _first_sentence(text, fallback):
    """Keep a complete first instruction; never hard-cut a narrative sentence."""
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    sentence = re.split(r'(?<=[。！？])', text, maxsplit=1)[0]
    return sentence if sentence and len(sentence) <= 150 else fallback


def task_brief(tasks, include_chapter_topics=True):
    from industry_substance import concise_tasks
    return concise_tasks(tasks,include_chapter_topics)


def balance_markdown(plans):
    rows = ['## 正文展开与证据使用', '',
        '以下检查正文是否充分使用已选材料，不以字数证明结论正确，也不自动追加模型请求。', '',
        '| 章节 | 适用材料档位 | 分析正文字符 | 建议展开范围 | 检查结果 |', '| --- | --- | --- | --- | --- |']
    for chapter, plan in plans.items():
        d = plan.get('reader_balance')
        if not d:
            continue
        low, high = d['target_analysis_characters']
        state = '已有适用材料，正文展开偏少，优先复核已知信息的解释与比较' if d['expansion_review_needed'] else '按材料和研究问题复核，不按字数单独判通过'
        rows.append(f'| 第{chapter}章 | {d["tier"]} | {d["substantive_analysis_characters"]} | {low}至{high} | {state} |')
    return '\n'.join(rows)+'\n\n' if len(rows) > 6 else ''
