import cv2, numpy as np, json
F=r"D:\galaxy_toyota_bot\face"
base=cv2.imread(F+r"\assets\path_b\mouths\base.png"); src=cv2.imread(F+r"\portrait\neha_toyota_red_source_1087x1447.jpeg")
s=cv2.SIFT_create(6000,contrastThreshold=0.01)
g=lambda x:cv2.cvtColor(x,cv2.COLOR_BGR2GRAY)
pts=json.load(open(F+r"\assets\prepared\face.json"))["points"]; cy=pts["chin"][1]
m=np.zeros(base.shape[:2],np.uint8); m[60:int(cy)+5,190:450]=255
k1,d1=s.detectAndCompute(g(base),m); k2,d2=s.detectAndCompute(g(src),None)
mt=[a for a,b in cv2.BFMatcher().knnMatch(d1,d2,k=2) if a.distance<.75*b.distance]
A=np.float32([k2[x.trainIdx].pt for x in mt]); B=np.float32([k1[x.queryIdx].pt for x in mt])
M,inl=cv2.estimateAffinePartial2D(A,B,ransacReprojThreshold=2)
M2,inl2=cv2.estimateAffine2D(A,B,ransacReprojThreshold=2)
print(len(mt),int(inl.sum()),int(inl2.sum())); print(M); print(M2)
up=2; W=640*up; H=852*up
MM=M2*up
al=cv2.warpAffine(src,MM,(W,H),flags=cv2.INTER_AREA,borderMode=cv2.BORDER_REPLICATE)
cv2.imwrite("al2x.png",al); a1=cv2.resize(al,(640,852),interpolation=cv2.INTER_AREA); cv2.imwrite("al.png",a1)
np.save("M.npy",M2)
box=(slice(130,430),slice(210,430)); d=np.abs(a1.astype(float)-base)[box]; print("face diff mean",d.mean())
# corners of src in base frame
c=np.array([[0,0,1],[1087,0,1],[0,1447,1],[1087,1447,1]]).T; print((M2@c).T)
cv2.imwrite("cmp.png",np.hstack([base,a1,cv2.convertScaleAbs(cv2.absdiff(base,a1),alpha=3)]))
