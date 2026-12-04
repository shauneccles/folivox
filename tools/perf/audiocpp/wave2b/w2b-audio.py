import os,sys,glob,wave,struct,json
import numpy as np
from faster_whisper import WhisperModel
B=os.environ['BIG_SCRATCH']
O=B+'/audiocpp-src/probe-out/w2b'
def rd(p):
    with open(p,'rb') as f: b=f.read()
    import io
    # try wave (pcm16) else parse float32 wav manually
    try:
        w=wave.open(io.BytesIO(b)); n=w.getnframes(); sw=w.getsampwidth(); raw=w.readframes(n)
        if sw==2: return np.frombuffer(raw,'<i2').astype(np.float32)/32768,w.getframerate()
        if sw==4: return np.frombuffer(raw,'<i4').astype(np.float32)/2**31,w.getframerate()
    except Exception: pass
    # IEEE float wav
    i=b.find(b'data'); sr=struct.unpack('<I',b[24:28])[0]; n=struct.unpack('<I',b[i+4:i+8])[0]
    return np.frombuffer(b[i+8:i+8+n],'<f4').copy(),sr
m=WhisperModel(B+'/model-weights/whisper-large-v3-turbo',device='cpu',compute_type='int8',cpu_threads=6)
def asr(p):
    x,sr=rd(p)
    if x.ndim>1: x=x.mean(1)
    t=np.arange(0,len(x)/sr,1/16000); x=np.interp(t,np.arange(len(x))/sr,x).astype(np.float32)
    s,_=m.transcribe(x,language='en',temperature=0.0); return ' '.join(x.text.strip() for x in s)
out={}
for tag,a,b in [('S2 base vs snake',O+'/s2-base/output.wav',O+'/s2-snake/output.wav'),('D3 f02 base vs snake',O+'/d3-base-f02-s7.wav',O+'/d3-snake-f02-s7.wav'),('D3 f05 base vs snake',O+'/d3-base-f05-s7.wav',O+'/d3-snake-f05-s7.wav')]:
    x,sr=rd(a); y,_=rd(b); n=min(len(x),len(y)); d=np.abs(x[:n]-y[:n])
    r=dict(samples=[len(x),len(y)],max_abs=float(d.max()),mean_abs=float(d.mean()),rms_ref=float(np.sqrt((x**2).mean())),peak_ref=float(np.abs(x).max()))
    r['asr_base']=asr(a); r['asr_snake']=asr(b); r['asr_equal']=r['asr_base']==r['asr_snake']
    out[tag]=r; print(tag,json.dumps(r),flush=True)
