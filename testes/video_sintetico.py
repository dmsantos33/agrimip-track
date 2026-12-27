# video sintetico: 2 placas brancas com disco verde e 3 "insetos" escuros cada
import cv2, numpy as np, sys
def gerar(caminho, n=240, fps=30, seed=1, ruido=0):
    # ruido > 0: quantas manchas redondas (nao inseto) aparecem por placa em cada quadro
    rng=np.random.default_rng(seed)
    rng_r=np.random.default_rng(1000+seed)
    W,H=960,540
    placas=[(260,270,200),(700,270,200)]
    base=np.full((H,W,3),(140,140,140),np.uint8)
    for (x,y,r) in placas:
        cv2.circle(base,(x,y),r,(245,245,245),-1); cv2.circle(base,(x,y),r,(90,90,90),3)
        cv2.circle(base,(x,y),55,(60,150,60),-1)
    ins=[]
    for (x,y,r) in placas:
        ins.append([x-120,y-60,1.5,0.8])     # anda
        ins.append([x+110,y+90,0.0,0.0])     # parado fora do disco
        ins.append([x+10,y-10,0.0,0.0])      # parado no disco
    vw=cv2.VideoWriter(caminho,cv2.VideoWriter_fourcc(*'mp4v'),fps,(W,H))
    for k in range(n):
        f=base.copy()
        for i,(px,py,vx,vy) in enumerate(ins):
            cx,cy,_=placas[i//3]
            if vx or vy:
                px+=vx; py+=vy
                if (px-cx)**2+(py-cy)**2>170**2: vx,vy=-vx,-vy; px+=2*vx; py+=2*vy
                ins[i]=[px,py,vx,vy]
            cv2.ellipse(f,(int(px),int(py)),(6,3),20,0,360,(25,25,25),-1)
        for (cx,cy,_r) in (placas if ruido else []):
            for _ in range(ruido):
                ang,d=rng_r.uniform(0,6.283),rng_r.uniform(70,160)
                cv2.circle(f,(int(cx+d*np.cos(ang)),int(cy+d*np.sin(ang))),4,(70,70,70),-1)
        f=np.clip(f.astype(int)+rng.integers(-2,3,f.shape),0,255).astype(np.uint8)
        vw.write(f)
    vw.release()
def posicoes(n):
    """Posicao (x, y) dos 6 insetos em cada quadro de 0 a n-1, igual a gerar()."""
    placas=[(260,270,200),(700,270,200)]
    ins=[]
    for (x,y,r) in placas:
        ins.append([x-120,y-60,1.5,0.8]); ins.append([x+110,y+90,0.0,0.0]); ins.append([x+10,y-10,0.0,0.0])
    saida=[]
    for k in range(n):
        for i,(px,py,vx,vy) in enumerate(ins):
            cx,cy,_=placas[i//3]
            if vx or vy:
                px+=vx; py+=vy
                if (px-cx)**2+(py-cy)**2>170**2: vx,vy=-vx,-vy; px+=2*vx; py+=2*vy
                ins[i]=[px,py,vx,vy]
        saida.append([(int(p[0]),int(p[1])) for p in ins])
    return saida
if __name__=="__main__": gerar(sys.argv[1], int(sys.argv[2]) if len(sys.argv)>2 else 240)
