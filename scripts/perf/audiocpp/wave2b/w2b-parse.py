import re,sys,collections
def parse(path):
    runs=[];cur=collections.defaultdict(float)
    for l in open(path,errors='replace'):
        m=re.match(r'\[TIMING ts=\S+\] (drama3\.(?:tower_ms|backbone_step_ms|generated_frames|codec_ms)|session\.wall_ms) (\S+)',l)
        if m:
            cur[m.group(1)]+=float(m.group(2))
            if m.group(1)=='session.wall_ms': runs.append(dict(cur));cur=collections.defaultdict(float)
    return runs
for p in sys.argv[1:]:
    for i,r in enumerate(parse(p)):
        f=r['drama3.generated_frames']
        print(p.split('gpu-')[-1],i,'frames',int(f),'tower ms/frame %.2f'%(r['drama3.tower_ms']/f),'step ms/frame %.2f'%(r['drama3.backbone_step_ms']/f),'codec ms %.0f'%r['drama3.codec_ms'],'wall %.0f'%r['session.wall_ms'])
