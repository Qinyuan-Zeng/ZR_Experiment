"""ZRA-style vertical press assembly, a structural illustration without scale."""
from pathlib import Path
from math import cos, pi, sin

from html import escape
from PIL import Image, ImageDraw, ImageFont

destination=Path(__file__).resolve().parent
dpi=400
w,h=1720,888
scale=w/155
raster=Image.new('RGB',(w,h),'white')
ink=ImageDraw.Draw(raster)
font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',round(dpi*10.1/72))
vectors=[]
def map_point(point):
    return ((point[0]+16)*scale,(78-point[1])*scale)
def coords(points):
    return ' '.join(f'{x:.2f},{y:.2f}' for x,y in points)
def stroke(points,color,width):
    points=list(map(map_point,points))
    ink.line(points,fill=color,width=max(1,round(width*dpi/72)),joint='curve')
    vectors.append(f'<polyline points="{coords(points)}" fill="none" stroke="{color}" stroke-width="{width*dpi/72:.2f}" stroke-linejoin="round"/>')
def dot(p,r,fill,edge=None):
    x,y=map_point(p); r*=scale
    ink.ellipse((x-r,y-r,x+r,y+r),fill=fill,outline=edge,width=2)
    vectors.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r:.2f}" fill="{fill}" stroke="{edge or fill}" stroke-width="2"/>')

def xy(x,y,z):
    return (x+y*.52,z+y*.29)

def poly(vertices,fill,edge='#35434e',width=.65):
    points=[map_point(xy(*p)) for p in vertices]
    ink.polygon(points,fill=fill)
    ink.line(points+[points[0]],fill=edge,width=max(1,round(width*dpi/72)),joint='curve')
    vectors.append(f'<polygon points="{coords(points)}" fill="{fill}" stroke="{edge}" stroke-width="{width*dpi/72:.2f}" stroke-linejoin="round"/>')

def box(x,y,z,w,d,h,colors):
    xx=x+w; yy=y+d; zz=z+h
    front=[(x,y,z),(xx,y,z),(xx,y,zz),(x,y,zz)]
    right=[(xx,y,z),(xx,yy,z),(xx,yy,zz),(xx,y,zz)]
    top=[(x,y,zz),(xx,y,zz),(xx,yy,zz),(x,yy,zz)]
    for face,color in zip((right,front,top),colors):
        poly(face,color)

def line(vertices,color='#697e8a',width=.7):
    stroke([xy(*vertex) for vertex in vertices],color,width)

def cylinder(x,y,z,r,h,colors):
    angles=[2*pi*i/32 for i in range(33)]
    ring=[(x+r*cos(a),y+r*sin(a)) for a in angles]
    for i in range(16,32):
        a,b=ring[i:i+2]
        shade=colors[0] if 20<=i<=27 else colors[1]
        poly([(*a,z),(*b,z),(*b,z+h),(*a,z+h)],shade,shade,.24)
    poly([(*p,z+h) for p in ring],colors[2],colors[1],.65)
    line([(*p,z) for p in ring[16:]],colors[1],.6)

silver=('#b7c4cc','#d6dee4','#e9eff2')
dark=('#17202a','#2a3541','#485765')
box(42,2,0,45,33,4,silver)
box(47,25,4,10,9,58,silver)
box(46,22,57,28,12,5,silver)
poly([(48,22,6),(48,22,28),(60,22,6)],'#9aabb5')
box(52,21,21,17,12,42,dark)
box(53,18,24,13,3,35,('#657789','#3d4f60','#718594'))
for x in (55,63):
    line([(x,17.9,25),(x,17.9,58)],'#a1afbb',.95)
box(51,14,34,18,4,10,dark)
box(55,7,32,11,8,4,silver)
cylinder(60.5,9,26,2.1,6,('#cad6df','#647786','#edf3f6'))
cylinder(60.5,9,20,4.4,6,('#a8bdc9','#516c7a','#e6f0f4'))
cylinder(60.5,9,12,2.5,8,('#bcd0db','#596d7c','#edf5f8'))
box(54,4,4,14,14,3,('#879bad','#aebecb','#cddbe5'))
box(56,6,7,9,8,4,('#446784','#688eae','#a0bccf'))
control=[xy(64.5,8,23),xy(78,5,23),xy(75,11,53),xy(88,16,54)]
points=[]
for j in range(41):
    u=j/40
    weights=((1-u)**3,3*u*(1-u)**2,3*u**2*(1-u),u**3)
    points.append(tuple(sum(p[k]*v for p,v in zip(control,weights)) for k in (0,1)))
stroke(points,'#ba531e',2)
for x,y,z in [(47,6,4),(80,6,4),(79,29,4),(60,14,40),(64,14,40)]:
    dot(xy(x,y,z),.65,'#394b58','white')

for name,to,location in [
    ('垂直直驱模组',(53,18,50),(-10,60)),
    ('柱式测力传感器',(60,5,23),(-13,29)),
    ('压头',(62,9,15),(102,14)),
    ('精密器件与底座',(67,8,8),(102,3)),
]:
    target=xy(*to)
    x,y=location
    right=x>target[0]
    start=x-2 if right else x+36
    stroke([(start,y),((start+target[0])/2,y),target],'#536574',.7)
    dot(target,.56,'#536574')
    px,py=map_point((x,y))
    ink.text((px,py),name,anchor='lm',fill='#29394a',font=font)
    vectors.append(f'<text x="{px:.2f}" y="{py:.2f}" fill="#29394a" dominant-baseline="middle" font-family="Microsoft YaHei" font-size="{font.size}">{escape(name)}</text>')

header=f'<svg xmlns="http://www.w3.org/2000/svg" width="4.3in" height="2.22in" viewBox="0 0 {w} {h}"><rect width="{w}" height="{h}" fill="white"/>'
(destination/'press_module.svg').write_text(header+''.join(vectors)+'</svg>',encoding='utf-8')
raster.save(destination/'press_module.png',dpi=(dpi,dpi))
