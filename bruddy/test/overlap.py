"""Measure how far his board cuts into him, and he into it, in any picture. testguard: not-an-entry-point

The same shader draws the picture, with another ending. Down each pixel it steps through the board, and asks his body how
deep inside him that spot is. So builds, clothes, the hat and every blend are measured exactly as they are drawn.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "bruddy/src") not in sys.path:
    sys.path.insert(0, str(ROOT / "bruddy/src"))
import cairo
import actor
import figure
from figure import conjure, source

PARTS = "body", "hands", "cloth", "head", "feet", "order"
SCALE = 16.
STEP = .5
ENDING = """
void main(){
 vec2 p=(pixel-view.xy)*vec2(view.z,-1.)/u[0].w;
 p.x-=u[5].w;
 color=vec4(0);
 int scene=int(u[16].w);
#ifdef HAT
 dressUp();
#endif
 if(scene==1||scene==3||scene==6)board(p);
 if(!boardOn)return;
 vec2 span=vec2(1e3,-1e3);
 if(!passes(p,boardAt,boardFrame*boardShow,vec3(-55,-11,-18),vec3(55,4,18),span))return;
 float skin=0.,hands=0.,cloth=0.,feet=0.,head=0.,order=0.,seen=-1e3,him=-1e3;
 float ball=sq(radius)-sq(p.x-center.x)-sq(p.y-center.y);
 float glass=ball>0.?sqrt(ball):-1e3;
 for(float z=max(span.y,31.);z>min(span.x,-31.);z-=STEP){
   vec3 s=vec3(p,z);
   solids(s);
   bool face=ball>0.&&him<-1e2&&seen<-1e2;      // only there does it matter which of them we see first
   if(boardD>0.&&!face){z-=max(0.,.8*boardD-STEP);continue;}
   float b=body(s);
   if(b<0.&&him<-1e2)him=z;
   if(boardD>0.)continue;
   if(seen<-1e2)seen=z;
   float deep=-bare,palm=1e3,sole=1e3;
   if(-garb>deep)cloth=max(cloth,-garb);
   for(int i=6;i<16;i+=5){
     palm=min(palm,length(s-vec3(u[i+4].w,u[i+3].w,u[i+2].w))-u[5].y);
     vec3 q=s-u[i+2].xyz;
     vec2 to=i==6?frame[0].xy:frame[0].zw;
     sole=min(sole,(length((q-vec3(to.x,0,to.y))/vec3(8.98,5.5,8.98))-1.)*5.5);
   }
   if(palm<2.)hands=max(hands,deep);
   else if(sole<.8)feet=max(feet,deep);
   else skin=max(skin,deep);
   head=max(head,radius-length(s-vec3(center,0)));
 }
 // The ball is a flat picture. A board that is nearer than the glass has to be drawn over it.
#ifndef HAT
 if(seen>-1e2&&glass>-1e2&&seen>him)order=seen-glass;
#endif
 color=(int(gl_FragCoord.x)%2==0?vec4(skin,hands,cloth,head):vec4(feet,max(0.,order),0,0))/SCALE;
}
"""


def shader(hat=False):
    text = source.shader(hat).decode()
    text, _ = text.rsplit("void main(){", 1)
    text = text.replace("float body(vec3 p){", "float bare=100.;\nfloat body(vec3 p){", 1)
    text = text.replace(" garb=100.;\n", " bare=d;garb=100.;\n", 1)
    return (text+ENDING.replace("STEP", str(STEP)).replace("SCALE", str(SCALE))).encode()


class Probe(figure.Renderer):
    """Draws like the real one, and keeps what it measured."""
    found = None

    def open(self):
        real, figure.shader = figure.shader, shader
        try:
            super().open()
        finally:
            figure.shader = real

    def frame(self, ctx, pose, bones, *args, **options):
        paint, conjure.paint = conjure.paint, lambda *a, **k: None
        try:
            image = super().frame(ctx, pose, bones, *args, **options)
        finally:
            conjure.paint = paint
        if image is None:
            raise RuntimeError("the measuring shader did not draw")
        self.found = bytes(image.get_data()), image.get_width(), image.get_height()
        return image

    def deepest(self):
        """The deepest overlap of each part in this picture, and the pixel it is at."""
        data, wide, high = self.found
        out = {}
        for part, start, channel in (("body", 0, 2), ("hands", 0, 1), ("cloth", 0, 0), ("head", 0, 3),
                                     ("feet", 1, 2), ("order", 1, 1)):
            values = data[start*4+channel::8]
            top = max(values)
            spot = values.index(top) if top else 0
            out[part] = top/255*SCALE, (2*(spot % (wide//2)), spot//(wide//2))
        return out


def measure(probe, height, body, *, facing=1, look, sample, density=1):
    actor.render({}, height, body, facing=facing, renderer=probe, look=look, sample=sample, backdrop=.12, density=density)
    return probe.deepest()
