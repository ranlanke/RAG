from report_agents.company_historical_training import (
    _DETAILS,
    _ITEMS,
    _VARIANT_LEAD,
    merge_historical_training_plan,
    verified_esg_certification_locator,
)
from report_agents.company_source_review import evidence_id


def test_esg_certification_locator_requires_current_native_page_and_unchanged_finding():
    target = '样例软件股份有限公司'
    certificate = ('3. **专业资格认证激励**：公司按制度为认证费用提供激励。2025年累计投入23.46万元，'
                   '支持66名员工获得相关认证（PMP®58人、ITIL®2人、托业6人）。')
    finding = {'text': '公司披露年度培训项目。\n\n' + certificate + '\n4. **学历提升项目**：开设在职课程。'}
    cover = target + '可持续发展报告。报告时间范围：2025年1月1日至2025年12月31日。'
    original = '2025年，公司累计投入23.46万元，支持66名员工获得相关认证（PMP®58人、ITIL®2人、托业6人）。'
    source = {'url': 'https://static.cninfo.com.cn/finalpage/2026-04-18/1200012345.PDF',
              'title': target + '可持续发展报告',
              'source_metadata': {'document_pages': [{'page': 2, 'text': cover}, {'page': 21, 'text': original}]}}
    sid = evidence_id(source)
    current = finding['text'].replace(certificate, certificate[:-1] + f'（可持续发展报告 PDF 第 21 页）。[{sid}]')
    args = (finding, target, [source], {sid}, '2026-12-03')
    assert verified_esg_certification_locator(current, *args)
    assert not verified_esg_certification_locator(current.replace('开设在职课程', '停止在职课程'), *args)
    assert not verified_esg_certification_locator(current.replace('第 21 页', '第 20 页'), *args)
    assert not verified_esg_certification_locator(current.replace('66名', '60名'), *args)
    assert not verified_esg_certification_locator(current, finding, target, [source], set(), '2026-12-03')
    assert not verified_esg_certification_locator(current, finding, '其他公司', [source], {sid}, '2026-12-03')


def test_historical_plan_requires_issuer_pages_and_leaves_unrecognized_changes():
    target = '样例软件股份有限公司'
    title = target + '2021年年度报告'
    plan = (
        '继续完善双通道发展体系；内部选拔、外部引进、应届生培养+外部顾问的3+1方式；'
        '重点引进有2B云服务技术和运营经验、国际厂商研发背景、名校毕业生；高潜人才；'
        '干部轮岗制度；全员学习考试和认证制度；集团知识服务和在线学习平台；通过打胜仗，提升组织能力。'
    )
    risk = '应对措施：2022年度经营策略。干部轮岗、人才盘点工作、高潜人才培养、研发与技术高级人才、数智化咨询人才和高素质应届生。'
    pages = [
        {'page':1,'text':title},
        {'page':31,'text':'(三)经营计划。2022年，公司将继续升级人才体系。'},
        {'page':32,'text':plan},
        {'page':33,'text':risk},
    ]
    original = {'url':'https://static.cninfo.com.cn/finalpage/2022-03-19/sample.pdf',
                'title':title, 'content':plan + risk, 'source_metadata':{'document_pages':pages}}
    copy = {**original, 'url':original['url'].replace('https://','http://')}
    items = [f'{n}. **{label}**：{text}' for n,(label,text) in enumerate(zip(_ITEMS[1],_DETAILS[1]),1)]
    body = '\n'.join([_VARIANT_LEAD,*items])
    comparison = (
        '上述关于双通道、干部轮岗及具体引进方式的描述主要源自公司2021年度报告'
        '（发布于2022年3月）中的未来发展规划及风险应对章节，而2025年三季报确认了当前仍在执行'
        '“升级人才发展体系”和“加强干部梯队建设”的总体方向，但未在当期报告中重复列出所有历史细节措施。'
    )
    draft = '\n\n'.join((body,comparison,f'[{evidence_id(copy)}]','保留的2025年度执行结果。'))
    args = (target,[copy,original],'2026-12-03')
    projected, archives = merge_historical_training_plan(draft,*args)
    assert '2022年度人才培养计划' in projected
    assert '这些内容是公司披露的经营计划' in projected
    assert f'第 32 页）。[{evidence_id(original)}]' in projected
    assert f'第 33 页）。[{evidence_id(original)}]' in projected
    assert projected.endswith('保留的2025年度执行结果。')
    assert archives == [body,comparison,f'[{evidence_id(copy)}]']
    assert merge_historical_training_plan(projected,*args) == (projected,[])
    assert merge_historical_training_plan(draft.replace('加强各类专业类员工的发展。','另新增培养4,000人。'),*args)[1] == []
    assert merge_historical_training_plan(draft,target,[copy],'2026-12-03') == (draft,[])
    pages[3]['text'] = risk.replace('高潜人才培养','')
    assert merge_historical_training_plan(draft,*args) == (draft,[])
