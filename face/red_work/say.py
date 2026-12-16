import sys; sys.path.insert(0,r'D:\galaxy_toyota_bot'); sys.path.insert(0,r'D:\galaxy_toyota_bot\human_bot')
import os; os.environ.update(HUMAN_BOT_TTS_PROVIDER="openai,edge",HUMAN_BOT_OPENAI_VOICE="marin")
from human_bot.llm import client as c
for a in sys.argv[1:]:
    n,e,t=a.split("|"); b=b"".join(c._openai_stream(t,None,e)) if not isinstance(c._openai_stream(t,None,e),bytes) else c._openai_stream(t,None,e)
    open(fr'D:\galaxy_toyota_bot\face\heygen_clips\aud\{n}.mp3','wb').write(b); print(n,len(b))
