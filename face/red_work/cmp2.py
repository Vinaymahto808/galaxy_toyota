import stream as s,clips as c,numpy as np,cv2
for p in ['m3_listen_a','hv2_m3_listen_a']:
    import itertools
    f=next(itertools.islice(s.reader(f'../assets/prepared/clips_neha_lp/{p}.webm',4),60,61))
    a=s.flat(c.dress(f,c.flows([f])[0])); b=s.flat(s.dress(f,s.fl(f)))
    tl=lambda q:[next(itertools.islice(s.reader(q,4),60,61))]
    print(p,'new vs full-res method',np.abs(a.astype(int)-b).mean(),'vs old render',np.abs(s.flat(tl('t/listen_a.webm')[0]).astype(int)-a).mean())
    cv2.imwrite(f't/c_{p}.jpg',np.hstack([s.flat(f),b]))
