"""Resolve actual office changes and changes to the statutory officer list."""

import re

from .company_growth_review import _exchange_pages
from .company_management import DATE, PERSON, disclosed_president_handover, iso
from .company_text import match_compact


_MIDYEAR_LEAD = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{2})年半年度报告，报告期内公司核心管理团队发生了显著的人事更迭。'
    rf'在离任方面，(?P<outgoing>{PERSON})（原董事兼总裁）、(?P<names>{PERSON}(?:、{PERSON})+)等多名高级副总裁级别的高管在报告期内离任。'
    rf'在新任方面，(?P<interim>{PERSON})新任董事，(?P<employee>{PERSON})新任职工董事，(?P<accounting>{PERSON})新任副总裁兼总会计师，'
    rf'(?P<vp>{PERSON})新任副总裁。此外，(?P<head>{PERSON})(?:继续担任董事长兼总裁|于{DATE}起再次兼任总裁\[E-[A-Z0-9-]{{6,}}\])，'
    rf'(?P<deputy>{PERSON})担任副董事长，(?P<finance>{PERSON})担任董事兼财务总监。'
    r'目前提供的资料仅列示了20\d{2}年上半年的具体离任与新任名单及持股情况，未提供每位高管具体的离职生效日期或任命公告日期，'
    r'亦未详细展开“第四节公司治理”中关于变动原因的完整叙述，因此无法精确构建逐日变动的详细时间线，'
    r'但可确认上述人员变动发生在20\d{2}年1月至6月期间。$'
)
_ANNUAL_LIST = re.compile(
    rf'公司于(?P<day>{DATE})召开了[^。]{{5,45}}，经公司总裁提名，公司董事会决定聘任'
    rf'(?P<vp>{PERSON})、(?P<accounting>{PERSON})为公司高级管理人员。'
    rf'(?P<names>{PERSON}(?:、{PERSON})+)不再担任公司高级管理人员，其公司内部职务保持不变。'
    rf'\d+、公司工会委员会于(?P=day)召开了职工代表大会，选举(?P<employee>{PERSON})先生为公司'
)
_ANNUAL_RECAP = re.compile(
    rf'(?m)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{{2}})年年度报告披露，报告期内公司董事及高级管理人员发生多项变动。'
    rf'在总裁层面，(?P<outgoing>{PERSON})因工作调动离任总裁职务，(?P<interim>{PERSON})新聘任为总裁后亦因工作调动离任，'
    rf'随后(?P<head>{PERSON})被新聘任为总裁；在董事会成员方面，(?P=outgoing)因工作调动离任董事，'
    rf'(?P=interim)经选举新任董事，(?P<employee>{PERSON})经选举新任职工董事。'
    rf'在高级副总裁及财务相关岗位，(?P<vp>{PERSON})新聘任为副总裁，(?P<accounting>{PERSON})新聘任为副总裁兼总会计师，'
    rf'(?P<later>{PERSON})新聘任为高级副总裁；(?P<names>{PERSON}(?:、{PERSON})+)退出披露的高级管理人员名单，'
    r'公司称其内部职务保持不变（年报 PDF 第 \d+ 页）\[E-[A-Z0-9-]{6,}\]。'
    r'上述变动均有具名原件支持，反映了公司在报告期内的管理层更迭情况。\[E-[A-Z0-9-]{6,}\]$'
)
_ASSESSMENT = re.compile(
    rf'(?m)^在治理事件与人事变动方面，(?P<year>20\d{{2}})年年报显示公司核心管理团队经历显著调整：'
    rf'(?P<timeline>20\d{{2}}-\d{{2}}-\d{{2}}，(?P<outgoing>{PERSON})辞去总裁职务。'
    rf'20\d{{2}}-\d{{2}}-\d{{2}}，董事会决定聘任(?P<interim>{PERSON})担任总裁。'
    rf'20\d{{2}}-\d{{2}}-\d{{2}}起，(?P=interim)不再担任总裁，(?P<head>{PERSON})兼任总裁'
    r'（年报 PDF 第 \d+ 页）。\[(?P<sid>E-[A-Z0-9-]{6,})\])'
    rf'此外，(?P<names>{PERSON}(?:、{PERSON})+)退出披露的高级管理人员名单，'
    rf'公司称其内部职务保持不变（年报 PDF 第 \d+ 页）\[(?P=sid)\]，(?P<later>{PERSON})新聘为高级副总裁。'
    r'年报另说明近三年内公司未受证券监管机构处罚，且董事会专门委员会（如审计委员会）运作正常，'
    r'未发现连续两次缺席会议等异常履职行为。管理连续性应结合总裁交接和实际职责变化判断。'
    r'名单调整本身无法说明员工离职或团队流失。\[(?P=sid)\]$'
)
_DECLARED_INCUMBENT = re.compile(
    rf'(?P<name>{PERSON})(?P<role>副董事长|董事)(?P=name)先生[^。]{{0,100}}。'
    r'[^。]{0,200}现任公司(?P<current>副董事长|董事兼财务总监)'
)
_OLD_ASSESSMENT = re.compile(
    rf'在治理事件与人事变动方面，(?P<year>20\d{{2}})年年报显示公司核心管理团队经历显著调整：'
    rf'原总裁(?P<outgoing>{PERSON})因工作调动离任，(?P<head>{PERSON})重新聘任为总裁；'
    rf'(?P<interim>{PERSON})先被聘任为总裁后亦因工作调动离任，随后由(?P=head)接任。'
    rf'此外，(?P<names>{PERSON}(?:、{PERSON})+)等多名高级副总裁因“高管定义调整”离任，(?P<later>{PERSON})新聘为高级副总裁。'
    r'尽管存在频繁的高管更替，但年报明确说明近三年内公司未受证券监管机构处罚，'
    r'且董事会专门委员会（如审计委员会）运作正常，未发现连续两次缺席会议等异常履职行为。'
    r'上述变动虽反映组织架构优化意图，但短期内多位高管集中离任可能带来管理连续性挑战，需关注新任总裁'
    r'(?P=head)回归后的整合能力。'
)


def _annual_roster(target, year, sources, cutoff, indexed_ids):
    proof = []
    for sid,pages in _exchange_pages(sources,cutoff):
        if ((indexed_ids is not None and sid not in indexed_ids)
                or match_compact(target+year+'年年度报告') not in match_compact(pages[1])):
            continue
        for page,body in pages.items():
            meeting = _ANNUAL_LIST.search(match_compact(body))
            if not meeting or not meeting['day'].startswith(year):
                continue
            names = meeting['names'].split('、')
            reason_matches = [(n,text) for n,raw in pages.items() if (text:=match_compact(raw))
                and '公司董事、高级管理人员变动情况' in text
                and all(name+'高级副总裁离任高管定义调整' in text for name in names)]
            if len(reason_matches) != 1:
                continue
            reason_page,reason_body = reason_matches[0]
            later = re.search(rf'公司董事会决定聘任({PERSON})为公司高级管理人员，任期至',
                              match_compact(body)[meeting.end():])
            if not later or later[1]+'高级副总裁聘任新聘任' not in reason_body:
                continue
            committees = [n for n,raw in pages.items() if
                          re.search(r'报告期内审计委员会召开\d+次会议',match_compact(raw))]
            incumbents = {(m['name'],m['current'],n)
                          for n,raw in pages.items() for m in _DECLARED_INCUMBENT.finditer(match_compact(raw))}
            proof.append({'year':year,'eid':sid,'meeting_page':page,'reason_page':reason_page,
                          'later':later[1],'meeting':meeting.groupdict(),'names':set(names),
                          'reason_body':reason_body,'committees':committees,'incumbents':incumbents})
    return proof[0] if len(proof)==1 else None


def _profile_matches(claim, native, handover):
    if not handover or (claim['outgoing'],claim['interim'],claim['head'])!=handover[:3]:
        return False
    field = claim.groupdict()
    annual = native['reason_body']
    names = re.split(r'[、及和]',claim['names'])
    if not (set(names)==native['names'] and len(names)==len(native['names'])
            and all(signal in annual for signal in (field['outgoing']+'总裁离任工作调动',
                field['interim']+'总裁聘任新聘任',field['interim']+'总裁离任工作调动',field['head']+'总裁聘任新聘任'))):
        return False
    if field.get('later') and field['later']!=native['later']:
        return False
    if field.get('employee'):
        if not all(field[key]==native['meeting'][key] for key in ('employee','accounting','vp')):
            return False
    incumbents = {(name,role) for name,role,_ in native['incumbents']}
    if field.get('deputy') and not {(field['deputy'],'副董事长'),(field['finance'],'董事兼财务总监')} <= incumbents:
        return False
        if not all(signal in annual for signal in (field['outgoing']+'董事离任工作调动',
                field['interim']+'董事选举新聘任',field['employee']+'职工董事选举新聘任',
                field['vp']+'副总裁聘任新聘任',field['accounting']+'副总裁兼总会计师聘任新聘任')):
            return False
    return True


def _roster_line(proof):
    eid, day = proof['eid'],proof['meeting']['day']
    return (
        f'{day}调整高级管理人员披露范围。{proof["meeting"]["names"]}不再列为公司高级管理人员，'
        f'公司说明其内部职务保持不变（年报 PDF 第 {proof["meeting_page"]} 页）。[{eid}]'
        f'年报变动表列明原因为“高管定义调整”（年报 PDF 第 {proof["reason_page"]} 页）。[{eid}]')


def _annual_lines(proof, handover):
    first,interim,head,left,appointed,_,effective,eid,page=handover
    m=proof['meeting']
    return (
        f'{left}，{first}辞去总裁职务。{appointed}，董事会决定聘任{interim}担任总裁。'
        f'{effective}起，{interim}不再担任总裁，{head}兼任总裁（年报 PDF 第 {page} 页）。[{eid}]'
        +_roster_line(proof)+
        f'年报另列{first}离任董事、{interim}当选董事、{m["employee"]}当选职工董事，'
        f'{m["vp"]}获聘副总裁、{m["accounting"]}获聘副总裁兼总会计师，'
        f'{proof["later"]}获聘高级副总裁（年报 PDF 第 {proof["reason_page"]} 页）。[{eid}]')


def _midyear_lines(proof, handover, claim):
    line = _annual_lines(proof,handover)
    incumbents = [(name,role,page) for name,role,page in proof['incumbents']
                  if (name,role) in {(claim['deputy'],'副董事长'),(claim['finance'],'董事兼财务总监')}]
    locators = '、'.join(map(str,sorted({page for _,_,page in incumbents})))
    return (line+f'年报履历另列{claim["deputy"]}为副董事长、{claim["finance"]}为董事兼财务总监'
            f'（年报 PDF 第 {locators} 页）。[{proof["eid"]}]')


def _assessment_text(proof, handover):
    _,_,_,left,appointed,_,effective,eid,page=handover
    if len(proof['committees'])!=1 or not all(token in proof['reason_body'] for token in (
            '近三年受证券监管机构处罚的情况说明□适用√不适用',
            '连续两次未亲自出席董事会会议的说明□适用√不适用')):
        return None
    return (
        f'管理连续性方面，总裁交接的三个时点分别为{left}、{appointed}和{effective}，'
        f'任免过程见本章时间线（年报 PDF 第 {page} 页）。[{eid}]'
        f'高管名单调整的日期及原因见本章“任职变动与时间线”（年报 PDF 第 {proof["meeting_page"]} 页）。[{eid}]'
        f'年报将近三年受证券监管机构处罚和连续两次未亲自出席董事会会议的说明均列为“不适用”'
        f'（年报 PDF 第 {proof["reason_page"]} 页）。[{eid}]'
        f'审计委员会会议记录见年报 PDF 第 {proof["committees"][0]} 页。[{eid}]'
        '交接及会议记录可确认制度运行事件。管理交接效果仍待实际分工、项目交付和后续履职记录验证。')


def project_annual_roster_changes(section,target,sources,cutoff='',*,indexed_ids=None):
    matches = [m for pattern in (_MIDYEAR_LEAD,_ANNUAL_RECAP,_ASSESSMENT) if (m:=pattern.search(section))]
    if not matches or len({match['year'] for match in matches})!=1:
        return section
    native = _annual_roster(target,matches[0]['year'],sources,cutoff,indexed_ids)
    if not native:
        return section
    handover = disclosed_president_handover(sources,target,{native['eid']})
    replacements = []
    timeline = None
    for match in matches:
        if match.groupdict().get('issuer',target)!=target or not _profile_matches(match,native,handover):
            continue
        if match.re is _ASSESSMENT:
            if match['sid']!=native['eid']:
                continue
            revised = _assessment_text(native,handover)
        elif match.re is _MIDYEAR_LEAD:
            timeline = _midyear_lines(native,handover,match)
            revised = timeline
        elif timeline and match.start()>next(m.start() for m in matches if m.re is _MIDYEAR_LEAD):
            revised = '本章“任职变动与时间线”汇列总裁交接和董事、高级管理人员披露变动。'
        else:
            revised = _annual_lines(native,handover)
        if revised:
            replacements.append((match,revised))
    for match,revised in sorted(replacements,key=lambda item:item[0].start(),reverse=True):
        section = section[:match.start()]+revised+section[match.end():]
    if timeline:
        first,interim,head,_,_,_,effective,eid,page = handover
        y,m,d = effective.split('-')
        start = f'{y}年{int(m)}月{int(d)}日'
        old_summary = (f'{int(y)-1}年{first}接任总裁，{y}年上半年多名高管离任，'
                       f'{head}于{start}起再次兼任总裁。')
        summary = (f'{int(y)-1}年{first}接任总裁。{y}年总裁经{first}、{interim}交接，'
                   f'{head}自{start}兼任（年报 PDF 第 {page} 页）。[{eid}]'
                   f'{native["meeting"]["day"]}涉及的高管名单调整按年报另列'
                   f'（年报 PDF 第 {native["meeting_page"]} 页）。[{eid}]')
        section=section.replace(old_summary,summary,1)
    return section


def verified_roster_change(section, finding, target, sources, indexed_ids, cutoff=''):
    from .company_management import align_management_roster_scope
    from .company_governance import cited_evidence_ids

    text = finding['text'].strip()
    ids = set(finding.get('evidence_ids',())) & indexed_ids
    if not ids:
        return False
    if finding.get('aspect') == '管理能力与团队掌控力评估':
        claim = _OLD_ASSESSMENT.fullmatch(text)
        first,tail = '', ''
        valid_ids = ids
    elif finding.get('aspect') == '任职变动与时间线':
        first,_,tail = text.partition('\n\n')
        claim = _MIDYEAR_LEAD.fullmatch(first)
        if claim:
            if claim['issuer'] != target or not tail.startswith('关于董事任职变动的时间规则及程序，依据'):
                return False
            valid_ids = set(cited_evidence_ids(section)) & indexed_ids
        elif len(ids)==1:
            cited = text+f'[{next(iter(ids))}]'
            revised, removed = align_management_roster_scope(cited,sources,target,ids)
            claim = _ANNUAL_RECAP.fullmatch(revised) if removed==[cited] else None
            first,tail,valid_ids = '', '', ids
    else:
        return False
    if not claim or claim.groupdict().get('issuer',target)!=target:
        return False
    proof = _annual_roster(target,claim['year'],sources,cutoff,valid_ids)
    if not proof:
        return False
    handover = disclosed_president_handover(sources,target,{proof['eid']})
    if not _profile_matches(claim,proof,handover):
        return False
    if first:
        return (_midyear_lines(proof,handover,claim)+'\n\n'+tail in section
                and ids <= set(cited_evidence_ids(section)))
    if claim.re is _ANNUAL_RECAP:
        return _annual_lines(proof,handover) in section
    revised = _assessment_text(proof,handover)
    if not revised or _roster_line(proof) not in section:
        return False
    from .company_historical_risks import project_personnel_penalty_scope
    scoped=project_personnel_penalty_scope(revised,7,target,sources,cutoff,indexed_ids=indexed_ids)
    return revised in section or scoped in section


_INTERIM_RECAP = re.compile(
    rf'(?ms)^根据(?P<issuer>[^。\n]+?)(?P<year>20\d{{2}})年半年度报告披露，公司于(?P<meeting>{DATE})召开'
    r'20\d{2}年年度股东会。在此次会议期间，公司董事会进行了换届，'
    rf'(?P<director>{PERSON})女士被选举为公司第十届董事会独立董事。'
    r'该信息明确了特定管理层（独立董事）的任职起始时间点及对应的治理事件背景。\n\n'
    r'报告期内管理层发生显著变动，涉及独立董事、执行副总裁及高级副总裁等关键岗位。具体变动如下：\n\n'
    r'\*\*1\. 离任人员（4人）\*\*\n'
    rf'\*[ \t]+\*\*(?P<director_out1>{PERSON})\*\*：原独立董事，已离任。\n'
    rf'\*[ \t]+\*\*(?P<director_out2>{PERSON})\*\*：原独立董事，已离任。\n'
    rf'\*[ \t]+\*\*(?P<assigned>{PERSON})\*\*：原执行副总裁，已离任；[^\n]+\n'
    rf'\*[ \t]+\*\*(?P<term>{PERSON})\*\*：原高级副总裁，已离任；[^\n]+\n\n'
    r'\*\*2\. 新任人员（3人）\*\*\n'
    r'\*[ \t]+\*\*(?P<director_latin>[A-Za-z ]+)\*\*：新任独立董事。\n'
    r'\*[ \t]+\*\*(?P=director)\*\*：新任独立董事。\n'
    rf'\*[ \t]+\*\*(?P<appointed>{PERSON})\*\*：新任高级副总裁；[^\n]+$'
)
_INTERIM_OLD_SUMMARY = (
    '上述信息源自公司公开披露文件，反映了2026年上半年期间的人事调整轨迹。'
    '其中，两名独立董事同时离任并由两名新人接替，以及一名执行副总裁和一名高级副总裁的更替，构成了本期主要的人事变动事件。'
)


def project_interim_roster_changes(section,target,sources,cutoff='',*,indexed_ids=None):
    claim = _INTERIM_RECAP.search(section)
    if not claim or claim['issuer'] != target:
        return section
    proofs = set()
    year = claim['year']
    for eid,pages in _exchange_pages(sources,cutoff):
        if ((indexed_ids is not None and eid not in indexed_ids)
                or match_compact(target+year+'年半年度报告') not in match_compact(pages[1])):
            continue
        for page,raw in pages.items():
            text = match_compact(raw)
            if '公司董事、高级管理人员变动情况' not in text:
                continue
            assigned = re.search(rf'{claim["assigned"]}先生自({DATE})起不再担任公司高级管理人员，其工作另有任用。',text)
            appointment = re.search(
                rf'公司于({DATE})召开[^。]{{0,50}}会议，公司任命高级副总裁{claim["appointed"]}先生为公司高级管理人员。',text)
            if not assigned or not appointment or assigned[1]!=appointment[1] or iso(assigned[1])>=iso(claim['meeting']):
                continue
            latin = match_compact(claim['director_latin'])
            director = re.search(
                rf'{re.escape(latin)}（(?P<name>{PERSON})）先生被选举为公司第十届董事会独立董事。',text)
            terms = (claim['director_out1']+'先生到期离任',claim['director_out2']+'先生到期离任',
                     claim['term']+'先生到期离任',
                     claim['director']+'女士被选举为公司第十届董事会独立董事',
                     f'{claim["meeting"]}召开{int(year)-1}年年度股东会',
                     f'{claim["meeting"]}召开第十届董事会第一次会议，聘任高级管理人员')
            if director and all(term in text for term in terms):
                proofs.add((assigned[1],eid,page,director['name']))
    if len(proofs)!=1:
        return section
    day,eid,page,independent_director = proofs.pop()
    if cutoff and max(iso(day),iso(claim['meeting']))>cutoff:
        return section
    before = section[claim.end():]
    revised = (
        f'{day}，{claim["assigned"]}不再担任公司高级管理人员，公司披露其工作另有任用。'
        f'同日，时任高级副总裁{claim["appointed"]}获聘为公司高级管理人员'
        f'（半年报 PDF 第 {page} 页）。[{eid}]\n\n'
        f'{claim["meeting"]}，年度股东会选举第十届董事会，{claim["director_out1"]}、{claim["director_out2"]}'
        f'任期届满离任独立董事，{claim["director_latin"]}（{independent_director}）、{claim["director"]}当选独立董事。'
        f'同日，第十届董事会首次会议聘任高级管理人员，公司披露{claim["term"]}到期离任'
        f'（半年报 PDF 第 {page} 页）。[{eid}]')
    return (section[:claim.start()]+revised+before.replace(
        '\n\n'+_INTERIM_OLD_SUMMARY+'\n\n','\n\n',1)).replace(
        '**3. 留任核心管理人员**','**续任管理人员**',1)

_ANNUAL_ROSTER_TABLE = re.compile(
    r'(?m)^根据(?P<target>[^。\n]+?)(?P<year>20\d{2})年年度报告披露，报告期内公司核心管理团队发生显著人事变动。[^\n]+\n\n'
    r'(?P<table>\| 姓名 \| 担任的职务 \| 变动情形 \| 变动原因 \|\n\|[^\n]+\n(?:\|[^\n]+\n)+)\n'
    r'(?P<incentive>(?:以下为股权激励执行时间线。|此外，股权激励计划的执行情况也反映了人员流动与考核结果的时间线。)[^\n]+)\n\n'
    r'(?P<vesting>(?:在员工持股计划方面，|\*\*20\d{2}年\d+月\d+日\*\*，)[^\n]+)$'
)
_ANNUAL_ROSTER_RECAP = re.compile(
    r'(?m)^根据(?P<target>[^。\n]+?)(?P<year>20\d{2})年年度报告披露，报告期内公司核心管理层发生显著变动，'
    r'且存在大规模股权激励对象因人员变动或业绩不达标而被回购注销的情形，反映出一定的人事调整压力。具体事实如下：\n\n'
    r'1\. \*\*高管解任与聘任\*\*：(?P<management>[^\n]+)\n'
    r'2\. \*\*股权激励对象大规模变动\*\*：(?P<incentive>[^\n]+)\n'
    r'3\. \*\*监管处罚情况\*\*：[^\n]+\n\n'
    r'综上，现有证据显示公司存在高层职位更替[^\n]+$'
)
_ANNUAL_CANCELLATION = re.compile(
    rf'(?P<approval>{DATE})[^。]*?审议通过回购注销[^。]*?(?P<restricted>[\d,]+)股[。；，]'
    rf'.*?(?P<option_date>{DATE})[^。；]*?(?:决定|审议通过)作废[^。]*?(?P<options>[\d,]+)份'
)
_ANNUAL_REPORTED_AWARDS = re.compile(
    rf'(?P<year>20\d{{2}})年度员工持股计划第一个锁定期已于(?P<date>{DATE})届满[^。]{{0,240}}?'
    r'可以归属的股份数量为(?P<shares>[\d,]+)股，占公司当前总股本的(?P<ratio>[\d.]+%)'
)


def _roster_and_incentive_proof(claim, target, sources, cutoff, indexed_ids):
    year = claim['year']
    if match_compact(claim['target']) != match_compact(target):
        return None
    quantities = _ANNUAL_CANCELLATION.search(claim['incentive'])
    holders = re.search(r'([\d,]+)(?:名)?人发生了?《', claim['incentive'])
    options = re.search(r'([\d,]+)(?:名)?人', quantities[0].split(quantities['option_date'],1)[1]) if quantities else None
    if not (quantities and holders and options):
        return None
    archived = claim.groupdict()
    rows = []
    if archived.get('table'):
        for line in claim['table'].splitlines()[2:]:
            row = tuple(part.strip() for part in line.strip('|').split('|'))
            if len(row) != 4:
                return None
            rows.append(row)
    results = []
    for sid, raw_pages in _exchange_pages(sources, cutoff):
        if (indexed_ids is not None and sid not in indexed_ids
                or match_compact(target+year+'年年度报告') not in match_compact(raw_pages[1])):
            continue
        pages = {n:match_compact(text) for n,text in raw_pages.items()}
        roster = []
        for n, text in raw_pages.items():
            for line in text.splitlines():
                if m := re.fullmatch(
                    rf'\s*({PERSON})\s+(总裁|董事[、兼]总裁|独立董事|监事会主席)\s+(离任|聘任|选举)\s+(解任|新聘任)\s*',
                    line):
                    roster.append((n,m.groups()))
        if rows and set(rows) != {row for _,row in roster}:
            continue
        if archived.get('management') and (not roster or any(row[0] not in claim['management'] for _,row in roster)):
            continue
        if len({n for n,_ in roster}) > 2 or len({row[0] for _,row in roster}) != len(roster):
            continue
        approval,restricted,option_date,option_count = (
            quantities[k] for k in ('approval','restricted','option_date','options'))
        vesting = None
        for n, body in pages.items():
            involved = (f'{holders[1]}名激励对象发生变动或业绩考核不达标' in body
                        or f'等{holders[1]}人发生' in body)
            if involved and all(mark in body for mark in (
                approval, option_date, f'共计{restricted}股', f'共计{option_count}份'
            )):
                award = _ANNUAL_REPORTED_AWARDS.search(body)
                waiver = re.search(r'放弃第三期股票期权行权共计([\d,]+)份',body)
                if award and waiver and f'作废股票期权共计{waiver[1]}份' in body:
                    vesting = (n, award.groupdict(), waiver[1])
        if not vesting or not roster:
            continue
        n, award, waived = vesting
        if archived.get('vesting'):
            legacy_shares = re.search(r'可以归属的股份数量为([\d,]+)股，占公司当前总股本的([\d.]+%)', claim['vesting'])
            if (award['date'] not in claim['vesting'].replace('**','')
                    or legacy_shares and legacy_shares.groups() != (award['shares'],award['ratio'])):
                continue
        elif f'{waived}份' not in claim['incentive']:
            continue
        cancellations = [(n,m[1]) for n,body in pages.items() if (m:=re.search(
            rf'公司于({DATE})合计注销了{re.escape(restricted)}股限制性股票',body))]
        completed = [n for n,body in pages.items()
                     if (f'决定作废上述其中{options[1]}人已获授但未获准行权的股票期权共计{option_count}份' in body
                         and '报告期内，公司已实际作废上述股票期权' in body)]
        regulator = [n for n,body in pages.items()
                     if '近三年受证券监管机构处罚的情况说明□适用√不适用' in body]
        if len({day for _,day in cancellations})==len(completed)==len(regulator)==1:
            cancellation_page,cancellation_date = min(cancellations)
            if not iso(approval) <= iso(cancellation_date) <= iso(option_date):
                continue
            results.append((sid, roster, n, award, waived, cancellation_page, cancellation_date,
                            completed[0], regulator[0], quantities.groupdict(), holders[1], options[1]))
    return results[0] if len(results)==1 else None


def _annual_roster_and_awards(proof, year):
    sid, roster, incentives, award, waived, cancellation_page, date, option_page, _, amounts, holders, holders_options = proof
    pages = '、'.join(str(n) for n in sorted({page for page,_ in roster}))
    table = '\n'.join('| '+' | '.join(row)+' |' for _,row in roster)
    return (
        f'{year}年董事、监事及高级管理人员变动见年报 PDF 第 {pages} 页。[{sid}]'
        '下表保留年报所列变动情形和原因，离任动机仍待直接证据。\n\n'
        '| 姓名 | 担任的职务 | 变动情形 | 变动原因 |\n| --- | --- | --- | --- |\n'+table+'\n\n'
        f'**股权激励执行时间线**。{amounts["approval"]}审议回购注销{amounts["restricted"]}股限制性股票，'
        f'涉及激励对象变动或考核不达标的{holders}人。同期审议作废{waived}份主动放弃行权的期权'
        f'（年报 PDF 第 {incentives} 页）。[{sid}]'
        f'{date}完成前述限制性股票注销（年报 PDF 第 {cancellation_page} 页）。[{sid}]'
        f'{amounts["option_date"]}审议作废{holders_options}人未获准行权的{amounts["options"]}份股票期权'
        f'（年报 PDF 第 {incentives} 页）。[{sid}]报告期内实际作废见年报 PDF 第 {option_page} 页。[{sid}]'
        '人数按激励事项列示，其中实际离职人数仍待核实。\n\n'
        f'{award["date"]}，{award["year"]}年度员工持股计划首个锁定期届满，首期可归属{award["shares"]}股，'
        f'占当时总股本{award["ratio"]}（年报 PDF 第 {incentives} 页）。[{sid}]'
        '可归属人数及后续处置见第4章“内部激励”。参与者满足归属条件的比例仍待核实。'
    )


def _annual_roster_risk_recap(proof,year):
    sid, regulator = proof[0], proof[8]
    return (
        f'{year}年核心岗位换任和激励权益处理见本章前表及“股权激励执行时间线”。'
        f'年报在“近三年受证券监管机构处罚的情况说明”列示不适用（年报 PDF 第 {regulator} 页）。[{sid}]'
        '以现有公告判断团队稳定性或廉洁风险时，仍需核对离任原因及具体违规事件。'
    )


def project_annual_roster_and_awards(section, target, sources, cutoff='', *, indexed_ids=None):
    """Present the prior-year roster once and keep the subsequent risk section scoped."""
    first, second = _ANNUAL_ROSTER_TABLE.search(section), _ANNUAL_ROSTER_RECAP.search(section)
    if not first:
        return section
    proof = _roster_and_incentive_proof(first,target,sources,cutoff,indexed_ids)
    if not proof:
        return section
    if second and first['year']==second['year'] and proof==_roster_and_incentive_proof(second,target,sources,cutoff,indexed_ids):
        section = section[:second.start()]+_annual_roster_risk_recap(proof,first['year'])+section[second.end():]
    return section[:first.start()]+_annual_roster_and_awards(proof,first['year'])+section[first.end():]


def verified_annual_roster_and_awards(section, finding, target, sources, indexed_ids, cutoff=''):
    old = finding['text'].strip()
    detail = _ANNUAL_ROSTER_TABLE.fullmatch(old)
    recap = _ANNUAL_ROSTER_RECAP.fullmatch(old)
    claim = detail or recap
    if not claim:
        return False
    proof = _roster_and_incentive_proof(claim,target,sources,cutoff,indexed_ids)
    if not proof or _annual_roster_and_awards(proof,claim['year']) not in section:
        return False
    if not recap:
        return True
    from .company_historical_risks import project_personnel_penalty_scope
    original=_annual_roster_risk_recap(proof,claim['year'])
    scoped=project_personnel_penalty_scope(original,7,target,sources,cutoff,indexed_ids=indexed_ids)
    return original in section or scoped in section


_RETAINED_OFFICERS = re.compile(
    r'(?m)^\*\*续任管理人员\*\*\n'
    rf'\*[ \t]+\*\*(?P<chair>{PERSON})\*\*：继续担任董事长[^\n]+\n'
    rf'\*[ \t]+\*\*(?P<deputy>{PERSON})\*\*：继续担任副董事长。\n'
    rf'\*[ \t]+\*\*(?P<finance>{PERSON})\*\*：继续担任董事兼财务总监，持股(?P<finance_shares>[\d,]+)股保持不变。\n'
    rf'\*[ \t]+\*\*(?P<executive>{PERSON})\*\*：继续担任执行副总裁，持股(?P<executive_shares>[\d,]+)股保持不变。\n'
    r'\*[ \t]+\*\*其他留任高管\*\*：包括(?P<others>[^，。\n]+)等，均维持原有职务。$'
)
_COMMITTEE_PROPOSAL = re.compile(
    rf'(?m)^在治理架构调整方面，根据(?P<issuer>[^。\n]+?)(?P<board>第[一二三四五六七八九十]+届董事会第[一二三四五六七八九十]+次会议)'
    rf'决议公告（披露日期(?P<published>{DATE})），公司审议并通过了《关于调整公司董事会提名委员会成员的议案》。'
    r'该议案旨在完善H股发行上市后的公司治理结构，明确调整后提名委员会成员为(?P<names>[^，。\n]+)，'
    rf'其中独立董事(?P<chair>{PERSON})担任主任委员。此项人事架构调整设定了明确的生效时点，即'
    r'自公司本次发行的H股股票在香港联合交易所有限公司上市之日起生效。'
    r'表决结果显示，该议案以(?P<votes>\d+)票同意、0票反对、0票弃权通过。$'
)
_REVIEWED_INTERIM_HEADING = re.compile(
    rf'(?m)^(?P<day>{DATE})，(?P<assigned>{PERSON})不再担任公司高级管理人员，公司披露其工作另有任用。'
    rf'同日，时任高级副总裁(?P<appointed>{PERSON})获聘为公司高级管理人员'
    r'（半年报 PDF 第 \d+ 页）。\[(?P<source>E-[0-9A-F]{12})\]\n\n'
    rf'{DATE}，年度股东会选举第十届董事会，[^\n]+公司披露(?P<term>{PERSON})到期离任'
    r'（半年报 PDF 第 \d+ 页）。\[(?P=source)\]$'
)


def _interim_person_positions(claim, chronology, pages):
    """Locate the current and departed rows in the dated shareholding schedule."""
    finance, executive = (claim[k] for k in ('finance','executive'))
    expected = (
        claim['chair']+'董事长兼总裁', claim['deputy']+'副董事长',
        finance+'董事兼财务总监'+claim['finance_shares']*2,
        executive+'执行副总裁'+claim['executive_shares']*2,
    )
    active = [(n,text) for n,text in pages.items() if all(k in text for k in expected)
              and '现任及报告期内离任董事和高级管理人员持股变动情况' in text]
    if len(active)!=1:
        return None
    n, body = active[0]
    next_page = pages.get(n+1,'')
    if not all(name in body+next_page for name in claim['others'].split('、')):
        return None
    rows = []
    for key, role, tag, page in (
        ('appointed','高级副总裁','新任',n),
        ('assigned','执行副总裁','离任',n+1),
        ('term','高级副总裁','离任',n+1),
    ):
        m = re.search(rf'{chronology[key]}（{tag}）{role}(\d{{1,3}}(?:,\d{{3}})+|\d+)\1(?![\d,])',pages.get(page,''))
        if not m:
            return None
        rows.append((chronology[key],m[1],page))
    return n,rows


_OUTDATED_BOARD_ROSTER = re.compile(
    r'(?m)^根据(?P<issuer>[^。\n]+?股份有限公司)[^\n]+?董事会[^。\n]+?会议决议公告，'
    r'公司现任核心管理层包括[^。\n]+?以及独立董事(?P<names>[\u4e00-\u9fff、]{6,28})。'
    r'上述人员身份及岗位配置由具名原件支持，[^\n]+\[(?P<board>E-[A-F0-9]{12})\]$'
)

_BOARD_TERM = r'第[一二三四五六七八九十]+届'
_UNDATED_NOMINATION = re.compile(
    rf'公司(?P<outgoing>{_BOARD_TERM})董事会(?:'
    r'任期届满，拟进行换届选举。'
    rf'|将于20\d{{2}}年年度股东会选举出新一届董事会之日到期，并启动(?P<incoming>{_BOARD_TERM})董事会换届选举。'
    rf'|即将到期，拟选举(?P<tail_term>{_BOARD_TERM})董事会，)'
)
_PLAIN_NOMINEES = re.compile(
    r'非独立董事候选人包括(?P<directors>[^，。；：\n]+)[，；]'
    r'独立董事候选人包括(?P<independent>[^，。；：\n]+)。'
)

_OLD_PROSPECTUS_HEADER = '披露，公司现任董事及高级管理人员的姓名、职务、年龄、任期起始日期及主要履历如下表所示。'
_DATED_PROSPECTUS_HEADER = '披露，下表列示该募集说明书披露时点的董事及高级管理人员。后续董事会换届见本节股东会决议。'


_PROSPECTUS_BOARD_ROSTER = re.compile(
    rf'(?m)^在人员配置与治理结构方面，公司董事会由董事长兼总裁(?P<chair>{PERSON})、'
    rf'副董事长(?P<deputy>{PERSON})、董事(?P<director>{PERSON})、董事(?P<new>{PERSON})、'
    rf'独立董事(?P<independent>[\u4e00-\u9fff、]{{5,32}})以及职工代表董事(?P<employee>{PERSON})组成。'
    r'(?=[^\n]+\n\n\[(?P<source>E-[A-F0-9]{12})\])'
)


def project_historical_board_snapshot(section,target,sources,cutoff='',*,indexed_ids=None):
    """Keep organization and leadership chapters on their respective disclosure dates."""
    from .company_growth_review import _issuer_prospectus_pages

    claim=_PROSPECTUS_BOARD_ROSTER.search(section)
    if not claim:
        return section
    wanted=(claim['chair']+'董事长',claim['deputy']+'副董事长',claim['director']+'董事',
            claim['new']+'董事',claim['employee']+'职工代表董事',
            *(name+'独立董事' for name in claim['independent'].split('、')))
    witnesses={(sid,page) for sid,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids)
               if sid==claim['source'] for page,body in pages.items()
               if '表：公司现任董事及高管人员基本情况表' in body and all(row in body for row in wanted)}
    if len(witnesses)!=1:
        return section
    source,page=witnesses.pop()
    roster=claim[0].removeprefix('在人员配置与治理结构方面，公司董事会由').removesuffix('组成。')
    revised=(f'本期募集说明书披露时，董事会由{roster}组成（募集说明书 PDF 第 {page} 页）。[{source}]'
             '后续董事会换届情况见第7章。')
    return section[:claim.start()]+revised+section[claim.end():]


def replay_dated_prospectus_header(previous,target,sources,cutoff,indexed_ids):
    from .company_growth_review import _issuer_prospectus_pages

    if _OLD_PROSPECTUS_HEADER not in previous:
        return previous
    title=re.match(r'根据《([^》]*募集说明书)》',previous)
    if not title:
        return previous
    for _,pages in _issuer_prospectus_pages(sources,target,cutoff,indexed_ids):
        if (match_compact(title[1]) in pages[1]
                and any('表：公司现任董事及高管人员基本情况表' in body for body in pages.values())):
            return previous.replace(_OLD_PROSPECTUS_HEADER,_DATED_PROSPECTUS_HEADER,1)
    return previous


def _board_nomination_date(pages, issuer):
    notice=match_compact(pages.get(1,''))
    nomination=re.search(r'于(20\d{2}年\d{1,2}月\d{1,2}日)[^。]{0,42}召开[^。]{0,38}董事会',notice)
    if nomination and '次会议决议公告' in notice and issuer in notice:
        return nomination[1]


def _board_elections(originals, issuer, nomination):
    elections=[]
    for sid,pages in originals:
        cover=match_compact(pages[1])
        if issuer not in cover or '年度股东会决议公告' not in cover:
            continue
        meeting=re.search(r'股东(?:大会|会)召开的时间[：:]?(20\d{2}年\d{1,2}月\d{1,2}日)',cover)
        if not meeting or meeting[1][:4]!=nomination[:4] or iso(meeting[1])<=iso(nomination):
            continue
        for page,raw in pages.items():
            body=match_compact(raw).split('涉及重大事项',1)[0]
            if '累积投票议案表决情况' not in body or '是否当选' not in body:
                continue
            groups=[]
            terms=set()
            for key in ('非独立董事','独立董事'):
                rows=re.search(rf'关于提名({_BOARD_TERM})董事会{key}候选人的议案》([^《]+)',body)
                if not rows:
                    break
                names=tuple(re.findall(
                    r'\d+\.\d{2}([\u4e00-\u9fffA-Za-z（）()·]+?)\d{1,3}(?:,\d{3})+\d+\.\d{4}是',rows[2]))
                if not names:
                    break
                terms.add(rows[1])
                groups.append(names)
            if len(groups)==2 and len(terms)==1:
                elections.append((terms.pop(),meeting[1],sid,page,*groups))
    return elections


def _date_nomination_recaps(section, originals, issuer):
    def revise(paragraph):
        claim=_UNDATED_NOMINATION.search(paragraph)
        if not claim:
            return paragraph
        witnesses=[]
        for sid,pages in originals:
            if f'[{sid}]' not in paragraph:
                continue
            nomination=_board_nomination_date(pages,issuer)
            if not nomination:
                continue
            for term,day,vote,vote_page,directors,independent in _board_elections(originals,issuer,nomination):
                incoming=claim['incoming'] or claim['tail_term']
                if incoming and incoming!=term:
                    continue
                if not incoming and not paragraph[claim.end():].startswith(term+'董事会'):
                    continue
                nomination_pages=[
                    page for page,body in ((n,match_compact(raw)) for n,raw in pages.items())
                    if f'关于提名{term}董事会独立董事候选人的议案' in body
                    and f'公司{claim["outgoing"]}董事会将于' in body
                ]
                if len(nomination_pages)==1:
                    witnesses.append((nomination,sid,nomination_pages[0],term,day,vote,vote_page,directors,independent))
        if len(witnesses)!=1:
            return paragraph
        nomination,sid,notice_page,term,day,vote,vote_page,directors,independent=witnesses[0]
        roster=_PLAIN_NOMINEES.search(paragraph,claim.end())
        if roster and (
            tuple(match_compact(n) for n in roster['directors'].split('、'))==directors
            and tuple(match_compact(n) for n in roster['independent'].split('、'))==independent
        ):
            paragraph=paragraph[:roster.start()]+paragraph[roster.end():]
            paragraph=paragraph.replace('之日。其中，','之日。',1)
        elif claim['tail_term']:
            return paragraph
        replacement=(
            f'{nomination}，董事会审议{term}董事会人选及换届安排（董事会决议 PDF 第 {notice_page} 页）。[{sid}]'
            f'{day}，年度股东会选出{term}董事会的非独立董事和独立董事（股东会决议 PDF 第 {vote_page} 页）。[{vote}]'
        )
        tail=paragraph[claim.end():]
        if claim['tail_term'] and tail==f'[{sid}]':
            # The board source is already attached to the nomination sentence.
            tail=''
        return paragraph[:claim.start()]+replacement+tail

    return '\n'.join(revise(line) for line in section.split('\n'))


def project_board_election_timeline(section,target,sources,cutoff='',*,indexed_ids=None):
    """Date nomination recaps and separate the outgoing roster from the vote."""
    if not (_OUTDATED_BOARD_ROSTER.search(section) or _UNDATED_NOMINATION.search(section)):
        return section
    issuer=match_compact(target)
    originals=[(sid,pages) for sid,pages in _exchange_pages(sources,cutoff)
               if indexed_ids is None or sid in indexed_ids]
    section=_date_nomination_recaps(section,originals,issuer)
    claim=_OUTDATED_BOARD_ROSTER.search(section)
    if not claim or match_compact(claim['issuer'])!=issuer:
        return section
    board=next((pages for sid,pages in originals if sid==claim['board']),{})
    nomination=_board_nomination_date(board,issuer)
    if not nomination:
        return section
    elections=_board_elections(originals,issuer,nomination)
    if len(elections)!=1:
        return section
    _,day,sid,page,directors,independent=elections[0]
    departing=set(claim['names'].split('、'))-set(independent)
    if not departing:
        return section
    handover=set()
    for source,pages in originals:
        if match_compact(f'{target}{day[:4]}年半年度报告') not in match_compact(pages[1]):
            continue
        for number,raw in pages.items():
            body=match_compact(raw)
            if '公司董事、高级管理人员变动情况' in body and all(
                    name+'独立董事离任换届'+day in body for name in departing):
                handover.add((source,number))
    if len(handover)!=1:
        return section
    interim,number=handover.pop()

    def display(name):
        if 'dengfeng' in name:
            return name.replace('dengfeng','Deng Feng')
        return name

    names='、'.join(display(name) for name in independent)
    departures='、'.join(name for name in claim['names'].split('、') if name in departing)
    result=(f'{day}，年度股东会选举新一届董事会。非独立董事当选人为{"、".join(directors)}，'
            f'独立董事当选人为{names}（股东会决议 PDF 第 {page} 页）。[{sid}]'
            f'同日，{departures}任期届满离任（半年报 PDF 第 {number} 页）。[{interim}]')
    updated=section[:claim.start()]+result+section[claim.end():]
    # The earlier table carries the ages and biographies from its own source period.
    return updated.replace(_OLD_PROSPECTUS_HEADER,_DATED_PROSPECTUS_HEADER,1)


def project_interim_board_scope(section,target,sources,cutoff='',*,indexed_ids=None):
    """Cite the actual shareholding schedule and the separate contingent proposal."""
    from .company_evidence import get
    from .company_source_review import evidence_id
    from .company_board_credit import project_board_meeting_votes

    chronology = _REVIEWED_INTERIM_HEADING.search(section)
    officers = _RETAINED_OFFICERS.search(section)
    committee = _COMMITTEE_PROPOSAL.search(section)
    edits = []
    matching = set()
    if committee and committee['issuer']==target:
        date = iso(committee['published'])
        matching = {evidence_id(s) for s in sources if f'/{date}/' in str(get(s,'url') or '')}
    for sid,raw in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages = {n:match_compact(body) for n,body in raw.items()}
        if officers and chronology and sid==chronology['source'] and chronology['day'][:4]+'年半年度报告' in pages[1]:
            proof = _interim_person_positions(officers,chronology,pages)
            if proof:
                n, rows = proof
                new, assigned, term = rows
                revised = (
                    f'半年报持股表列示{officers["chair"]}为董事长兼总裁、{officers["deputy"]}为副董事长。'
                    f'董事兼财务总监{officers["finance"]}持股{officers["finance_shares"]}股、'
                    f'执行副总裁{officers["executive"]}持股{officers["executive_shares"]}股，期初与期末相同。'
                    f'{new[0]}期初及期末均持有{new[1]}股（半年报 PDF 第 {n} 页）。[{sid}]'
                    f'{assigned[0]}和{term[0]}的期初、期末持股数分别均为{assigned[1]}股和{term[1]}股'
                    f'（半年报 PDF 第 {assigned[2]} 页）。[{sid}]'
                    f'{officers["others"]}的报告期职务见半年报 PDF 第 {n}、{n+1} 页。[{sid}]'
                )
                edits.append((officers,revised))
        if sid not in matching or match_compact(target+committee['board']+'决议公告') not in pages[1]:
            continue
        meeting = re.search(rf'于({DATE})[^。]*?召开了{committee["board"]}，',pages[1])
        if not meeting or iso(meeting[1])>iso(committee['published']):
            continue
        expected = (
            '关于调整公司董事会提名委员会成员的议案',
            f'提名委员会成员：{committee["names"]}，其中独立董事{committee["chair"]}先生任该委员会主任委员。',
            '上述调整自公司本次发行的h股股票在香港联合交易所有限公司上市之日起生效。',
            f'表决结果：{committee["votes"]}票同意、0票反对、0票弃权。',
        )
        for page,body in pages.items():
            anchor = body.find(expected[0])
            if anchor < 0 or not all(x in body[anchor:anchor+650] for x in expected):
                continue
            revised = (
                f'{meeting[1]}，{committee["board"]}审议提名委员会调整，'
                f'拟由{committee["names"]}组成，{committee["chair"]}任主任委员，'
                f'{committee["votes"]}票同意、0票反对、0票弃权。'
                '该方案以本次发行的H股在香港联交所上市为生效条件'
                f'（董事会决议 PDF 第 {page} 页）。[{sid}]'
                '实际董事换届见本节的半年报披露。'
            )
            edits.append((committee,revised))
    for match,revised in sorted(edits,key=lambda item:item[0].start(),reverse=True):
        if sum(other.span()==match.span() for other,_ in edits)==1:
            section=section[:match.start()]+revised+section[match.end():]
    return project_board_meeting_votes(section,target,sources,cutoff,indexed_ids=indexed_ids)


def verified_interim_board_scope(section,finding,target,sources,indexed_ids,cutoff=''):
    """Require the 3 distinct original disclosures before closing an old compound finding."""
    text = finding['text'].strip()
    interim = _INTERIM_RECAP.search(text)
    if not interim or not _COMMITTEE_PROPOSAL.search(text):
        return False
    old_holding = re.findall(r'期初及期末持股数均为([\d,]+)股',interim[0])
    if len(old_holding)!=3:
        return False
    timeline = project_interim_roster_changes(text,target,sources,cutoff,indexed_ids=indexed_ids)
    revised = project_interim_board_scope(timeline,target,sources,cutoff,indexed_ids=indexed_ids)
    if timeline==text or timeline==revised or '期初、期末持股数分别均为' not in revised:
        return False
    if ('该方案以本次发行的H股在香港联交所上市为生效条件' not in revised
            or '长期决策协同仍需结合多期会议及执行情况。' not in revised
            or f'{interim["appointed"]}期初及期末均持有{old_holding[2]}股' not in revised
            or f'{interim["assigned"]}和{interim["term"]}的期初、期末持股数分别均为{old_holding[0]}股和{old_holding[1]}股' not in revised):
        return False
    return revised in section


_EXECUTIVE_BIO_TABLE = re.compile(
    r'(?m)^\| 姓名身份 \| 岗位 \| 履历来源 \| 任职起止 \| 变动状态 \| 关联主体及有效期 \| 具体治理事件 \|\n'
    r'\|(?:[^|\n]*\|){7}\n'
    rf'\| (?P<founder>{PERSON})（创始人） \| 董事长（曾任总裁） \| 2024年年度报告、百度百科公开表述 \|'
    r' (?P<began>19\d{2})[～—-](?P<founded>19\d{2})年：国务院某直属机关工作；<br>[^|\n]+\|[^|\n]+\|[^|\n]+\|[^|\n]+\|\n'
    rf'\| (?P<deputy>{PERSON}) \| 副董事长 \| 百度百科公开表述 \| (?P<joined>19\d{{2}})年加入用友公司；'
    r'<br>20\d{2}年\d+月至今任副董事长 \| 现任 \|[^|\n]+\|[^|\n]+\|$'
)



_VERIFIED_EXECUTIVE_BIO_TABLE = re.compile(
    r'(?m)^20\d{2}年半年报所列职务如下[^\n]+\n\n'
    r'\| 姓名 \| 职务／披露时点 \| 履历要点（公司自述） \| 出处 \|\n'
    r'\|(?:[^|\n]*\|){4}\n'
    rf'\| (?P<founder>{PERSON}) \| 董事长兼总裁 \| (?P<began>19\d{{2}})—(?P<founded>19\d{{2}})年'
    r'在国务院机关事务管理局工作[^\n]+\n'
    rf'\| (?P<deputy>{PERSON}) \| 副董事长 \| (?P<joined>19\d{{2}})年加入用友[^\n]+$'
)
_REPEATED_EXECUTIVE_LOOKUP = re.compile(
    r'(?m)^根据公开披露资料，[^。\n]+核心创始人及现任董事长为[^\n]+\n\n'
    r'除公司内部职务外，[^。\n]+兼任多项社会及行业职务[^\n]+\n\n'
    r'另一核心管理人员[^\n]+分管公司财务、基地建设和董事会薪酬委员会工作[^\n]+\n\n'
    r'(?P<committee>在公司治理机制方面，公司章程规定董事会下设提名委员会，[^\n]+?)'
    r'这一制度安排明确了高层管理人员选拔的程序性规范，但本次提供的片段未包含[^\n]+\n\n'
    r'\| 姓名 \| 出生年月/学历 \| 关键履历节点 \| 现任职务 \| 其他主要兼职/背景 \| 资料来源 \|\n'
    r'\|(?:[^|\n]*\|){6}\n'
    r'\|[^\n]+\n\|[^\n]+加入用友[^\n]+\n\n'
    r'注：上述信息基于公司披露的年报及百科词条整理[^\n]+\n\n'
    r'(?:(?P<cites>(?:\[E-[0-9A-F]{12}\])+)\n\n)?'
)
_STALE_EXECUTIVE_GAP = re.compile(
    r'(?m)^本次核验资料仅包含百度百科关于创始人[^\n]+其他关键管理人员变动情况。\n\n'
)


def _render_executive_bio(claim,target,sources,cutoff,indexed_ids):
    founder,deputy,began,founded,joined = (claim[k] for k in ('founder','deputy','began','founded','joined'))
    history = set()
    annual = set()
    interim = set()
    for sid,native in _exchange_pages(sources,cutoff):
        if indexed_ids is not None and sid not in indexed_ids:
            continue
        pages = {page:match_compact(text) for page,text in native.items()}
        title=pages[1]
        if match_compact(target) not in title:
            continue
        if '2024年年度报告' in title:
            for page,body in pages.items():
                if (f'{began}至{founded}年在国务院某直属机关工作' in body
                        and f'{founded}年与苏启强先生共同出资创建用友软件服务社' in body
                        and f'{founder}创立用友公司前曾在国务院机关事务管理局工作' in body):
                    history.add((sid,page))
        if (year:=re.search(r'(20\d{2})年年度报告',title)) and int(year[1])>2024:
            roster=[]
            bios=[]
            for page,body in pages.items():
                deputy_date = re.search(rf'{deputy}副董事长[男女]\d{{2}}({DATE})',body)
                if deputy_date and re.search(rf'{founder}董事长.{{0,110}}?总裁({DATE})',body):
                    roster.append((page,deputy_date[1]))
                if all(term in body for term in (
                    f'{founder}董事长{founder}先生',f'{founded}年创建用友公司',
                    f'{deputy}副董事长{deputy}先生',f'{joined}年加入用友，曾任公司副董事长、总裁、财务总监等职务',
                    '目前还担任畅捷通信息技术股份有限公司监事会主席',
                    '曾任公司董事长、总裁等职务，现任公司董事长兼总裁，目前还担任畅捷通信息技术股份有限公司董事长',
                )):
                    bios.append(page)
            if len(roster)==len(bios)==1:
                annual.add((int(year[1]),sid,roster[0],bios[0]))
        if year:=re.search(r'(20\d{2})年半年度报告',title):
            for page,body in pages.items():
                if all(term in body for term in (
                    '现任及报告期内离任董事和高级管理人员持股变动情况',
                    founder+'董事长兼总裁',deputy+'副董事长',
                )):
                    interim.add((int(year[1]),sid,page))
    if len(history)!=1 or not annual or not interim:
        return '', ''
    annual_year=max(row[0] for row in annual)
    interim_year=max(row[0] for row in interim)
    annual_latest=[row for row in annual if row[0]==annual_year]
    interim_latest=[row for row in interim if row[0]==interim_year]
    if len(annual_latest)!=1 or len(interim_latest)!=1 or interim_year<=annual_year:
        return '', ''
    old,biography=history.pop()
    _,year_id,(roster,deputy_date),profiles=annual_latest[0]
    _,interim_id,interim_n=interim_latest[0]
    deputy_date=iso(deputy_date)
    start_y,start_m,start_d=map(int,deputy_date.split('-'))
    revised=(
        f'{interim_year}年半年报所列职务如下（半年报 PDF 第 {interim_n} 页）。[{interim_id}]\n\n'
        '| 姓名 | 职务／披露时点 | 履历要点（公司自述） | 出处 |\n'
        '| --- | --- | --- | --- |\n'
        f'| {founder} | 董事长兼总裁 | {began}—{founded}年在国务院机关事务管理局工作，'
        f'{founded}年与苏启强共同创办用友软件服务社。{annual_year}年报另列其为畅捷通董事长。'
        f' | 2024年报 PDF 第 {biography} 页 [{old}]；{annual_year}年报 PDF 第 {profiles} 页 [{year_id}] |\n'
        f'| {deputy} | 副董事长 | {joined}年加入用友，曾任总裁、财务总监等。{annual_year}年报任职表列其副董事长任期始于'
        f'{start_y}年{start_m}月{start_d}日，履历另列其为畅捷通监事会主席。'
        f' | {annual_year}年报 PDF 第 {roster}、{profiles} 页 [{year_id}] |'
    )
    return revised, year_id


def project_executive_bio_table(section,target,sources,cutoff='',*,indexed_ids=None):
    """Bind the comparison table to dated issuer biographies and current officer disclosures."""
    claim = _EXECUTIVE_BIO_TABLE.search(section) or _VERIFIED_EXECUTIVE_BIO_TABLE.search(section)
    if not claim:
        return section
    revised, _ = _render_executive_bio(claim,target,sources,cutoff,indexed_ids)
    if not revised:
        return section
    founder,deputy=claim['founder'],claim['deputy']
    updated = section[:claim.start()]+revised+section[claim.end():]
    duplicate = _REPEATED_EXECUTIVE_LOOKUP.search(updated,0,claim.start())
    if duplicate and all(name in duplicate[0] for name in (founder,deputy)):
        # The term and career table is backed by the issuer originals above.
        # Keep the adjacent nomination procedure and its citations in place.
        citations = duplicate['cites']+'\n\n' if duplicate['cites'] else ''
        updated = (updated[:duplicate.start()]+duplicate['committee'].rstrip()+'\n\n'
                   +citations+updated[duplicate.end():])
    if re.search(r'(?m)^具名原件披露了核心管理团队成员的详细履历与现任职务：[^\n]+\[E-[0-9A-F]{12}\]',updated):
        updated = _STALE_EXECUTIVE_GAP.sub('',updated,count=1)
    return updated



def verified_executive_bio_relocation(section,finding,target,sources,cutoff='',*,indexed_ids=None):
    """Reuse historical reviews only when the replacement is reproduced from original filings."""
    old = str(finding.get('text') or '').strip()
    redundant = _REPEATED_EXECUTIVE_LOOKUP.fullmatch(old+'\n\n')
    stale_gap = _STALE_EXECUTIVE_GAP.fullmatch(old+'\n\n')
    if not (redundant or stale_gap) or old in section:
        return False
    table = _VERIFIED_EXECUTIVE_BIO_TABLE.search(section)
    if not table:
        return False
    revised, annual = _render_executive_bio(table,target,sources,cutoff,indexed_ids)
    if revised != table[0]:
        return False
    if redundant:
        return redundant['committee'].rstrip() in section
    profile = '具名原件披露了核心管理团队成员的详细履历与现任职务'
    if profile not in section:
        return False
    return any(sid == annual and any(
        all(token in match_compact(text) for token in ('吴政平','1992年加入用友','财务总监'))
        for text in pages.values()
    ) for sid,pages in _exchange_pages(sources,cutoff))



_MEDIA_TENURE_CONFLICT = re.compile(
    r'此外，新浪财经公开的高管信息显示，(?P<name>[^，。\n]+?)先生曾于'
    r'(?P<start_year>20\d{2})年(?P<start_month>\d{1,2})月(?P<start_day>\d{1,2})日至'
    r'(?P<end_year>20\d{2})年(?P<end_month>\d{1,2})月(?P<end_day>\d{1,2})日期间担任公司(?P<role>[^，。\n]+)，'
    r'并于(?P<join_year>20\d{2})年(?P<join_month>\d{1,2})月加入(?P<short_name>[^，。\n]+)分管国际业务，'
    r'该信息反映了早期管理团队的构成情况。\[(?P<source>E-[0-9A-F]{12})\]'
)


def project_media_tenure_conflict(section,target,sources,*,indexed_ids=None):
    """Keep conflicting profile dates visible for a secondary-source historical tenure."""
    from .company_evidence import get, source_body
    from .company_source_review import evidence_id
    from .company_text import match_compact
    from urllib.parse import urlsplit

    claim = _MEDIA_TENURE_CONFLICT.search(section)
    if not claim or (indexed_ids is not None and claim['source'] not in indexed_ids):
        return section

    start = f'{int(claim["start_year"]):04d}-{int(claim["start_month"]):02d}-{int(claim["start_day"]):02d}'
    end = f'{int(claim["end_year"]):04d}-{int(claim["end_month"]):02d}-{int(claim["end_day"]):02d}'
    joined = f'{int(claim["join_year"]):04d}-{int(claim["join_month"]):02d}'
    if start[:7]>=joined:
        return section

    for source in sources:
        if evidence_id(source)!=claim['source']:
            continue
        url=urlsplit(str(get(source,'url') or ''))
        raw,origin=source_body(source)
        body=match_compact(raw)
        bio = f'简历{claim["name"]}先生'
        employment = f'{target}{claim["role"]}{start}{end}'
        joined_phrase = f'{int(claim["join_year"])}年{int(claim["join_month"])}月加入{claim["short_name"]}，分管公司国际业务'
        if (not url.hostname or not url.hostname.endswith('.sina.com.cn') or origin=='discovery_summary'
                or not all(match_compact(marker) in body for marker in (bio,employment,joined_phrase))):
            continue
        replacement=(
            f'新浪财经的历史高管资料将{claim["name"]}列为公司{claim["role"]}，'
            f'任职表列示{start}至{end}。同一页面的简历记载其于'
            f'{int(claim["join_year"])}年{int(claim["join_month"])}月加入并分管国际业务。'
            f'任职表的起始时间早于简历所列加入时间，任职起点仍需对应任命公告核实。[{claim["source"]}]'
        )
        return section[:claim.start()]+replacement+section[claim.end():]
    return section
