
import json,re,sys,glob,os
rows=[]
for d in sys.argv[1:]:
    for f in sorted(glob.glob(d+'/*.json')):
        j=json.load(open(f)); log=open(f[:-5]+'.log').read(); t=j['timing']
        m=dict(re.findall(r'^metrics\.(\w+)=(\S+)',log,re.M))
        w=j.get('win') or {}
        rows.append(dict(name=j['name'],rtf=m.get('rtf'),wall_ms=m.get('wall_ms'),audio_ms=m.get('audio_duration_ms'),
          codec_ms=t.get('fish_audio.codec_decode_ms') or t.get('drama3.codec_ms'),
          nvml_before=t.get('meas.nvml_used_mib.before_codec'),nvml_peak=t.get('meas.nvml_used_mib.after_codec'),
          graph_mb=t.get('fish_codec.stream.graph_buffer_mb'),frames=t.get('drama3.generated_frames'),
          backbone_ms=t.get('drama3.backbone_step_ms'),ar_ms=t.get('fish_audio.ar_generate_ms'),
          shared_growth=w.get('shared_growth_mb'),shared_base=w.get('shared_baseline_mb'),dedicated_peak=w.get('dedicated_peak_mb'),
          nvml_job=j['nvml_used_mib_before_job'],exit=j['exit']))
print(json.dumps(rows,indent=1))
