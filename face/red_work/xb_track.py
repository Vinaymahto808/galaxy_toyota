"""Expression bodies, step 1: head track of the source takes in card space -> t/trx_<name>.npy; prints where the pose is near the calm one."""
import sys; from trk import *; from hd_build import frames,card,SRC
for n in sys.argv[1:]:
    if os.path.exists(f't/trx_{n}.npy') if (os:=__import__('os')) else 0: T=np.load(f't/trx_{n}.npy')
    else:
        T,R=run(cv2.resize(card(f)[:1114],(640,891),interpolation=cv2.INTER_AREA)[list(range(891))+[890]] for f in frames(SRC/f'n_{n}.webm')); np.save(f't/trx_{n}.npy',T)
    c=T@np.array([316,400,1.])-[316,400]; print(n,len(T),'offset of the mouth every 5 frames:',' '.join(f'{i}:{int(x)},{int(y)}' for i,(x,y) in list(enumerate(c))[::5]),flush=True)
