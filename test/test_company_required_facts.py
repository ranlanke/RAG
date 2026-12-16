import pytest

from report_agents.company_required_facts import retain_required_facts,validate_output_citations


@pytest.mark.parametrize('aspect,label,value',[('人员配置','在职人员','2,400'),('业务交付','已验收项目','1,280')])
def test_required_metric_stays_in_body_and_matches_exact_evidence(aspect,label,value):
    iid='I-abcdef0123456789'
    quote=f'{label}的数量合计 {value}'
    rows=[{'information_id':iid,'text':quote+'。本期另有其他背景数据。','evidence_ids':['E-123456789ABC']}]
    plan={'source_handling':[{'information_id':iid,'disposition':'main'}],
        'questions':[{'aspect':aspect,'source_ids':[iid],'required_facts':[
            {'information_id':iid,'quote':quote},{'information_id':iid,'quote':'无依据的收入 946'}]}]}
    paragraph={'finding_id':'old','aspect':aspect,'text':f'预算为 {value} 元。','information_ids':[iid]}
    result=retain_required_facts([paragraph],rows,plan)
    assert len(result)==2 and result[0]==paragraph and quote in result[1]['text']
    assert retain_required_facts(result,rows,plan)==result
    supported={**paragraph,'text':f'{label}总数为{value.replace(",", "")}。'}
    assert retain_required_facts([supported],rows,plan)==[supported]
    wrong={**supported,'text':supported['text'].replace('。','0。')}
    assert len(retain_required_facts([wrong],rows,plan))==2
    validate_output_citations(result,rows)
    with pytest.raises(ValueError,match='unknown_output_citation'):
        validate_output_citations([{**paragraph,'information_ids':[iid[:10]]}],rows)
    with pytest.raises(ValueError,match='unknown_output_citation'):
        validate_output_citations([{**paragraph,'text':'来源：I-abcdef01'}],rows)


@pytest.mark.parametrize('aspect',['内部治理','业务运营'])
def test_required_quote_is_not_reinserted_after_display_heading_changes(aspect):
    from report_agents.company_semantic_review import prepare_findings

    iid='I-abcdef0123456789'
    other='I-123456789abcdef0'
    quote='审议事项；\n\n## 表决结果：7 票同意、0 票反对、0 票弃权。\n\n表决结束。'
    rows=[{'information_id':iid,'text':quote},{'information_id':other,'text':'另一份材料。'}]
    plan={'source_handling':[{'information_id':iid,'disposition':'main'}],
        'questions':[{'aspect':aspect,'source_ids':[iid],'required_facts':[{'information_id':iid,'quote':quote}]}]}
    saved=retain_required_facts([],rows,plan)
    rendered=prepare_findings(saved,rows,8,aspect)
    assert '**表决结果' in rendered[0]['text']
    assert retain_required_facts(rendered,rows,plan)==rendered
    unbound=[{**rendered[0],'finding_id':'other','information_ids':[other]}]
    assert retain_required_facts(unbound,rows,plan)[1]==saved[0]


def test_required_quote_ending_in_heading_survives_reconciliation():
    from report_agents.company_semantic_review import prepare_findings

    iid = 'I-abcdef0123456789'
    aspect = '内部治理'
    quote = '审议事项；\n\n## 表决结果：7 票同意、0 票反对。'
    rows = [{'information_id': iid, 'text': quote}]
    plan = {'source_handling': [{'information_id': iid, 'disposition': 'main'}],
            'questions': [{'aspect': aspect, 'source_ids': [iid],
                           'required_facts': [{'information_id': iid, 'quote': quote}]}]}
    saved = retain_required_facts([], rows, plan)
    rendered = prepare_findings(saved, rows, 10, aspect)
    assert rendered[0]['text'].endswith('0 票反对。」**')
    assert retain_required_facts(rendered, rows, plan) == rendered
    altered = [{**rendered[0], 'text': rendered[0]['text'].replace('7 票', '6 票')}]
    assert retain_required_facts(altered, rows, plan)[1] == saved[0]
