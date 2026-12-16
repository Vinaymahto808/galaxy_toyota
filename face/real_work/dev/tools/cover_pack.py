import json,base64,numpy as np
D='D:/galaxy_toyota_bot/face/real_work/dev/'; J=json.load(open(D+'tools/mouthof2.json')); t={}
for n,R in J.items(): t[n]=base64.b64encode(np.array([[c,dx+32,dy+32,min(255,round(e))] for c,dx,dy,e in R],np.uint8).tobytes()).decode()
json.dump({'v':1,'n':176,'t':t},open(D+'hg_mouthof.json','w'),separators=(',',':')); import os; print(len(t),os.path.getsize(D+'hg_mouthof.json')//1024,'KB')
