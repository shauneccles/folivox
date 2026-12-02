"""Per-job table for the F16 KV and bucketed-attention turns: RTF, AR and slow-step time per frame, one NVML read."""
import glob, json, re, sys

def timings(log, key):
    return [float(v) for v in re.findall(r'^\[TIMING[^\]]*\] ' + re.escape(key) + r' (\S+)', log, re.M)]

rows = []
for d in sys.argv[1:]:
    for f in sorted(glob.glob(d + '/*.json')):
        j = json.load(open(f)); log = open(f[:-5] + '.log').read()
        m = dict(re.findall(r'^metrics\.(\w+)=(\S+)', log, re.M))
        fr = re.findall(r'^call=\d+ frames=(\d+) codebooks=\d+ ms=(\S+)', log, re.M)
        if fr:
            frames = sum(int(a) for a, _ in fr)
        else:  # CLI: 44.1 kHz, 2048 samples a frame, per take
            frames = round(float(m['audio_duration_ms']) * 44.1 / 2048) if 'audio_duration_ms' in m else None
        ar = sum(timings(log, 'fish_audio.ar_generate_ms')); st = sum(timings(log, 'fish_audio.ar.profile.step_graph_ms'))
        gb = sum(timings(log, 'fish_audio.ar.profile.graph_build_step_ms'))
        nb = timings(log, 'meas.nvml_used_mib.before_codec'); na = timings(log, 'meas.nvml_used_mib.after_codec')
        rows.append(dict(name=j['name'], exit=j['exit'], rtf=m.get('rtf'), wall_ms=m.get('wall_ms'), frames=frames,
                         ar_ms_per_frame=round(ar / frames, 3) if frames else None,
                         step_graph_ms_per_frame=round(st / frames, 3) if frames else None,
                         graph_build_step_ms=round(gb, 1),
                         nvml_after_ar_mib=max(nb) if nb else None, nvml_after_codec_mib=max(na) if na else None,
                         nvml_before_job_mib=j.get('nvml_used_mib_before_job')))
print(json.dumps(rows, indent=1))
