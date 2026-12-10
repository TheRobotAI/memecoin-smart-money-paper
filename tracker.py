#!/usr/bin/env python3
"""Smart-money paper tracker v1 — read-only, $0, no keys, no trades.
Sources: DexScreener public API (profiles + boosts, Solana only).
Paper rules: entry on signal score>=60, TP +80%, SL -40%, time exit 6h.
Every signal + exit is appended to ledger.jsonl so win rate is measurable.
"""
import json, time, urllib.request, os, sys
from collections import Counter, defaultdict
from datetime import datetime
BASE=os.path.dirname(os.path.abspath(__file__))
STATE=os.path.join(BASE,'state.json'); LEDGER=os.path.join(BASE,'ledger.jsonl')
BLACKLIST=os.path.join(BASE,'suspicious_wallets.json')
def get(url):
    req=urllib.request.Request(url,headers={'User-Agent':'nat-paper-tracker/1.0'})
    with urllib.request.urlopen(req,timeout=20) as r: return json.loads(r.read())
def candidates():
    addrs={}
    for ep in ('token-profiles/latest/v1','token-boosts/latest/v1','token-boosts/top/v1'):
        try:
            for it in get(f'https://api.dexscreener.com/{ep}'):
                if it.get('chainId')=='solana' and it.get('tokenAddress'):
                    addrs[it['tokenAddress']]=ep
        except Exception as e: print('source fail',ep,e)
    return addrs
def pairs(addrs):
    out=[]
    lst=list(addrs)
    for i in range(0,len(lst),30):
        chunk=','.join(lst[i:i+30])
        try: out+=get(f'https://api.dexscreener.com/tokens/v1/solana/{chunk}')
        except Exception as e: print('pairs fail',e)
    # best pair per token by liquidity
    best={}
    for p in out:
        t=p.get('baseToken',{}).get('address'); liq=(p.get('liquidity') or {}).get('usd') or 0
        if t and liq>(best.get(t,{}).get('_liq',-1)): p['_liq']=liq; best[t]=p
    return best
def score(p,now):
    liq=p['_liq']; mc=p.get('marketCap') or p.get('fdv') or 0
    age_h=(now-(p.get('pairCreatedAt') or now)/1000)/3600
    tx=(p.get('txns') or {}).get('h1') or {}; buys,sells=tx.get('buys',0),tx.get('sells',0)
    vol=((p.get('volume') or {}).get('h1') or 0)
    pc=(p.get('priceChange') or {}); m5,h1=pc.get('m5',0),pc.get('h1',0)
    s=0; why=[]
    if 10000<=liq<=750000: s+=20; why.append(f'liq ${liq:,.0f}')
    if 20000<=mc<=2000000: s+=15; why.append(f'mcap ${mc:,.0f}')
    if age_h<=6: s+=15; why.append(f'age {age_h:.1f}h')
    elif age_h<=24: s+=7; why.append(f'age {age_h:.1f}h')
    if buys>sells and buys>=30: s+=20; why.append(f'buys {buys}>{sells} sells/h1')
    if liq and vol/liq>=0.5: s+=15; why.append(f'vol/liq {vol/liq:.1f}')
    if 0<m5<=40: s+=8; why.append(f'm5 +{m5:.0f}%')
    if h1>300: s-=25; why.append(f'already +{h1:.0f}%/h1 (late)')
    if liq<5000: s-=30; why.append('thin liquidity')
    return s,why,{'liq':liq,'mcap':mc,'age_h':round(age_h,2),'buys_h1':buys,'sells_h1':sells,'vol_h1':vol,'m5':m5,'h1':h1}
def load_blacklist():
    if os.path.exists(BLACKLIST):
        try: return json.load(open(BLACKLIST))
        except Exception: pass
    return {}
def analyze_trades(pair,blacklist):
    """Bundle/sniper check on last ~300 trades (GeckoTerminal, read-only).
    Bundle = >=3 different wallets buying near-identical USD size (within 3%)
    inside 180s. Flipper = wallet buying >=$100 and selling >=50% of it in-sample.
    Returns risk dict or None if data unavailable (never blocks on missing data)."""
    try:
        d=get(f'https://api.geckoterminal.com/api/v2/networks/solana/pools/{pair}/trades')
        tr=[t['attributes'] for t in d.get('data',[])]
    except Exception as e:
        print(' risk check fail',pair[:8],e); return None
    if not tr: return None
    for t in tr:
        t['_v']=float(t.get('volume_in_usd') or 0)
        try: t['_ts']=datetime.fromisoformat(t['block_timestamp'].replace('Z','+00:00')).timestamp()
        except Exception: t['_ts']=0
    buys=sorted([t for t in tr if t.get('kind')=='buy'],key=lambda x:x['_ts'])
    sells=[t for t in tr if t.get('kind')=='sell']
    bv=sum(t['_v'] for t in buys); sv=sum(t['_v'] for t in sells)
    clusters=[]; seen=set()
    for i,a in enumerate(buys):
        if a['_v']<50: continue
        grp=[a]; wallets={a.get('tx_from_address')}
        for b in buys[i+1:]:
            if b['_ts']-a['_ts']>180: break
            if abs(b['_v']-a['_v'])/a['_v']<=0.03 and b.get('tx_from_address') not in wallets:
                grp.append(b); wallets.add(b.get('tx_from_address'))
        if len(grp)>=3:
            k=tuple(sorted(wallets))
            if k not in seen:
                seen.add(k)
                clusters.append({'n':len(grp),'avg_usd':round(sum(g['_v'] for g in grp)/len(grp)),
                                 'span_s':round(grp[-1]['_ts']-grp[0]['_ts'])})
    bw=defaultdict(float); sw=defaultdict(float)
    for t in buys: bw[t.get('tx_from_address')]+=t['_v']
    for t in sells: sw[t.get('tx_from_address')]+=t['_v']
    flippers=[w for w in bw if w in sw and bw[w]>=100 and sw[w]>=0.5*bw[w]]
    burst=max(Counter(int(t['_ts']) for t in tr).values())
    bl_present=[w for w in set(bw)|set(sw) if w in blacklist]
    bl_flipping=[w for w in flippers if w in blacklist]
    severe=any(c['avg_usd']>=200 or c['n']>=6 for c in clusters) or bool(bl_flipping)
    moderate=bool(clusters) or len(flippers)>=5 or burst>=12 or bool(bl_present)
    level='severe' if severe else 'moderate' if moderate else 'ok'
    # smart-money proxy: big buyers, repeat buyers, unique buyers
    buy_counts=Counter(t.get('tx_from_address') for t in buys)
    big_buyers=sorted(({'wallet':w,'usd':round(v)} for w,v in bw.items() if v>=200),
                      key=lambda x:-x['usd'])[:5]
    big_sellers=sorted(({'wallet':w,'usd':round(v)} for w,v in sw.items() if v>=200),
                       key=lambda x:-x['usd'])[:5]
    # whale = wallet moving >=$1000 in-sample (huge relative to MC $1-10k coins)
    whale_buyers=[b for b in big_buyers if b['usd']>=1000]
    whale_sellers=[s for s in big_sellers if s['usd']>=1000]
    whale_net=round(sum(bw[w] for w in bw if bw[w]>=1000)
                    -sum(sw[w] for w in sw if sw[w]>=1000))
    # whale bundle = coordinated big-size buys: >=3 wallets, near-identical
    # size averaging >=$200 each inside 180s (fake smart money, dump risk)
    whale_bundle=[c for c in clusters if c['avg_usd']>=200]
    repeat_buyers=sum(1 for c in buy_counts.values() if c>=3)
    # GMGN-style metrics approximated from our own trade sample (reference:
    # GMGNAI/gmgn-skills, MIT): bundler rate = bundle-cluster buy volume
    # share of total buy volume; sniper count = flipper wallets in-sample.
    bundle_vol=sum(c['n']*c['avg_usd'] for c in clusters)
    bundler_rate=round(bundle_vol/bv,3) if bv>0 else 0
    return {'level':level,'net_usd':round(bv-sv),'clusters':clusters[:3],
            'bundler_rate':bundler_rate,'sniper_count':len(flippers),
            'flippers':len(flippers),'flipper_wallets':flippers,'burst_per_s':burst,
            'blacklisted_present':[w[:8] for w in bl_present],
            'blacklisted_flipping':[w[:8] for w in bl_flipping],
            'big_buyers':big_buyers,'big_sellers':big_sellers,
            'whale_buyers':whale_buyers,'whale_sellers':whale_sellers,
            'whale_net_usd':whale_net,'whale_bundle':whale_bundle,
            'repeat_buyers':repeat_buyers,
            'unique_buyers':len(buy_counts)}
def load():
    return json.load(open(STATE)) if os.path.exists(STATE) else {'open':{},'seen':{}}
def save(st): json.dump(st,open(STATE,'w'),indent=1)
def log(rec):
    with open(LEDGER,'a') as f: f.write(json.dumps(rec)+'\n')
def run():
    now=time.time(); st=load(); cand=candidates(); bp=pairs(cand)
    print(f'candidates {len(cand)} pairs {len(bp)} open {len(st["open"])}')
    blacklist=load_blacklist(); risk_cache={}; flipper_coins=defaultdict(set)
    def risk_for(pair,sym):
        if not pair: return None
        if pair not in risk_cache:
            risk_cache[pair]=analyze_trades(pair,blacklist); time.sleep(0.7)
            r=risk_cache[pair]
            if r:
                for w in r['flipper_wallets']: flipper_coins[w].add(sym)
        return risk_cache[pair]
    # exits first
    for addr,pos in list(st['open'].items()):
        p=bp.get(addr)
        if not p:
            try:
                r=get(f'https://api.dexscreener.com/tokens/v1/solana/{addr}')
                p=max(r,key=lambda x:(x.get('liquidity') or {}).get('usd') or 0) if r else None
            except Exception: p=None
        if not p: continue
        price=float(p.get('priceUsd') or 0); 
        if not price: continue
        chg=(price/pos['entry']-1)*100; held=(now-pos['ts'])/3600
        reason='TP' if chg>=80 else 'SL' if chg<=-40 else 'TIME' if held>=6 else None
        print(f"OPEN {pos['symbol']:12s} {chg:+.1f}% held {held:.1f}h")
        r=risk_for(pos.get('pair'),pos['symbol'])
        if r and r['level']!='ok':
            print(f"  WARNING {r['level'].upper()} bundle/sniper {pos['symbol']}: clusters={r['clusters']} flippers={r['flippers']} burst={r['burst_per_s']}/s net=${r['net_usd']:,} blacklist_flip={r['blacklisted_flipping']}")
            log({'type':'warning','ts':now,'token':addr,'symbol':pos['symbol'],'risk':{k:v for k,v in r.items() if k!='flipper_wallets'}})
        if reason:
            rec={'type':'exit','strategy':pos.get('strategy','momentum'),'ts':now,'token':addr,'symbol':pos['symbol'],'entry':pos['entry'],'exit':price,'chg_pct':round(chg,2),'reason':reason,'held_h':round(held,2)}
            log(rec); del st['open'][addr]; print(' EXIT',rec)
    # entries
    scored=[]
    for addr,p in bp.items():
        s,why,m=score(p,now); scored.append((s,addr,p,why,m))
    scored.sort(reverse=True,key=lambda x:x[0]); entries_this_run=0
    # peak tracking for clean-dip detection: remember coins that reached MC>=18k
    st.setdefault('peak',{}); st.setdefault('dip_seen',{})
    for s,addr,p,why,m in scored:
        if m['mcap']>=18000:
            pk=st['peak'].get(addr)
            if not pk or m['mcap']>pk['mcap']:
                st['peak'][addr]={'symbol':p.get('baseToken',{}).get('symbol','?'),
                                  'mcap':m['mcap'],'liq':m['liq'],'ts':now}
    # prune peaks older than 12h
    st['peak']={a:pk for a,pk in st['peak'].items() if now-pk['ts']<=12*3600}
    for s,addr,p,why,m in scored[:10]:
        sym=p.get('baseToken',{}).get('symbol','?')
        print(f"{s:3d} {sym:14s} ${float(p.get('priceUsd') or 0):.8g} {' | '.join(why)}")
        if s>=70 and m['h1']<=300 and entries_this_run<3 and addr not in st['open'] and addr not in st['seen']:
            r=risk_for(p.get('pairAddress'),sym)
            if r and r['level']=='severe':
                print(f"  BLOCKED severe bundle/sniper {sym}: clusters={r['clusters']} blacklist_flip={r['blacklisted_flipping']}")
                log({'type':'blocked','ts':now,'token':addr,'symbol':sym,'score':s,'risk':{k:v for k,v in r.items() if k!='flipper_wallets'}})
                st['seen'][addr]=now; continue
            if r and r['level']=='moderate':
                s-=20; print(f"  risk penalty -20 {sym}: clusters={r['clusters']} flippers={r['flippers']} burst={r['burst_per_s']}/s -> score {s}")
                if s<70: continue
            price=float(p.get('priceUsd') or 0)
            if price>0:
                st['open'][addr]={'symbol':sym,'entry':price,'ts':now,'score':s,'why':why,'metrics':m,'pair':p.get('pairAddress'),'strategy':'momentum'}
                st['seen'][addr]=now
                log({'type':'entry','strategy':'momentum','ts':now,'token':addr,'symbol':sym,'entry':price,'score':s,'why':why,'metrics':m})
                entries_this_run+=1; print('  PAPER ENTRY',sym,price)
    # clean-dip entries: was MC>=18k within 12h, now MC 4-12k (drop>=40%),
    # liquidity held (>=2.5k and >=80% of peak liq), buys returning, m5 stabilizing,
    # and trade pattern CLEAN (risk ok: no bundle cluster, flippers<5, no blacklist)
    dip_entries=0
    for s,addr,p,why,m in scored:
        if dip_entries>=2 or addr in st['open'] or addr in st['dip_seen']: continue
        pk=st['peak'].get(addr)
        if not pk: continue
        sym=p.get('baseToken',{}).get('symbol','?')
        ratio=m['buys_h1']/max(m['sells_h1'],1)
        if not (4000<=m['mcap']<=12000 and m['mcap']<=0.6*pk['mcap']
                and m['liq']>=2500 and m['liq']>=0.8*pk['liq']
                and m['age_h']<=12 and ratio>=1.3 and m['m5']>=-5 and m['h1']<=-25):
            continue
        r=risk_for(p.get('pairAddress'),sym)
        if not r or r['level']!='ok' or r['net_usd']<0:
            print(f"  dip candidate NOT clean {sym}: risk={r and r['level']} net={r and r['net_usd']}")
            continue
        price=float(p.get('priceUsd') or 0)
        if price<=0: continue
        drop=(1-m['mcap']/pk['mcap'])*100
        st['open'][addr]={'symbol':sym,'entry':price,'ts':now,'score':s,'why':why,'metrics':m,
                          'pair':p.get('pairAddress'),'strategy':'dip','peak_mcap':pk['mcap']}
        st['dip_seen'][addr]=now; st['seen'][addr]=now
        log({'type':'entry','strategy':'dip','ts':now,'token':addr,'symbol':sym,'entry':price,
             'peak_mcap':pk['mcap'],'drop_pct':round(drop,1),'metrics':m,
             'risk':{k:v for k,v in r.items() if k!='flipper_wallets'}})
        dip_entries+=1
        print(f"  DIP PAPER ENTRY {sym} MC ${m['mcap']:,.0f} (peak ${pk['mcap']:,.0f}, -{drop:.0f}%) liq ${m['liq']:,.0f} ratio {ratio:.2f} net ${r['net_usd']:,}")
    # auto-blacklist: wallet flipping in >=3 different coins in one scan = sniper bot
    added=0
    for w,syms in flipper_coins.items():
        if len(syms)>=3 and w not in blacklist:
            blacklist[w]={'reason':f'flipping in {len(syms)} coins one scan: {sorted(syms)}','ts':now}
            added+=1; print('  BLACKLISTED sniper wallet',w[:8],sorted(syms))
    if added: json.dump(blacklist,open(BLACKLIST,'w'),indent=1)
    save(st)
def report():
    rows=[json.loads(l) for l in open(LEDGER)] if os.path.exists(LEDGER) else []
    ex=[r for r in rows if r['type']=='exit']; en=[r for r in rows if r['type']=='entry']
    wins=[r for r in ex if r['chg_pct']>0]
    print(f"entries {len(en)} exits {len(ex)} wins {len(wins)} winrate {len(wins)/len(ex)*100:.0f}%" if ex else f"entries {len(en)} exits 0 (belum ada yang tutup)")
    if ex: print('avg chg',round(sum(r['chg_pct'] for r in ex)/len(ex),2),'%')
    for strat in ('momentum','dip','early'):
        se=[r for r in ex if r.get('strategy','momentum')==strat]
        if se:
            sw=[r for r in se if r['chg_pct']>0]
            print(f"{strat}: exits {len(se)} winrate {len(sw)/len(se)*100:.0f}% avg {sum(r['chg_pct'] for r in se)/len(se):+.1f}%")
if __name__=='__main__':
    report() if len(sys.argv)>1 and sys.argv[1]=='report' else run()
