import re, json, requests, traceback, os, time
H={"User-Agent":"Mozilla/5.0 harvest-squeeze (github.com/birdsley/Harvest-Squeeze)"}
def sec(n):
    def d(f):
        print(f"\n===== {n}",flush=True); t=time.time()
        try: f()
        except Exception: traceback.print_exc(limit=1)
        print(f"[{time.time()-t:.1f}s]",flush=True)
    return d
@sec("ethanol")
def _():
    u="https://services7.arcgis.com/FGr1D95XCGALKXqM/ArcGIS/rest/services/Ethanol_Plants_US_EIA/FeatureServer/112/query"
    j=requests.get(u,params={"where":"1=1","outFields":"*","returnGeometry":"true","outSR":4326,"f":"geojson"},headers=H,timeout=60).json()
    print(len(j["features"]),j["features"][:2])
@sec("ers page")
def _():
    t=requests.get("https://www.ers.usda.gov/data-products/commodity-costs-and-returns",headers=H,timeout=60).text
    l=re.findall(r'href="([^"]+\.(?:csv|xlsx|xls|zip)[^"]*)"',t); print(len(l)); [print(x) for x in l if re.search('corn|soy',x,re.I)]
    for x in [x for x in l if re.search('corn|soy',x,re.I) and '.csv' in x][:4]:
        r=requests.get(requests.compat.urljoin("https://www.ers.usda.gov",x),headers=H,timeout=60); print(x,r.status_code,len(r.text)); print(r.text[:700])
        import io,pandas as pd
        d=pd.read_csv(io.StringIO(r.text)); print(list(d.columns)); 
        for c in d.columns:
            if d[c].nunique()<40: print(c,d[c].unique().tolist())
@sec("reglink")
def _():
    for u in ["https://www.ers.usda.gov/webdocs/DataFiles/48276/reglink.xls","https://www.ers.usda.gov/media/5rfk1yff/reglink.xls","https://www.ers.usda.gov/webdocs/publications/42298/reglink.xls","https://webarchive.library.unt.edu/eot2008/20080920132846/http://www.ers.usda.gov/Briefing/ARMS/resourceregions/reglink.xls","https://webarchives.cdlib.org/sw1wp9v27r/http://ers.usda.gov/briefing/arms/resourceregions/reglink.xls","https://www.ers.usda.gov/publications/42299"]:
        try:
            r=requests.get(u,headers=H,timeout=40); print(r.status_code,len(r.content),r.content[:8],u)
            if r.content[:4]==b"\xd0\xcf\x11\xe0":
                import pandas as pd,io; d=pd.read_excel(io.BytesIO(r.content),header=None); print(d.head(8).to_string()); break
            if u.endswith("42299"): print(re.findall(r'href="([^"]*(?:xls|csv|region)[^"]*)"',r.text)[:20])
        except Exception as e: print(type(e).__name__,u)
    for u in ["https://webarchives.cdlib.org/sw1wp9v27r/http://ers.usda.gov/briefing/arms/resourceregions/resourceregions.htm","https://webarchive.library.unt.edu/eot2008/20080920132846/http://www.ers.usda.gov/Briefing/ARMS/resourceregions/resourceregions.htm"]:
        try: r=requests.get(u,headers=H,timeout=40); print(r.status_code,re.findall(r'href="([^"]*xls[^"]*)"',r.text))
        except Exception as e: print(type(e).__name__)
@sec("sda")
def _():
    u="https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest"
    q="""SELECT DISTINCT ci.mrulename, ci.rulename, ci.ruledepth FROM legend l JOIN mapunit m ON m.lkey=l.lkey JOIN component c ON c.mukey=m.mukey JOIN cointerp ci ON ci.cokey=c.cokey WHERE l.areasymbol='IL113' AND ci.mrulename LIKE 'NCCPI%' AND ci.ruledepth<=1"""
    r=requests.post(u,json={"query":q,"format":"JSON"},timeout=180); print(r.status_code,r.text[:1500])
    q="""SELECT lo.areasymbol, MAX(lo.areaname), COUNT(DISTINCT m.mukey), SUM(1.0*mo.areaovacres) FROM legend l JOIN laoverlap lo ON lo.lkey=l.lkey AND lo.areatypename='County or Parish' JOIN muaoverlap mo ON mo.lareaovkey=lo.lareaovkey JOIN mapunit m ON m.mukey=mo.mukey WHERE l.areasymbol LIKE 'IL11%' GROUP BY lo.areasymbol"""
    r=requests.post(u,json={"query":q,"format":"JSON"},timeout=180); print(r.status_code,r.text[:800])
@sec("cdl")
def _():
    for u in ["https://www.nass.usda.gov/Research_and_Science/Cropland/Release/datasets/2025_30m_cdls.zip","https://www.nass.usda.gov/Research_and_Science/Cropland/Release/index.php"]:
        r=requests.get(u,headers=H,timeout=60,stream=True); print(r.status_code,r.headers.get("content-length"),r.headers.get("accept-ranges"),u)
        if "index" in u: print(re.findall(r'href="([^"]*zip)"',r.text)[:8])
@sec("usgs imagery")
def _():
    r=requests.get("https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/export",params={"bbox":"-89.3,40.28,-88.45,40.76","bboxSR":4326,"imageSR":3857,"size":"900,660","format":"jpg","f":"image"},headers={**H,"Origin":"https://birdsley.github.io"},timeout=60)
    print(r.status_code,r.headers.get("content-type"),len(r.content),"cors",r.headers.get("access-control-allow-origin"))
    r=requests.get("https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer?f=json",headers=H,timeout=60).json(); print(r.get("copyrightText"),r.get("maxImageWidth"),r.get("capabilities"))
@sec("nass")
def _():
    k=os.environ["USDA_API_KEY"].strip()
    def g(**p):
        r=requests.get("https://quickstats.nass.usda.gov/api/get_counts/",params={"key":k,**p},timeout=90); return r.status_code,r.text[:200].replace(k,"***")
    for y in(1990,2000,2010): print("corn yld",y,g(commodity_desc="CORN",statisticcat_desc="YIELD",agg_level_desc="COUNTY",unit_desc="BU / ACRE",source_desc="SURVEY",year__GE=y,prodn_practice_desc="ALL PRODUCTION PRACTICES"))
    print("rent",g(commodity_desc="RENT",agg_level_desc="COUNTY",short_desc="RENT, CASH, CROPLAND, NON-IRRIGATED - EXPENSE, MEASURED IN $ / ACRE"))
    print("rent irr",g(commodity_desc="RENT",agg_level_desc="COUNTY",short_desc="RENT, CASH, CROPLAND, IRRIGATED - EXPENSE, MEASURED IN $ / ACRE"))
    for s in("ACRES HARVESTED","ACRES PLANTED"): print(s,g(short_desc=f"SOYBEANS - {s}",agg_level_desc="COUNTY",source_desc="SURVEY",year__GE=2010))
    print("nat",g(commodity_desc="CORN",statisticcat_desc="YIELD",agg_level_desc="NATIONAL",unit_desc="BU / ACRE",source_desc="SURVEY",year__GE=1990,freq_desc="ANNUAL",reference_period_desc="YEAR"))
