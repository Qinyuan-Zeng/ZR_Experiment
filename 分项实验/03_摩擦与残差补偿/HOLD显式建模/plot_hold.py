"""Render a compact overview of the candidate and ablation metrics."""
from pathlib import Path

import pandas as pd
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent / "结果"
FONT = Path("C:/Windows/Fonts/arial.ttf")
COLOR = ("#64748b", "#2563eb", "#db7c20", "#2d8464")


def font(size):
    return ImageFont.truetype(str(FONT), size) if FONT.exists() else ImageFont.load_default(size=size)


def panel(draw, top, title, groups, labels, ymax, threshold=None):
    left, right = 117, 1440
    y0, bottom = top + 80, top + 315
    draw.text((55, top), title, font=font(29), fill="#152337")
    draw.text((56, top+37), "RMSE (raw)", font=font(20), fill="#485870")
    step = 10
    for tick in range(0, ymax+1, step):
        y = bottom-(bottom-y0)*tick/ymax
        draw.line((left,y,right,y),fill="#d9e3ed",width=1)
        draw.text((69,y-10),str(tick),font=font(19),fill="#485870")
    if threshold is not None:
        y = bottom-(bottom-y0)*threshold/ymax
        draw.line((left,y,right,y),fill="#a64949",width=2)
        draw.line((475,bottom+62,511,bottom+62),fill="#a64949",width=2)
        draw.text((520,bottom+52),"RMSE threshold: 12 raw",font=font(18),fill="#a64949")
    spacing = (right-left)/len(groups)
    for index,(name,values) in enumerate(groups):
        center = left + spacing*(index+.5)
        width = min(58,spacing/(len(labels)+1))
        for j,v in enumerate(values):
            x = center+(j-len(labels)/2)*width+2
            y = bottom-(bottom-y0)*v/ymax
            draw.rectangle((x,y,x+width-4,bottom),fill=COLOR[j])
            draw.text((x+width/2,y-12),f"{v:.1f}",anchor="mm",font=font(16),fill="#26364a")
        draw.text((center,bottom+25),name,anchor="mm",font=font(20),fill="#152337")
    for i,name in enumerate(labels):
        x=left+i*86
        draw.rectangle((x,bottom+53,x+16,bottom+69),fill=COLOR[i])
        draw.text((x+22,bottom+52),name,font=font(18),fill="#26364a")


def main():
    cv = pd.read_csv(ROOT/"候选验证.csv")
    ab = pd.read_csv(ROOT/"消融指标.csv")
    keys=("H0","H1","H2","H3")
    groups=[]
    for split in ("D_oof","D_16k","H_all"):
        data = cv.loc[cv.split.eq(split)&cv.support.eq("common")].set_index("model")
        groups.append((split,[data.at[k,"rmse"] for k in keys]))
    canvas = Image.new("RGB",(1500,900),"#ffffff")
    draw=ImageDraw.Draw(canvas)
    panel(draw,32,"A. Development and position holdout",groups,keys,30)
    keys=("M0","M1","M2","M3")
    groups=[]
    for dataset,group,label in (("H","all","H"),("E02","all","E02"),("APP01","all","APP-01"),
                                ("APP01","condition:P1","APP P1"),("APP01","condition:P8","APP P8")):
        data=ab.loc[ab.dataset.eq(dataset)&ab.group.eq(group)&ab.window.eq("0.2-2s")&
                    ab.transition_ms.eq(100)&ab.support.eq("common")].set_index("model")
        if not data.empty:
            groups.append((label,[data.at[k,"rmse"] for k in keys]))
    panel(draw,450,"B. HOLD 0.2-2 s on common valid samples",groups,keys,80,threshold=12)
    canvas.save(ROOT/"HOLD验证与消融.png")


if __name__ == "__main__":
    main()
