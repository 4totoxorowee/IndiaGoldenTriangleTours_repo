"""Download pinned vendor libraries and licensed Commons photos; preserve attribution."""
import concurrent.futures
import hashlib
import html
import io
import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parent.parent
STATIC=ROOT/'frontend/static'
UA='IndiaGoldenTriangle/1.0 (travel website; Wikimedia Commons attribution retained)'

def get(url):
    last=None
    for attempt in range(3):
        try:
            # Windows curl uses the system TLS/proxy configuration reliably.
            if __import__('os').name=='nt':
                return subprocess.run(['curl.exe','-fsSL','--max-time','30','-A',UA,url],check=True,capture_output=True).stdout
            request=urllib.request.Request(url,headers={'User-Agent':UA})
            with urllib.request.urlopen(request,timeout=25) as response:return response.read()
        except Exception as e:last=e;time.sleep(attempt+1)
    raise RuntimeError(f'Cannot download {url}: {last}')

QUERIES={'taj':'Taj Mahal front view','red-fort':'Red Fort Delhi Lahori Gate','delhi':'Lodi Gardens Delhi','qutb':'Qutb Minar Delhi','humayun':"Humayun tomb Delhi",'agra-fort':'Agra Fort','fatehpur':'Fatehpur Sikri Panch Mahal','amber':'Amber Fort Jaipur','hawa':'Hawa Mahal Jaipur facade','jaipur':'City Palace Jaipur','craft':'Bagru block printing','food':'Rajasthani thali','pushkar':'Pushkar lake','udaipur':'Udaipur Lake Pichola City Palace','chandni':'Chandni Chowk Delhi','mehtab':'Mehtab Bagh Taj Mahal','jantar':'Jantar Mantar Jaipur','nahar':'Nahargarh Fort Jaipur','brahma':'Brahma Temple Pushkar','pichola':'Lake Pichola Udaipur'}

def photo(item):
    key,query=item;target=STATIC/'images'/f'{key}.webp';record=STATIC/'images'/f'{key}.json'
    if target.exists() and record.exists():return json.loads(record.read_text(encoding='utf-8'))
    params=dict(action='query',format='json',generator='search',gsrsearch=query+' filetype:bitmap',gsrnamespace=6,gsrlimit=8,prop='imageinfo',iiprop='url|extmetadata',iiurlwidth=1600)
    result=json.loads(get('https://commons.wikimedia.org/w/api.php?'+urllib.parse.urlencode(params)))
    for page in sorted(result.get('query',{}).get('pages',{}).values(),key=lambda p:p.get('index',100)):
        info=page.get('imageinfo',[{}])[0];meta=info.get('extmetadata',{})
        value=lambda k:html.unescape(re.sub('<[^>]+>','',meta.get(k,{}).get('value','')))
        licence=value('LicenseShortName')
        if not any(s in licence.lower() for s in ('cc by','cc0','public domain')):continue
        url=info.get('thumburl',info.get('url',''))
        if not url:continue
        try:
            image=Image.open(io.BytesIO(get(url))).convert('RGB');image.thumbnail((1600,1600));image.save(target,'WEBP',quality=84)
            credit=dict(file=target.name,title=page['title'],author=value('Artist'),attribution=value('Attribution'),license=licence,license_url=value('LicenseUrl'),source=info.get('descriptionurl'),downloaded_from=url,changes='Resized and re-encoded as WebP; display may crop image.')
            record.write_text(json.dumps(credit,ensure_ascii=False,indent=2),encoding='utf-8');return credit
        except Exception:continue
    raise RuntimeError('No licensed usable image found for '+query)

def vendors():
    folder=STATIC/'vendor';folder.mkdir(exist_ok=True)
    for name,urls in {'leaflet.js':['https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js','https://unpkg.com/leaflet@1.9.4/dist/leaflet.js'],'leaflet.css':['https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css','https://unpkg.com/leaflet@1.9.4/dist/leaflet.css'],'chart.js':['https://cdn.jsdelivr.net/npm/chart.js@4.4.8/dist/chart.umd.js'],'LEAFLET-LICENSE.txt':['https://cdn.jsdelivr.net/npm/leaflet@1.9.4/LICENSE'],'CHART-LICENSE.txt':['https://cdn.jsdelivr.net/npm/chart.js@4.4.8/LICENSE.md']}.items():
        target=folder/name
        if target.exists() and target.stat().st_size>100:continue
        for i,url in enumerate(urls):
            try:target.write_bytes(get(url));break
            except Exception:
                if i==len(urls)-1:raise
    for family,name in [('Manrope:wght@200..800','manrope'),('Cormorant+Garamond:ital,wght@0,300..700;1,300..700','cormorant')]:
        fonts=STATIC/'fonts';fonts.mkdir(exist_ok=True)
        if (fonts/(name+'.woff2')).exists():continue
        css=get('https://fonts.googleapis.com/css2?family='+family+'&display=swap').decode()
        # Google serves separate unicode subsets. Keep the full CSS and each subset locally.
        urls=list(dict.fromkeys(re.findall(r'url\((https://[^)]+)\)',css)))
        for i,url in enumerate(urls):
            filename=f'{name}-{i}.woff2';(fonts/filename).write_bytes(get(url));css=css.replace(url,'/static/fonts/'+filename)
        css=css.replace("'Cormorant Garamond'","'Cormorant'")
        (fonts/(name+'.css')).write_text(css,encoding='utf-8')
        if urls:(fonts/(name+'.woff2')).write_bytes((fonts/f'{name}-0.woff2').read_bytes())

def main():
    (STATIC/'images').mkdir(parents=True,exist_ok=True)
    vendors()
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:credits=list(pool.map(photo,QUERIES.items()))
    for path in (STATIC/'images').glob('*.webp'):
        if re.search(r'-(640|960)\.webp$',path.name):continue
        original=Image.open(path)
        for width in (640,960):
            variant=original.copy();variant.thumbnail((width,width));variant.save(path.with_name(path.stem+f'-{width}.webp'),'WEBP',quality=82)
    (STATIC/'image-credits.json').write_text(json.dumps(credits,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Local assets ready. Attribution: frontend/static/image-credits.json')

if __name__=='__main__':main()
