import requests, json
H={"User-Agent":"Mozilla/5.0 harvest-squeeze (github.com/birdsley/Harvest-Squeeze)"}
def g(u,**p):
    try:
        r=requests.get(u,params=p,headers=H,timeout=60); print(r.status_code,len(r.content),r.url[:160]); return r
    except Exception as e: print(type(e).__name__,u[:140])
print("==a"); r=g("https://web.archive.org/web/20100623125700id_/http://www.ers.usda.gov/Briefing/ARMS/resourceregions/reglink.xls"); print(r.text if r is not None else "")
b="https://services1.arcgis.com/SyUSN23vOoYdfLC8/ArcGIS/rest/services/Farm_Regions/FeatureServer"
r=g(b,f="json"); print(r.text[:1500])
for l in r.json().get("layers",[]):
    q=g(f"{b}/{l['id']}/query",where="1=1",outFields="*",returnGeometry="false",f="json",resultRecordCount=3000); j=q.json(); print(l["name"],l.get("geometryType"),[f["name"] for f in j.get("fields",[])],len(j.get("features",[])),j.get("features",[])[:12])
print("==cdx")
for p in ["www.ers.usda.gov/Briefing/ARMS/resourceregions/","www.ers.usda.gov/media/926929/"]:
    r=g("https://web.archive.org/cdx/search/cdx",url=p,matchType="prefix",filter="mimetype:application/vnd.ms-excel",limit=10)
    if r is not None: print(r.text[:1200])
