"""order.py <batch> <i>..  -> upload aud/a<i>.mp3 and write the HeyGen order (one prompt per answer, style from the approved a0 take)"""
import sys,subprocess,os
SP=r'C:\Users\Galaxy\AppData\Local\Temp\claude\s\786568148897\scratchpad'; PY=sys.executable
ST='She starts in a calm still pose with lips closed, then speaks politely and warmly to one customer, soft friendly smile, relaxed natural mouth movements, small natural nods and slight head tilts, eyebrows lifting gently on the key words, steady kind eye contact, normal quick blinks. '
EN=' Chin stays level, the head never tips back, nothing exaggerated. She ends with hands down and lips closed in the same calm starting pose.'
ASK='One open palm rises to upper chest height while she explains and lowers again; on the final question she tilts her head slightly and smiles, inviting an answer.'
P={'price':'One flat hand rises to upper chest height as she gives the price, a small confident nod on the numbers; on the final question she tilts her head slightly and smiles.',
'about':'She introduces a car she likes, bright interested eyes, one open palm presented towards the viewer at upper chest height, an encouraging nod; on the final question she smiles.',
'book':'Helpful and ready, a clear small yes nod at the start, one open palm offered towards the viewer, attentive look on the question.',
'place':'She gives directions, one hand points softly to the side at upper chest height, then an open palm; attentive look on the final question.',
'info':'She explains reassuringly, both open palms rise gently at chest height and lower again, small reassuring nods.',
'sorry':'Sincere concern from the very first word, inner eyebrows slightly raised, soft caring eyes, no smile, one slow understanding nod, one hand briefly on her chest.',
'happy':'Pleased and grateful, a warm smile grows, eyebrows lift, one polite small bow of the head.'}
K={1:'book',2:'place',4:'book',3:'info',25:'info',26:'info',27:'info',28:'info',29:'place',31:'info',22:'info',30:'sorry',32:'happy',**{i:'price' for i in (0,6,8,10,12,14,16,18)},**{i:'about' for i in (5,7,9,11,13,15,17,21)}}
b,ids=sys.argv[1],[int(x) for x in sys.argv[2:]]
o=subprocess.run([PY,SP+r'\hg.py']+[f'a{i}' for i in ids],capture_output=True,text=True).stdout; A=dict(l.split()[:2] for l in o.strip().splitlines()); assert all(len(v)==32 for v in A.values()) and len(A)==len(ids),o
t=f'Use the HeyGen connector. First read the account\'s remaining credits. Then call create_video_from_avatar exactly {len(ids)} times (never retry an accepted one). Common: avatarId b16fdc313b6a4e1a84572df771e65811, aspectRatio 9:16, resolution 1080p, removeBackground true, outputFormat webm, engine {{"type":"heygen-avatar-6","motion_expressiveness":"default"}}.\n'
for n,i in enumerate(ids,1): t+=f'{n}) title a{i}, audioAssetId {A[f"a{i}"]}, motionPrompt: {ST}{P[K[i]]}{EN}\n'
open(SP+f'\\{b}.txt','w',encoding='utf-8').write(t+'Print only one JSON object {title: video_id, ..., "credits_before": number} plus any errors.\n'); print(len(ids),'ordered in',b)
