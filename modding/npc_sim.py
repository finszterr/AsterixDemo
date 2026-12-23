"""Rough simulation of the computer drivers through the pit lanes and around the main route.

usage:  py npc_sim.py <track folder with bana.sfp and gate.dat> [...]

Steering and target choice follow the exe (0x41d440 steering, 0x41d800 target: the racing line of
the next gate +-512/4096 of its width at random, 0x41cbc0 turning and speed). The sideways grip
(kl) and the 900 units between the two axles are guesses, so use it to compare layouts, not as a
prediction. Printed per top speed and grip: gate:share of runs that touch a wall on the way to
that gate/smallest gap (negative = into the wall). Walls do not push the cars back here.
"""
import sys,math,random; sys.path.insert(0,'.')
import sfp,gates
def load(D):
    d=open(D+'/bana.sfp','rb').read(); _,_,G=sfp.material_table(d); _,end=sfp.scene_nodes(d,G)
    ph=sfp.read_physics(d,sfp.find_physics(d,end)); w=set()
    for t in ph['tris']:
        if t[6]==20:
            p=sorted({(ph['verts'][i][0],ph['verts'][i][2]) for i in t[3:6]})
            if len(p)==2: w.add(tuple(p))
    return gates.read_gates(D+'/gate.dat'),[(a,b,(b[0]-a[0]),(b[1]-a[1]),((b[0]-a[0])**2+(b[1]-a[1])**2)) for a,b in w]
def run(D,runs=25,seed=1,verbose=True):
    g,W=load(D); out=[]; m=gates.main_route(g)
    for A in [i for i,r in enumerate(g) if r['alt_next']!=255]:
        if verbose: print('pit lane after gate',A)
        out.append(route(g,W,A,runs,seed,verbose))
    if verbose: print('main route')
    out.append(drive(g,W,m[-5:]+m+m[:2],runs,seed,verbose))
    return out
def route(g,W,A,runs,seed,verbose):
    n=g[A]['alt_next']; main=min(r['alt_next'] for r in g)
    ch=[]; k=A
    for _ in range(6): ch.insert(0,k); k=g[k]['prev']
    k=n
    while k>=main: ch.append(k); k=g[k]['next']
    for _ in range(3): ch.append(k); k=g[k]['next']
    return drive(g,W,ch,runs,seed,verbose)
def drive(g,W,ch,runs,seed,verbose):
    def near(p): return [w for w in W if min(math.dist(p,w[0]),math.dist(p,w[1]))<9000]
    def pd(p,ws):
        b=1e9
        for a,_,dx,dz,l in ws:
            u=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dz)/l)); b=min(b,math.hypot(p[0]-a[0]-u*dx,p[1]-a[1]-u*dz))
        return b
    rnd=random.Random(seed); res={}
    for thr in (225,300):
      for kl in (5,8):
        hits=[0]*len(ch); lo=[1e9]*len(ch)
        for _ in range(runs):
            def tgt(i):
                r=g[ch[i]]; f=max(0,min(4096,r['s'][4]+rnd.randrange(1024)-512))/4096; p=r['p']
                return (p[0]+(p[3]-p[0])*f,p[2]+(p[5]-p[2])*f)
            x,z=tgt(0); i=1; t=tgt(1); h=math.atan2(t[1]-z,t[0]-x); v=5000; vx,vz=v*math.cos(h),v*math.sin(h); r=0; ch2=h
            cx,cz=x-900*math.cos(h),z-900*math.sin(h); dt=1/40; hit=set(); wn=near((x,z)); k=0
            while i<len(ch) and k<4000:
                k+=1
                e=(math.atan2(t[1]-z,t[0]-x)-h+math.pi)%(2*math.pi)-math.pi
                s=min(255,abs(e)/(math.pi/3)*255); r+=(1 if e>0 else -1)*s*64; r=max(-32768,min(32768,r))*(1-1000/4096)
                h+=r*dt/65536*2*math.pi
                fwd=vx*math.cos(h)+vz*math.sin(h); lat=-vx*math.sin(h)+vz*math.cos(h)
                fwd+=(thr*23-fwd*4000/4096)*dt; lat*=math.exp(-kl*dt)
                vx,vz=fwd*math.cos(h)-lat*math.sin(h),fwd*math.sin(h)+lat*math.cos(h); x+=vx*dt; z+=vz*dt
                q=math.atan2(z-cz,x-cx); cx,cz=x-900*math.cos(q),z-900*math.sin(q)
                if k%2==0:
                    if k%12==0: wn=near((x,z))
                    c=min(pd((x,z),wn)-400,pd((cx,cz),wn)-800); lo[i]=min(lo[i],c)
                    if c<0: hit.add(i)
                a=g[ch[i]]; p=a['p']; fx,fz=a['s'][0],a['s'][1]
                if (x-p[0])*fx+(z-p[2])*fz>=0: i+=1; t=tgt(i) if i<len(ch) else t
            for j in hit: hits[j]+=1
        res[(thr,kl)]=(hits,lo)
        if verbose: print(thr*23,kl,' '.join(f'{ch[j]}:{hits[j]*100//runs}%/{round(lo[j])}' for j in range(5,len(ch)) if len(ch)<20 or hits[j]*20>=runs))
    return res
if __name__=='__main__':
    for D in sys.argv[1:]:
        print(D)
        run(D, 40, 7)
