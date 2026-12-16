from pathlib import Path

from research_store import ResearchObjectStore


def test_atomic_write_near_windows_path_limit(tmp_path):
    store=ResearchObjectStore()
    store.local_root=tmp_path
    stem='cache/'+'a'*64+'.json'
    extra=max(1,250-len(str(tmp_path/stem))-1)
    key='cache/'+'x'*extra+'/'+'a'*64+'.json'
    target=Path(tmp_path,key)
    assert len(str(target))<=259
    store.put_text(key,'原文回执')
    assert store.get_text(key)=='原文回执'


def test_checkpoint_cache_responses_are_readable_beyond_windows_path_limit(tmp_path):
    store = ResearchObjectStore()
    store.local_root = tmp_path
    key = 'projects/1/company_chapter_flow/cache/' + 'x'*145 + '/' + 'a'*64 + '.json'
    assert len(str(tmp_path / key)) > 260
    store.put_text(key, '已收到的付费回复')
    assert store.get_text(key) == '已收到的付费回复'
    store.put_text(key, '已收到的付费回复与用量')
    assert store.get_text(key) == '已收到的付费回复与用量'
