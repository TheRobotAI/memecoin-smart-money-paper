#!/usr/bin/env python3
"""Early coin whitelist watcher — MC $1k-$20k, read-only, $0.
Sources (all Solana launch platforms reachable via free APIs): GeckoTerminal
new/trending pools + per-DEX pools for pump-fun, pumpswap, raydium-launchlab
(letsbonk), meteora-dbc, moonshot, boop-fun, bags-fm, heaven, raydium, orca,
meteora; plus DexScreener profiles/boosts. Giga X has no public API/web access
(app-only), so its coins surface here only once they trade on Solana DEXes.
Each new coin (deduped by mint in early_state.json) is classified once:
  WHITELIST = clean trade pattern + healthy flow (paper watch, NOT a buy call)
  DANGER    = bundle cluster / sniper flipper / blacklisted wallet / parabolic
Smart-money proxy per coin: big buyers >=$200, repeat buyers, unique buyers, net flow.
Output lines start with NEW_WHITELIST / NEW_DANGER / NO_NEW for the cron reporter.
"""
import json, os, time
from datetime import datetime, timezone
import tracker as T

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, 'early_state.json')
LOG = os.path.join(BASE, 'early_log.jsonl')

def load_state():
    if os.path.exists(STATE):
        try: return json.load(open(STATE))
        except Exception: pass
    return {'seen': {}}

PLATFORMS = ('pump-fun', 'pumpswap', 'raydium-launchlab', 'letsbonk-fun',
             'meteora-dbc', 'moonshot', 'boop-fun', 'bags-fm', 'heaven',
             'raydium', 'orca', 'meteora', 'daos-fun', 'moonit')

def gecko_pools():
    pools = {}
    sources = [(f'https://api.geckoterminal.com/api/v2/networks/solana/{src}?page={page}&include=base_token', src)
               for src in ('new_pools', 'trending_pools') for page in (1, 2)]
    sources += [(f'https://api.geckoterminal.com/api/v2/networks/solana/dexes/{dex}/pools?page=1&include=base_token', dex)
                for dex in PLATFORMS]
    for url, platform in sources:
            try:
                d = T.get(url)
                inc = {i['id']: i['attributes'] for i in d.get('included', [])}
                for it in d.get('data', []):
                    a = it['attributes']
                    rel = ((it.get('relationships') or {}).get('base_token') or {}).get('data') or {}
                    mint = rel.get('id', '').replace('solana_', '')
                    tok = inc.get(rel.get('id'), {})
                    pools.setdefault(a['address'], {
                        'platform': platform,
                        'name': tok.get('name') or a.get('name', '?').split(' / ')[0],
                        'symbol': tok.get('symbol') or a.get('name', '?').split(' / ')[0],
                        'mint': mint, 'pair': a['address'],
                        'mcap': float(a.get('fdv_usd') or a.get('market_cap_usd') or 0),
                        'liq': float(a.get('reserve_in_usd') or 0),
                        'created': a.get('pool_created_at'),
                        'buys': ((a.get('transactions') or {}).get('h1') or {}).get('buys', 0),
                        'sells': ((a.get('transactions') or {}).get('h1') or {}).get('sells', 0),
                        'vol': float((a.get('volume_usd') or {}).get('h1') or 0),
                        'm5': float((a.get('price_change_percentage') or {}).get('m5') or 0),
                        'h1': float((a.get('price_change_percentage') or {}).get('h1') or 0),
                        'price': float(a.get('base_token_price_usd') or 0),
                    })
            except Exception as e:
                print('source fail', platform, e)
            time.sleep(0.6)
    return pools

def dex_pools():
    out = {}
    try:
        cand = T.candidates(); bp = T.pairs(cand); now = time.time()
        for addr, p in bp.items():
            s, why, m = T.score(p, now)
            out[p.get('pairAddress')] = {
                'platform': p.get('dexId', 'dexscreener'),
                'name': p.get('baseToken', {}).get('name', '?'),
                'symbol': p.get('baseToken', {}).get('symbol', '?'),
                'mint': addr, 'pair': p.get('pairAddress'),
                'mcap': m['mcap'], 'liq': m['liq'],
                'created': datetime.fromtimestamp(now - m['age_h'] * 3600, timezone.utc).isoformat(),
                'buys': m['buys_h1'], 'sells': m['sells_h1'], 'vol': m['vol_h1'],
                'm5': m['m5'], 'h1': m['h1'],
                'price': float(p.get('priceUsd') or 0),
            }
    except Exception as e:
        print('dex fail', e)
    return out

RPCS = ['https://solana-rpc.publicnode.com',
        'https://api.mainnet-beta.solana.com']

def mint_authorities(mint):
    """Pattern from seelffff/memecoin-claude (MIT): mint/freeze authority
    must be checked with proof. Returns dict or None if UNKNOWN."""
    import urllib.request
    body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'getAccountInfo',
                       'params': [mint, {'encoding': 'jsonParsed'}]}).encode()
    for rpc in RPCS:
        try:
            req = urllib.request.Request(rpc, data=body,
                                         headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=10) as resp:
                d = json.load(resp)
            info = d['result']['value']['data']['parsed']['info']
            return {'mint_authority': info.get('mintAuthority'),
                    'freeze_authority': info.get('freezeAuthority'),
                    'extensions': [e.get('extension') for e in info.get('extensions', [])]}
        except Exception:
            continue
    return None

def dev_info(mint):
    """Dev/social footprint from GeckoTerminal token info. Dev wallet itself is
    not exposed by free APIs (pump.fun API blocked, public RPC rate-limited),
    so this reports socials/website/description/gt_score + graduation progress."""
    try:
        d = T.get(f'https://api.geckoterminal.com/api/v2/networks/solana/tokens/{mint}/info')
        a = d.get('data', {}).get('attributes', {})
        socials = [x for x in (a.get('websites') or []) if x]
        if a.get('twitter_handle'): socials.append('x:@' + str(a['twitter_handle']).split('/')[0])
        if a.get('telegram_handle'): socials.append('tg:' + str(a['telegram_handle']))
        if a.get('discord_url'): socials.append('discord')
        return {'socials': socials, 'description': (a.get('description') or '')[:160],
                'gt_score': a.get('gt_score'), 'dev_wallet': 'unknown'}
    except Exception as e:
        return {'socials': [], 'description': '', 'gt_score': None,
                'dev_wallet': 'unknown', 'error': str(e)[:80]}

def main():
    st = load_state(); now = time.time()
    pools = gecko_pools()
    for k, v in dex_pools().items():
        pools.setdefault(k, v)
    cands = []
    for c in pools.values():
        if not c['mint'] or c['mint'] in st['seen']:
            continue
        try:
            age_h = (datetime.now(timezone.utc) -
                     datetime.fromisoformat(c['created'].replace('Z', '+00:00'))).total_seconds() / 3600
        except Exception:
            age_h = 99
        c['age_h'] = round(age_h, 2)
        if 1000 <= c["mcap"] <= 20000 and age_h <= 3 and c['vol'] >= 500 and c['buys'] >= 20:
            cands.append(c)
    cands.sort(key=lambda x: -x['vol'])
    print(f"pools {len(pools)} new MC1-20k candidates {len(cands)}")
    blacklist = T.load_blacklist()
    reported = 0
    for c in cands[:8]:
        r = T.analyze_trades(c['pair'], blacklist); time.sleep(0.7)
        ratio = c['buys'] / max(c['sells'], 1)
        reasons = []
        if r:
            if r['clusters']: reasons.append(f"bundle cluster {r['clusters']}")
            if r['flippers'] >= 5: reasons.append(f"{r['flippers']} flipper/sniper")
            if r.get('bundler_rate', 0) >= 0.25:
                reasons.append(f"bundler rate {r['bundler_rate']:.0%} dari volume beli")
            if r['blacklisted_present']: reasons.append(f"wallet blacklist hadir {r['blacklisted_present']}")
            if r['burst_per_s'] >= 12: reasons.append(f"burst {r['burst_per_s']} trade/detik")
            if r['net_usd'] < 0: reasons.append(f"net sell ${r['net_usd']:,}")
            if r.get('whale_sellers'):
                reasons.append(f"paus jual {[(w['wallet'][:8], w['usd']) for w in r['whale_sellers']]}")
            if r.get('whale_bundle'):
                reasons.append(f"PAUS BUNDLE (smart money palsu) {r['whale_bundle']}")
        if c['m5'] > 60: reasons.append(f"parabolik m5 +{c['m5']:.0f}%")
        if ratio < 1.3: reasons.append(f"rasio buys:sells lemah {ratio:.2f}")
        if c['liq'] < 1000: reasons.append(f"likuiditas tipis ${c['liq']:,.0f}")
        dev = dev_info(c['mint']); time.sleep(0.5)
        if not dev['socials']: reasons.append('dev tanpa sosial/website')
        auth = mint_authorities(c['mint'])
        if auth is None:
            reasons.append('mint/freeze authority belum terverifikasi (UNKNOWN)')
        else:
            if auth['mint_authority']: reasons.append('MINT AUTHORITY AKTIF (supply bisa ditambah)')
            if auth['freeze_authority']: reasons.append('FREEZE AUTHORITY AKTIF (wallet bisa dibekukan)')
            risky_ext = [e for e in auth['extensions']
                         if e in ('transferFeeConfig', 'transferHook',
                                  'permanentDelegate', 'pausableConfig',
                                  'nonTransferable')]
            if risky_ext: reasons.append(f"Token-2022 extension berisiko: {risky_ext}")
        clean = bool(r) and r['level'] == 'ok' and not reasons
        # traffic light: green clean / yellow watch / red danger
        auth_fail = bool(auth) and (auth['mint_authority'] or auth['freeze_authority'])
        red = bool(r) and (r['level'] == 'severe' or r['blacklisted_flipping']) or c['m5'] > 100 or auth_fail
        color = 'green' if clean else 'red' if red else 'yellow'
        tag = 'NEW_WHITELIST' if clean else 'NEW_DANGER' if red else 'NEW_WATCH'
        # buy-fit score (paper entry candidate): only green coins can qualify
        buy_score = 0
        if r and r['level'] == 'ok': buy_score += 30
        buy_score += 15 if ratio >= 1.5 else 10 if ratio >= 1.3 else 0
        buy_score += 15 if c['liq'] >= 3000 else 8 if c['liq'] >= 1000 else 0
        if r:
            buy_score += 10 if r['net_usd'] >= 500 else 5 if r['net_usd'] > 0 else 0
            buy_score += 10 if r['repeat_buyers'] >= 5 else 5 if r['repeat_buyers'] >= 2 else 0
            buy_score += 5 if r['big_buyers'] else 0
            buy_score += 5 if r.get('whale_buyers') and r.get('whale_net_usd', 0) > 0 and not r.get('whale_bundle') else 0
        buy_score += 10 if dev['socials'] else 0
        buy_score += 5 if 0 <= c['m5'] <= 40 else 0
        buy_score = min(buy_score, 100)
        layak = clean and buy_score >= 75
        paper_entry = False
        if layak and c.get('price', 0) > 0:
            # auto paper-buy into tracker positions (strategy 'early', TP+80/SL-40/6h)
            tst = T.load()
            if c['mint'] not in tst['open']:
                tst['open'][c['mint']] = {
                    'symbol': c['symbol'], 'entry': c['price'], 'ts': now,
                    'score': buy_score, 'why': [f"early MC ${c['mcap']:,.0f}"],
                    'metrics': {'mcap': c['mcap'], 'liq': c['liq'], 'age_h': c['age_h']},
                    'pair': c['pair'], 'strategy': 'early'}
                tst.setdefault('seen', {})[c['mint']] = now
                T.save(tst)
                T.log({'type': 'entry', 'strategy': 'early', 'ts': now, 'token': c['mint'],
                       'symbol': c['symbol'], 'entry': c['price'], 'score': buy_score,
                       'platform': c.get('platform'), 'mcap': c['mcap']})
                paper_entry = True
        rec = {'tag': tag, 'color': color, 'ts': now, **{k: c[k] for k in
               ('platform','name','symbol','mint','pair','mcap','liq','age_h','buys','sells','vol','m5','h1')},
               'ratio': round(ratio, 2), 'reasons': reasons, 'dev': dev,
               'authorities': auth,
               'buy_score': buy_score, 'layak_entry_paper': layak,
               'paper_entry': paper_entry, 'price': c.get('price'),
               'risk': ({k: v for k, v in r.items() if k != 'flipper_wallets'} if r else None)}
        print(tag, json.dumps(rec, ensure_ascii=False))
        with open(LOG, 'a') as f: f.write(json.dumps(rec) + '\n')
        st['seen'][c['mint']] = now
        reported += 1
    # prune seen older than 7 days
    st['seen'] = {k: v for k, v in st['seen'].items() if now - v <= 7 * 86400}
    json.dump(st, open(STATE, 'w'), indent=1)
    if not reported:
        print('NO_NEW')

if __name__ == '__main__':
    main()
