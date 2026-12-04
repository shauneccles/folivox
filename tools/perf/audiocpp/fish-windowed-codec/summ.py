
import json,sys,glob,os
for f in sorted(glob.glob(sys.argv[1]+'/*.json')):
    j=json.load(open(f)); t=j['timing']
    keys=[k for k in t if any(s in k for s in ('drama3.','fish_audio.','meas.','session.wall','codec'))]
    print(j['name'], 'exit',j['exit'],'wall',j['container_wall_s'],'nvml_before_job',j['nvml_used_mib_before_job'])
    for k in keys: print('   ',k,t[k])
    w=j.get('win') or {}
    print('    win', {k:w.get(k) for k in ('shared_baseline_mb','shared_peak_mb','shared_growth_mb','dedicated_peak_mb','proc_shared_peak_mb')})
