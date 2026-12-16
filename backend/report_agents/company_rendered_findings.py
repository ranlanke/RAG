"""Check delivery artifacts, not the truth of a source-bound claim."""
from .company_history_timeline import ROLE, timeline_display


def finding_is_rendered(project,finding,section,rows):
    if finding.get('content_role')!=ROLE:
        return finding['text'] in section
    from research_store import research_store
    project_id = getattr(project, 'id', None)
    if project_id is None:
        return False
    try:
        intake=getattr(project,'company_research_intake',{}) or {}
        assets,references=timeline_display(project_id,finding['timeline_data'],rows,getattr(project,'target_name',''),
                                           getattr(project,'sources',[]) or [],intake.get('as_of_date') or '')
        return references.strip() in section and all(
            line in section and research_store.get_bytes(key)==svg for line,key,svg in assets)
    except (OSError,KeyError,ValueError):return False
