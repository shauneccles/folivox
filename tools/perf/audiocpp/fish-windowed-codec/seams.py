
import numpy as np, soundfile as sf, sys
a,_=sf.read(sys.argv[1]); b,_=sf.read(sys.argv[2]); d=np.abs(a-b)
W=64*2048
idx=np.argsort(d)[-10:][::-1]
print('top diffs (sample, diff, offset in 64-frame window, |a|):')
for i in idx: print(i, round(float(d[i]),5), i%W, round(float(abs(a[i])),4))
# per-window rms diff vs within-window position: near seams (first 2048 samples of a window) vs rest
pos=np.arange(len(d))%W
print('rms diff near seams (first frame of each window):', float(np.sqrt(np.mean(d[pos<2048]**2))), 'elsewhere:', float(np.sqrt(np.mean(d[pos>=2048]**2))))
print('peak |a|', float(np.abs(a).max()))
