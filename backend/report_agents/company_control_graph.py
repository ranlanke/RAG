"""Render a small, evidence-bound ownership network without flattening its layers."""
import html
import re


FOCUS_FILL='#dceafa'
FOCUS_INK='#14283c'


def office_ownership_colors(svg):
    """Keep labels legible when an Office renderer forces SVG text to black."""
    light=re.sub(rb'(<rect\b[^>]*\bfill=")#214767(")',
                 rb'\g<1>'+FOCUS_FILL.encode()+rb'\2',svg)
    if light==svg:
        return svg
    return re.sub(rb'(<text\b[^>]*\bfill=")(?:#fff|#ffffff)(")',
                  rb'\g<1>'+FOCUS_INK.encode()+rb'\2',light)


def _wrap(value, width):
    if len(value)>width and all(ord(char)>127 for char in value):
        line_count=(len(value)+width-1)//width
        width=(len(value)+line_count-1)//line_count
    parts=re.findall(r'[0-9][0-9,.%]*|.', value)
    lines=[]; line=''
    for part in parts:
        if line and len(line)+len(part)>width:
            lines.append(line);line=''
        line+=part
    return lines+[line]


def layered_ownership_svg(target, edges):
    """Return the image and covered edges, or let the caller use its full edge list."""
    equity=[edge for edge in edges if edge['kind']=='equity' and edge.get('evidence_ids')]
    parents={}
    for edge in equity:
        parents.setdefault(edge['target'],[]).append(edge)
    holders=list(dict.fromkeys(edge['source'] for edge in parents.get(target,[])))
    upstream=list(dict.fromkeys(edge['source'] for holder in holders for edge in parents.get(holder,[])
                                if edge['source'] not in holders and edge['source']!=target))
    if not holders or not upstream or len(holders)>4 or len(upstream)>3:
        return '',[]
    # Place same-level links between their two cards. All other relationships
    # remain in the complete edge list, including parallel/conflicting facts.
    holders.sort(key=lambda name: (not any(e['source']==name and e['target'] in holders for e in equity),
                                    -next((float(m[1]) for e in parents[target] if e['source']==name
                                           if (m:=re.search(r'(\d+(?:\.\d+)?)%',e['relation']))),0)))
    rank={**dict.fromkeys(upstream,0),**dict.fromkeys(holders,1),target:2}
    visible=[e for e in equity if e['source'] in rank and e['target'] in rank
             and rank[e['source']]<=rank[e['target']]
             and (rank[e['source']]!=rank[e['target']] or
                  (rank[e['source']]==1 and abs(holders.index(e['source'])-holders.index(e['target']))==1))]
    if (len(visible)>10 or any(len(e['relation'])>24 or len(e.get('period',''))>18 for e in visible)
            or len({(e['source'],e['target']) for e in visible})!=len(visible)):
        return '',[]
    width=1200
    levels=(upstream,holders,[target])
    layout={name:((i+0.5)*width/len(group),[116,307,516][level])
            for level,group in enumerate(levels) for i,name in enumerate(group)}
    box_width=240 if len(holders)==4 else 272
    half=box_width/2
    header=('股权控制路径')
    esc=html.escape
    def text(x,y,value,size=25,color='#14283c',weight=400):
        return f'<text x="{x:g}" y="{y:g}" text-anchor="middle" fill="{color}" font-size="{size}" font-weight="{weight}">{esc(value)}</text>'
    pieces=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="665" viewBox="0 0 {width} 665">',
            '<rect width="100%" height="100%" fill="#ffffff"/>',
            '<defs><marker id="a" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto">'
            '<path d="M0 0L10 5L0 10z" fill="#687d92"/></marker></defs>',
            '<g font-family="Microsoft YaHei, sans-serif">',text(width/2,42,header,32)]
    sources=list(dict.fromkeys(eid for edge in visible for eid in edge['evidence_ids']))
    periods=set(e.get('period','') for e in visible)
    if len(periods)==1 and next(iter(periods)):
        pieces.append(text(width/2,75,next(iter(periods)),20,'#52677a'))
    for e in visible:
        source,destination=e['source'],e['target']
        x,y=layout[source];xx,yy=layout[destination]
        if y==yy:
            direction=1 if x<xx else -1
            path=f'M{x+half*direction:g} {y+39:g} H{xx-(half+8)*direction:g}'
            lx,ly=(x+xx)/2,y+23 if abs(xx-x)-box_width>=110 else y-14
        else:
            if destination==target:
                xx+=max(-108,min(108,(x-600)*.28))
            middle=(y+88+yy)/2
            path=f'M{x:g} {y+88:g} V{middle:g} H{xx:g} V{yy-9:g}'
            if rank[source]==0:
                # The shared upper connector branches into several holders.
                # Label each branch beside its destination instead of the fork.
                lx,ly=xx+55,yy-22
            else:
                lx,ly=((x+xx)/2 if abs(x-xx)>100 else x+60),middle-13
        pieces.append(f'<path d="{path}" fill="none" stroke="#687d92" stroke-width="1.7" marker-end="url(#a)"/>')
        words=_wrap(e['relation'],9 if y==yy else 18)
        if rank[source]==0:
            ly-=23*(len(words)-1)+19*bool(len(periods)>1 and e.get('period'))
        percentage = len(words)==1 and re.fullmatch(r'\d{1,3}(?:\.\d{1,4})?%',words[0])
        for j,line in enumerate(words):
            pieces.append(text(lx,ly+23*j,line,28 if percentage else 22,weight=600 if percentage else 400))
        if len(periods)>1 and e.get('period'):
            pieces.append(text(lx,ly+23*len(words),e['period'],16,'#52677a'))
    for name,(x,y) in layout.items():
        fill=FOCUS_FILL if name==target else '#eef3f7'
        stroke='#698caf' if name==target else '#9aaebe'
        pieces.append(f'<rect x="{x-half:g}" y="{y:g}" width="{box_width}" height="88" rx="8" fill="{fill}" stroke="{stroke}"/>')
        labels=_wrap(name,11)
        for j,line in enumerate(labels):pieces.append(text(x,y+48+(j-(len(labels)-1)/2)*28,line,24,FOCUS_INK))
    source_text=' · '.join(sources)
    pieces.append(text(width/2,640,source_text,19,'#52677a'))
    pieces.append('</g></svg>')
    return ''.join(pieces),visible
