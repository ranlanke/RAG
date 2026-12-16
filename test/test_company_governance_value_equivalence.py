import json
import pytest
from report_agents.company_governance import build_governance_package, read_fields

TARGET='青禾精密股份有限公司'
CODE='91110108587665983J'


def package(field,values):
    facts=[];sources=[]
    for i,value in enumerate(values):
        url=f'structured://isolated-governance/{i}'
        sources.append({'url':url,'title':TARGET+'登记信息','content':f'企业名称：{TARGET}\n{field}：{value}',
            'source_metadata':{'entity_validation':'verified','content_kind':'structured_data','tool':'get_company_registration_info'}})
        facts.append({'evidence_id':f'E-{i:012X}','source_url':url,'company_name':TARGET,
            'evidence_scope':'target_direct','eligible_for_report':True,'source_entity_validation':'verified',
            'claim_type':'source_excerpt','fact':TARGET+'登记记录。'})
    return build_governance_package({'facts':facts},TARGET,sources),sources


@pytest.mark.parametrize('variant',['2011 年 12 月 20 日','2011年12月20日','2011/12/20','2011.12.20','2011-12-20'])
def test_calendar_equivalence_keeps_raw_values_without_a_false_conflict(variant):
    values=['2011-12-20',variant]
    result,_=package('成立日期',values)
    assert not [r for r in result['conflicts'] if r['field']=='成立日期']
    assert {r['value'] for r in result['facts'] if r.get('field')=='成立日期'}==set(values)


@pytest.mark.parametrize('other',['2011-12-21','2012-12-20','2011年12月','2011年12月20日整体改制','2011-02-30','20/12/2011'])
def test_distinct_incomplete_invalid_and_narrative_dates_remain_distinct(other):
    result,_=package('成立日期',['2011-12-20',other])
    assert any(r['field']=='成立日期' for r in result['conflicts'])
    assert any(r.get('value')==other for r in result['facts'])


def test_invalid_calendar_dates_are_not_silently_equated():
    result,_=package('成立日期',['2011-02-30','2011年2月30日'])
    assert any(r['field']=='成立日期' for r in result['conflicts'])


@pytest.mark.parametrize('suffix',['） ，公司类型为股份有限','），公司类型为股份有限',')，企业类型为有限责任公司','）'])
@pytest.mark.parametrize('container',['plain','table','json'])
def test_identifier_boundary_is_shared_by_native_record_containers(suffix,container):
    value=CODE+suffix
    if container=='plain':raw=f'企业名称：{TARGET}\n统一社会信用代码：{value}'
    elif container=='table':raw=f'| 字段 | 值 |\n| --- | --- |\n| 企业名称 | {TARGET} |\n| 统一社会信用代码 | {value} |'
    else:raw=json.dumps({'companyName':TARGET,'creditCode':value},ensure_ascii=False)
    original=raw
    fields,_=read_fields(raw,TARGET)
    assert fields['统一社会信用代码']==CODE and raw==original


@pytest.mark.parametrize('value',[
    CODE+'A），公司类型为股份有限',CODE[:-1]+'），公司类型为股份有限',
    CODE+'），旧代码为123456789012345678',CODE+'），公司类型为股份有限，新代码123456789012345678',
    CODE+'，公司类型为股份有限',CODE+'附注',
])
def test_identifier_does_not_guess_across_unknown_or_multiple_values(value):
    fields,_=read_fields(f'企业名称：{TARGET}\n统一社会信用代码：{value}',TARGET)
    assert fields['统一社会信用代码']==value


def test_native_identifier_suffix_does_not_create_a_conflict_and_source_text_is_unchanged():
    result,sources=package('统一社会信用代码',[CODE,CODE+'） ，公司类型为股份有限'])
    assert not [r for r in result['conflicts'] if r['field']=='统一社会信用代码']
    assert '公司类型为股份有限' in sources[1]['content']


@pytest.mark.parametrize('values',[
    ['36000万元','46100万元','46337.2121万元'],['100万元','100万美元'],[CODE,'91110108587665984J']
])
def test_real_capital_currency_and_identifier_differences_are_not_collapsed(values):
    field='统一社会信用代码' if values[0]==CODE else '注册资本'
    result,_=package(field,values)
    assert any(r['field']==field for r in result['conflicts'])
def test_dedicated_registry_citation_keeps_lookup_date_distinct_from_research_cutoff():
    from report_agents.company_governance import bind_dedicated_registry_rows
    from report_agents.company_source_review import evidence_id

    target='样本软件股份有限公司'
    identifier='91110000600001760P'
    source={'title':'工商登记','url':'structured://registry/same-company',
            'content':'{"企业名称":"样本软件股份有限公司","统一社会信用代码":"91110000600001760P",'
                      '"注册资本":"341699.7409万元","登记状态":"存续（在营、开业、在册）"}',
            'source_metadata':{'tool':'get_company_registration_info','entity_validation':'verified',
                               'retrieved_at':'2026-12-13T10:38:22'}}
    body=('## 2. 工商\n\n### 主体工商信息表\n\n'
          '| 项目 | 内容/状态 | 备注/依据 |\n| --- | --- | --- |\n'
          f'| **统一社会信用代码** | {identifier} | 平台数据 |\n'
          '| **注册资本及单位** | 341,699.7409万人民币 | 平台数据 |\n'
          '| **登记状态** | 存续（在营、开业、在册） | 年报表述为“存续（上市）” |\n'
          '\n2. **登记状态判定**：鉴于公司发行债券，可确认为有效存续状态。\n'
          '\n### 股权与治理信息表\n\n以下内容保持原样。')
    result=bind_dedicated_registry_rows(body,target,identifier,[source],'2026-12-12')
    assert f'341699.7409万元 | 企查查工商登记（查询于2026-12-13，晚于研究截止日）[{evidence_id(source)}]' in result
    assert '存续（上市）' not in result
    assert '登记状态按该查询时点引用' in result
    assert '发行债券' not in result
    assert bind_dedicated_registry_rows(body,target,'',[source],'2026-12-12')==result
    ambiguous=body.replace('| **注册资本及单位**', '| 统一社会信用代码 | 911100006000017601 | 平台数据 |\n| **注册资本及单位**')
    assert bind_dedicated_registry_rows(ambiguous,target,'',[source],'2026-12-12')==ambiguous
    assert bind_dedicated_registry_rows(result,target,identifier,[source],'2026-12-12')==result
    assert bind_dedicated_registry_rows(body,target,'911100006000017601',[source],'2026-12-12')==body


def test_dedicated_registry_uses_the_platform_snapshot_for_operating_fields():
    from report_agents.company_governance import bind_dedicated_registry_rows
    from report_agents.company_source_review import evidence_id

    target='样本软件股份有限公司'
    source={'title':'工商登记','url':'structured://registry/snapshot',
            'content':'{"企业名称":"样本软件股份有限公司","统一社会信用代码":"91110000600001760P",'
                      '"登记状态":"存续","核准日期":"2026-07-06","参保人数":"51","分支机构参保人数":"18"}',
            'source_metadata':{'tool':'get_company_registration_info','entity_validation':'verified',
                               'retrieved_at':'2026-12-03T17:30:00'}}
    sid=evidence_id(source)
    other='E-123456ABCDEF'
    proof=f'企查查工商登记（查询于2026-12-03）[{sid}]'
    body=('## 2. 工商\n\n### 主体工商信息表\n\n'
          '| 字段 | 登记记录 | 来源 |\n| --- | --- | --- |\n'
          f'| 核准日期 | 2026-07-06 | 企查查平台记录 [{sid}][{other}] |\n'
          f'| 参保人数 | 51人（另有分支机构参保18人） | 企查查平台记录 [{sid}][{other}] |\n'
          f'| 登记状态 | 存续 | 企查查平台记录 [{sid}][{other}]<br>另载事项 [{other}] |\n'
          '\n3. **时间口径**：企查查记录的核准日期为2026-07-06，晚于2025年半年报报告期。'
          '鉴于研究截止时间为2026-12-03，该日期为本次取得的平台记录所列核准日期，'
          '且核心字段与中报保持一致，未发现重大变更冲突。')
    result=bind_dedicated_registry_rows(body,target,'91110000600001760P',[source],'2026-12-03')
    assert f'| 核准日期 | 2026-07-06 | {proof} |' in result
    assert f'| 参保人数 | 51人（另有分支机构参保18人） | {proof} |' in result
    assert f'| 登记状态 | 存续 | {proof}<br>另载事项 [{other}] |' in result
    assert '对应的登记事项及办结日仍待登记原件确认。' in result
    assert '未发现重大变更冲突' not in result
    earlier=body.replace('该日期为本次取得的平台记录所列核准日期','该核准日期代表了最新的工商备案状态')
    assert bind_dedicated_registry_rows(earlier,target,'91110000600001760P',[source],'2026-12-03')==result
    unrelated=earlier.replace('核准日期为2026-07-06','核准日期为2026-07-07')
    assert '核准日期为2026-07-07' in bind_dedicated_registry_rows(unrelated,target,'91110000600001760P',[source],'2026-12-03')
