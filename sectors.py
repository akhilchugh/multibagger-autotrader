"""Sector groups, from Yahoo industry names. data/sectors.json remembers what has been looked up."""
import json
from pathlib import Path

import yfinance as yf

FILE = Path(__file__).parent / "data/sectors.json"
G={'Pharma & health':['Drug','Medical','Biotech','Diagnostics','Health'],'Textiles':['Textile','Apparel Man','Footwear'],'Fertiliser & chemicals':['Chemical','Agricultural Inputs'],'Metals':['Steel','Metal','Alumin','Copper','Coal'],'Autos':['Auto'],'Finance':['Bank','Credit','Capital Markets','Asset Man','Insurance','Mortgage','Financial'],'Technology':['Software','Information Tech','Electronic','Computer','Communication Equip','Semiconductor'],'Energy & power':['Oil','Utilities','Solar'],'Engineering':['Specialty Industrial','Electrical','Farm & Heavy','Tools','Conglomerate'],'Defence & aerospace':['Aerospace'],'Construction & property':['Engineering &','Building','Real Estate','Infrastructure','Lumber'],'Transport':['Shipping','Freight','Railroad','Airline','Trucking'],'Consumer goods':['Luxury','Furnish','Household','Packag','Paper','Beverage','Tobacco','Confection','Farm Prod','Foods'],'Retail, travel & media':['Retail','Lodging','Restaurant','Travel','Entertain','Broadcast','Publish','Telecom','Department','Internet','Leisure','Advertis']}

def group(ind):
    for g,ks in G.items():
        if ind and any(ind.startswith(k) or k in ind for k in ks): return g
    return None


def lookup(symbols):
    known = json.loads(FILE.read_text()) if FILE.exists() else {}
    for s in [s for s in symbols if s not in known]:
        try:
            hit = [x for x in yf.Search(s + ".NS", max_results=3, news_count=0).quotes if x.get("symbol") == s + ".NS"]
            g = group(hit[0].get("industry")) if hit else None
            if g:
                known[s] = g
        except Exception as e:
            print("no sector for", s, type(e).__name__)
    FILE.write_text(json.dumps(dict(sorted(known.items())), indent=0))
    return {s: known.get(s, "Other: " + s) for s in symbols}
