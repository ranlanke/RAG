"""Version knowledge assets and the navigation script; retain other entrypoint bytes."""
from pathlib import Path
import hashlib,re

root=Path(__file__).resolve().parents[1]/'frontend'
index=root/'index.html';html=index.read_text(encoding='utf-8')
for name in ['company-knowledge.js','script.js','knowledge-library-simple.css']:
    source=root/name
    source.write_text(source.read_text(encoding='utf-8'),encoding='utf-8',newline='\n')
    digest=hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    asset=source.stem+'.'+digest+source.suffix
    (root/asset).write_bytes(source.read_bytes())
    if name.endswith('.js'):
        html,count=re.subn(r'(?<=src=")'+re.escape(source.stem)+r'(?:\.[a-f0-9]{12})?\.js',asset,html)
        assert count==1
    else:
        html=re.sub(r'\n?<link rel="stylesheet" href="knowledge-library-simple(?:\.[a-f0-9]{12})?\.css">','',html)
        assert html.count('</head>')==1
        html=html.replace('</head>','<link rel="stylesheet" href="'+asset+'">\n</head>')
    print(asset)
index.write_text(html,encoding='utf-8',newline='\n')
