"""Immutable per-chapter research checkpoints, never final report artifacts."""
import hashlib
import json
import re
from copy import deepcopy

VERSION = 'industry-chapter-checkpoint-v1'
PIPELINE = 'industry-report-evidence-v64.1-current-outlook'

def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def binding(project, cleaned, risk):
    return digest(encode({'project_id':getattr(project,'id',None),
        'target':str(getattr(project,'target_name','')), 'scope':getattr(project,'industry_scope',{}),
        'pipeline':PIPELINE, 'cleaned':digest(cleaned), 'risk':digest(risk)}))

def prefix(project, key):
    pid = getattr(project, 'id', None)
    return f'projects/{pid}/industry_chapter_checkpoints/{key[:16]}' if type(pid) is int and pid > 0 else ''

def checkpoint_folders(project, key):
    folder = prefix(project, key)
    return (folder, f'{folder.rsplit("/", 1)[0]}/{key}') if folder else ()

def stored_text(store, key):
    try:
        return store.get_text(key)
    except FileNotFoundError:
        return None
    except Exception as exc:
        if getattr(exc, 'code', '') in {'NoSuchKey', 'NoSuchObject', 'NoSuchBucket'}:
            return None
        raise

def verified_payload(store, folders, chapter, sha):
    for folder in folders:
        for filename in dict.fromkeys((sha[:16], sha)):
            try:
                text = stored_text(store, f'{folder}/{chapter}-{filename}.json')
            except OSError:
                continue  # A legacy path can exceed the local Windows path limit.
            if text is not None and digest(text) == sha:
                return text
    return None

def save_chapter(project, cleaned, risk, chapter, section, package):
    store = getattr(project, 'industry_checkpoint_store', None)
    folders = checkpoint_folders(project, binding(project, cleaned, risk))
    if store is None or not folders:
        return
    folder = folders[0]
    plan = deepcopy(getattr(project, 'industry_statement_plans', {}).get(chapter, {}))
    if not plan:
        return
    # Private checkpoint only. It does not advance report/delivery status.
    row = {'version':VERSION, 'chapter':chapter, 'section':section, 'plan':plan,
           'package_sha256':digest(package), 'run_id':getattr(project,'industry_run_id',None)}
    text = encode(row)
    sha = digest(text)
    store.put_text(f'{folder}/{chapter}-{sha[:16]}.json', text, 'application/json; charset=utf-8')
    # Keep a valid previous pointer before replacing the head. Custom stores
    # and interrupted head writes can recover without accepting partial data.
    for old_folder in folders:
        try:
            previous_text = stored_text(store, f'{old_folder}/{chapter}.json')
            previous = json.loads(previous_text or '{}')
            old_sha = previous.get('sha256', '') if isinstance(previous, dict) else ''
            if (isinstance(old_sha, str) and re.fullmatch('[0-9a-f]{64}', old_sha)
                    and previous.get('version') == VERSION
                    and verified_payload(store, folders, chapter, old_sha) is not None):
                break
        except (ValueError, TypeError, KeyError):
            continue
        except OSError:
            if old_folder == folder:
                raise
    else:
        previous_text = None
    if previous_text is not None:
        store.put_text(f'{folder}/{chapter}.previous.json', previous_text,
                       'application/json; charset=utf-8')
    store.put_text(f'{folder}/{chapter}.json', encode({'version':VERSION,'sha256':sha}),
                   'application/json; charset=utf-8')

def restore_chapters(project, cleaned, risk, packages):
    store = getattr(project, 'industry_checkpoint_store', None)
    key = binding(project, cleaned, risk)
    folders = checkpoint_folders(project, key)
    if store is None or not folders:
        return {}
    sections = {}
    reused = []
    for chapter in (2,3,4,5,6,7,10,11,13):
        package = packages.get(chapter)
        if not isinstance(package,str):
            continue
        for pointer_key in (f'{folder}/{chapter}{suffix}.json' for folder in folders for suffix in ('', '.previous')):
            try:
                pointer = json.loads(store.get_text(pointer_key))
                sha = pointer.get('sha256','')
                if not isinstance(sha, str) or pointer.get('version') != VERSION or not re.fullmatch('[0-9a-f]{64}', sha):
                    continue
                text = verified_payload(store, folders, chapter, sha)
                if text is None:
                    continue
                row = json.loads(text)
                if (row.get('version') != VERSION or row.get('chapter') != chapter
                        or row.get('package_sha256') != digest(package)
                        or not isinstance(row.get('section'),str) or not isinstance(row.get('plan'),dict)):
                    continue
                plan = row['plan']
                # Every resumed claim still goes through the normal support review.
                project.industry_statement_plans[chapter] = plan
                sections[chapter] = row['section']
                reused.append({'chapter':chapter,'source_run_id':row.get('run_id'),'input_binding':key,'review_status':'requires_current_support_review'})
                break
            except (OSError, ValueError, TypeError, KeyError):
                continue
            except Exception:
                # Object-store outages must never turn an unverified pointer into output.
                continue
    project.industry_checkpoint_reuse = reused
    return sections
