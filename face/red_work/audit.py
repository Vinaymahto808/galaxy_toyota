"""audit.py: typical conversations through /chat (no voice, no credits): which replies are filmed (first sentence starts a take)"""
import json,urllib.request,re
B='http://127.0.0.1:4002'
def post(p,d):
    return urllib.request.urlopen(urllib.request.Request(B+p,data=json.dumps(d).encode(),headers={'Content-Type':'application/json','Origin':B}),timeout=60)
L=json.load(open('../assets_red/prepared/clips_neha_lp/hg_lib.json',encoding='utf-8')); bare=lambda t:re.sub(r'^ji ','',re.sub(r'[\W_]+',' ',t.lower()).strip())
C=[["Gaadi ki price jaanni hai","Fortuner","On road price kitni hai","Test drive book karni hai"],["Gaadi ki price jaanni hai","Hyryder","EMI kitni banegi"],["Gaadi ki price jaanni hai","Innova Hycross ki","Mileage kitna hai"],["Gaadi ki price jaanni hai","Glanza"],["Gaadi ki price jaanni hai","Innova Crysta"],
["Aapka showroom kahan hai?","Dwarka"],["Aapka showroom kahan hai?","Okhla","Timing kya hai"],["Aapka showroom kahan hai?","Shalimar Bagh"],["Aapka showroom kahan hai?","Azadpur"],["Aapka showroom kahan hai?","Service centre kahan hai"],["Aapka showroom kahan hai?","Phone number do"],["Showroom Moti Nagar"],
["Mere liye kaunsi Toyota sahi rahegi?","Family ke liye","7 seater chahiye"],["Mere liye kaunsi Toyota sahi rahegi?","Budget 15 lakh"],["Mere liye kaunsi Toyota sahi rahegi?","10 lakh tak","Petrol"],["Mere liye kaunsi Toyota sahi rahegi?","SUV chahiye"],["Mere liye kaunsi Toyota sahi rahegi?","City me chalani hai"],
["Mujhe car service book karni hai","Innova","Dwarka","Kal"],["Mujhe car service book karni hai","Glanza"],["Mujhe car service book karni hai","Fortuner"],["Mujhe test drive book karni hai","Fortuner","Kal"],["Mujhe test drive book karni hai","Hyryder"],["Mujhe test drive book karni hai","Glanza"],["Mujhe test drive book karni hai","Innova Hycross"],
["Fortuner ke baare me batao","Haan test drive book karo"],["Fortuner ke baare me batao","Mileage kitna hai","Kitne seater hai"],["Fortuner dikhao"],["Toyota ki kaun kaun si gaadiyan hain"],["Car ke model batao"],["Hyryder ke variants batao"],["Sabse sasti car kaunsi hai"],["Land Cruiser ki price kya hai"],["Hilux ki price kya hai"],["Camry ki price kya hai"],["Ebella ki price kya hai"],["Innova ki price kya hai"],["Vellfire ki price"],["Legender ki price"],["Fortuner aur Innova Hycross me kaunsi acchi hai"],["Hyryder CNG me milti hai"],["7 seater car kaunsi hai"],["Automatic car batao"],["Delivery kab milegi"],["Insurance claim karna hai"],["Insurance renew karna hai"],["Kisi se baat karni hai"],["Brochure bhejo"],["Hello"],["Aap kaun ho"],["Theek hai"],["Haan"],["Nahi"]]
import sys,time
C=C[int(sys.argv[1]):]
out=[]
for c in C:
    time.sleep(13); sid=json.load(post("/session",{"persona":"galaxy-toyota"}))["session_id"]
    for q in c:
        S=[]; ev=''
        for line in post('/chat',{'session_id':sid,'text':q}).read().decode('utf-8').split('\n'):
            if line.startswith('event:'): ev=line[6:].strip()
            elif line.startswith('data:') and ev=='sentence': S.append(json.loads(line[5:]).get('text',''))
        t=' '.join(S)
        b=bare(t); hit=next((k for k,v in L.items() if b.startswith(bare(v[0][0]))),None); out.append({'q':q,'ctx':c[0] if q!=c[0] else '','a':t,'s':S,'hit':hit}); print(('OK  ' if hit else '--  ')+(hit or ''),'|',(c[0][:14]+' > ' if q!=c[0] else '')+q,'|',t[:230],flush=True)
json.dump(out,open('t/audit2.json','w',encoding='utf-8'),ensure_ascii=False,indent=1); print(sum(1 for o in out if o['hit']),'of',len(out))
