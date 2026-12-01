"""Render two editable white-background SVG comparisons from published CSVs."""
from html import escape
from pathlib import Path
import pandas as pd

HERE=Path(__file__).resolve().parent
RESULTS=HERE/"results"
OUT=HERE/"figures"
PALETTE=("#1f618d","#bb5c19","#56866a","#756b88")


class Figure:
    def __init__(self,width,height):
        self.markup=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
                     f'<rect width="{width}" height="{height}" fill="white"/>']
    def txt(self,x,y,value,size=16,anchor="start",ink="#202936"):
        self.markup.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-family="Arial, Noto Sans CJK SC, sans-serif" font-size="{size}" fill="{ink}">{escape(str(value))}</text>')
    def rect(self,x,y,w,h,fill="none",stroke="none"):
        self.markup.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" stroke="{stroke}"/>')
    def line(self,x,y,x2,y2,color="#a4aab1"):
        self.markup.append(f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{color}"/>')
    def save(self,name):
        (OUT/name).write_text("\n".join(self.markup+["</svg>"]),encoding="utf-8")


def comparison():
    t=pd.read_csv(RESULTS/"T3-1分窗与弱格.csv")
    t=t.query("group == 'all' and support == 'common' and window == '0.2-2s'")
    fig=Figure(1220,580)
    axes=[(132,"rmse","(a) RMSE (raw)",16,4),(737,"p95","(b) Absolute-error P95 (raw)",32,8)]
    keys=(("trial","Whole trial"),("speed","Speed"),("position","Position"),("session","Session"))
    for x,col,title,lim,step in axes:
        fig.txt(x,42,title,20)
        for tick in range(0,lim+1,step):
            mark=x+455*tick/lim
            fig.line(mark,68,mark,478,"#dce2e8")
            fig.txt(mark,504,tick,15,"middle")
        fig.rect(x,68,455,410,stroke="#515c69")
        for row,(scheme,label) in enumerate(keys):
            y=80+row*100
            fig.txt(x-10,y+41,label,16,"end")
            for j,model in enumerate(("SPL","R1","R2","R3")):
                v=float(t.loc[t.scheme.eq(scheme)&t.model.eq(model),col].iloc[0])
                fig.rect(x,y+j*19,455*v/lim,13,PALETTE[j])
                fig.txt(x+455*v/lim+6,y+j*19+11,f"{v:.2f}",13)
    for j,label in enumerate(("SPL","R1","R2","R3")):
        x=410+j*100
        fig.rect(x,536,22,13,PALETTE[j])
        fig.txt(x+28,548,label,15)
    fig.save("HOLD留出误差.svg")


def coverage():
    t=pd.read_csv(RESULTS/"T3-2失效归因.csv")
    t=t.query("scope == 'motion' and group == 'all'")
    fig=Figure(1200,485)
    fig.txt(55,43,"Frozen T1 strict movement coverage by exclusive gate",23)
    categories=(
        ("Valid",(), "#24638b"),
        ("F1 position",("outside_F1_position",),"#c06b2d"),
        ("Startup / speed",("startup_or_near_zero","outside_F1_speed"),"#6b9477"),
        ("Short ramp",("short_ramp",),"#7d658f"),
        ("Acceleration / window agreement",("acceleration_baseline","dual_window_inconsistent","S2_acceleration"),"#c99d51"),
        ("Other gates",("clock_or_derivative","S2_missing_history","S2_outside_F1_speed","replay_quality_gate","joint_support_unclassified"),"#89939c"),
    )
    origin,width=200,935
    for i in range(6):
        x=origin+width*i/5
        fig.line(x,82,x,315,"#d9e0e7")
        fig.txt(x,342,f"{i*20}%",15,"middle")
    fig.rect(origin,82,width,233,stroke="#515c69")
    for i,name in enumerate(("D-EXT","E02","APP-01")):
        q=t.loc[t.dataset.eq(name)].set_index("reason")
        total=int(q.total.iloc[0])
        accepted=int(q.strict.iloc[0])
        y=103+i*70
        x=origin
        fig.txt(origin-15,y+25,name,17,"end")
        for text,keys,color in categories:
            value=int(q.loc[list(keys),"exclusive"].sum()) if keys else accepted
            span=width*value/total
            fig.rect(x,y,span,34,color)
            x+=span
        fig.txt(origin+8,y+24,f"{accepted:,}/{total:,}",15,ink="white")
    for j,(text,_,color) in enumerate(categories):
        x=200+(j%3)*310
        y=390+(j//3)*39
        fig.rect(x,y-13,22,13,color)
        fig.txt(x+29,y,text,15)
    fig.save("T1运动严格覆盖.svg")


if __name__=="__main__":
    OUT.mkdir(exist_ok=True)
    comparison()
    coverage()

