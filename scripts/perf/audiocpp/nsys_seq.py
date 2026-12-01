"""Usage: python3 scripts/perf/audiocpp/nsys_seq.py TRACE.sqlite  (nsys export --type sqlite)

Prints the CUDA kernel sequence of one Fish S2 step from an nsys trace (2026-12-01 perf hunt)."""
import sqlite3, sys, collections
if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
    print(__doc__.strip())
    sys.exit(0 if sys.argv[1:2] in (["-h"], ["--help"]) else 2)
db=sqlite3.connect(sys.argv[1])
names=dict(db.execute("select id,value from StringIds"))
rows=db.execute("select start,end,shortName,gridX*gridY*gridZ,blockX*blockY*blockZ from CUPTI_ACTIVITY_KIND_KERNEL order by start").fetchall()
tk=[i for i,r in enumerate(rows) if names[r[2]]=='exact_topk_kernel']
print('topk count',len(tk))
# segment between topk #k and #k+1 in the middle of generation
mid=len(tk)//2
for k in (mid, mid+1, mid+8, mid+9):
    a,b=tk[k],tk[k+1]
    seg=rows[a+1:b]
    c=collections.Counter(names[r[2]] for r in seg)
    t=collections.Counter()
    for r in seg: t[names[r[2]]]+= r[1]-r[0]
    span=(rows[b][0]-rows[a][1])/1e3
    print('segment',k,'kernels',len(seg),'span_us',round(span,1),'busy_us',round(sum(t.values())/1e3,1))
    for n,v in c.most_common(12): print('   ',n,v,round(t[n]/1e3,1),'us')
# cpy_scalar_contiguous grid sizes
g=collections.Counter((r[3],r[4]) for r in rows if names[r[2]]=='cpy_scalar_contiguous')
print('cpy grids',g.most_common(8))
cu=collections.Counter((r[3],r[4]) for r in rows if names[r[2]]=='convert_unary')
print('convert grids',cu.most_common(5))
m=db.execute("select bytes,count(*) from CUPTI_ACTIVITY_KIND_MEMCPY where copyKind=8 group by bytes order by count(*) desc limit 6").fetchall()
print('DtoD sizes',m)
