import re, json, requests, traceback, io, time
import pandas as pd
H={"User-Agent":"Mozilla/5.0 harvest-squeeze (github.com/birdsley/Harvest-Squeeze)"}
b="https://services7.arcgis.com/FGr1D95XCGALKXqM/ArcGIS/rest/services/Ethanol_Plants_US_EIA/FeatureServer"
j=requests.get(b,params={"f":"json"},headers=H,timeout=60).json(); print(j.get("layers"),j.get("error"),(j.get("serviceDescription")or"")[:200])
for l in j.get("layers",[]):
    r=requests.get(f"{b}/{l['id']}/query",params={"where":"1=1","outFields":"*","outSR":"4326","f":"geojson"},headers=H,timeout=60); print(r.status_code,r.text[:700])
def tryx(u):
    try:
        r=requests.get(u,headers=H,timeout=50); print(r.status_code,len(r.content),r.content[:6],r.url[:150]); return r
    except Exception as e: print(type(e).__name__,u[:120])
r=tryx("https://webarchives.cdlib.org/sw1wp9v27r/http://ers.usda.gov/briefing/arms/resourceregions/reglink.xls")
if r is not None: print(r.text[:470])
for q in ["ers.usda.gov/*reglink*"]:
    r=tryx("https://web.archive.org/cdx/search/cdx?url=ers.usda.gov&matchType=domain&filter=original:.*reglink.*&filter=statuscode:200&collapse=digest&limit=20")
    if r is not None:
        print(r.text[:2500])
        for line in r.text.splitlines()[-4:]:
            p=line.split(" ")
            if len(p)<3: continue
            x=tryx(f"https://web.archive.org/web/{p[1]}id_/{p[2]}")
            if x is not None and x.content[:4]==b"\xd0\xcf\x11\xe0":
                d=pd.read_excel(io.BytesIO(x.content),header=None); print(d.shape); print(d.head(12).to_string()); break
r=requests.get("https://www.nass.usda.gov/sites/default/files/Research_and_Science/Cropland/Release/datasets/2025_30m_cdls.zip",headers={**H,"Range":"bytes=0-3"},timeout=60,stream=True); print(r.status_code,r.headers.get("content-range"),r.headers.get("content-length"))
