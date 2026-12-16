"""hg_lib.json from t/lib/*.json for every answer whose HeyGen take is converted (order = lib_q.txt: the suggested topics first)."""
import json,os,glob,re
P=r'..\assets_red\prepared\clips_neha_lp'+'\\'; out={}
for f in sorted(glob.glob('t/lib/*.json'),key=lambda f:int(re.findall(r'(\d+)\.json',f)[0])):
    i=re.findall(r'(\d+)\.json',f)[0]; J=json.load(open(f,encoding='utf-8'))
    if 'off' in J and os.path.exists(P+f'hg_hd_a{i}.webm'): out['a'+i]=J['off']
json.dump(out,open(P+'hg_lib.json','w',encoding='utf-8'),ensure_ascii=False,separators=(',',':')); print({k:len(v) for k,v in out.items()})
