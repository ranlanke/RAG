"""Recover the holdings actually drawn on an issuer's original PDF chart."""
import hashlib
from decimal import Decimal
from io import BytesIO
import json
import re
from urllib.parse import urlsplit


VERSION='company-control-image-v3'
HEADING=re.compile(r'公司与实际控制人之间的产权及控制关系(?:的)?方框图')


def ownership_edges(image, issuer, recognize):
    """Recognize a three-tier chart with observable cards and arrowheads."""
    import cv2
    import numpy as np
    from PIL import Image

    rgb=np.array(image.convert('RGB'))
    h,w=rgb.shape[:2]
    if not 320<=w<=2200 or not 110<=h<=1200:
        return []
    saturation=cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)[:,:,1]
    _,_,regions,_=cv2.connectedComponentsWithStats((saturation>95).astype('uint8'))
    cards=sorted([tuple(map(int,r[:4])) for r in regions[1:]
                  if .10*w<=r[2]<=.52*w and .06*h<=r[3]<=.27*h
                  and r[4]>.60*r[2]*r[3]],key=lambda r:r[1])
    if not 4<=len(cards)<=6:
        return []
    top,*middle,bottom=cards
    middle.sort(key=lambda r:r[0])
    if (max(r[1] for r in middle)-min(r[1] for r in middle)>.06*h
            or any(left[0]+left[2]>=right[0] for left,right in zip(middle,middle[1:]))):
        return []
    scale=min(3,2800/w)
    enlarged=image.resize((round(w*scale),round(h*scale)),Image.Resampling.LANCZOS).convert('RGB')
    glyphs=[(''.join(str(value).split()),np.mean(box,axis=0)/scale,float(score))
            for box,value,score in recognize(np.array(enlarged))]
    card_label={}
    for card in cards:
        x,y,ww,hh=card
        named=[(s,yy) for s,(xx,yy),score in glyphs if x<xx<x+ww and y<yy<y+hh
               and score>=.92 and re.fullmatch(r'[\u3400-\u9fffA-Za-z（）()·&]+',s)]
        if not named:return []
        card_label[card]=''.join(s for s,_ in sorted(named,key=lambda item:item[1]))
    if card_label[bottom]!=''.join(issuer.split()) or len(set(card_label.values()))!=len(cards):
        return []
    # Arrowheads widen the thin connector close to a destination card.
    ink=(rgb.mean(2)<195)&((rgb.max(2)-rgb.min(2))<36)
    def down_tip(card):
        x,y,ww,_=card
        patch=ink[max(0,y-16):y-2,x+ww//4:x+3*ww//4]
        return any(np.convolve(line.astype(int),np.ones(4,dtype=int),'valid').max()>=4 for line in patch)
    if not all(down_tip(card) for card in [*middle,bottom]):
        return []
    def horizontal_tip(card, side):
        x,y,ww,hh=card
        boundary=x if side=='left' else x+ww
        a,b=(max(0,boundary-10),boundary-1) if side=='left' else (boundary+1,min(w,boundary+10))
        patch=ink[y+hh//2-10:y+hh//2+8,a:b]
        return any(np.convolve(col.astype(int),np.ones(4,dtype=int),'valid').max()>=4 for col in patch.T)
    cross={}
    for left,right in zip(middle,middle[1:]):
        found_left,found_right=horizontal_tip(left,'right'),horizontal_tip(right,'left')
        if found_left and found_right:return []
        if found_left!=found_right:
            cross[left,right]=(right,left) if found_left else (left,right)
    result={}
    def center(card):return card[0]+card[2]/2
    for value,(x,y),score in glyphs:
        if not re.fullmatch(r'\d{1,3}(?:\.\d+)?[%％]',value):
            continue
        if score<.94 or float(value[:-1])>100:return []
        if top[1]+top[3]<y<min(r[1] for r in middle):
            closest=min(middle,key=lambda c:abs(x-center(c)))
            pair=(top,closest) if abs(x-center(closest))<.09*w else None
        elif max(r[1]+r[3] for r in middle)<y<bottom[1]:
            closest=min(middle,key=lambda c:abs(x-center(c)))
            pair=(closest,bottom) if abs(x-center(closest))<.09*w else None
        else:
            pair=None
            for left,right in zip(middle,middle[1:]):
                if not left[0]+left[2]<x<right[0] or not left[1]-6<y<left[1]+left[3]:
                    continue
                pair=cross.get((left,right))
        if pair is None or pair in result:return []
        result[pair]=value.replace('％','%')
    expected={(top,card) for card in middle}|{(card,bottom) for card in middle}|set(cross.values())
    if expected!=result.keys():return []
    return [{'source':card_label[a],'target':card_label[b],'relation':v,'kind':'equity'}
            for (a,b),v in result.items()]


def converging_ownership_edges(image, issuer, recognize):
    """Read a two-owner fork followed by a vertical ownership chain."""
    import cv2
    import numpy as np
    from PIL import Image

    rgb=np.array(image.convert('RGB'))
    h,w=rgb.shape[:2]
    if not 350<=w<=2200 or not 450<=h<=1600:
        return []
    hsv=cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV)
    _,_,regions,_=cv2.connectedComponentsWithStats((hsv[:,:,1]>36).astype('uint8'))
    cards=sorted([tuple(map(int,r[:4])) for r in regions[1:]
                  if .15*w<=r[2]<=.68*w and .045*h<=r[3]<=.18*h
                  and r[4]>.72*r[2]*r[3]],key=lambda r:(r[1],r[0]))
    if not 5<=len(cards)<=8:
        return []
    top=sorted(cards[:2])
    chain=cards[2:]
    center=lambda card:card[0]+card[2]//2
    x=center(chain[0])
    if (abs(top[0][1]-top[1][1])>.03*h or top[0][0]+top[0][2]>=top[1][0]
            or not center(top[0])<x<center(top[1])
            or any(abs(center(card)-x)>.025*w for card in chain)
            or any(a[1]+a[3]>=b[1] for a,b in zip(chain,chain[1:]))):
        return []
    ink=(rgb.mean(2)<195)&((rgb.max(2)-rgb.min(2))<36)
    lx,rx=map(center,top)
    fork_bottom=max(a[1]+a[3] for a in top)
    bus=ink[fork_bottom+4:chain[0][1]-18,lx:rx+1]
    if not len(bus) or bus.mean(axis=1).max()<.90:
        return []
    bus_y=fork_bottom+4+int(bus.mean(axis=1).argmax())
    for card in top:
        stem=ink[card[1]+card[3]+2:bus_y,center(card)-3:center(card)+4]
        if not len(stem) or stem.any(axis=1).mean()<.30:
            return []
    for card in chain:
        tip=ink[card[1]-23:card[1]-3,x-13:x+14]
        if not len(tip) or np.max(tip.sum(axis=1))<7:
            return []
    scale=min(2,2600/w)
    enlarged=image.resize((round(w*scale),round(h*scale)),Image.Resampling.LANCZOS).convert('RGB')
    glyphs=[(''.join(str(value).split()),np.mean(box,axis=0)/scale,float(score))
            for box,value,score in recognize(np.array(enlarged))]
    labels={}
    for card in [*top,*chain]:
        left,y,width,height=card
        names=[s for s,(xx,yy),score in glyphs if score>=.94 and left<xx<left+width and y<yy<y+height]
        if len(names)!=1:
            return []
        labels[card]=names[0]
    if labels[chain[-1]]!=''.join(issuer.split()) or len(set(labels.values()))!=len(cards):
        return []
    edges=[]
    percentages=[(s,xx,yy,score) for s,(xx,yy),score in glyphs if re.fullmatch(r'\d{1,3}(?:\.\d+)?%',s)]
    if len(percentages)!=len(chain)+1 or any(score<.95 or Decimal(s[:-1])>100 for s,_,_,score in percentages):
        return []
    for start,end in [*((card,chain[0]) for card in top),*zip(chain,chain[1:])]:
        limit=bus_y if start in top else end[1]
        values=[s for s,xx,yy,_ in percentages
                if start[1]+start[3]<yy<limit and abs(xx-center(start))<.08*w]
        if len(values)!=1:
            return []
        edges.append({'source':labels[start],'target':labels[end],'relation':values[0],'kind':'equity'})
    voting=[(m,score) for s,(xx,yy),score in glyphs
            if bus_y<yy<chain[0][1] and xx>x
            and (m:=re.fullmatch(r'(.+)实际控制(\d{1,3}(?:\.\d+)?%)的股份表决权',s))]
    if len(voting)!=1:
        return []
    vote,score=voting[0]
    if (score<.95 or vote[1] not in {labels[c] for c in top}
            or Decimal(vote[2][:-1])!=sum(Decimal(e['relation'][:-1]) for e in edges[:2])):
        return []
    edges.append({'source':vote[1],'target':labels[chain[0]],
                  'relation':f'实际控制{vote[2]}的股份表决权','kind':'relationship'})
    return edges


def _continued_control_image(page, next_page, image_type):
    text=page.get_textpage()
    try:
        ending=''.join(text.get_text_range().split())
        heading=HEADING.search(ending)
        if not heading or not re.fullmatch(r'[√□✓✔适用不]*',ending[heading.end():]):
            return None
    finally:
        text.close()
    text=next_page.get_textpage()
    try:
        search=text.search('实际控制人通过信托')
        try:following=search.get_next()
        finally:search.close()
        if not following:return None
        _,_,_,following_top=text.get_charbox(following[0])
    finally:
        text.close()
    width,height=next_page.get_size()
    pictures=[]
    for image in next_page.get_objects(filter=[image_type]):
        left,bottom,right,top=image.get_bounds()
        if bottom>following_top and top>.83*height and right-left>.18*width and top-bottom>.15*height:
            pictures.append(image)
    return pictures[0] if len(pictures)==1 else None


def extract_control_charts(payload,pages,issuer,recognize=None,*,save_original=None):
    candidates=[p['page'] for p in pages if HEADING.search(''.join(p['text'].split()))][:2]
    if not candidates:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            for number,page in enumerate(PdfReader(BytesIO(payload)).pages,1):
                if HEADING.search(''.join((page.extract_text() or '').split())):
                    candidates.append(number)
                    if len(candidates)==2:
                        break
        except PdfReadError:
            return {'version':VERSION,'status':'not_located'}
    if not candidates:
        return {'version':VERSION,'status':'not_located'}
    from company_ocr import _pdfium_lock,_recognize
    import pypdfium2 as pdfium
    read=recognize or _recognize

    def inspect_image(obj,page,*,allow_original=False):
        bitmap=obj.get_bitmap(render=False)
        try:
            image=bitmap.to_pil()
            receipt={'version':VERSION,'issuer':issuer,'physical_page':page,
                     'original_sha256':hashlib.sha256(payload).hexdigest()}
            edges=ownership_edges(image,issuer,read)
            if edges:
                return {**receipt,'status':'passed','edges':edges}
            edges=converging_ownership_edges(image,issuer,read)
            if save_original and (edges or allow_original):
                out=BytesIO()
                image.save(out,format='PNG')
                receipt['image_key']=save_original(out.getvalue())
            if edges:
                return {**receipt,'status':'passed','edges':edges}
            if 'image_key' in receipt:
                return {**receipt,'status':'original_image'}
            return None
        finally:
            bitmap.close()

    if not _pdfium_lock.acquire(timeout=10):
        return {'version':VERSION,'status':'busy'}
    try:
        pdf=pdfium.PdfDocument(payload)
        try:
            for n in candidates:
                if not 1<=n<=len(pdf):continue
                page=pdf[n-1]
                try:
                    textpage=page.get_textpage()
                    try:text=''.join(textpage.get_text_range().split())
                    finally:textpage.close()
                    if not HEADING.search(text):continue
                    for obj in list(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE]))[:3]:
                        receipt=inspect_image(obj,n)
                        if receipt:
                            return receipt
                    if n<len(pdf):
                        next_page=pdf[n]
                        try:
                            obj=_continued_control_image(page,next_page,pdfium.raw.FPDF_PAGEOBJ_IMAGE)
                            if obj is None:continue
                            receipt=inspect_image(obj,n+1,allow_original=True)
                            if receipt:
                                return receipt
                        finally:next_page.close()
                finally:
                    page.close()
        finally:
            pdf.close()
    except (ImportError,RuntimeError,ValueError,OSError):
        return {'version':VERSION,'status':'unreadable','candidate_pages':candidates}
    finally:
        _pdfium_lock.release()
    return {'version':VERSION,'status':'layout_unverified','candidate_pages':candidates}


def issuer_control_chart(project,store,evidence_id,*,fetch_original=None):
    """One admitted issuer PDF, shared by fresh runs and resumed exports."""
    from report_agents.company_diligence import exchange,issuer_heading
    from report_agents.company_evidence import document_pages
    from report_agents.company_governance import get

    target=str(getattr(project,'target_name','') or '')
    if not target:return {'version':VERSION,'status':'not_located'}
    candidates=[]
    for source in getattr(project,'sources',[]) or []:
        url=str(get(source,'url') or '')
        title=str(get(source,'title') or '')
        year=re.search(r'(20\d\d)\s*年\s*年度报告',title)
        parsed=urlsplit(url)
        meta=get(source,'source_metadata',{}) or {}
        if (not year or parsed.scheme!='https' or not parsed.path.lower().endswith('.pdf')
                or not exchange(source)
                or meta.get('entity_validation') in {'rejected','ambiguous','related_entity_context'}):
            continue
        pages=document_pages(source)
        has_indexed_chart=any(HEADING.search(''.join(p['text'].split())) for p in pages)
        has_local_original=bool(meta.get('original_object_key') or get(source,'object_key'))
        if issuer_heading(pages,target) and (has_indexed_chart or has_local_original):
            candidates.append((int(year[1]),url,title,source,pages))
    if not candidates:return {'version':VERSION,'status':'not_located'}
    year,url,title,source,pages=max(candidates,key=lambda c:(c[0],len(c[4])))
    source_id=evidence_id(url,title)
    identifier=hashlib.sha256((VERSION+'\n'+target+'\n'+url).encode()).hexdigest()[:20]
    cache=f'projects/{project.id}/visual_evidence/control_receipt_{identifier}.json'
    saved=None
    try:
        candidate=json.loads(store.get_bytes(cache))
        if (isinstance(candidate,dict) and candidate.get('version')==VERSION and candidate.get('issuer')==target
                and candidate.get('source_url')==url and candidate.get('source_id')==source_id
                and (candidate.get('status')=='passed' and candidate.get('edges') or
                     candidate.get('status')=='original_image' and candidate.get('image_key'))
                and (not candidate.get('image_key') or
                     str(candidate['image_key']).startswith(f'projects/{project.id}/visual_evidence/control_original_')
                     and store.get_bytes(candidate['image_key']).startswith(b'\x89PNG\r\n\x1a\n'))
                and re.fullmatch(r'[0-9a-f]{64}',str(candidate.get('original_sha256') or ''))):
            saved=candidate
    except (FileNotFoundError,ValueError):
        pass
    payload=None
    for location in ((get(source,'source_metadata',{}) or {}).get('original_object_key'),get(source,'object_key')):
        if not location:continue
        try:raw=store.get_bytes(location)
        except FileNotFoundError:continue
        if raw.startswith(b'%PDF-'):
            payload=raw
            break
    if saved is not None and (payload is None or hashlib.sha256(payload).hexdigest()==saved['original_sha256']):
        return saved
    if payload is None:
        if not any(HEADING.search(''.join(p['text'].split())) for p in pages):
            return {'version':VERSION,'status':'not_located'}
        payload=(fetch_original or _fetch_issuer_pdf)(url)
    if not payload or not payload.startswith(b'%PDF-'):
        return {'version':VERSION,'status':'original_unavailable','source_url':url}
    def save_original(png):
        key=f'projects/{project.id}/visual_evidence/control_original_{hashlib.sha256(png).hexdigest()[:20]}.png'
        store.put_bytes(key,png,'image/png')
        return key
    receipt=extract_control_charts(payload,pages,target,save_original=save_original)
    if receipt['status'] in {'passed','original_image'}:
        receipt.update(source_url=url,source_id=source_id)
        for edge in receipt.get('edges',[]):
            edge.update(period=f'{year}年年报披露',evidence_ids=[source_id],physical_page=receipt['physical_page'])
        store.put_bytes(cache,json.dumps(receipt,ensure_ascii=False).encode(),'application/json')
    return receipt


def _fetch_issuer_pdf(url):
    import requests

    try:
        with requests.get(url,timeout=(5,15),allow_redirects=False,stream=True) as response:
            if response.status_code!=200:return None
            import time
            until=time.monotonic()+25
            data=bytearray()
            for chunk in response.iter_content(65536):
                if time.monotonic()>until or len(data)+len(chunk)>30*1024**2:return None
                data.extend(chunk)
            return bytes(data)
    except requests.RequestException:
        return None
