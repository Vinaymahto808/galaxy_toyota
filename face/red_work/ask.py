import json,urllib.request,sys
Q=sys.argv[2:] ; B=f"http://127.0.0.1:{sys.argv[1]}"
def post(p,b):
    r=urllib.request.urlopen(urllib.request.Request(B+p,data=json.dumps(b).encode(),headers={"Content-Type":"application/json"}),timeout=40); return r.read().decode('utf-8','replace')
for q in Q: print('Q',q,'\n  TOOL',post('/rt/tool',{"session_id":"libtest","name":"toyota_answer","arguments":{"query":q,"question":q}})[:900])
