"""Mouth grid v2: 4 width rows (spread .. round) x 29 openings, morphed both ways, jaw line included (wide mask: the calm takes allow it)."""
from bank import *
NR=4
def mask2():
    y,x=np.mgrid[0:BH,0:BW].astype(np.float32); X=x+BX; Y=y+BY
    up=np.clip((Y-336)/15,0,1); dn=np.clip((496-Y)/26,0,1); hw=np.interp(Y,[320,350,400,440,470,500],[58,76,90,86,70,54]); sd=np.clip((hw-np.abs(X-316))/18,0,1)
    m=up*dn*sd; return cv2.GaussianBlur(m*m*(3-2*m),(0,0),2)
if __name__=='__main__':
    K=keys(); dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); c=lambda i:K[i][BY:BY+BH,BX:BX+BW]; R=[]
    for r in ROWS:
        cells=[c(r[0])]
        for a,b in zip(r,r[1:]): cells+=[mix(c(a).copy(),c(b).copy(),k/SUB,dis) for k in range(1,SUB)]+[c(b)]
        R.append(cells)
    G=[[R[0][j] if k==0 else R[1][j] if k==NR-1 else mix(R[0][j].copy(),R[1][j].copy(),k/(NR-1),dis) for j in range(29)] for k in range(NR)]
    np.save('t/grid2.npy',np.array(G).clip(0,255).astype(np.uint8)); m=mask()[...,None]*255
    A=np.vstack([np.hstack([np.dstack([x,m]) for x in r]) for r in G]).clip(0,255).round().astype(np.uint8); cv2.imwrite(r'..\assets_red\path_b\mouths\hg_mouths2.webp',A,[cv2.IMWRITE_WEBP_QUALITY,90]); print(A.shape)
    cv2.imwrite('t/bank.jpg',np.vstack([np.hstack([cv2.resize(G[k][j],(186,159)) for j in range(0,29,3)]) for k in range(NR)]))
