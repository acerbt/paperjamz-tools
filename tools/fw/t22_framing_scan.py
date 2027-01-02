"""Round 10b: hidden framing (fixed fields at a fixed stride, like the ADPCM frame header) in the stored firmware?
Read-only, statistics only.  Bit bias per byte column for strides (multiples of 4, up to 1100 bytes) with the known unmixed bit 0 of bytes 0 and 2
of each word masked out; the first block is the positive control (ADPCM, unmasked), the shuffled max z is the control for the rest.
A z above the shuffled max at any stride would be a candidate framing; none is expected or seen for the firmware."""
import numpy as np, sys
import os; sys.path.insert(0,os.path.dirname(__file__)); sys.path.insert(0,os.path.join(os.path.dirname(__file__),'..','..'))
import fwload
from paperjamz import adpcm
I=fwload.load_images(); rng=np.random.default_rng(3)
MASK=False
def scan(a, smax=1100):
    out={}
    for s in range(2,smax):
        n=len(a)//s
        if n<24: break
        m=np.unpackbits(a[:n*s].reshape(n,s),axis=1).reshape(n,s,8).mean(0)   # (s,8)
        z=np.abs(m-0.5)*2*np.sqrt(n)
        if MASK and s%4==0: z[0::4,7]=0; z[2::4,7]=0
        out[s]=(z.max(), int(z.argmax()//8), int(z.argmax()%8))
    return out
def top(o,k=6): return sorted(o.items(), key=lambda kv:-kv[1][0])[:k]
pcm=[int(9000*np.sin(i*0.03)+2000*np.sin(i*0.31)) for i in range(40000)]
pos=np.frombuffer(adpcm.encode_frames(pcm),np.uint8)[:24000]
print("positive control (ADPCM)", [(s,round(v[0],1),v[1:]) for s,v in top(scan(pos))])
MASK=True
for k in ['pjf_g_b4','pjf_d_b4','pjf_m_b4','flash_b2']:
    a=np.frombuffer(I[k],np.uint8)[4096:28000]
    o={k:v for k,v in scan(a).items() if k%4==0}; sh={k:v for k,v in scan(rng.permutation(a)).items() if k%4==0}
    print(k,[(s,round(v[0],1),v[1:]) for s,v in top(o)],"| shuffled max z %.1f"%max(v[0] for v in sh.values()))
