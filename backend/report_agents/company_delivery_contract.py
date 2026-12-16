"""A verifiable release contract for every company, independent of its name.

Unknowns are allowed in a bounded public-information report. Missing identity,
missing actual business evidence, failed generation, unreviewed assertions and
failed export cannot be relabelled as a successful delivery.
"""
import hashlib
import io
import json
import re
from company_chapters import chapter as chapter_contract, question_scope_matches
import zipfile
import unicodedata
from collections import Counter
from xml.etree import ElementTree as ET

from .company_editorial import VERSION as EDITORIAL_VERSION, fingerprint, record_payload, compact, package_errors
from .company_reading_status import pending_delivery_native_reading

VERSION = 'company-delivery-v8-reader-attachments'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
COMPANY_INDEX_SUMMARY = re.compile(r'(?m)^> 本章索引列示(\d+)个证据编号，涉及(\d+)个规范化来源定位。$')
COMPANY_INDEX_SCOPE = re.compile(r'(?m)^> 清洗事实库可追溯来源(\d+)个，目标主体初筛匹配来源(\d+)个。$')
COMPANY_REPORT_MARKER = re.compile(
    r'(?m)^[ \t]*<!-- (?:optional-visual|reviewed-case-table|company-(?:'
    r'(?:governance-graphs|chapter-gaps):(?:start|end)|gap-search-receipts:[0-9a-f]{64})) -->[ \t]*\r?$'
)
_COMPANY_INDEX_ROW = re.compile(r'(?mi)^\|[ \t]*(E-[A-Z0-9-]{6,})[ \t]*\|[^|\n]*\|[^|\n]*\|([^|\n]*)\|[ \t]*\r?$')
CHAPTER_KEYS = ('summary','governance','history','operations','reputation','business',
                'management','people','judicial','diligence','risk_register','assessment')
MISSING_EVIDENCE_ERRORS = {
    'governance': {'第二章没有主体匹配的字段或历史事件证据'},
    'history': {'第三章没有可核对事件或成长数据'},
    'operations': {'第四章没有可核对的治理及运行记录'},
    'reputation': {'第五章没有可核对的评价及对标材料'},
    'business': {'第六章没有可核对的经营数据'},
    'management': {'第七章尚无可核对的管理团队记录'},
    'people': {'第八章尚无可核对的文化与人员记录'},
    'judicial': {'第九章尚无可核对记录'},
    'diligence': {'第十章尚无具体证据触发的专项核查对象'},
    'risk_register': {'尚未形成具体可追溯风险事项，需要补充原件核查'},
    'assessment': {'尚无可按原件和锚点评价的公司分项，需人工复核'},
}
CHAPTER_MATERIALS = {
    2:'对应目标法人的登记档案、股东名册、公司章程及变更原件',
    3:'按日期排列的设立、变更、业务节点原件，以及同口径经营数据',
    4:'组织架构、授权矩阵、议事规则及对应的会议和执行记录',
    5:'具名评价原件、调查方法、样本范围与同期间同口径行业比较数据',
    6:'具体业务、产品、产销、交付及收入披露，区分计划与实际结果',
    7:'正式任免公告、岗位与生效日期、履历及明确关联关系原件',
    8:'按人员范围、岗位和期间区分的人资统计、制度及执行记录',
    9:'精确主体标识、查询平台与时间范围、文书或查询原始回执',
    10:'具体交易对象、合同、用途、对价及履行凭证，区分收款人与付款人',
    11:'具体事项原件、事件主体和日期、程序状态及后续处理记录',
    12:'固定评分锚点要求的公司指标、期间、单位与原始计算依据',
}
QUESTION_MATERIALS = {
    '主体工商信息表':'目标适用司法辖区的登记档案或发行人身份原件、注册编号及登记日期',
    '股权与治理信息表':'股东名册、权益披露、表决权安排、公司章程及生效日期',
    '股东/实控人/关联方关系网图':'逐条持股、表决、任职或关联关系的原件与对应主体标识',
    '治理底盘判断':'治理章程、表决安排、关联交易审批及实际执行记录',
    '历史工商变更':'逐次登记变更档案、核准日期、变更前后字段及生效凭证',
    '业务发展历程与关键节点':'产品或服务发布、上线、投产、交付及终止原件和日期',
    '同口径成长质量核对':'相同主体、业务范围、币种和会计期间的经营指标及比较期原表',
    '历史遗留事项与核验边界':'具体历史事项的原始决定、履行/处理结果及后续状态',
    '组织架构合理性':'组织架构、部门与岗位职责、汇报层级及业务分工原件',
    '决策机制':'议事规则、权限划分、会议议案、表决及决议执行记录',
    '权责划分':'岗位责任、授权矩阵、审批权限及实际授权/审批样本',
    '执行流程':'业务与内控流程、控制测试、审计发现和整改闭环记录',
    '内部激励':'薪酬/股权激励方案、授予与归属记录、业绩条件和实际考核结果',
    '企业应变能力':'应急或业务连续预案、具体应对事件的决策时间线与执行结果',
    '组织创新能力':'研发立项、跨部门协作机制、项目评审、阶段验收及成果转化记录',
    '员工评价':'具名或可说明样本与时期的员工调查、原始评价及调查方法',
    '竞品评价':'具名竞品原始表述、评测方法、产品/版本、条件与发布时间',
    '合作方评价':'具名合作方的原始表述、合作范围、履约记录及可核对评价',
    '行业地位':'行业统计原件、统计机构、样本、地域、品类、期间及指标定义',
    '技术实力':'产品/技术版本、测试方法、基准条件、结果及可复现实验记录',
    '综合软实力':'可追溯品牌、合作、人才与组织评价的具体原件及其适用范围',
    '同业对标':'明确可比企业、产品/服务范围、同期间同口径指标及各自原始披露',
    '分部门业务运营数据核验表':'部门/业务分部定义、年度或期间经营披露、研发成果与销售或服务交付记录',
    '核心业务板块运营进展核验表':'具体产品或服务的发布、测试、上线、商用、验收及交付原件',
    '关键经营事实与风险研判':'业务分部披露、经营指标定义、客户或用户数据、收入及履约/回款依据',
    '视觉/图谱证据说明':'原图、坐标与标签、底层数据、来源页码及可复核的生成关系',
    '管理层履历与岗位配置':'正式人员名册、岗位、生效日期、任免原件及逐项履历依据',
    '任职变动与时间线':'任免/换届原件、候选与正式生效条件、岗位及日期',
    '产业资源及明确关联关系':'具名任职、投资、合作关系原件及关系有效期间',
    '管理能力与团队掌控力评估':'明确岗位职责、期前批准目标、原考核权重及同期实际执行记录',
    '派系斗争、人事动荡与商业腐败信号':'具体人员与事件的调查、决定或裁判原件和后续状态，区分指控与结论',
    '本章待核验事项':'管理团队待确认人员、岗位、来源冲突与需要补齐的任免/履历原件',
    '内部文化价值观与文化践行引导':'公开文化表述、具体制度、实施样本及可核对的员工反馈',
    '团队激励与人才结构现状':'岗位/职能/地区人员结构、招聘状态、薪酬与激励实施原始记录',
    '人才储备、培养与梯队建设':'培训对象、人数/人次/时数定义、培养计划、梯队配置及实施记录',
    '销售/研发/技术等核心岗位人员流失情况':'分岗位离职统计、人数、分母、原计算公式、统计范围与期间',
    '核验判断与具体缺口':'人员指标的口径说明及与具体判断有关的缺失原始统计或执行记录',
    '核心事实汇总':'目标主体标识、案号或事项编号、角色、程序状态及原始文书',
    '风险事项分类核查表':'文书全文、请求/裁判/执行阶段、金额性质与后续履行结果',
    '视觉证据/图谱证据':'司法原件页码、关系依据及逐节点证据，不能由聚合计数生成责任关系',
    '结论与行动建议':'具体事项的责任性质、履行结果及足以判断影响范围的公司或交易数据',
    '融资情况':'目标作为收款方的融资协议、完成状态、净额或实际到账凭证',
    '资金使用合规性':'明确资金来源、用途条款、授权/审批、实际支付及使用凭证',
    '战略布局':'具名投资、合作或布局原件、目标、完成条件与实际进展',
    '业务真实性':'具体产品/服务、合同、交付/验收、发票及回款之间的对应记录',
    '大额资金往来':'付款人、收款人、交易背景、合同、银行凭证、币种及期间',
    '客户指定专项':'委托方明确的专项问题、对象、范围与需要达到的验收条件',
    '技术/供应商/资金往来穿透':'具名技术/供应商关系、采购或研发合同、交付及资金往来对应凭证',
    '组织与管理风险':'具体治理或管理事件、权责主体、发生日期和处理结果',
    '业务与运营风险':'具体产品/服务、履约、质量或资金事件及影响和后续处理依据',
    '行业特殊风险':'与目标实际业务相关的监管要求、具体事项和原件，不能将模板问题当事件',
    '具体事项与有边界的判断':'具名事项的事件原件、适用范围、程序与执行状态及影响判断依据',
    '75项核查目录及扩展事项':'按每个适用问题需要的事件原件、查询范围及后续状态记录',
}


def question_materials(chapter,aspect):
    return QUESTION_MATERIALS.get(aspect,CHAPTER_MATERIALS[chapter])


# Layout labels are not company questions. Their evidence belongs to the
# substantive rows (or the existing deterministic score/checklist tables).
PRESENTATION_ASPECTS={'视觉/图谱证据说明','视觉证据/图谱证据','本章待核验事项',
    '核验判断与具体缺口','结论与行动建议','具体事项与有边界的判断','75项核查目录及扩展事项'}
QUESTION_LABELS={
    '分部门业务运营数据核验表':'各业务分部的收入、成本及经营成果能否按同一期口径比较',
    '核心业务板块运营进展核验表':'主要产品或服务在报告期达到何种实际交付状态',
    '主体工商信息表':'目标法人的登记身份与当前状态能否确认',
    '股权与治理信息表':'股东权益与表决权分别由谁持有',
    '股东/实控人/关联方关系网图':'持股、控制、任职及关联关系分别有哪些原件依据',
}
QUESTION_ACTIONS={
    '主体工商信息表':('向适用登记机关或发行人披露渠道取得登记或身份原件，逐项比对名称、编号、状态及生效日期。','主体身份未闭合，不能把相近名称的记录归于目标法人。'),
    '股权与治理信息表':('向公司秘书及适用披露渠道取得股东名册、权益和表决权文件，分别列明直接持有人、比例及日期。','不能把最大股东等称谓等同于登记持股比例或实际控制。'),
    '股东/实控人/关联方关系网图':('逐边登记持股、表决、任职或交易关系及其原件；无法定位的关系不进入图谱。','关系链未闭合，不能据相同姓名或合并口径穿透控制人。'),
    '治理底盘判断':('取得章程、审批权限及关联交易决议，抽取具体事项核对授权与实际执行。','制度存在与执行有效性需分别判断。'),
    '历史工商变更':('按登记机关档案逐次列出核准日期与变更前后字段，再核对是否已生效。','无法重建法人及股权的完整变更时间线。'),
    '业务发展历程与关键节点':('按公司历史披露与产品原页逐项登记发布、投产、交付或终止日期，分别标明计划与完成。','不能把发布计划当作已实现的成长节点。'),
    '同口径成长质量核对':('从年度及期间原表提取本期与比较期数据，先对齐合并范围、业务、币种与会计政策，再计算变化。','现有零散数值不能支持同口径增长判断。'),
    '历史遗留事项与核验边界':('按具体历史事项调取原始决定及后续处理凭证，核对是否履行、撤销或仍在持续。','不能把历史事件直接当作当前未解决风险。'),
    '组织架构合理性':('向公司取得架构及岗位职责文件，沿具体业务流程核对部门分工、汇报层级与责任空档。','无法判断组织配置与实际业务的匹配程度。'),
    '决策机制':('调取议事规则及具体会议议案、表决、决议与执行记录，逐步核对权限及生效条件。','不能仅凭规则名称认定决策机制有效。'),
    '权责划分':('比对岗位责任和授权矩阵，抽查同一事项的申请、审批及执行责任人。','无法判断职责是否重叠、缺失或越权。'),
    '执行流程':('按具体流程调取控制测试、审计发现和整改记录，追踪发现、责任人、期限及闭环证据。','流程文件不能代替执行有效性结论。'),
    '内部激励':('调取激励方案、授予及归属记录，逐项比对对象、条件、考核结果与实际兑现。','不能由福利或培训表述推断股权激励及激励效果。'),
    '企业应变能力':('选取已披露的具体应对事件，调取预案、决策时间线和执行结果；没有事件样本时不评价实效。','应急预案不能单独证明实际应变能力。'),
    '组织创新能力':('沿具体项目核对立项、跨部门评审、阶段验收和成果转化记录。','研发活动或投入不能单独证明组织创新结果。'),
    '员工评价':('取得具名原始评价或可说明样本与期间的调查，核对样本来源和调查方法后区分个案与整体。','无法由零散评价代表全体员工。'),
    '竞品评价':('定位具名竞品的原始评价，记录产品版本、测试条件、方法及发布时间。','不能从无来源评论推出产品优劣。'),
    '合作方评价':('定位具名合作方的原始表述，并与合作范围及履约记录对应核对。','合作公告不能替代合作方对实际履约的评价。'),
    '行业地位':('向原统计发布机构取得原始报告，核对品类、地域、样本、期间和指标定义，再判断能否排序。','自述排名及覆盖率不能替代可比市场地位结论。'),
    '技术实力':('取得对应版本的测试方法、基准条件和原始结果，区分发布主张、第三方测试及可复现结果。','不能把功能宣传直接当作技术领先或商业贡献。'),
    '综合软实力':('分别定位品牌、合作及人才评价的具名原件，说明每项评价的对象、样本与期间。','不同评价不能无定义地合并为整体实力评级。'),
    '同业对标':('先按实际产品或服务选择可比对象，再取得双方同期间同口径指标；条件不一致的项目单列。','未对齐范围的数据不能形成排名。'),
    '分部门业务运营数据核验表':('定位目标适用的年度或期间报告及分部附注，先确认分部定义，再核对各分部当期与比较期收入、成本及经营结果。','无法判断集团总量来自哪些分部，也不能把集团增长分配给单一业务。'),
    '核心业务板块运营进展核验表':('按公司实际披露的产品或服务逐项建立状态表，分别定位发布、测试、商业使用及验收交付原件和日期。','不能由平台定位或产品发布推定实际商用、验收或收入。'),
    '关键经营事实与风险研判':('将公司披露的指标定义、数据期与合并范围对应到原表，再核对合同、履约或回款依据；未获内部凭证的环节单列。','自述用户、客户或收入数据不能自动形成经营真实性闭环。'),
    '管理层履历与岗位配置':('从正式管理层名册及任免披露确认人员、岗位与生效日，再逐项核对履历原件。','无法判断当前岗位配置及履历真实性。'),
    '任职变动与时间线':('对照任免或换届决议逐次列出候选、批准、生效和离任日期。','候选提名不能当作已经任职。'),
    '产业资源及明确关联关系':('逐项定位人员任职、投资或合作文件，核对具名主体和关系有效期间。','背景相似或履历不能证明有效资源或关联关系。'),
    '管理能力与团队掌控力评估':('取得期前批准的责任目标、原权重及同期间实际执行结果，按原目标体系核对兑现情况。','高管观点、任期或股权不能替代管理执行评分。'),
    '派系斗争、人事动荡与商业腐败信号':('按具名人员与具体事件查找调查、决定或裁判原件，并追踪后续状态，分别标明指控与确认结论。','任职变更本身不能证明内斗或腐败，缺少记录也不构成排除。'),
    '内部文化价值观与文化践行引导':('将公司公开价值观与具体制度逐条对应，再取得实施样本和可核对员工反馈。','文化口号与实际践行需分别判断。'),
    '团队激励与人才结构现状':('向公司取得岗位、职能、地区及用工性质的人数分表，并核对激励方案的适用对象和兑现记录。','总体员工数不能说明人才结构或激励覆盖情况。'),
    '人才储备、培养与梯队建设':('取得培训计划、实际参加统计及梯队配置，分开核对人数、人次、时数和完成情况。','培训投入或招聘计划不能等同于人才储备成果。'),
    '销售/研发/技术等核心岗位人员流失情况':('取得分岗位离职人数、平均在册分母、期间和原计算公式，复算流失率并区分主动离职与其他变动。','不能用总人数变化推算核心岗位离职率。'),
    '核心事实汇总':('使用精确法人标识在适用司法或监管平台查询，保存平台、日期、范围、案号、角色及文书回执。','未完成对应范围查询前，不能认定有或无司法负面。'),
    '风险事项分类核查表':('逐案读取文书全文，分开列示请求、裁判与执行金额及当前程序状态，再查后续履行。','聚合数量和涉案金额不能当作败诉、损失或未履行金额。'),
    '融资情况':('从融资协议或发行披露核对收款主体、签署、交割、净额及到账状态。','意向、投资方出资和目标实际到账不能互相替代。'),
    '资金使用合规性':('沿明确资金来源比对用途条款、审批、支付及实际使用凭证。','公开融资用途不能证明资金已按用途支出。'),
    '战略布局':('按具名投资或合作逐项核对目标、完成条件及实际进展，不以签约替代完成。','不能从布局意向推出经营成效。'),
    '业务真实性':('按具体交易对应合同、交付验收、发票与回款，标明公开披露和待内部核验的环节。','产品存在与真实交易收入需分别验证。'),
    '大额资金往来':('向公司调取具名交易双方、合同及银行凭证，逐笔核对背景、币种、期间与支付方向。','不能将合同总额视作已收款或净流入。'),
    '客户指定专项':('先由委托方明确专项对象、范围与验收条件，再据此列出所需原件及核对步骤。','未确定委托问题时不声称已完成专项。'),
    '技术/供应商/资金往来穿透':('按具名供应商或技术关系对应采购或研发合同、交付、付款人与收款凭证。','技术合作或供应关系不能自动证明实际采购和资金流向。'),
    '组织与管理风险':('按具体治理事件定位责任主体、授权依据、发生日期与处理结果；无事件原件时仅保留核查问题。','模板问题不构成已发生的管理风险。'),
    '业务与运营风险':('按具体产品、履约、质量或资金事件核对原件、影响与后续处理。','无法仅凭经营宣传或一般行业风险给公司定级。'),
    '行业特殊风险':('按目标实际业务确认适用监管要求，再定位具体合规事项、决定及处理状态。','一般监管要求不等于目标存在违规。'),
}


def question_plan(chapter,aspect):
    action,impact=QUESTION_ACTIONS.get(aspect,('取得'+question_materials(chapter,aspect)+'，分别记录原件出处、适用主体、数据期及实际状态。',
        '该问题尚不能形成直接判断。'))
    return {'question':QUESTION_LABELS.get(aspect,aspect),'materials':question_materials(chapter,aspect),
            'action':action,'impact':impact}


def split_sections(report):
    return {int(m[1]): m[0].strip() for m in re.finditer(
        r'(?ms)^##\s*(\d+)[.、．][^\n]*\n.*?(?=^##\s*\d+[.、．]|\Z)', report or '')}


def company_index_counts(section, sources):
    from search_results import canonical_source_url
    from .company_governance import get
    from .company_source_review import evidence_id

    rows = _COMPANY_INDEX_ROW.findall(section)
    evidence_ids = {eid.upper() for eid, _ in rows}
    source_urls = {evidence_id(source): str(get(source, 'url') or '') for source in sources}
    locations = set()
    for eid, value in rows:
        label, _, locator = value.partition('→')
        if label.strip() == '原始链接':
            url = locator.strip()
            if re.fullmatch(r'https?://\S+', url):
                locations.add(canonical_source_url(url))
        elif label.strip() == '结构化记录':
            url = source_urls.get(eid.upper(), '')
            if url.startswith('structured://'):
                locations.add(canonical_source_url(url))
    return len(evidence_ids), len(locations), len(rows) != len(evidence_ids)


def refresh_company_index_counts(report, sources):
    """Match the displayed totals to the evidence table after reader projection."""
    index = split_sections(report).get(13, '')
    if len(COMPANY_INDEX_SUMMARY.findall(index)) != 1:
        return report
    ids, locations, duplicates = company_index_counts(index, sources)
    if duplicates:
        return report
    updated = COMPANY_INDEX_SUMMARY.sub(f'> 本章索引列示{ids}个证据编号，涉及{locations}个规范化来源定位。', index)
    return report.replace(index, updated, 1)


def report_hash(report):
    return hashlib.sha256((report or '').encode()).hexdigest()


def stamp_research_date(project,sections):
    result=dict(sections)
    cutoff=str((getattr(project,'company_research_intake',{}) or {}).get('as_of_date') or '')
    if cutoff and 1 in result:
        result[1]=re.sub(r'(?m)^研究截至日为\d{4}-\d{2}-\d{2}。资料原始时点以各条引用为准。\n*','',result[1])
        marker='研究截至日为'+cutoff+'。资料原始时点以各条引用为准。\n\n'
        result[1]=re.sub(r'(### 报告概述\s*\n)',lambda m:m[0]+'\n'+marker,result[1],count=1)
    return result


def delivery_requirements(intake):
    # An operator can add chapter requirements without hard-coding companies
    # or sectors. Identity and real operations are the minimum for this report.
    requested = intake.get('required_chapters') or []
    chapters = sorted({2, 6} | {int(i) for i in requested if str(i).isdigit() and 2 <= int(i) <= 12})
    from company_chapters import uses_chapter_contract, selected_chapters
    if uses_chapter_contract(intake):
        chapters=sorted(set(chapters) | set(selected_chapters(intake)))
    scoring=intake.get('scoring_required')
    if type(scoring) is not bool:
        request=str(intake.get('special_requirements') or '')
        request=re.sub(r'(?:不需要|无需|不要求|不用|不必)[^。；\n]{0,16}(?:评分|评级|打分)','',request)
        scoring=bool(re.search(r'(?:必须|需要|要求|务必|完整|给出)[^。；\n]{0,12}(?:评分|打分|评级)|(?:评分|评级)[^。；\n]{0,10}(?:不得留空|必须完整|不允许缺项)',request))
    return {'required_chapters': chapters, 'scoring_required': scoring,
            'scope': '公开资料桌面研究；未取得的访谈、流水、现场及内部验证不声明已完成。'}


def evidence_repair_queries(target, contract, outline):
    queries = []
    for task in contract.get('repair_tasks', []):
        chapter = task.get('chapter')
        if type(chapter) is not int or not 2 <= chapter <= 12: continue
        topic = task.get('question') or outline[chapter-1][0]
        query = '"' + target.replace('"', '') + '" ' + topic + ' 原始披露 原文'
        queries.append({'query': query, 'module': outline[chapter-1][0], 'search_tier': 'authority_first',
                        'authority_required': 1, 'preferred_providers': ['tavily','exa','serper','bocha'],
                        'delivery_repair_chapter': chapter})
    return list({q['query']:q for q in queries}.values())[:4]


def unreviewed_chapters(usage,editorial):
    chapters={b['chapter'] for b in editorial.get('batches',[]) if not b.get('accepted')}
    for row in usage.get('records',[]):
        if row.get('decision',{}).get('status') not in {'use','exclude'}:
            chapters.update(n for n in row.get('chapters',[]) if type(n) is int)
    return chapters


def fill_evidence_gaps(sections, editorial, outline, *, usage=None, project=None):
    """Retain facts AND concrete unresolved questions and collection outcomes."""
    result=dict(sections)
    for chapter in range(2,13):
        result.setdefault(chapter,f'## {chapter}. '+outline[chapter-1][0])
    if project is None:return result
    from .company_governance import _table
    from company_chapters import chapter as chapter_spec
    journal=getattr(project,'_company_flow_journal',None)
    coverage=getattr(project,'company_question_coverage',{}) or {}
    intake=getattr(project,'company_research_intake',{}) or {}
    cutoff=str(intake.get('as_of_date') or '')
    for number in range(2,13):
        start='<!-- company-chapter-gaps:start -->';end='<!-- company-chapter-gaps:end -->'
        result[number]=re.sub(re.escape(start)+r'.*?'+re.escape(end),'',result[number],flags=re.S).rstrip()
        state=(journal.data.get('chapters',{}).get(str(number),{}) if journal else {})
        local=coverage.get(number,coverage.get(str(number),{}))
        questions=[q for q in local.get('questions',[]) if q.get('status') not in {'answered','not_applicable'}]
        if not questions and len(result[number].splitlines())<=2:
            questions=[{'question':q.format(target=project.target_name),'missing_fields':[]}
                for q in chapter_spec(number)['questions']]
        if not questions:continue
        research=chapter_spec(number)['mode']=='research'
        lines=[start,'**资料限制**' if research else '### 本章未解决的具体问题','']
        actions={}
        for query in local.get('follow_up_queries',[]):
            actions.setdefault(query.get('question_id'),[]).append(str(query.get('query','')))
        history_years=()
        parent_years=()
        if number==3:
            from .company_history import comparable_annual_history_years, comparable_parent_history_years
            originals=getattr(project,'sources',[]) or []
            history_years=comparable_annual_history_years(result[number],project.target_name,originals,cutoff)
            if history_years:
                parent_years=comparable_parent_history_years(result[number],project.target_name,originals,cutoff)
        rows=[]
        for q in questions:
            action=str(q.get('next_step') or '；'.join(actions.get(q.get('id'),[])))
            fields=[str(field) for field in q.get('missing_fields',[])]
            if number==7:
                from .company_historical_risks import scope_personnel_gap
                fields=[scope_personnel_gap(field,result[number]) for field in fields]
            if history_years and q.get('id')=='Q03-2':
                resolved=re.compile(r'同期间、同范围的经营变化数据对比（如(20\d{2})[-—–至](20\d{2})年'
                                    r'实际营收、净利润、经营性现金流的历史趋势分析）')
                uncovered=[]
                for field in fields:
                    match=resolved.fullmatch(field)
                    if not match or not (history_years[0] <= int(match[1]) <= int(match[2]) <= history_years[-1]):
                        uncovered.append(field)
                if uncovered!=fields:
                    fields=uncovered
                    action=action.replace('获取发行人主体连续三年的核心财务数据，以支持同期间、同范围的成长性量化分析',
                                          '如需判断母公司单体表现，另核母公司同期营收、净利润及经营现金流')
                    action=(f'{history_years[0]}—{history_years[-1]}年合并口径的营收、归母净利润和经营现金流已见上表。'
                            '余项按下列范围核对。'+action)
            if parent_years and q.get('id')=='Q03-2':
                remaining=[field for field in fields
                           if not field.endswith('母公司单体口径的同期间经营数据（营收、净利、现金流等）')]
                if remaining!=fields:
                    fields=remaining
                    action=action.replace('如需判断母公司单体表现，另核母公司同期营收、净利润及经营现金流；','')
                    action=action.replace('余项按下列范围核对。',
                        f'{parent_years[0]}—{parent_years[-1]}年母公司单体营收、净利润和经营现金流已列于本章。')
            if re.fullmatch(r'20\d{2}-\d{2}-\d{2}',cutoff):
                action=re.sub(r'截至(20\d{2})年底',
                    lambda match:f'截至研究基准日（{cutoff}）' if match[1]+'-12-31'>cutoff else match[0],action)
            rows.append([q.get('question',''),'；'.join(fields),action])
        lines+=_table(['问题','缺失的原件或字段','下一步核验'],rows)
        receipts=state.get('search_receipts',[])
        if receipts:
            lines+=['','**补采情况**' if research else '### 本章实际补采记录','']
            names={'finished':'已执行','finished_with_gaps':'已执行；部分平台资料未取得（见平台回执）',
                'failed':'检索或平台调用失败，仍需重试','no_query':'未形成可执行查询','running':'调用未完成'}
            lines+=_table(['轮次','查询数','新增资料数','执行结果'],[
                ['定向补查' if r['phase']=='gap' else '初次补采',
                 str(len(r.get('queries') or [])),
                 str(r.get('added_sources','')),names.get(r.get('status'),'执行状态未确认')] for r in receipts])
            lines+=['<!-- company-gap-search-receipts:'+fingerprint(receipts)+' -->']
        else:
            reason=('本任务关闭了外部搜索。' if intake.get('ai_search_enabled') is False else
                '本章未选择外部补采。' if number not in __import__('company_chapters').selected_chapters(intake) else
                '本章尚无已完成的外部补采回执。')
            lines+=['',reason]
        lines+=[end]
        result[number]+='\n\n'+'\n'.join(lines)
    if getattr(project,'company_flow_version',None) and usage:
        from .company_history import add_verified_annual_growth
        result[3]=add_verified_annual_growth(result[3],getattr(project,'company_assessment_package',{}) or {},
            [r for r in usage.get('records',[]) if r.get('decision',{}).get('chapter')==6],project.target_name)
    return result


def followup_chapter(project,outline,invoke=None):
    """Reconcile old gaps against reviewed findings before rendering."""
    from .company_governance import _table, refs
    reading = getattr(project, 'company_closing_read_package', None)
    if reading is not None and invoke:
        from .company_closing_evidence import closing_followups
        items = closing_followups(project, reading, invoke)
        project.company_followup_resolution_receipt = {'reviewed_focus':items}
        body = ['- ' + item['text'] + refs(item) for item in items]
        if not body:
            body = ['本轮未形成可发布的后续关注点。']
        return '\n\n'.join(['## 14. '+outline[13][0],
                           *body])
    pending, fields = [], []
    coverage = getattr(project, 'company_question_coverage', {}) or {}
    for number, chapter_coverage in sorted(coverage.items(),key=lambda item:int(item[0])):
        queries = {}
        for item in chapter_coverage.get('follow_up_queries', []):
            if isinstance(item, dict) and item.get('query'):
                queries.setdefault(item.get('question_id'), []).append(str(item['query']))
        for q in chapter_coverage.get('questions', []):
            if q.get('status') in {'answered','not_applicable'} or q.get('review_origin')!='model_review':
                continue
            missing = [str(v) for v in q.get('missing_fields', []) if str(v).strip()]
            actions = list(queries.get(q.get('id') or q.get('question_id'), []))
            if q.get('next_step'):
                actions.insert(0, str(q['next_step']))
            if not missing and not actions:
                continue
            question = str(q.get('question') or '')
            keys = [f'G{len(fields)}-{i}' for i in range(len(missing))]
            fields.extend({'key':k,'chapter':int(number),'question':question,'field':value}
                          for k,value in zip(keys,missing))
            pending.append((number,question,str(q.get('reason') or ''),dict(zip(keys,missing)),actions))
    resolved = {}
    if invoke and fields:
        from .company_closing_evidence import followup_resolutions
        resolved = followup_resolutions(project, fields, invoke)
    project.company_followup_resolution_receipt = resolved
    rows = []
    for number,question,reason,missing,actions in pending:
        checked = [resolved[k] for k in missing if k in resolved]
        left = list(dict.fromkeys(resolved[k]['remaining'] if k in resolved else field
                                  for k, field in missing.items()))
        left = [field for field in left if field]
        if checked:
            if not left:
                continue
            partial = [row for row in checked if row['remaining']]
            reason = ('已核：' + '；'.join(dict.fromkeys(row['quote'] + refs(row) for row in partial))
                      if partial else '已依据前章披露销项，仍缺下列材料。')
            actions = [row['action'] for row in partial if row['action']]
            open_names = [field for key, field in missing.items() if key not in resolved]
            if open_names or not actions:
                actions.append('核对对应期间和主体的原件，确认' + '、'.join(open_names or left))
        elif invoke:
            # Search strings belong to the research journal. A reader needs the next action.
            reason = '本轮材料仍无法确认下列事项。'
            actions = actions[:1]
        rows.append([f'第{number}章 '+question,reason,'；'.join(left),'；'.join(actions)])
    lines = ['## 14. '+outline[13][0],'']
    if rows:
        lines += _table(['待核验问题','具体原因','缺失字段','下一步核验或查询'],rows)
    else:
        lines.append('本轮未形成可列出的后续研究事项。')
    return '\n'.join(lines)


def diagnostic_requires_review(project, key, report):
    diagnostic = getattr(project,'company_'+key+'_diagnostic',{}) or {}
    if not diagnostic.get('degraded'): return False
    errors = diagnostic.get('errors') or []
    if not errors or not set(errors) <= MISSING_EVIDENCE_ERRORS.get(key,set()): return True
    contract = getattr(project,'company_delivery_contract',{}) or {}
    review = getattr(project,'company_document_review',{}) or {}
    if contract.get('status') != 'passed' or review.get('status') != 'passed' or review.get('report_sha256') != report_hash(report):
        return True
    chapter = CHAPTER_KEYS.index(key)+1
    editorial = getattr(project,'company_editorial_package',{}) or {}
    # A general semantic parser can recover relevant records missed by a
    # specialized table parser, but only checked, present narrative counts.
    if any(f['chapter']==chapter for f in editorial.get('findings',[])): return False
    if chapter in contract.get('requirements',{}).get('required_chapters',[]):
        return chapter not in contract.get('disclosed_material_gap_chapters',[])
    section = split_sections(report).get(chapter,'')
    if chapter==12:
        # The existing rubric already gives the exact dimension, weight,
        # unscored reason and anchor. Do not add self-referential gap rows.
        from .company_assessment import RUBRIC
        dimensions=(getattr(project,'company_assessment_package',{}) or {}).get('dimensions',[])
        if (diagnostic.get('presentation') in {'unscored_rubric_retained_in_metadata','qualitative_with_unscored_rubric_in_metadata'} and
                not delivery_requirements(getattr(project,'company_research_intake',{}) or {}).get('scoring_required') and
                [d.get('id') for d in dimensions]==[d['id'] for d in RUBRIC] and
                all(d.get('score') is None and d.get('reason') and d.get('anchors') for d in dimensions)):
            return False
        return not ([d.get('id') for d in dimensions]==[d['id'] for d in RUBRIC] and
            all(d.get('score') is None and d.get('reason') and d.get('anchors') and
                compact(d['name']) in compact(section) and compact(d['reason']) in compact(section) and
                compact(d['anchors']) in compact(section) for d in dimensions) and '未评分' in section)
    # A passed evidence/delivery contract already distinguishes mandatory gaps.
    # Optional missing data stays in diagnostics; boilerplate in the body is
    # never a prerequisite for accepting an otherwise reviewed report.
    return False


def disclosed_question_gaps(project,number,result,report):
    """A scoped gap needs completed review, settled research and exact disclosure."""
    if result.get('complete') is not False or result.get('errors'):return False
    if not re.fullmatch(r'[0-9a-f]{64}',str(result.get('input_sha256',''))):return False
    if not question_scope_matches(number,project.target_name,result):return False
    rows=result['questions']
    proofs={p.get('id') for p in result.get('proofs',[])}
    unresolved=[]
    for q in rows:
        status=q.get('status');support=q.get('support_ids') or []
        if (q.get('review_origin')!='model_review' or not str(q.get('reason') or '').strip()
                or status not in {'answered','not_applicable','partial','missing','conflict'}
                or any(s not in proofs for s in support)):
            return False
        if status in {'answered','not_applicable','partial'} and not support:return False
        if status=='conflict' and len(support)<2:return False
        if status in {'answered','not_applicable'}:continue
        fields=q.get('missing_fields')
        actions=[r.get('query') for r in result.get('follow_up_queries',[]) if r.get('question_id')==q['id']]
        if (not isinstance(fields,list) or not fields or not all(isinstance(f,str) and f.strip() for f in fields)
                or not (str(q.get('next_step') or '').strip() or any(str(a or '').strip() for a in actions))):
            return False
        unresolved.append(q)
    if not unresolved:return False
    intake=getattr(project,'company_research_intake',{}) or {}
    from company_chapters import selected_chapters,outline
    journal=getattr(project,'_company_flow_journal',None)
    state=journal.data.get('chapters',{}).get(str(number),{}) if journal else {}
    if intake.get('ai_search_enabled',True) and number in selected_chapters(intake):
        from company_flow_state import collection_phase_finished, latest_collection_receipt

        initial_done=collection_phase_finished(state,'initial')
        # Progressive research can start from the native material already
        # present. A closed, source-bound read plus a completed gap search is
        # the resulting receipt; a failed or partial initial call is different.
        reused_originals=(not state.get('initial_search_done_attempted')
            and not state.get('initial_search_done_status')
            and not latest_collection_receipt(state,'initial')
            and str(state.get('research_policy') or '').startswith('company-progressive-reading-')
            and state.get('round_closed') is True and state.get('reading_complete') is True
            and all(re.fullmatch(r'[0-9a-f]{64}',str(state.get(key,''))) for key in (
                'selected_read_complete_sha256','settled_sources_sha256','settled_policy_sha256')))
        if not (initial_done or reused_originals):return False
        if not collection_phase_finished(state,'gap'):return False
    section=split_sections(report).get(number,'')
    expected_section=fill_evidence_gaps({number:section}, {},outline(),project=project)[number]
    pattern=r'<!-- company-chapter-gaps:start -->.*?<!-- company-chapter-gaps:end -->'
    wanted=re.search(pattern,expected_section,re.S);actual=re.search(pattern,section,re.S)
    return bool(wanted and actual and wanted[0]==actual[0])


def unresolved_numeric_source_markers(section):
    """Find ordinal citations without a source mapping in their own subsection."""
    marker=re.compile(r'(?<=[\w）)])[\[［](\d{1,3})[\]］](?!\s*\()(?=[。！？，、；：,.!?;:\s]|$)')
    definition=re.compile(r'\[(\d{1,3})\]\s+\[[EI]-[0-9A-F]{12,16}\]',re.I)
    visible=re.sub(r'(?ms)^```[^\n]*\n.*?^```[^\n]*(?:\n|$)','',section)
    unbound=set()
    for part in re.split(r'(?m)(?=^#{2,6}\s)',visible):
        lines=part.splitlines()
        local={m[1] for line in lines if line.lstrip().startswith('[') for m in definition.finditer(line)}
        for line in lines:
            if line.lstrip().startswith(('#','!','[','>','据原文披露')):
                continue
            unbound.update(m[1] for m in marker.finditer(line) if m[1] not in local)
    return sorted(unbound,key=int)


def _chapter_appendix_texts(appendix, chapters):
    """Read exact excerpt text once, including equivalent HTML entity encodings."""
    from bs4 import BeautifulSoup, NavigableString

    document = BeautifulSoup(appendix, 'html.parser')
    marker = re.compile(r'^[a-z][a-z0-9-]*-(\d+)$')
    groups = document.find_all('section', id=marker)
    excerpts = {}
    if groups:
        for group in groups:
            chapter = int(marker.fullmatch(group['id'])[1])
            excerpts.setdefault(chapter, set()).update(
                str(node.string) for node in group.find_all('pre')
                if node.find_parent('section', id=marker) is group and len(node.contents) == 1 and type(node.contents[0]) is NavigableString
            )
    elif len(chapters) == 1:
        # Older single-chapter attachments may consist of bare excerpt blocks.
        chapter, = chapters
        excerpts[chapter] = {
            str(node.string) for node in document.find_all('pre')
            if node.find_parent('section') is None and len(node.contents) == 1 and type(node.contents[0]) is NavigableString
        }
    return excerpts


def _replaced_legacy_competition_review(project, sections, qualitative, review, report):
    """Allow the current native market block to supersede its one rejected predecessor."""
    from .company_reputation import verified_assessment_market_block

    if qualitative.get('errors') != ['qualitative_review_rejected']:
        return False
    decisions = [item for batch in qualitative.get('batches', [])
                 for item in (batch.get('review') or {}).get('findings', [])]
    rejected = [item for item in decisions if item.get('status') != 'supported']
    if [(item.get('id'),item.get('status')) for item in rejected] != [('competition','reject')]:
        return False
    retained = {item.get('id') for item in qualitative.get('findings', [])}
    if (not any(item.get('status') == 'supported' for item in decisions)
            or any(item.get('id') not in retained for item in decisions if item.get('status') == 'supported')):
        return False
    receipts = review.get('receipts') or []
    from .company_delivery_review import current_market_specialist_review
    if current_market_specialist_review(project,sections,receipts):
        return True
    if (review.get('status') != 'passed' or review.get('issues')
            or review.get('report_sha256') != report_hash(report)):
        return False
    if not any(row.get('kind') == 'assessment_market_originals'
               and list(map(str,row.get('chapters',[]))) == ['12']
               and row.get('verified_blocks') and row.get('response',{}).get('status') == 'pass'
               for row in receipts):
        return False
    group = re.search(r'(?m)^### 竞争位置的证据边界\n\n([^\n]+)',sections.get(12,''))
    if not group:
        return False
    indexed_ids = set(re.findall(r'(?m)^\|\s*(E-[0-9A-F]{12})\s*\|',sections.get(13,'')))
    intake = getattr(project,'company_research_intake',{}) or {}
    return verified_assessment_market_block(group[1],project.target_name,
        getattr(project,'sources',[]) or [],intake.get('as_of_date'),indexed_ids)


def merged_editorial_errors(package, records, target):
    """Check each independently signed chapter under its saved review format."""
    from .company_semantic_review import VERSION as semantic_version

    batches = package.get('batches', [])
    if package.get('review_mode') == semantic_version or not any(
            batch.get('review_mode') == semantic_version for batch in batches):
        return package_errors(package, records, target)

    # Receipt routing is part of delivery. Changing it should not invalidate
    # earlier writing or review instructions, which have their own signatures.
    lookup = {row['information_id']: row for row in records}
    semantic_ids = set()
    legacy = []
    errors = []
    for batch in batches:
        if batch.get('review_mode') != semantic_version:
            legacy.append(batch)
            continue
        ids = batch.get('information_ids') or []
        if (batch.get('accepted') is not True or not ids or len(ids) != len(set(ids))
                or semantic_ids.intersection(ids) or any(iid not in lookup for iid in ids)):
            errors.append('invalid_or_failed_editorial_batch')
            continue
        semantic_ids.update(ids)
        chapter_package = {key: batch.get(key) for key in (
            'review_mode', 'policy_sha256', 'review_rules_sha256', 'input_sha256', 'findings')}
        chapter_package['batches'] = [batch]
        errors.extend(package_errors(chapter_package, [lookup[iid] for iid in ids], target))

    legacy_records = [row for row in records if row['information_id'] not in semantic_ids]
    if legacy:
        legacy_package = {**package, 'batches': legacy,
                          'findings': [finding for batch in legacy for finding in batch.get('findings', [])]}
        errors.extend(package_errors(legacy_package, legacy_records, target))
    elif legacy_records:
        errors.append('editorial_receipts_do_not_cover_all_information')
    flattened = [finding for batch in batches for finding in batch.get('findings', [])]
    if fingerprint(flattened) != fingerprint(package.get('findings', [])):
        errors.append('editorial_findings_differ_from_reviewed_receipts')
    return list(dict.fromkeys(errors))


def assess_delivery(project, report):
    from .company_governance import refs

    usage = getattr(project, 'company_information_usage_package', {}) or {}
    editorial = getattr(project, 'company_editorial_package', {}) or {}
    review = getattr(project, 'company_document_review', {}) or {}
    intake = getattr(project, 'company_research_intake', {}) or {}
    requirements = delivery_requirements(intake); errors = []; tasks = []; disclosed_gaps=[]; incomplete_reviews=[]
    from .company_case_table import (case_amount_conflicts, case_presence_conflicts, replayed_platform_case_amounts,
                                     separate_platform_case_amounts)
    from .company_management import (qualify_governance_inferences, replayed_cancellation_blocks,
                                     replayed_president_handover_lines, replayed_supervisory_block,
                                     restricted_share_cancellations, supervisory_transition)
    sections=split_sections(report)
    from .company_research_completeness import has_unproven_role_control
    if has_unproven_role_control(sections.get(2,'')):
        errors.append('第2章把法定代表人职务或关联交易回避扩大为控制权依据，需对照控制路径')
    if 1 in sections and getattr(project,'company_flow_version',None):
        from .company_summary import summary_format_errors
        errors.extend('第1章'+error for error in summary_format_errors(sections[1]))
    from .company_financial_review import (align_equity_fund_replacement, align_financing_evidence_gap, align_temporary_fund_dates,
                                           align_customer_concentration_periods, align_registration_procedure,
                                           has_equity_receipt_scope_conflict, has_financial_scope_overreach,
                                           qualify_financing_inferences, qualify_operating_cash_flow, replayed_annual_policy_lines,
                                           replayed_fund_assurance_blocks, replayed_temporary_fund_lines,
                                           related_funds_needs_reconciliation, transaction_evidence_overreach,
                                           verify_interim_cash_flow_tables)
    if has_financial_scope_overreach(sections.get(10,'')):
        errors.append('第10章把财务报表审计或资金用途披露扩大为逐笔交易保证，需回原件核对')
    if has_equity_receipt_scope_conflict(sections.get(10,'')):
        errors.append('第10章将首次到账账户与募投项目专户混列，需复核收款主体')
    for number in (3,6,7,10):
        if related_funds_needs_reconciliation(sections.get(number,''),number):
            errors.append(f'第{number}章关联资金往来金额或专项核对范围需按母公司原件复核')
    if transaction_evidence_overreach(sections.get(10,'')):
        errors.append('第10章把案件记录、预计关联交易或公开披露扩大为交易实证，需核对来源和范围')
    if qualify_operating_cash_flow(sections.get(6,''))[1]:
        errors.append('第6章把单一期间经营现金流转正扩大为主业恢复，需复核期间与原因')
    for number in (2,4,7):
        _, overstated = qualify_governance_inferences(sections.get(number,''),number)
        if overstated:
            errors.append(f'第{number}章把披露内容扩大解释为治理或风险结论，需校正原文口径')
    # Chapter 11 synthesizes original-backed findings; its inputs are not routed
    # through the research-chapter admission queue.
    risk_synthesis_verified=False
    if 11 in requirements['required_chapters']:
        from .company_risk_register import has_delivered_target_risk
        risk_synthesis_verified=has_delivered_target_risk(sections.get(11,''),
            getattr(project,'company_risk_register_package',{}) or {},str(project.target_name),
            getattr(project,'sources',[]) or [])
    incomplete_number=re.compile(r'(?<![A-Za-z0-9_,.])\d{1,3}(?:,\d{3})+[,，][xX*…]{2,}\s*(?:亿元|万元|元|股)')
    for number, text in sections.items():
        if number!=13 and incomplete_number.search(text):
            errors.append(f'第{number}章有未填完整的金额或股数，需回原件确认')
        if number!=13 and (unbound:=unresolved_numeric_source_markers(text)):
            errors.append(f'第{number}章的临时引用编号尚未绑定来源：'+ '、'.join(f'[{n}]' for n in unbound))
    judicial_section=sections.get(9,'')
    from .company_judicial import case_catalog_rollups
    if case_catalog_rollups(judicial_section):
        errors.append('第9章由平台收录的个案推定整体结案或执行状态，需按案核对')
    if case_presence_conflicts(judicial_section):
        errors.append('第9章总括称未获得具体案件记录，与正文中已引用的具体案件表冲突')
    if case_amount_conflicts(judicial_section):
        errors.append('第9章将商业承诺及受限资产同司法金额混列，并与案件表中已有判决金额冲突')
    if separate_platform_case_amounts(judicial_section,getattr(project,'sources',[]) or [],str(project.target_name))[1]:
        errors.append('第9章把平台案件金额写成判付合计，需按裁判摘要分列')
    from .company_share_payments import checked_share_payment_grids, share_payment_table_errors
    errors.extend(share_payment_table_errors(sections.get(8,'') or ''))
    from .company_people import has_undated_research_headcount, project_employee_relief_scope, qualify_workforce_fee_inferences
    employee_section = sections.get(8, '')
    if project_employee_relief_scope(employee_section,str(project.target_name),getattr(project,'sources',[]) or [],
                                     intake.get('as_of_date','')) != employee_section:
        errors.append('第8章将历史员工救助基金投入写成持续到当前的安排，需标明披露期间')
    from .company_historical_training import consolidate_esg_training_recaps
    if consolidate_esg_training_recaps(employee_section,str(project.target_name),getattr(project,'sources',[]) or [],
                                       intake.get('as_of_date','')) != employee_section:
        errors.append('第8章重复列出同一可持续发展报告的校招、认证和领导力数据，需要合并引用')
    if has_undated_research_headcount(sections.get(8,'')):
        errors.append('第8章研发人员规模缺少明确统计时点，需与年报同口径核对')
    if qualify_workforce_fee_inferences(sections.get(8,''))[1]:
        errors.append('第8章从股份支付费用推断激励覆盖范围，需区分金额和人数')
    from .company_reader_format import INTERIM_CASH_FLOW_REVIEW_PENDING, SHARE_PAYMENT_REVIEW_PENDING
    cash_flow_section=sections.get(6,'')
    cash_flow_checks=verify_interim_cash_flow_tables(cash_flow_section,getattr(project,'sources',[]) or [],
                                                     str(project.target_name))
    if cash_flow_checks and any(check['status']!='passed' for check in cash_flow_checks):
        errors.append('第6章半年报合并现金流表的期间、原件页码或金额未核对通过')
    elif INTERIM_CASH_FLOW_REVIEW_PENDING in cash_flow_section:
        errors.append('第6章半年报现金流补列后尚未独立复核')
    share_payment_section=sections.get(8,'')
    source_index=sections.get(13,'')
    original_ids={eid.upper() for eid in re.findall(r'(?m)^\|\s*(E-[A-Z0-9-]{6,})\s*\|',source_index,re.I)}
    from .company_historical_risks import goodwill_comparison_is_verified
    if not goodwill_comparison_is_verified(sections.get(3,''),str(project.target_name),
            getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids):
        errors.append('第3章商誉余额对照的期间、原件页码或金额未核对通过')
    from .company_financial_review import annual_operating_cash_pressure_is_verified, interim_rd_spending_is_verified
    if not annual_operating_cash_pressure_is_verified(sections.get(6,''),str(project.target_name),
            getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
        errors.append('第6章经营现金流的收支方向、净额变动或原件页码需复核')
    if not interim_rd_spending_is_verified(sections.get(6,''),str(project.target_name),
            getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
        errors.append('第6章研发支出附注的金额、比例或原件页码未核对通过')
    if align_temporary_fund_dates(sections.get(10,''),getattr(project,'sources',[]) or [],
                                  str(project.target_name),original_ids)[1]:
        errors.append('第10章把临时补流审批日写成实际使用日，需按原表校正')
    _,share_payment_checks=checked_share_payment_grids(share_payment_section,getattr(project,'sources',[]) or [],
                                                     str(project.target_name),original_ids)
    if share_payment_checks and any(check['status']!='passed' for check in share_payment_checks):
        errors.append('第8章股份支付表的期间、原件页码、列位或单元格未核对通过')
    elif SHARE_PAYMENT_REVIEW_PENDING in share_payment_section:
        errors.append('第8章股份支付表按原表校正后尚未独立复核')
    from .company_employee_plan import employee_vesting_weights_verified
    if not employee_vesting_weights_verified(sections.get(8,''),str(project.target_name),
            getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids):
        errors.append('第8章员工持股分层考核权重与公告原件不一致或尚未列明')
    control=getattr(project,'company_control_chart',{}) or {}
    if control.get('status')=='passed':
        from .company_research_completeness import native_control_delivered
        assets=(getattr(project,'company_relationship_package',{}) or {}).get('assets',[])
        if not native_control_delivered(sections.get(2,''),control,assets):
            errors.append('第2章未完整交付已核年报控制链及持股比例')
    elif control.get('status') not in {None,'not_located'}:
        errors.append('第2章年报控制原图已定位，控制链或比例待核')
    if getattr(project,'company_flow_version',None):
        coverage=getattr(project,'company_question_coverage',{}) or {}
        for number in requirements['required_chapters']:
            if number==11 and risk_synthesis_verified:
                continue
            result=coverage.get(number,coverage.get(str(number),{}))
            scope_matches=question_scope_matches(number,project.target_name,result)
            if result.get('complete') is True and scope_matches:
                continue
            if disclosed_question_gaps(project,number,result,report):
                disclosed_gaps.append(number)
                continue
            incomplete_reviews.append(number)
            if result.get('questions') and not scope_matches:
                errors.append(f'第{number}章必答问题回执范围与当前题目不一致')
            else:
                errors.append(f'第{number}章必答问题尚未全部核对完成')
    corpus_review=getattr(project,'company_source_review_package',{}) or {}
    material_review_complete=corpus_review.get('diagnostic',{}).get('all_candidate_windows_reviewed') is True
    if getattr(project,'company_flow_version',None) and not material_review_complete:
        errors.append('候选记录的引用或主体格式校验尚未全部完成' if
            corpus_review.get('diagnostic',{}).get('native_windows_acknowledged') is True else
            '本轮选定原文的阅读核对尚未全部完成')
    if getattr(project,'company_flow_version',None):
        body='\n'.join(section for number,section in sections.items() if number!=13)
        if pending_delivery_native_reading(project,corpus_review,body):
            errors.append('本轮选定原文仍有未读范围或具体结构缺口，需恢复阅读核对')
    records = [r for r in usage.get('records', []) if r.get('decision', {}).get('status') == 'use']
    reading_format=getattr(project,'company_reading_mode','detailed')
    if reading_format not in {'detailed','analysis_with_annex'}:errors.append('报告阅读形式无效，不能完成交付验收')
    if reading_format=='analysis_with_annex':
        from .company_presentation import package_errors as presentation_errors,main_usage,presentation_scope,annex_errors
        presentation=getattr(project,'company_presentation_package',{}) or {}
        issues=presentation_errors(presentation,usage,str(project.target_name),presentation_scope(project))
        if issues:errors.append('正文与证据附件取舍回执未通过：'+'、'.join(issues))
        annex=getattr(project,'company_evidence_annex_html','') or ''
        manifest=getattr(project,'company_evidence_annex_manifest',{}) or {}
        if (manifest.get('sha256')!=hashlib.sha256(annex.encode('utf-8')).hexdigest() or
                manifest.get('native_input_sha256')!=fingerprint([record_payload(r) for r in usage.get('records',[])]) or
                manifest.get('information_records')!=len(usage.get('records',[]))):
            errors.append('完整证据附件与当前原文或内容哈希不一致')
        if not annex or annex_errors(usage,annex,presentation):errors.append('完整证据附件存在原文缺失、改写、范围出处变动或重复编号')
        from .company_main_focus import package_errors as focus_errors
        focus=getattr(project,'company_main_focus_package',{}) or {}
        issues=focus_errors(focus,usage,presentation,str(project.target_name),presentation_scope(project))
        if issues:errors.append('正文关键事实与限定条件取舍回执未通过：'+'、'.join(issues))
        records=main_usage(usage,presentation,focus)['records']
    if editorial.get('version') != EDITORIAL_VERSION:
        errors.append('缺少本轮逐信息语义精编与独立审稿结果')
    if editorial.get('input_sha256') != fingerprint([record_payload(r) for r in records]):
        errors.append('精编依据与当前原文、归因或用途决定不一致')
    receipt_errors=merged_editorial_errors(editorial,records,str(project.target_name))
    if receipt_errors:
        errors.append('正文精编回执复验未通过：'+'、'.join(receipt_errors))
    if usage.get('diagnostic', {}).get('pending_information_ids'):
        errors.append('仍有信息未完成用途审查')
    if editorial.get('diagnostic', {}).get('pending_information_ids') or editorial.get('diagnostic', {}).get('failed_batches'):
        errors.append('仍有信息未通过正文语义保留核对')
    if not records or not editorial.get('findings'):
        errors.append('没有形成可核对的正文实质内容')
    represented = {i for f in editorial.get('findings', []) for i in f['information_ids']}
    if getattr(project,'company_flow_version',None):
        from .company_chapter_placements import accounted_ids
        represented=accounted_ids(editorial)
        import html
        appendix=getattr(project,'company_chapter_appendix_html','')
        lookup={r['information_id']:r for r in records}
        for batch in editorial.get('batches',[]):
            if not batch.get('accepted'):continue
            for placement in batch.get('placements',[]):
                if placement.get('destination')=='annex':
                    record=lookup.get(placement['information_id'],{})
                    if not record or html.escape(record['text']) not in appendix:
                        errors.append('已核章节附件原文未进入最终附件：'+placement['information_id'])
    if represented != {r['information_id'] for r in records}:
        errors.append('实际精编段落未覆盖全部应进入正文的信息' if reading_format=='analysis_with_annex' else '实际精编段落未覆盖全部已接纳可用信息')
    from .company_closing_read import citation_aliases, referenced_sources, unresolved_information_ids
    from .company_governance import cited_evidence_ids
    missing_originals={}
    if getattr(project,'company_flow_version',None):
        from docx_exporter import _company_citation_aliases
        # An internal citation map cannot prove that a reader receives the
        # alias row, its target source entry, or an unambiguous mapping.
        aliases=_company_citation_aliases(source_index.splitlines(),original_ids)
        missing_originals={
            number:missing for number,section in sections.items() if number!=13
            and (missing:=sorted({eid.upper() for eid in cited_evidence_ids(section)}-original_ids))}
    else:
        aliases = citation_aliases(project)
    unresolved_citations = {number: ids for number, section in sections.items() if number != 13
                            and (ids := unresolved_information_ids(section, aliases))}
    if getattr(project,'company_flow_version',None):
        for number in sorted(unresolved_citations.keys()|missing_originals.keys()):
            count=len(unresolved_citations.get(number,[]))+len(missing_originals.get(number,[]))
            errors.append(f'第{number}章有{count}个引文编号未在交付稿中闭合')
    body='\n\n'.join(text for chapter,text in sections.items() if 2<=chapter<=12)
    for row in usage.get('records',[]):
        if row.get('decision',{}).get('status')!='exclude':continue
        ctx=row.get('context') or {};field=ctx.get('field') or ctx.get('metric');value=ctx.get('value')
        literal=len(compact(row.get('text','')))>=12 and any(compact(row['text']) in compact(paragraph) and
            any(eid in paragraph for eid in row.get('evidence_ids',[]))
            for paragraph in body.split('\n\n'))
        table=bool(field and value is not None and any(str(field) in line and
            any(compact(str(value))==compact(c) or (ctx.get('unit') and compact(str(value))+compact(ctx['unit'])==compact(c))
                for c in line.strip().strip('|').split('|')) and
            any(eid in line for eid in row.get('evidence_ids',[])) and
            (not ctx.get('period') or '未载' in str(ctx['period']) or str(ctx['period']) in line)
            for line in body.splitlines() if line.lstrip().startswith('|')))
        if literal or table:errors.append('排除清单与实际正文出现冲突：'+row['information_id'])
    from .company_reader_format import (_EXCERPT, _SOURCE_LINE, replayed_bond_cash_flow_tables,
                                       replayed_bond_operating_tables, replayed_interim_cash_flow_lines,
                                       replayed_registration_tables,
                                       strip_legacy_diagrams, verified_bond_cash_flow_finding,
                                       verified_people_practice_merge)
    relocated=getattr(project,'company_reader_excerpts',{}) or {}
    appendix=getattr(project,'company_chapter_appendix_html','')
    if not relocated and re.search(r'(?:《章节证据附件》|\[章节证据附件\]\(evidence-annex\.html\))',
                                  sections.get(13,'')):
        errors.append('来源索引引用了章节证据附件，但缺少可验证的附件记录')
    archived_sections={}
    archived_quotes={}
    archived_quote_sources={}
    merged_cash_flow_tables=set()
    merged_registration_tables=set()
    delivered_training_blocks=[]
    replayed_reader_lines={}
    approval_receipt_bases={}
    verified_warning_tables={}
    cancellations=None
    if relocated:
        appendix_texts = _chapter_appendix_texts(appendix, relocated)
        from .company_financial_review import align_registration_vote, registration_capital_approval
        capital_approval = registration_capital_approval(
            getattr(project, 'sources', []) or [], str(project.target_name), original_ids, intake.get('as_of_date',''))
        missing_archive=False
        unbound_quotes=set()
        if getattr(project,'company_flow_version',None) and getattr(project,'sources',None):
            from .company_reader_format import unbound_archive_excerpts
            unbound_quotes=unbound_archive_excerpts(relocated,report,project.sources)
        for number,blocks in relocated.items():
            section_texts = appendix_texts.get(number, set())
            delivered_blocks = [block for block in blocks if block in section_texts]
            if number in (2,4,10):
                from .company_interim_governance import related_approval_receipt_basis
                actual_section = sections.get(number,'')
                restored = related_approval_receipt_basis(
                    actual_section,delivered_blocks,number,str(project.target_name),
                    getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids)
                if restored != actual_section:
                    approval_receipt_bases[number] = restored
            delivered=[]
            quotes=set()
            quote_sources={}
            for block in blocks:
                if block in section_texts:
                    delivered.append(compact(block))
                    trimmed=block.strip()
                    quoted=_EXCERPT.match(trimmed)
                    if quoted and block not in unbound_quotes:
                        remainder=trimmed[quoted.end():]
                        source_line=bool(_SOURCE_LINE.fullmatch(remainder))
                        if source_line or (not remainder and quoted['inline'].strip()):
                            quotes.update((compact(trimmed),compact(quoted[0])))
                            literal=compact(trimmed[:quoted.start('inline')])
                            sources=set(referenced_sources(trimmed[quoted.start('inline'):],aliases))
                            if getattr(project,'company_flow_version',None):
                                sources &= original_ids
                            if sources:
                                quote_sources.setdefault(literal,[]).append(sources)
                else:
                    missing_archive=True
            if number==2:
                from .company_management import align_control_holder_date_label
                from .company_research_completeness import replayed_native_control_lines
                from .company_governance import bind_dedicated_registry_rows
                from .company_governance_resolution import qualify_related_party_holdings
                from .company_pledge_disclosure import project_pledge_disclosures
                from .company_registration_capital import project_primary_capital
                originals = getattr(project, 'sources', []) or []

                def registry_projection(table):
                    bound = bind_dedicated_registry_rows(
                        table, project.target_name, intake.get('official_identifier'), originals,
                        intake.get('as_of_date', ''))
                    dated = qualify_related_party_holdings(
                        bound, project.target_name, originals, aliases, intake.get('as_of_date', ''))
                    return project_primary_capital(dated,str(project.target_name),originals,
                                                   intake.get('as_of_date',''),index=original_ids)[0]

                merged_registration_tables=replayed_registration_tables(
                    sections.get(2,''),delivered_blocks,str(project.target_name),original_ids,capital_approval,
                    registry_projection=registry_projection)
                replayed_reader_lines[number]=replayed_native_control_lines(
                    sections.get(2,''),delivered_blocks,
                    getattr(project,'company_control_chart',{}) or {},original_ids)
                from .company_research_completeness import align_appointment_prose
                chapter_lines=set(sections.get(2,'').splitlines())
                capital_rows=next((block for block in delivered_blocks if block.startswith('| 注册资本 |')), '')
                for block in delivered_blocks:
                    amended,previous=project_pledge_disclosures(
                        block,str(project.target_name),originals,intake.get('as_of_date',''),index=original_ids)
                    if previous==[block] and amended in sections.get(2,''):
                        replayed_reader_lines[number][block]=amended
                    amended,previous=align_control_holder_date_label(
                        block,target=str(project.target_name),sources=getattr(project,'sources',[]) or [],
                        indexed_ids=original_ids)
                    if previous==[block] and amended in chapter_lines:
                        replayed_reader_lines[number][block]=amended
                    amended,previous=align_appointment_prose(
                        block,getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                    if previous==[block] and amended in chapter_lines:
                        replayed_reader_lines[number][block]=amended
                    if capital_rows and merged_registration_tables and not block.startswith('|'):
                        amended,previous=align_registration_vote(capital_rows+'\n\n'+block,2,capital_approval)
                        if previous!=[capital_rows,block]:
                            continue
                        visible=amended.partition('\n\n')[2]
                        if visible not in chapter_lines:
                            projected,archived=project_primary_capital(
                                '### 主体工商信息表\n\n'+amended,str(project.target_name),originals,
                                intake.get('as_of_date',''),index=original_ids)
                            if visible in archived:
                                visible=projected.split('\n\n',2)[-1].strip()
                        if visible in chapter_lines:
                            replayed_reader_lines[number][block]=visible
            if number==6:
                from .company_financial_review import align_operating_cash_drivers, qualify_operating_cash_flow
                merged_cash_flow_tables=replayed_bond_cash_flow_tables(sections.get(6,''),
                    delivered_blocks)
                merged_cash_flow_tables.update(replayed_bond_operating_tables(sections.get(6,''),
                    delivered_blocks))
                replayed_reader_lines[number]=replayed_annual_policy_lines(sections.get(6,''),
                    delivered_blocks,
                    getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                replayed_reader_lines[number].update(replayed_interim_cash_flow_lines(
                    sections.get(6,''),delivered_blocks,
                    cash_flow_checks,str(project.target_name)))
                current_lines=set(sections.get(6,'').splitlines())
                for block in delivered_blocks:
                    revised,previous=align_customer_concentration_periods(
                        block,getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                    if previous==[block] and revised in current_lines:
                        replayed_reader_lines[number][block]=revised
                    qualified,_=qualify_operating_cash_flow(block)
                    revised,previous=align_operating_cash_drivers(
                        qualified,6,getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                    if previous and revised in current_lines:
                        replayed_reader_lines[number][block]=revised
            if number==10:
                from .company_financial_review import (align_distribution_cash_flow_scope, align_operating_cash_drivers,
                                                        bind_equity_receipt_table, replayed_bond_prospectus_lines,
                                                        replayed_fund_balance_quotes, replayed_occupation_scope,
                                                        replayed_audited_key_matters)
                from .company_governance_resolution import reconcile_governance_votes
                original_sources=getattr(project,'sources',[]) or []
                replayed_reader_lines[number]=replayed_temporary_fund_lines(
                    sections.get(10,''),delivered_blocks,original_sources,str(project.target_name),original_ids)
                replayed_reader_lines[number].update(replayed_fund_assurance_blocks(
                    sections.get(10,''),delivered_blocks,original_sources,str(project.target_name),original_ids))
                replayed_reader_lines[number].update(replayed_bond_prospectus_lines(
                    approval_receipt_bases.get(10,sections.get(10,'')), delivered_blocks,
                    original_sources, str(project.target_name), original_ids))
                replayed_reader_lines[number].update(replayed_fund_balance_quotes(
                    sections.get(10,''), delivered_blocks, original_sources, str(project.target_name), original_ids,
                    corrections=[item['text'] for item in editorial.get('findings', []) if item['chapter'] == 10]))
                replayed_reader_lines[number].update(replayed_occupation_scope(
                    sections.get(10,''), delivered_blocks, original_sources, str(project.target_name), original_ids))
                replayed_reader_lines[number].update(replayed_audited_key_matters(
                    sections.get(10,''), delivered_blocks, original_sources, str(project.target_name), original_ids))
                from .company_revenue_deduction import replayed_revenue_deduction
                replayed_reader_lines[number].update(replayed_revenue_deduction(
                    sections.get(10,''), delivered_blocks, original_sources, str(project.target_name), original_ids))
                current_lines=set(sections.get(10,'').splitlines())
                current_blocks=set(sections.get(10,'').split('\n\n'))
                detail = sorted(line for line in current_lines if line.startswith('*   **实际执行**：董事会于'))
                for block in delivered_blocks:
                    approval = reconcile_governance_votes(block, project.target_name, original_sources,
                                                          intake.get('as_of_date', ''))
                    if approval != block and approval in current_blocks:
                        replayed_reader_lines[number][block] = approval
                    supplied = '\n'.join(detail + [block])
                    recast, previous_recaps = align_temporary_fund_dates(
                        supplied, original_sources, project.target_name, original_ids)
                    if previous_recaps == [block] and recast.splitlines()[-1] in current_lines:
                        replayed_reader_lines[number][block] = recast.splitlines()[-1]
                    table, prior = bind_equity_receipt_table(block, original_sources, str(project.target_name), original_ids)
                    if prior==[block] and table in current_blocks:
                        replayed_reader_lines[number][block]=table
                    for line in block.splitlines():
                        revised, prior = align_distribution_cash_flow_scope(line, original_sources, str(project.target_name), original_ids)
                        if prior==[line] and revised in current_lines:
                            replayed_reader_lines[number][line]=revised
                        revised, prior = align_registration_procedure(line, original_sources, str(project.target_name), original_ids)
                        revised, vote = align_registration_vote(revised,10,capital_approval)
                        if (prior or vote) and revised in current_lines:
                            replayed_reader_lines[number][line] = revised
                        revised, prior = align_financing_evidence_gap(line, original_sources, str(project.target_name), original_ids)
                        if prior and revised in current_lines:
                            replayed_reader_lines[number][line] = revised
                        revised, prior = align_operating_cash_drivers(line,10,original_sources,str(project.target_name),original_ids)
                        if prior and revised in current_lines:
                            replayed_reader_lines[number][line] = revised
                        ids={eid.upper() for eid in cited_evidence_ids(line)}
                        if not ids or not ids <= original_ids:
                            continue
                        tightened,prior_lines=qualify_financing_inferences(line)
                        if prior_lines and tightened in current_lines:
                            replayed_reader_lines[number][line]=tightened
                        if line.startswith('在募集资金使用相关的专项穿透核验中，'):
                            replayed, original = align_equity_fund_replacement(
                                line, getattr(project,'sources',[]) or [], str(project.target_name), original_ids,
                            )
                            if original == [line] and replayed in current_lines:
                                replayed_reader_lines[number][line]=replayed
            if number in {3,7}:
                replayed_reader_lines[number]=replayed_president_handover_lines(sections.get(number,''),
                    delivered_blocks,
                    getattr(project,'sources',[]) or [],str(project.target_name),number)
            if number==3:
                from .company_financial_review import qualify_historical_bond_plan
                history_lines = set(sections[3].splitlines())
                for block in delivered_blocks:
                    revised, previous = qualify_historical_bond_plan(
                        block, getattr(project, 'sources', []) or [], project.target_name, original_ids)
                    if previous == [block] and revised in history_lines:
                        replayed_reader_lines[number][block] = revised
            if number==3 and capital_approval:
                history=sections.get(3,'')
                history_lines=set(history.splitlines())
                for block in delivered_blocks:
                    revised,prior=align_registration_vote(block,3,capital_approval,cited_in=history)
                    if prior==[block] and revised in history_lines:
                        replayed_reader_lines[number][block]=revised
            if number==7:
                from .company_management import (_AUDIT_EFFECTIVENESS_OVERREACH, align_management_roster_scope,
                                                  replayed_shareholder_appointment_lines)
                replayed_reader_lines[number].update(replayed_shareholder_appointment_lines(
                    sections.get(number,''),delivered_blocks,getattr(project,'sources',[]) or [],
                    str(project.target_name),original_ids))
                current_blocks=set(sections.get(number,'').split('\n\n'))
                for block in delivered_blocks:
                    revised, prior=align_management_roster_scope(
                        block,getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                    if prior==[block] and revised in current_blocks:
                        replayed_reader_lines[number][block]=revised
                    if _AUDIT_EFFECTIVENESS_OVERREACH not in block:
                        continue
                    ids={eid.upper() for eid in cited_evidence_ids(block)}
                    revised,_=qualify_governance_inferences(block,number)
                    if ids and ids <= original_ids and revised!=block and revised in current_blocks:
                        replayed_reader_lines[number][block]=revised
            if number==8:
                delivered_training_blocks=delivered_blocks
                from .company_people import replayed_young_manager_training_lines
                from .company_quarterly_people import replayed_quarterly_headcount
                from .company_share_payments import replayed_interim_fee_tables
                replayed_reader_lines[number]=replayed_interim_fee_tables(
                    sections.get(number,''),delivered_blocks,
                    getattr(project,'sources',[]) or [],str(project.target_name),original_ids)
                replayed_reader_lines[number].update(replayed_young_manager_training_lines(
                    sections.get(number,''),delivered_blocks,str(project.target_name),
                    getattr(project,'sources',[]) or [],original_ids))
                replayed_reader_lines[number].update(replayed_quarterly_headcount(
                    sections.get(8,''), delivered_blocks, str(project.target_name),
                    getattr(project,'sources',[]) or [], original_ids, intake.get('as_of_date','')))
            if number in {4,7,8} and '完成该批限制性股票注销' in sections.get(number,''):
                if cancellations is None:
                    cancellations=restricted_share_cancellations(
                        getattr(project,'sources',[]) or [],str(project.target_name),original_ids,
                        as_of=intake.get('as_of_date',''))
                replayed_reader_lines.setdefault(number,{}).update(replayed_cancellation_blocks(
                    sections[number], delivered_blocks, cancellations))
            if number==9:
                from .company_case_table import replayed_regulatory_warnings
                replayed_reader_lines[number]=replayed_platform_case_amounts(sections.get(9,''),
                    delivered_blocks,
                    getattr(project,'sources',[]) or [],str(project.target_name))
                verified_warning_tables=replayed_regulatory_warnings(
                    sections.get(9,''),delivered_blocks,getattr(project,'sources',[]) or [],
                    str(project.target_name),source_index,as_of=intake.get('as_of_date',''))
                replayed_reader_lines[number].update(verified_warning_tables)
            archived_sections[number]=delivered
            archived_quotes[number]=quotes
            archived_quote_sources[number]=quote_sources
        if missing_archive:
            errors.append('终稿移出的原件摘录未完整保存在章节证据附件')
    from .company_management import verified_governance_warning_relocation
    compact_sections={number:compact(text) for number,text in sections.items()}
    case_reference='\n\n'.join((sections.get(9,''),*verified_warning_tables))
    unconfirmed_editorial_findings=[]
    supervisory_transitions={}
    from .company_history_timeline import ROLE as HISTORY_TIMELINE_ROLE
    from .company_presentation import align_native_board_caption_mentions, source_captions
    from .company_rendered_findings import finding_is_rendered
    from .company_source_review import evidence_id as source_evidence_id

    board_captions=None
    board_sources={}
    esg_training_receipts=None

    for f in editorial.get('findings', []):
        if f.get('content_role') == HISTORY_TIMELINE_ROLE:
            if not finding_is_rendered(project, f, sections.get(f['chapter'], ''), records):
                errors.append('第3章时间线缺少与已核对事件一致的图件：' + f['finding_id'])
            continue
        audited=strip_legacy_diagrams(f['text'])
        visible=compact(audited)
        chapter=f['chapter']
        approval_basis=approval_receipt_bases.get(chapter)
        reader_section=compact(approval_basis) if approval_basis is not None else compact_sections.get(chapter,'')
        archive=archived_sections.get(chapter,[])
        expected_sources={eid.upper() for eid in f.get('evidence_ids',())}
        if not expected_sources:
            expected_sources={eid.upper() for key in f.get('information_ids',()) for eid in aliases.get(key.upper(),())}

        def exact_archived_quote(block):
            return block in archived_quotes.get(chapter,()) or bool(expected_sources and any(
                expected_sources <= archived_sources for archived_sources in
                archived_quote_sources.get(chapter,{}).get(block,())))

        if visible not in reader_section and not exact_archived_quote(visible):
            corrected_board=audited
            board_attribution = chapter==7 and '\n' not in audited.strip() and '内部控制评价报告' in audited
            if ('《' in audited or board_attribution) and expected_sources:
                if board_captions is None:
                    board_captions={url:caption for url,caption in source_captions(project).items()
                                    if caption.get('basis')=='native_board_notice_cover'}
                    from .company_governance import get
                    board_sources={source_evidence_id(source):source
                                   for source in getattr(project,'sources',[]) or []
                                   if str(get(source,'url') or '') in board_captions}
                if board_captions:
                    sources=[board_sources[eid] for eid in expected_sources & original_ids if eid in board_sources]
                    anchors=''.join(f'[{source_evidence_id(source)}]' for source in sources
                                    if f'[{source_evidence_id(source)}]' not in audited) if board_attribution else ''
                    corrected=align_native_board_caption_mentions(audited+anchors,sources,board_captions)
                    if anchors:
                        corrected=corrected.removesuffix(anchors)
                    if corrected!=audited and compact(corrected) in reader_section:
                        continue
                    corrected_board=corrected
            if chapter==4:
                from .company_distribution_history import verified_distribution_governance
                from .company_governance_resolution import verified_historical_committee_reference
                from .company_historical_risks import verified_audit_scope_rewrite
                from .company_interim_governance import verified_interim_scope_rewrite
                governance_basis=approval_basis or sections[4]
                if verified_distribution_governance(governance_basis,f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_interim_scope_rewrite(governance_basis,f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''),
                        people_section=sections.get(8,'')):
                    continue
                if verified_audit_scope_rewrite(governance_basis,f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_historical_committee_reference(governance_basis,f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
            if chapter==3:
                from .company_commitments import verified_commitment_rewrite
                from .company_growth_review import verified_growth_quality_rewrite
                from .company_history import verified_historical_risk_rewrite, verified_history_registration_rewrite
                from .company_historical_risks import verified_personnel_penalty_summary
                from .company_reader_format import verified_operating_history_rewrite
                if verified_operating_history_rewrite(sections[3], source_index, f, str(project.target_name),
                        getattr(project,'sources',[]) or [], original_ids, intake.get('as_of_date','')):
                    continue
                if verified_personnel_penalty_summary(sections[3],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_commitment_rewrite(sections[3],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_history_registration_rewrite(sections[3],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_historical_risk_rewrite(sections[3],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''),sections.get(9,'')):
                    continue
                if verified_growth_quality_rewrite(sections[3],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
            if chapter==5:
                from .company_reputation import project_interim_customer_scope, verified_annual_rankings_rewrite
                from .company_reputation_ai import project_esg_software_engineering, verified_issuer_ai_rewrite
                from .company_reputation_employees import verified_composite_reputation_rewrite, verified_employee_context_rewrite
                from .company_reputation_incentives import verified_employee_incentives
                from .company_people import project_research_team_comparatives
                if verified_employee_incentives(sections[5],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''),
                        governance=sections.get(4,'')):
                    continue
                if verified_employee_context_rewrite(sections[5],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''),
                        people_section=sections.get(8,'')):
                    continue
                if verified_issuer_ai_rewrite(sections[5],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_annual_rankings_rewrite(sections[5],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_composite_reputation_rewrite(sections[5],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''),
                        governance=sections.get(4,'')):
                    continue
                old=f['text'].strip()
                engineering_finding=old+refs(f)
                software_scope=project_esg_software_engineering(
                    engineering_finding,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=original_ids)
                if software_scope!=engineering_finding and software_scope in sections[5]:
                    continue
                customer_scope=project_interim_customer_scope(
                    old,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=original_ids)
                if customer_scope!=old and customer_scope in sections[5]:
                    continue
                updated=project_research_team_comparatives(
                    old,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=original_ids)
                if updated!=old and updated in sections[5]:
                    continue
            if chapter==9:
                from .company_judicial import (project_case_catalog_outcomes, project_labor_dismissal_scope, project_prospectus_contingencies,
                                               verified_case_catalog_rewrite,
                                               verified_case_observation_rewrite, verified_charter_case_scope,
                                               verified_hk_governance_case_rewrite, verified_judicial_summary_rewrite)
                prior=f['text'].strip()+'\n\n'+refs(f)
                checked=project_prospectus_contingencies(prior,str(project.target_name),
                    getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids)
                if checked!=prior and checked in sections[9]:
                    continue
                if verified_case_catalog_rewrite(sections[9],f['text'],str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                catalogue_prior=f['text'].strip()+refs(f)
                catalogue=project_case_catalog_outcomes(catalogue_prior,str(project.target_name),
                    getattr(project,'sources',[]) or [],intake.get('as_of_date',''))
                if (catalogue!=catalogue_prior and catalogue in sections[9]
                        and set(cited_evidence_ids(catalogue)) <= original_ids):
                    continue
                if verified_hk_governance_case_rewrite(sections[9],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                dismissal_prior=f['text'].strip()+refs(f)
                dismissal=project_labor_dismissal_scope(dismissal_prior,str(project.target_name),
                    getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids)
                if dismissal!=dismissal_prior and dismissal in sections[9]:
                    continue
                if verified_case_observation_rewrite(sections[9],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_judicial_summary_rewrite(sections[9],f,original_ids):
                    continue
                if verified_charter_case_scope(sections[9],f['text'].strip(),str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
            if chapter==6 and verified_bond_cash_flow_finding(audited,reader_section,merged_cash_flow_tables):
                continue
            if chapter==6:
                from .company_business import verified_goodwill_group_relocation, verified_operating_entity_relayout
                from .company_financial_review import (
                    project_annual_deducted_profit, project_annual_quarter_summary, project_bond_operating_margin,
                    verified_annual_operating_comparison,
                    verified_annual_operating_review, verified_cloud_margin_attribution,
                    verified_contract_breakdown_table, verified_contract_product_relocation, verified_operating_policy_table,
                    verified_rd_asset_scope,
                )
                from .company_reader_format import restore_annual_expense_amounts, verified_operating_risk_rewrite
                target=str(project.target_name)
                originals=getattr(project,'sources',[]) or []
                cutoff=intake.get('as_of_date','')
                current=sections[6]
                if verified_operating_risk_rewrite(current, source_index, f, target, originals, original_ids, cutoff):
                    continue
                bond_table=project_bond_operating_margin(audited,target,originals,cutoff,indexed_ids=original_ids)
                bond_table=project_annual_deducted_profit(bond_table,target,originals,cutoff,
                                                        indexed_ids=original_ids,cited_in=current)
                if bond_table!=audited and (compact(bond_table) in reader_section or
                        verified_bond_cash_flow_finding(bond_table,reader_section,merged_cash_flow_tables)):
                    continue
                if verified_cloud_margin_attribution(current,f,target,originals,original_ids,cutoff):
                    continue
                if verified_operating_entity_relayout(current,f,target,originals,original_ids,cutoff):
                    continue
                if verified_goodwill_group_relocation(current,f,editorial.get('findings',[]),target,originals,original_ids,cutoff):
                    continue
                if verified_contract_breakdown_table(current,f,target,originals,original_ids,cutoff):
                    continue
                if verified_operating_policy_table(current,f,target,originals,original_ids,cutoff):
                    continue
                if verified_annual_operating_review(current,f,records,target,originals,original_ids,cutoff):
                    continue
                if verified_annual_operating_comparison(current,f,target,originals,original_ids,cutoff):
                    continue
                if verified_rd_asset_scope(current,f,target,originals,original_ids,cutoff):
                    continue
                old=f['text'].strip()+refs(f)
                if verified_contract_product_relocation(current,old,target,originals,original_ids,cutoff):
                    continue
                quarter_summary=project_annual_quarter_summary(old,target,originals,cutoff,indexed_ids=original_ids)
                if quarter_summary!=old:
                    normalized=re.sub(
                        r'年报 PDF 第 (\d+) 页，原列为人民币元，表中按亿元四舍五入。',
                        r'原列为人民币元，表中按亿元四舍五入（年报 PDF 第 \1 页）。',current)
                    if quarter_summary in normalized:
                        continue
                expenses,archived=restore_annual_expense_amounts(old,target,originals)
                if archived==[old] and expenses in current:
                    continue
            if chapter==2:
                from .company_governance_resolution import project_related_approval_issuer_scope, verified_committee_rule_relocation
                from .company_reader_format import verified_shareholder_table_rewrite
                from .company_research_completeness import project_control_period_recaps
                if verified_shareholder_table_rewrite(sections[2], source_index, f, project, original_ids, aliases):
                    continue
                if verified_committee_rule_relocation(sections[2],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                prior=f['text'].strip()
                cited=prior+'\n\n'+refs(f)
                issuer_scoped=project_related_approval_issuer_scope(
                    cited,str(project.target_name),getattr(project,'sources',[]) or [],intake.get('as_of_date',''),
                    indexed_ids=original_ids)
                if issuer_scoped!=cited and issuer_scoped in sections[2]:
                    continue
                scoped=project_control_period_recaps(prior,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=original_ids)
                if scoped!=prior and scoped in sections[2]:
                    continue
            if chapter==2 and merged_registration_tables:
                from .company_governance import bind_dedicated_registry_rows
                from .company_governance_resolution import (
                    project_interim_treasury_share_balance, project_registry_filing_footnotes, qualify_related_party_holdings,
                )
                from .company_pledge_disclosure import project_pledge_disclosures
                table,_,discussion=audited.partition('\n\n')
                if compact(table) in merged_registration_tables and discussion:
                    target=str(project.target_name)
                    originals=getattr(project,'sources',[]) or []
                    cutoff=intake.get('as_of_date','')
                    seed='### 主体工商信息表\n\n'+table+'\n\n'+discussion+'\n\n'+refs(f)
                    revised=project_interim_treasury_share_balance(seed,target,originals,cutoff,indexed_ids=original_ids)
                    revised=project_registry_filing_footnotes(revised,target,originals,cutoff,indexed_ids=original_ids)
                    if revised!=seed:
                        adjusted=bind_dedicated_registry_rows(
                            revised,target,intake.get('official_identifier'),originals,cutoff)
                        if adjusted!=revised and compact(adjusted.split('\n\n',2)[-1]) in reader_section:
                            continue
                    dated=qualify_related_party_holdings(seed,target,originals,aliases,cutoff)
                    if dated!=seed:
                        rows=[line for line in dated.splitlines() if line.startswith('| 关联方资料（')]
                        compared,_=project_pledge_disclosures(dated,target,originals,cutoff,index=original_ids)
                        if (rows and all(compact(line) in reader_section for line in rows)
                                and compared!=dated and compact(compared.split('\n\n',2)[-1]) in reader_section):
                            continue
            if chapter in (2,10):
                from .company_governance_resolution import project_related_trade_execution
                old=f['text'].strip()
                originals=getattr(project,'sources',[]) or []
                target=str(project.target_name)
                updated=project_related_trade_execution(old,chapter,target,originals,intake.get('as_of_date',''),
                    indexed_ids=original_ids,review_ids=f.get('evidence_ids',()))
                if updated!=old and updated in (approval_basis or sections[chapter]):
                    continue
            if chapter==10:
                from .company_audit_disclosures import project_issuer_impairment
                from .company_governance_resolution import verified_information_disclosure_vote
                from .company_reader_format import verified_funding_control_rewrite
                from .company_financial_review import (
                    align_equity_receipt_and_project_accounts, align_transaction_evidence_scope,
                    bind_equity_receipt_table, project_approval_and_giving_scope, project_construction_funding_scope,
                    project_financing_period_leverage, project_fund_balance_movement,
                    project_issuer_fund_closure, project_overseas_business_assets,
                    verified_audit_assurance_relocation, verified_equity_and_listing_recap,
                    verified_fund_disclosure_quote, verified_independent_director_statement, verified_issuer_finance_history,
                    verified_related_deposit_evidence_scope, verified_related_deposit_finding,
                    verified_issuer_fund_recap, verified_parent_fund_reconciliation, verified_strategy_and_distribution,
                )
                from .company_revenue_deduction import verified_legacy_revenue_overview
                if verified_funding_control_rewrite(sections[10], source_index, f, target, originals, original_ids,
                        intake.get('as_of_date', '')):
                    continue
                if verified_information_disclosure_vote(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                updated=project_issuer_impairment(old,target,originals,
                    intake.get('as_of_date',''),indexed_ids=original_ids,canonical=sections[10])
                if updated!=old and updated in sections[10]:
                    continue
                updated,replaced=bind_equity_receipt_table(old,originals,target,original_ids)
                if replaced and updated in sections[10]:
                    continue
                if verified_fund_disclosure_quote(sections[10],old,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if '**收款主体**' in old and '**4. 资金使用概况' in old:
                    as_of=intake.get('as_of_date','')
                    receipts,replaced=align_equity_receipt_and_project_accounts(old,originals,target,original_ids)
                    balances=project_fund_balance_movement(receipts,target,originals,as_of,indexed_ids=original_ids)
                    period=project_financing_period_leverage(balances,target,originals,as_of)
                    if replaced and balances!=receipts and period!=balances and period in sections[10]:
                        continue
                if verified_issuer_fund_recap(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                old_fund_blocks=(item['text'] for item in editorial.get('findings', [])
                                 if item.get('chapter')==10 and isinstance(item.get('text'),str))
                if verified_parent_fund_reconciliation(sections[10],f,old_fund_blocks,target,originals,original_ids,
                                                       intake.get('as_of_date','')):
                    continue
                if verified_equity_and_listing_recap(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_audit_assurance_relocation(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_issuer_finance_history(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_strategy_and_distribution(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_independent_director_statement(sections[10],old,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                close=project_issuer_fund_closure(old,target,originals,intake.get('as_of_date',''),indexed_ids=original_ids)
                if close!=old and close in sections[10]:
                    continue
                if verified_related_deposit_finding(sections[10],old,originals,target,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_related_deposit_evidence_scope(sections[10],f,target,originals,original_ids,intake.get('as_of_date','')):
                    continue
                if verified_legacy_revenue_overview(old,target,replayed_reader_lines.get(10,{})):
                    continue
                if f.get('evidence_ids'):
                    cited_old=old+refs(f)
                    giving_old=old+'\n\n'+refs(f)
                    giving=project_approval_and_giving_scope(giving_old,target,originals,
                        intake.get('as_of_date',''),indexed_ids=original_ids)
                    if giving!=giving_old and giving in (approval_basis or sections[10]):
                        continue
                    scoped=project_construction_funding_scope(cited_old,target,originals,
                        intake.get('as_of_date',''),indexed_ids=original_ids)
                    if scoped!=cited_old and scoped in sections[10]:
                        continue
                    qualified,_=align_transaction_evidence_scope(cited_old,originals,original_ids)
                    updated=project_overseas_business_assets(qualified,target,originals,
                        intake.get('as_of_date',''),indexed_ids=original_ids)
                    if updated!=qualified and updated in sections[10]:
                        continue
            if verified_people_practice_merge(sections.get(chapter,''),str(project.target_name),f,archive):
                continue
            if chapter in {2,10}:
                from .company_governance_resolution import (
                    verified_duplicate_related_trade_subject, verified_governance_vote_rewrite,
                    verified_registry_original_rewrite, verified_related_control_roles,
                )
                if verified_governance_vote_rewrite(approval_basis or sections[chapter],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if chapter==2:
                    from .company_registration_capital import verified_cancellation_timeline
                    if any(
                        verify(sections[2],f,str(project.target_name),getattr(project,'sources',[]) or [],
                               original_ids,intake.get('as_of_date',''))
                        for verify in (verified_duplicate_related_trade_subject, verified_related_control_roles,
                                       verified_registry_original_rewrite,
                                       verified_cancellation_timeline)
                    ):
                        continue
            if chapter==4:
                from .company_interim_governance import verified_audit_charter_vote
                if verified_audit_charter_vote(sections[4],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                from .company_employee_plan import project_employee_plan
                from .company_growth_review import align_historical_staffing
                from .company_interim_governance import (project_budget_governance_scope, project_dividend_charter_vote,
                                                         project_organization_authorities, project_related_vote_threshold)
                from .company_management_role_changes import project_historical_board_snapshot
                from .company_people import project_research_team_comparatives

                old=f['text'].strip()
                originals=getattr(project,'sources',[]) or []
                cutoff=intake.get('as_of_date','')
                target=str(project.target_name)
                updated=project_organization_authorities(old,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_related_vote_threshold(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_budget_governance_scope(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=align_historical_staffing(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_employee_plan(updated,4,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_dividend_charter_vote(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_research_team_comparatives(updated,target,originals,cutoff,indexed_ids=original_ids)
                if updated!=old and updated in sections[4]:
                    continue
                if len(expected_sources)==1 and expected_sources <= original_ids:
                    anchor='\n\n'+f'[{next(iter(expected_sources))}]'
                    dated_roster=project_historical_board_snapshot(updated+anchor,target,originals,cutoff,
                                                                   indexed_ids=expected_sources).removesuffix(anchor)
                    if dated_roster!=updated and compact(dated_roster) in reader_section:
                        continue
            if chapter==8:
                from .company_employee_plan import project_historical_equity_staff_boundary
                from .company_reader_format import verified_staff_grant_fee_rewrite, verified_staff_plan_recap
                from .company_historical_training import (
                    project_reported_training_approach, verified_disclosed_training_rewrite, verified_historical_training_move,
                    verified_esg_certification_locator, verified_esg_training_recaps, verified_training_and_quarterly_workforce,
                )
                from .company_people import (project_quarter_strategy_scope, verified_duplicate_leadership_recap,
                                             verified_employee_dialogue_recap,
                                             verified_employee_feedback_rewrite, verified_governance_dialogue,
                                             verified_quarter_strategy_dialogue, verified_sales_role_limited_scope,
                                             verified_succession_disclosure, verified_workforce_table_rewrite)
                from .company_quarterly_people import (
                    verified_historical_headcount, verified_quarterly_fee_rewrite, verified_workforce_limit_rewrite,
                    verified_workforce_summary_relocation,
                )
                from .company_share_payments import verified_legacy_share_payment_scope
                if esg_training_receipts is None:
                    esg_training_receipts=verified_esg_training_recaps(sections[8],editorial.get('findings',[]),
                        str(project.target_name),getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date',''))
                if f['finding_id'] in esg_training_receipts:
                    continue
                prior=f['text'].strip()
                relief_prior=prior+refs(f)
                relief=project_employee_relief_scope(relief_prior,str(project.target_name),
                    getattr(project,'sources',[]) or [],intake.get('as_of_date',''))
                if relief!=relief_prior and relief in sections[8] and set(cited_evidence_ids(relief)) <= original_ids:
                    continue
                if verified_staff_plan_recap(sections[8], source_index, f, str(project.target_name),
                        getattr(project,'sources',[]) or [], original_ids, intake.get('as_of_date',''),
                        governance=sections.get(4,''), archived=(block for block in relocated.get(8,())
                            if block in appendix_texts.get(8,()))):
                    continue
                if verified_staff_grant_fee_rewrite(sections[8], source_index, f, str(project.target_name),
                        getattr(project,'sources',[]) or [], original_ids, intake.get('as_of_date',''), governance=sections.get(4,'')):
                    continue
                if verified_workforce_summary_relocation(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_duplicate_leadership_recap(
                        sections[8],f,str(project.target_name),getattr(project,'sources',[]) or [],original_ids):
                    continue
                if verified_succession_disclosure(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                training_refs=set(f.get('evidence_ids') or []) & original_ids
                equity=project_historical_equity_staff_boundary(
                    prior,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=training_refs)
                if equity!=prior and equity in sections[8]:
                    continue
                training=project_reported_training_approach(
                    prior,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=training_refs)
                if training!=prior and training in sections[8]:
                    continue
                scoped=project_quarter_strategy_scope(prior,str(project.target_name),getattr(project,'sources',[]) or [],
                    intake.get('as_of_date',''),indexed_ids=original_ids)
                if scoped!=prior and scoped in sections[8]:
                    continue
                if verified_quarter_strategy_dialogue(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_employee_dialogue_recap(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_governance_dialogue(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_quarterly_fee_rewrite(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_historical_headcount(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_workforce_limit_rewrite(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_employee_feedback_rewrite(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_sales_role_limited_scope(sections[8],sections.get(7,''),f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_legacy_share_payment_scope(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids):
                    continue
                if verified_workforce_table_rewrite(sections[8],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_training_and_quarterly_workforce(
                        sections[8],f,str(project.target_name),getattr(project,'sources',[]) or [],original_ids,
                        intake.get('as_of_date','')):
                    continue
                if verified_esg_certification_locator(
                        sections[8],f,str(project.target_name),getattr(project,'sources',[]) or [],original_ids,
                        intake.get('as_of_date','')):
                    continue
                if verified_disclosed_training_rewrite(
                        sections[8],f,delivered_training_blocks,str(project.target_name),getattr(project,'sources',[]) or [],
                        original_ids,intake.get('as_of_date','')):
                    continue
                if verified_historical_training_move(
                        sections[8],f,archive,str(project.target_name),getattr(project,'sources',[]) or [],
                        original_ids,intake.get('as_of_date','')):
                    continue
            if chapter==7:
                from .company_management_role_changes import project_media_tenure_conflict
                media_old=f['text'].strip()+refs(f)
                media_ready=project_media_tenure_conflict(
                    media_old,str(project.target_name),getattr(project,'sources',[]) or [],indexed_ids=original_ids)
                if media_ready!=media_old and media_ready in sections[7]:
                    continue
                from .company_governance_resolution import verified_historical_director_proposal
                from .company_interim_governance import (project_adopted_director_rules, project_control_risk_sources,
                                                         project_board_decision_scope, project_chapter7_management_summary,
                                                         project_employee_governance_scope,
                                                         project_management_esg_scope,
                                                         verified_appointment_recap_relocation,
                                                         verified_associated_governance_relocation)
                from .company_management_role_changes import (
                    project_board_election_timeline, project_executive_bio_table, replay_dated_prospectus_header,
                    verified_annual_roster_and_awards,
                    verified_executive_bio_relocation, verified_interim_board_scope, verified_roster_change)
                from .company_pledge_disclosure import project_governance_pledge_notice
                if verified_historical_director_proposal(sections[7],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                if verified_roster_change(sections[7],f,str(project.target_name),
                        getattr(project,'sources',[]) or [],original_ids,intake.get('as_of_date','')):
                    continue
                old=f['text'].strip()
                target=str(project.target_name)
                originals=getattr(project,'sources',[]) or []
                cutoff=intake.get('as_of_date','')
                prior_roster=old+refs(f)
                election=project_board_election_timeline(prior_roster,target,originals,cutoff,indexed_ids=original_ids)
                if election!=prior_roster and election in sections[7]:
                    continue
                if corrected_board!=audited:
                    dated_board=corrected_board.strip()+refs(f)
                    election=project_board_election_timeline(dated_board,target,originals,cutoff,indexed_ids=original_ids)
                    if election!=dated_board and election in sections[7]:
                        continue
                dated_roster=replay_dated_prospectus_header(old,target,originals,cutoff,expected_sources & original_ids)
                if (dated_roster!=old and compact(dated_roster) in reader_section
                        and '独立董事当选人为' in sections[7] and '股东会决议 PDF 第' in sections[7]):
                    continue
                if (verified_annual_roster_and_awards(sections[7],f,target,originals,original_ids,cutoff)
                        or verified_interim_board_scope(sections[7],f,target,originals,original_ids,cutoff)
                        or verified_executive_bio_relocation(sections[7],f,target,originals,cutoff,indexed_ids=original_ids)):
                    continue
                chapter_findings = [row for row in editorial.get('findings',[]) if row.get('chapter')==7]
                if (verified_associated_governance_relocation(sections[7],f,target,originals,original_ids,cutoff)
                        or verified_appointment_recap_relocation(sections[7],f,chapter_findings,target,originals,
                                                                original_ids,cutoff)):
                    continue
                updated=project_adopted_director_rules(old,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_governance_pledge_notice(updated,target,originals,cutoff,index=original_ids)
                updated=project_management_esg_scope(updated,target,originals,cutoff,indexed_ids=original_ids,
                                                     people_section=sections.get(8,''))
                updated=project_control_risk_sources(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_employee_governance_scope(updated,target,originals,cutoff,indexed_ids=original_ids,
                                                           people_section=sections.get(8,''))
                updated=project_chapter7_management_summary(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_board_decision_scope(updated,target,originals,cutoff,indexed_ids=original_ids)
                updated=project_executive_bio_table(updated,target,originals,cutoff,indexed_ids=original_ids)
                if updated!=old and updated in sections[7]:
                    continue
            if chapter==7 and verified_governance_warning_relocation(
                    sections.get(7,''),case_reference,str(project.target_name),getattr(project,'sources',[]) or [],
                    original_ids,f,archive,as_of=intake.get('as_of_date','')):
                continue
            # Exact source quotations may move to the verified attachment
            # while all authored paragraphs remain in their original order.
            parts=[block.strip() for block in re.split(r'\n\s*\n',audited) if block.strip()]
            cursor=0
            reproduced=False
            replacements=replayed_reader_lines.get(chapter,{})
            finding_citations=''.join(f'[{eid}]' for eid in dict.fromkeys(f.get('evidence_ids',())))
            for block in parts:
                if chapter==9:
                    from .company_case_table import scope_regulatory_lookback
                    from .company_judicial import project_oral_warning_notice
                    cited='\n\n'+finding_citations
                    revised=project_oral_warning_notice(block+cited,str(project.target_name),
                        getattr(project,'sources',[]) or [],intake.get('as_of_date',''),indexed_ids=original_ids)
                    revised,_=scope_regulatory_lookback(revised.removesuffix(cited),case_context=sections[9])
                    if revised!=block and compact(revised) in reader_section:
                        block=revised
                        reproduced=True
                if (chapter in {2,4,7} and '关联交易控制委员会' in block
                        and reader_section.find(compact(block),cursor)==-1):
                    if chapter not in supervisory_transitions:
                        supervisory_transitions[chapter]=supervisory_transition(
                            getattr(project,'sources',[]) or [],str(project.target_name),original_ids,
                            as_of=intake.get('as_of_date',''),related_section=sections.get(chapter,''))
                    revised=replayed_supervisory_block(
                        block,chapter,sections.get(chapter,''),supervisory_transitions[chapter])
                    if revised!=block and compact(revised) in reader_section:
                        block=revised
                        reproduced=True
                normalized=compact(block)
                if replacements:
                    revised=replacements.get(block)
                    if revised is None:
                        revised='\n'.join(replacements.get(line,replacements.get(line+finding_citations,line))
                                          for line in block.splitlines())
                    reproduced|=revised!=block
                    normalized=compact(revised)
                found=reader_section.find(normalized,cursor)
                if found!=-1:
                    cursor=found+len(normalized)
                elif exact_archived_quote(normalized):
                    reproduced=True
                elif chapter==2 and normalized in merged_registration_tables:
                    reproduced=True
                else:
                    break
            else:
                if reproduced:
                    continue
            errors.append('核对通过的段落在最终正文中丢失或被改写：' + f['finding_id'])
            parts=[compact(block) for block in parts]
            unchanged=sum(part in reader_section for part in parts)
            prior_versions=sum(part not in reader_section and any(part in block for block in archive) for part in parts)
            unconfirmed_editorial_findings.append({
                'finding_id':f['finding_id'],'chapter':chapter,
                'unchanged_blocks':unchanged,'archived_prior_blocks':prior_versions,
                'unlocated_blocks':len(parts)-unchanged-prior_versions,
            })
    for chapter in requirements['required_chapters']:
        if chapter==11 and risk_synthesis_verified:
            continue
        direct = [r for r in records if r['decision'].get('chapter') == chapter
                  and r.get('context', {}).get('scope') not in {'industry_context', 'unrelated', 'related_background'}
                  and r.get('evidence_ids')]
        explicit_required={int(n) for n in intake.get('required_chapters',[]) if str(n).isdigit()}
        if not direct and (chapter in {2,6} or chapter in explicit_required or chapter not in disclosed_gaps):
            errors.append(f'第{chapter}章缺少回答核心问题的目标主体证据')
            if material_review_complete:tasks.append({'chapter': chapter, 'priority': 'high',
                'question': ('确认目标法人及登记/发行人身份' if chapter == 2 else
                    '确认目标公司具体产品、服务及实际经营状态' if chapter == 6 else
                    '补齐'+chapter_contract(chapter)['title']+'的目标主体原件'),
                'action': '定向获取对应主体原件并重跑材料接纳、成稿及验收，不能以章节占位通过。',
                'source_types': ['登记机关或交易所发行人原件'] if chapter == 2 else
                    ['公司产品原页', '年度/期间经营披露', '可追溯业务记录'] if chapter == 6 else [CHAPTER_MATERIALS[chapter]]})
    assessment = getattr(project, 'company_assessment_package', {}) or {}
    dimensions = assessment.get('dimensions', [])
    assessment_section = sections.get(12, '')
    if assessment.get('aggregate') or '### 分项评价与原件依据' in assessment_section:
        from .company_assessment import assessment_score_presentation_errors
        errors.extend('第12章'+error for error in assessment_score_presentation_errors(assessment_section,assessment))
    unscored = [d.get('id') for d in dimensions if d.get('score') is None]
    if requirements['scoring_required'] and (not dimensions or unscored):
        errors.append('委托要求完整评分，但评分原始指标不足')
        if material_review_complete:tasks.append({'chapter': 12, 'priority': 'high', 'question': '补齐评分锚点对应的原始指标',
                      'dimensions': unscored, 'action': '按固定权重和原锚点定向补原件；不得用材料数量或默认分填补。'})
    source_mapping = usage.get('source_map') or {}
    source_map = source_mapping.get('diagnostic', {})
    if source_map.get('unmapped_accepted_passages') or source_map.get('literal_offset_failures'):
        errors.append('原文定位或已接纳片段的使用映射未通过')
    from .company_information_usage import changed_native_mapping_sources
    stale_native_sources = changed_native_mapping_sources(getattr(project,'sources',[]) or [],source_mapping)
    if stale_native_sources:
        errors.append('原文用途映射对应的已审正文有变动，需重新核对原件定位')
    if review.get('status') != 'passed' or review.get('report_sha256') != report_hash(report):
        errors.append('最终正文缺少对应相同字节内容的全文审稿通过记录')
    if review.get('issues'):
        errors.append('最终全文仍有未解决的审稿问题')
    for conflict in editorial.get('conflicts', []):
        section = sections.get(conflict['chapter'], '')
        if conflict['boundary'] not in section or any(str(v['value']) not in section for v in conflict['values']):
            errors.append('同口径差异未在实际交付章节保留：' + conflict['conflict_id'])
    errors = list(dict.fromkeys(errors))
    qualitative=getattr(project,'company_qualitative_assessment_package',{}) or {}
    if qualitative.get('errors') and not _replaced_legacy_competition_review(project, sections, qualitative, review, report):
        errors.append('第12章定性综合评价尚未全部通过独立核对')
    reading = getattr(project, 'company_closing_read_package', {}) or {}
    if any(row.get('kind') == 'followup_review' for row in reading.get('errors', [])):
        errors.append('第14章后续关注点尚未完成原文复核')
    relationships=getattr(project,'company_relationship_package',{}) or {}
    for asset in relationships.get('assets',[]):
        if '('+asset['object_key']+')' not in sections.get(2,''):
            errors.append('第二章已生成的关系图未保留在最终正文中')
    return {'version': VERSION, 'target_name': str(project.target_name), 'report_sha256': report_hash(report),
            **({'chapter_annex_sha256':hashlib.sha256(appendix.encode('utf-8')).hexdigest()} if relocated else {}),
            'reading_format':reading_format,
            'editorial_input_sha256': editorial.get('input_sha256'), 'status': 'passed' if not errors else 'needs_repair',
            'errors': errors, 'repair_tasks': tasks, 'requirements': requirements,
            'disclosed_material_gap_chapters':disclosed_gaps,
            'question_review_incomplete_chapters':incomplete_reviews,
            'research_completeness':'review_incomplete' if incomplete_reviews else
                'material_gaps_disclosed' if disclosed_gaps else 'answered_required_questions',
            'unscored_dimensions': unscored, 'scope': requirements['scope'],
            'unresolved_information_citations': unresolved_citations,
            'unresolved_original_citations': missing_originals,
            'interim_cash_flow_checks': cash_flow_checks,
            'share_payment_checks': share_payment_checks,
            'unconfirmed_editorial_findings': unconfirmed_editorial_findings,
            'stale_native_source_mapping_ids': stale_native_sources,
            'risk_synthesis_verified':risk_synthesis_verified,
            'export_status': 'not_checked', 'delivery_ready': False}


def validate_docx(docx_payload, report, outline):
    """Verify the actual bytes to be saved, including all prose and citations."""
    errors = []; text = ''; hyperlinks = 0
    try:
        from docx_exporter import (_COMPANY_SOURCE_NOTE, _clean_inline_markdown, _company_citation_aliases,
                                   _company_citation_ids, _company_source_note_at)
        from .company_reader_format import strip_legacy_diagrams
        sections = split_sections(strip_legacy_diagrams(report))
        source_index=sections.get(13,'')
        originals={key.upper() for key in re.findall(r'(?m)^\|\s*(E-[A-Z0-9-]{6,})\s*\|',source_index,re.I)}
        aliases=_company_citation_aliases(source_index.splitlines(),originals)
        def anchor(eid):
            return 'evidence_'+re.sub(r'[^A-Za-z0-9_]','_',eid)

        with zipfile.ZipFile(io.BytesIO(docx_payload)) as archive:
            if archive.testzip() is not None: errors.append('docx_corrupt_zip')
            root = ET.fromstring(archive.read('word/document.xml'))
            def valid_short_link(link):
                eid=link.get(W+'tooltip','')
                sources=aliases.get(eid,())
                targets={anchor(eid)}
                if len(sources)==1:
                    targets.add(anchor(sources[0]))
                return _company_citation_ids(eid)==[eid] and link.get(W+'anchor') in targets

            expected_notes = []
            for number, section in sections.items():
                if number not in range(1, 13):
                    continue
                lines = section.splitlines()
                index = 0
                in_code = False
                while index < len(lines):
                    line = lines[index].strip()
                    if line.startswith('```'):
                        in_code = not in_code
                    if not in_code and _COMPANY_SOURCE_NOTE.fullmatch(line):
                        note, index = _company_source_note_at(lines, index)
                        ids = _company_citation_ids(note)
                        if all(eid in originals or eid in aliases for eid in ids):
                            expected_notes.append(tuple(ids))
                    else:
                        index += 1
            actual_notes = []
            for paragraph in root.findall('./'+W+'body/'+W+'p'):
                style = paragraph.find('./'+W+'pPr/'+W+'pStyle')
                if style is None or style.get(W+'val') != 'CompanySource':
                    continue
                links = [link for link in paragraph.findall(W+'hyperlink') if link.get(W+'tooltip')]
                if links and all(valid_short_link(link) for link in links):
                    actual_notes.append(tuple(link.get(W+'tooltip') for link in links))
            if actual_notes != expected_notes:
                errors.append('docx_source_note_changed')

            def citation_text(node):
                if node.tag==W+'t':
                    return node.text or ''
                if node.tag==W+'br':
                    return '\n'
                if node.tag==W+'hyperlink' and node.get(W+'tooltip') and valid_short_link(node):
                    return node.get(W+'tooltip')
                return ''.join(citation_text(child) for child in node)

            paragraphs = [citation_text(p) for p in root.iter(W + 'p')]
            text = '\n'.join(paragraphs)
            hyperlinks = len(list(root.iter(W + 'hyperlink')))
            # The same citation projection must apply on both sides. A native
            # hyperlink can sit before a page locator or a substantive clause;
            # leaving its [E-ID] in XML text breaks an otherwise exact match.
            # Only explicit citation markers disappear, never trailing prose,
            # quantities, conditions, page locators or ordinary identifiers.
            citation_pattern = r'\[E-[A-Z0-9-]{6,}\]'
            def stable_aliases(value):
                return re.sub(r'\bI-[0-9A-F]{16}\b',lambda m:m[0].upper(),value,flags=re.I)

            normalized = compact(stable_aliases(re.sub(citation_pattern, '', text, flags=re.I)))
            heading_numbers=[]
            for p in root.iter(W+'p'):
                style=p.find('./'+W+'pPr/'+W+'pStyle')
                if style is None or style.get(W+'val')!='Heading1':continue
                heading=''.join(t.text or '' for t in p.iter(W+'t'))
                m=re.match(r'\s*(\d+)[.、．]',heading)
                if m:heading_numbers.append(int(m[1]))
            if heading_numbers!=list(range(1,len(outline)+1)):errors.append('docx_chapter_order_or_count')
            def visible(value):
                # Only explicit citation markers are formatting. A native
                # hyphenated name (e.g. Remote-Northstar) is company content.
                value=re.sub(citation_pattern, '', value,flags=re.I)
                return compact(stable_aliases(_clean_inline_markdown(value)))
            def table_content(value):
                ids=_company_citation_ids(value)
                return tuple(ids) if ids else visible(value)

            def actual_table_content(cell):
                value=''.join(t.text or '' for t in cell.iter(W+'t'))
                links=[link for link in cell.iter(W+'hyperlink') if link.get(W+'tooltip')]
                if links:
                    ids=[link.get(W+'tooltip') for link in links]
                    labels=''.join(''.join(t.text or '' for t in link.iter(W+'t')) for link in links)
                    if labels==value and all(valid_short_link(link) for link in links):
                        return tuple(ids)
                return table_content(citation_text(cell))

            actual_rows=[[actual_table_content(tc) for tc in tr.findall(W+'tc')]
                         for tr in root.iter(W+'tr')]
            for number, (title, _) in enumerate(outline, 1):
                if compact(title) not in normalized: errors.append('docx_missing_chapter:' + str(number))
            expected_images=Counter((match[1].strip() or '图片证据') for section in sections.values()
                for match in re.finditer(r'(?m)^!\[([^\]]*)\]\(([^)\n]+)\)[ \t]*$',section)
                if not re.match(r'https?://',match[2].strip(),re.I))
            if expected_images:
                relationships=ET.fromstring(archive.read('word/_rels/document.xml.rels'))
                image_parts={r.get('Id'):r.get('Target','') for r in relationships
                             if r.get('Type','').endswith('/image')}
                embedded=Counter()
                drawing_ns='{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}'
                drawingml='{http://schemas.openxmlformats.org/drawingml/2006/main}'
                relation='{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
                names=set(archive.namelist())
                for drawing in root.iter(W+'drawing'):
                    caption=drawing.find('.//'+drawing_ns+'docPr')
                    picture=drawing.find('.//'+drawingml+'blip')
                    if caption is None or picture is None:continue
                    part='word/'+image_parts.get(picture.get(relation+'embed'),'')
                    if part in names and archive.getinfo(part).file_size:
                        embedded[caption.get('descr','')]+=1
                if expected_images-embedded:errors.append('docx_missing_embedded_figures')
            for number, section in sections.items():
                if number==13: continue
                # XML structure changes line/table layout, never prose content.
                for line in section.splitlines():
                    if not line.strip() or line.lstrip().startswith(('#', '!', '>')): continue
                    if COMPANY_REPORT_MARKER.fullmatch(line): continue
                    if number in range(1, 13) and _COMPANY_SOURCE_NOTE.fullmatch(line) and all(
                            eid in originals or eid in aliases for eid in _company_citation_ids(line)):
                        continue
                    if line.lstrip().startswith('|'):
                        cells=[c.strip() for c in line.strip().strip('|').split('|')]
                        if all(re.fullmatch(r'[-: ]*',c) for c in cells):continue
                        expected_row=[table_content(c) for c in cells]
                        if not any(len(actual)>=len(expected_row) and all(not e or e==actual[i] for i,e in enumerate(expected_row))
                                   for actual in actual_rows):
                            errors.append('docx_table_row_changed:'+str(number))
                    else:
                        # DOCX represents Markdown list markers as numbering properties.
                        cells=[re.sub(r'^\s*[-*]\s+', '', line)]
                    for cell in cells:
                        if line.lstrip().startswith('|') and _company_citation_ids(cell):
                            continue
                        plain = visible(cell).lstrip('- ')
                        if len(plain) >= (4 if len(cells)>1 else 12) and plain not in normalized:
                            errors.append(('docx_missing_table_cell:' if len(cells)>1 else 'docx_missing_prose:') + str(number))
                            break
            cited={eid.upper() for n,section in sections.items() if 1<=n<=12 for eid in re.findall(r'\[(E-[A-Z0-9-]{6,})\]',section,re.I)}
            cited_aliases={key.upper() for n,section in sections.items() if n!=13
                           for key in re.findall(r'\bI-[A-F0-9]{16}\b',section,re.I)} & aliases.keys()
            cited.update(key for key in cited_aliases if len(aliases[key])!=1)
            cited.update(src for key in cited_aliases for src in aliases[key])
            expected={anchor(eid) for eid in cited}
            actual={h.get(W+'anchor') for h in root.iter(W+'hyperlink') if h.get(W+'anchor')}
            bookmarks={b.get(W+'name') for b in root.iter(W+'bookmarkStart')}
            if expected-actual or actual-bookmarks:
                errors.append('docx_missing_native_citation_links')
    except Exception as exc:
        errors.append('docx_integrity:' + type(exc).__name__)
    return {'docx_integrity_status': 'passed' if not errors else 'failed', 'docx_integrity_errors': list(dict.fromkeys(errors)),
            'docx_sha256': hashlib.sha256(docx_payload).hexdigest(), 'docx_native_hyperlinks': hyperlinks}


def audit_pdf_layout(pdf_payload, docx_payload):
    """Check actual rendered text, page bounds and extraction glyph failures."""
    errors = []; pages = 0; rendered_chars=[]
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(pdf_payload)) as pdf:
            pages = len(pdf.pages)
            if not pages: errors.append('rendered_pdf_has_no_pages')
            for number, page in enumerate(pdf.pages, 1):
                chars = page.chars
                if not chars and not page.images: errors.append('blank_rendered_page:' + str(number))
                if any(c['x0'] < -1 or c['top'] < -1 or c['x1'] > page.width + 1 or c['bottom'] > page.height + 1 for c in chars):
                    errors.append('rendered_text_outside_page:' + str(number))
                baselines={}
                for char in chars:
                    if str(char.get('text','')).strip():baselines.setdefault(round(char['top']),[]).append(char)
                for line in baselines.values():
                    line.sort(key=lambda c:c['x0'])
                    for a,b in zip(line,line[1:]):
                        width=min(a['x1']-a['x0'],b['x1']-b['x0'])
                        if width>1 and min(a['x1'],b['x1'])-max(a['x0'],b['x0'])>.65*width and a['text']!=b['text']:
                            errors.append('rendered_text_overlap:' + str(number));break
                text = page.extract_text() or ''
                if '\ufffd' in text: errors.append('rendered_replacement_glyph:' + str(number))
                rendered_chars.extend(c.get('text','') for c in chars)
        with zipfile.ZipFile(io.BytesIO(docx_payload)) as archive:
            root = ET.fromstring(archive.read('word/document.xml'))
            # PDF line order interleaves table columns and page continuations.
            # Compare rendered Unicode inventories, alongside XML row equality
            # and geometry, rather than falsely requiring contiguous cell text.
            expected=[];field_depth=0
            dynamic_simple_text={id(t) for f in root.iter(W+'fldSimple')
                if re.match(r'\s*(?:PAGE|PAGEREF|NUMPAGES|TOC)\b',f.get(W+'instr',''),re.I)
                for t in f.iter(W+'t')}
            for element in root.iter():
                if element.tag==W+'fldChar':
                    kind=element.get(W+'fldCharType')
                    if kind=='begin':field_depth+=1
                    elif kind=='end':field_depth=max(0,field_depth-1)
                elif element.tag==W+'t' and not field_depth and id(element) not in dynamic_simple_text:
                    expected.append(element.text or '')
            def inventory(parts):
                return Counter(c for c in unicodedata.normalize('NFKC',''.join(parts))
                               if not c.isspace() and unicodedata.category(c)!='Cf')
            if inventory(expected)-inventory(rendered_chars):
                errors.append('docx_text_missing_from_rendered_pdf')
    except Exception as exc:
        errors.append('pdf_layout_check:' + type(exc).__name__)
    return {'docx_layout_status': 'passed' if not errors else 'failed',
            'docx_layout_errors': list(dict.fromkeys(errors)), 'docx_render_page_count': pages,
            'docx_render_text_check':'unicode_inventory_excluding_dynamic_fields'}


def finalize_export(metadata, contract, render_metadata):
    """Export success cannot erase a content failure (or the reverse)."""
    errors = list(contract.get('errors', []))
    if metadata.get('quality_warning'): errors.append(str(metadata['quality_warning']))
    if contract.get('status') != 'passed': errors.append('content_contract_not_passed')
    if contract.get('version') != VERSION:errors.append('content_contract_version_changed')
    if metadata.get('docx_integrity_status') != 'passed': errors.append('docx_integrity_not_passed')
    if render_metadata.get('docx_render_status') != 'passed': errors.append('docx_render_not_passed')
    if metadata.get('docx_layout_status') != 'passed': errors.append('docx_layout_not_passed')
    if contract.get('reading_format')=='analysis_with_annex':
        if metadata.get('evidence_annex_status')!='passed':errors.append('complete_evidence_annex_not_exported')
        if metadata.get('delivery_bundle_status')!='passed':errors.append('complete_delivery_bundle_not_exported')
    if contract.get('chapter_annex_sha256') and (
            metadata.get('delivery_bundle_status')!='passed' or
            metadata.get('chapter_annex_sha256')!=contract['chapter_annex_sha256']):
        errors.append('chapter_evidence_annex_not_exported')
    if metadata.get('requires_human_review') and not errors:
        errors.append('report_requires_human_review')
    ready = not errors
    result = {**contract, 'export_status': 'passed' if ready else 'needs_repair',
              'delivery_ready': ready, 'errors': list(dict.fromkeys(errors))}
    return {'company_delivery_contract': result, 'delivery_status': 'final_candidate' if ready else 'review_draft',
            'requires_human_review': not ready,
            **({'quality_warning': '；'.join(result['errors'])} if errors else {})}
