"""Usage: python3 scripts/perf/audiocpp/nsys_slow.py TRACE.sqlite  (nsys export --type sqlite)

Summarises the kernels of Fish S2 slow steps (count, time per kernel name) from an nsys trace (2026-12-01)."""
import sqlite3, sys, collections
if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
    print(__doc__.strip())
    sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2), statistics
db=sqlite3.connect(sys.argv[1])
names=dict(db.execute("select id,value from StringIds"))
rows=db.execute("select start,end,shortName,gridX*gridY*gridZ,blockX*blockY*blockZ from CUPTI_ACTIVITY_KIND_KERNEL order by start").fetchall()
mem=db.execute("select start,end,bytes,copyKind from CUPTI_ACTIVITY_KIND_MEMCPY order by start").fetchall()
tk=[i for i,r in enumerate(rows) if names[r[2]]=='exact_topk_kernel']
segs=[(tk[i],tk[i+1]) for i in range(len(tk)-1) if tk[i+1]-tk[i]>1000]
print('big segments',len(segs))
mid=segs[len(segs)//2]
for a,b in (mid,):
    seg=rows[a+1:b]
    t0,t1=rows[a][1],rows[b][0]
    c=collections.Counter(); t=collections.Counter()
    for r in seg:
        key=names[r[2]]+('' if names[r[2]] not in ('cpy_scalar_contiguous','convert_unary') else '[grid %d]'%r[3])
        c[key]+=1; t[key]+=r[1]-r[0]
    mm=[m for m in mem if t0<=m[0]<=t1]
    mc=collections.Counter(); mt=collections.Counter(); mb=collections.Counter()
    for m in mm:
        k=(m[3],m[2]); mc[k]+=1; mt[k]+=m[1]-m[0]; mb[k]+=m[2]
    print('slow segment kernels',len(seg),'span_ms',round((t1-t0)/1e6,3),'kernel_busy_ms',round(sum(t.values())/1e6,3))
    for n,v in t.most_common(14): print('   %-45s n=%5d %8.1f us'%(n,c[n],v/1e3))
    for k,v in mt.most_common(6): print('   memcpy kind=%d bytes=%d n=%d %.1f us'%(k[0],k[1],mc[k],v/1e3))
