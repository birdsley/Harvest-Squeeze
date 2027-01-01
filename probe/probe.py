import re, requests, io, time
import pandas as pd
H={"User-Agent":"Mozilla/5.0 harvest-squeeze (github.com/birdsley/Harvest-Squeeze)"}
def tryx(u,**k):
    try:
        r=requests.get(u,headers=H,timeout=50,**k); print(r.status_code,len(r.content),r.content[:6],r.url[:170]); return r
    except Exception as e: print(type(e).__name__,u[:120])
def show(r,n=14):
    for k,d in pd.read_excel(io.BytesIO(r.content),header=None,sheet_name=None).items(): print(k,d.shape); print(d.head(n).to_string()[:3000])
print("== eia")
r=tryx("https://www.eia.gov/petroleum/ethanolcapacity/")
l=sorted(set(re.findall(r'href="([^"]+\.(?:xlsx?|zip|csv))"',r.text))); print(l[:12])
for x in [x for x in l if re.search('xls',x)][:12]:
    if re.search('archive',x): continue
    y=tryx(requests.compat.urljoin(r.url,x))
    if y is not None and y.ok: show(y); break
print("== waterboards copy")
r=tryx("https://gispublic.waterboards.ca.gov/portalserver/rest/services/Hosted/Ethanol_Plants_US_EIA/FeatureServer/0/query",params={"where":"1=1","outFields":"site_name,company,state,capacity,latitude,longitude,data_perio,source","returnGeometry":"false","f":"json"})
if r is not None: print(r.text[:200]); f=r.json().get("features",[]); print(len(f),f[:2])
print("== reglink")
for u in ["https://wayback.archive-it.org/5923/20110915065857id_/http://ers.usda.gov/briefing/arms/resourceregions/reglink.xls",
 "https://web.archive.org/web/2010id_/http://www.ers.usda.gov/Briefing/ARMS/resourceregions/reglink.xls",
 "https://web.archive.org/web/2014id_/http://www.ers.usda.gov/media/926929/reglink.xls",
 "https://web.archive.org/web/2005id_/http://www.ers.usda.gov/briefing/farmstructure/gallery/reglink.xls"]:
    for a in range(2):
        r=tryx(u)
        if r is not None and r.content[:4]==b"\xd0\xcf\x11\xe0": break
        time.sleep(25)
    if r is not None and r.content[:4]==b"\xd0\xcf\x11\xe0": show(r,10); break
