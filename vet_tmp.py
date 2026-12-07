
import sys, time, json
sys.path.insert(0,'/workspace/dawn-fresh')
import monitor
W={'kv4rl':'33qkCrKgTSittYJrbJK3vK8inJ3gWU4zVCiGdYQytTUj','leo':'3qBVJLMAWXCbW3nhz99T99in82zZeUHkbDeSDJThbN4Z','its_phobia':'5S8izhtVDvrr25hHWWnrhQNDBJscmUhXfH1K2xUSMF6G'}
STABLE={'EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v','Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB'}
now=time.time()
for h,a in W.items():
    sigs=monitor.rpc('getSignaturesForAddress',[a,{'limit':100}]) or []
    ok=[s for s in sigs if not s.get('err')]
    last=ok[0]['blockTime'] if ok else None
    wk=[s for s in ok if s.get('blockTime') and now-s['blockTime']<7*86400]
    swaps=0; solflow=0.0; big=0
    for s in ok[:25]:
        tx=monitor.gettx(s['signature'])
        if not tx: continue
        m=tx['meta']; keys=[k['pubkey'] if isinstance(k,dict) else k for k in tx['transaction']['message']['accountKeys']]
        dsol=0
        if a in keys:
            i=keys.index(a); dsol=(m['postBalances'][i]-m['preBalances'][i])/1e9
        pre={(b['mint']):float(b['uiTokenAmount']['uiAmount'] or 0) for b in (m.get('preTokenBalances') or []) if b.get('owner')==a}
        post={(b['mint']):float(b['uiTokenAmount']['uiAmount'] or 0) for b in (m.get('postTokenBalances') or []) if b.get('owner')==a}
        mints=set(pre)|set(post)
        changed=[x for x in mints if abs(post.get(x,0)-pre.get(x,0))>0]
        if changed and (abs(dsol)>0.01 or any(x in STABLE for x in changed)):
            swaps+=1; solflow+=dsol
            if abs(dsol)>=1: big+=1
    print(h, 'sigs',len(ok),'last', time.strftime('%d %b %H:%M', time.localtime(last)) if last else None, '7d_sigs',len(wk), 'swaps_in_last25',swaps,'net_sol_last25',round(solflow,2),'>=1SOL',big)
