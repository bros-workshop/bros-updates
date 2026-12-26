"""Contact-space choreography. Units are pixels at 96 px, with +y up and +z toward the viewer."""
from math import cos, exp, hypot, pi, sin, sqrt
import ctypes as C

from dataclasses import dataclass

from . import stance
@dataclass
class Build:
    ball:float=21.6
    hip:float=28.5
    waist:float=10.7
    thigh:float=5.35
    arm:float=3.95
    palm:float=4.9
    shoulder:float=10.4
    foot:float=1
    athletic:bool=False
    cap_width:float=0.
bodies={'House':Build(),'Skater':Build(athletic=True,cap_width=3.85,arm=3.52,thigh=4.64,palm=4.18,shoulder=15.4)}

def ease(x):
    x=max(0,min(1,x))
    return x*x*(3-2*x)
def pose(t,walk,head,scale,body='House',offset=0):
    b=bodies[body]
    phase=t%1
    a=2*pi*phase
    breath=sin(pi*t/2)
    glance=ease((t-.94)/.21)-ease((t-2.52)/.3)
    follow=ease((t-1.04)/.38)-ease((t-2.62)/.48)
    blink=min(1,abs(t-2.57)/.085,abs(t-3.79)/.074 if walk else 1)
    sway=follow*sin(2.6*(t-1.24))
    hip=b.hip+(-3.1-3.05*cos(2*a-.66) if walk else .25*breath)
    lean=5.9 if walk else .8+follow+.86*sway
    shoulder=hip+20+(.25*sin(2*a) if walk else .88*breath+.51*sway)
    cx=lean+(2.45+.55*sin(2*a-.3) if walk else .9*follow+.72*sway)
    cy=shoulder+96-b.ball-b.hip-20+(.45*sin(2*a-.95) if walk else .42*breath+.8*follow+.68*sway)
    yaw=.49+.035*sin(a) if walk else .17+.33*glance+.018*sway
    roll=-.065+.029*sin(2*a) if walk else .035+.125*follow+.063*sway
    eyeY=.024 if walk else .01+.124*glance+.025*sway
    gain=1+.075*sin(2*pi*t)+.045*sin(5*pi*t)
    data=[[t,walk,head,scale],[cx,cy,b.ball,gain],[yaw,roll,eyeY,ease(blink)],[0,hip,0,b.waist],[lean,shoulder,0,b.arm],[b.thigh,b.palm,b.foot,offset]]
    for s in (1,-1):
        p=(phase+(0 if s==1 else .5))%1
        ang=2*pi*p
        if walk:
            # Heel contact, flat stance, toe pivot, then a low recovery arc.
            r=.42*(1-ease(p/.11))-.82*ease((p-.402)/.16)+1.24*ease((p-.61)/.35)
            f=ease((p-.633)/.367)
            x=20.5-82*p+82*f
            y=5+9.25*sin(pi*max(0,(p-.56)/.44))**1.45
            x+=8*(1-cos(min(r,0)))
            y+=hypot(8.98*sin(r),4.95*cos(r))-4.95+.05*(cos(r)-1)-3.65*sin(r)
            root=(s*1.8,hip,s*5.8)
            ankle=(x,y,s*6)
            dx,dy=x-root[0],y-hip
            d=hypot(dx,dy)
            bend=sqrt(max(0,11.05**2-(d*.5)**2))
            bend=min(11.55,bend)*(.60+.40*ease((p-.48)/.15))
            passage=sin(pi*max(0,(p-.568)/.432))**2
            knee=(root[0]+dx*.5-dy/d*bend+6*passage,hip+dy*.5+dx/d*bend+3*passage,s*6)
            swing=-cos(ang-.21)
            sh=(lean+2.15*swing,shoulder-1.35,s*9)
            elbow=(sh[0]-4.5+9.2*swing,sh[1]-sqrt(14**2-(9.2*swing-4.5)**2),s*12)
            hand=(elbow[0]+2.95+10.25*swing,elbow[1]-sqrt(13.4**2-(2.95+10.25*swing)**2),s*13)
        else:
            r=0
            root=(s*-5.2,hip,s*2.6)
            ankle=(-s*10.4,5,s*4)
            knee=(-s*8,16.4,s*3)
            sh=(lean-s*b.shoulder*.8,shoulder-1.6,s*4.7)
            elbow=(sh[0]-s*(6+.7*breath),sh[1]-11.8,s*5.5)
            hand=(elbow[0]-s*3.6+.7*sin(pi*t/2-.58),elbow[1]-10.7,s*6.9)
        for pt,w in [(root,r),(knee,0),(ankle,0),(sh,0),(elbow,0)]:data.append([*pt,w])
        for j,v in enumerate(hand):data[-1-j][3]=v
    values=(C.c_float*92)(*(v for row in data for v in row))
    values[73]=float(b.athletic)
    values[75]=b.cap_width
    return values


def animate(v,t,name):
    # Keep ankle and palm contacts independent of the upper spine.
    phase=2*pi*t/(4 if name in ('idle','moves') else 3.56)
    b=sin(phase-.35)
    seated=name=='sit'
    rest=name in ('idle','moves')
    shift=2.15*sin(phase-.45) if rest else 0
    sway=.74*sin(phase-.88)
    if seated:
        sway+=2.45*sin(2.2*t+.3)*v[65]
        glance=(.5-.5*sin(2.43*t))*v[65]
        v[8]-=.32*glance
        v[9]+=.13*glance
        v[10]+=.13*glance
    v[12]+=shift
    v[16]+=sway+.48*shift
    v[17]+=.84*b
    v[4]+=.72*sway+.32*shift
    v[5]+=.65*b
    for j,s in enumerate((1,-1)):
        i=24+j*20
        v[i]+=shift
        v[i+4]+=.56*shift
        v[i+12]+=sway+.54*shift-s*.68*b
        v[i+13]+=1.04*b+s*.32*sin(phase+.4)
        v[i+16]+=.52*sway+.51*shift+.81*sin(phase-.44+s*.48)
        v[i+17]+=.72*b
        free=1-v[65]
        v[i+19]+=free*(1.18*sin(phase-1.1+s*.64)+.49*shift+.5*sway)
        v[i+15]+=free*.62*sin(phase-.39+s*.63)
    return v


def mix(a,b,f):
    if isinstance(a,(list,tuple)):
        return [mix(x,y,f) for x,y in zip(a,b)]
    return a+(b-a)*f

def setlimb(v,j,root,knee,ankle,angle,shoulder,elbow,hand,f=1):
    i=24+j*20
    row=[*root,angle,*knee,0,*ankle,hand[2],*shoulder,hand[1],*elbow,hand[0]]
    v[i:i+20]=mix(v[i:i+20],row,f)

def sit(t,head,scale,offset):
    v=pose(t,0,head,scale,offset=offset)
    v[64]=12
    def e(start,end):return ease((t-start)/(end-start))
    dip=e(.16,.48)-e(.49,.76)
    drop=e(.58,1.43)
    settle=e(1.43,1.83)
    brace=e(.42,1.24)
    tuck=e(.38,.95)-e(1.16,1.84)
    glance=e(.12,.4)-e(1.56,2.12)
    blink=e(1.32,1.42)-e(1.44,1.55)
    v[65]=e(1.12,1.34)
    v[1]=e(.48,1.)
    hip=mix(v[13],5.45,drop)-3.35*dip
    chest=hip+20+5.35*drop-3.5*tuck-1.5*(drop-settle)+.54*sin(3*t)*drop
    lean=1+2.6*dip+7*tuck-5.1*drop
    v[12:15]=[-5.8*drop,hip,0]
    v[16:19]=[lean,chest,0]
    v[4:6]=[lean+1+3.6*tuck+2.1*drop,chest+25.6-2*tuck+.42*sin(t*3)]
    v[8:12]=[.21+.1*glance+.14*settle,-.18*glance+.06*sin(2.7*t),-.2*glance-.04*drop,1-blink]
    lively=e(1.8,2.16)
    bob=lively*(2.0*sin(4.4*t-1.4)+.9*sin(6.8*t))
    v[5]+=bob
    v[17]+=bob
    chest+=bob
    for j,s in enumerate((1,-1)):
        i=24+j*20
        lift=e(.53+.16*j,1.21+.16*j)
        hang=e(.99+.12*j,1.55+.12*j)
        swing=sin(5.4*(t-1.66)+j*2.7)*exp(-.18*max(0,t-1.67))
        swing+=lively*(1.15*sin(4.2*t+2.5*j)+.48*sin(6.3*t+j))
        root=(-5*s+1-5*drop,hip,3+s*2)
        knee=(-8*s+12.1*drop+5*tuck,mix(16.4,5.7+2.5*j,drop)+2*tuck,3*s+10*drop)
        footx=mix(-s*10.4,11.6-8.15*s+5.14*swing,lift)+6*(lift-hang)
        ankle=(footx,5+1.3*(lift-hang)-16.55*hang+hang*(4.15*j+2.12*swing**2),s*4+13*lift)
        sh=(lean-s*8.4,chest-1.6,s*4.7)
        el=(lean*.72-s*(16.2+3*tuck),mix(chest-13,16.4,brace),s*6)
        hand=(-25.5 if not j else 13.6,2.65,s*6)
        setlimb(v,j,root,knee,ankle,(.12+.18*swing)*hang+.24*(lift-hang),sh,el, mix([v[i+19],v[i+15],v[i+11]],hand,brace),e(.25,.62))
    return v

def keypose(t,name,head,scale,offset=0):
    if name=='idle':
        v=pose(t,0,head,scale,offset=offset)
        # A small bow with the hands tucked behind his back.
        lean=ease((t-.66)/.77)-ease((t-2.46)/.82)
        tuck=ease((t-.43)/.74)-ease((t-2.74)/.81)
        v[4]+=7.3*lean
        v[5]-=4.5*lean
        v[8]-=.25*lean
        v[9]-=.24*lean
        v[10]-=.17*lean
        v[16]+=5.2*lean
        v[17]-=2.65*lean
        v[12]-=2.2*lean
        for j,s in enumerate((1,-1)):
            i=24+j*20
            v[i]-=2.2*lean
            v[i+12]+=5.2*lean
            v[i+13]-=2.65*lean
            v[i+16]=mix(v[i+16],-s*12.3-1.7,tuck)
            v[i+17]+=1.8*tuck
            v[i+18]-=9*tuck
            v[i+19]=mix(v[i+19],-s*3.1-3,tuck)
            v[i+15]+=6*tuck
            v[i+11]=mix(v[i+11],-13.8,tuck)
        return v
    if name=='moves':
        v=pose(t,0,head,scale,offset=offset)
        v[76:80]=[t,0,0,1]
        flash=exp(-((t-4.76)/.23)**2)
        gust=exp(-((t-2.69)/.39)**2)
        v[7]+=.47*exp(-((t-.38)/.18)**2)+.19*gust+1.05*flash
        v[4]+=2.1*gust
        v[5]+=1.7*flash
        v[9]-=.11*gust
        return v
    if name=='sack':
        return sack(t,head,scale,offset)
    if name=='sit':return sit(t,head,scale,offset)
    return pose(t,int(name=='walk'),head,scale,offset=offset)

def evaluate(t,name,head,scale,offset=0,body="House"):
    v=animate(keypose(t,name,head,scale,offset),t,name)
    return apply_build(v,body)

def apply_build(v,body):
    build=bodies[body]
    v[73]=float(build.athletic)
    v[75]=build.cap_width
    if build.athletic:
        v[19]=build.arm
        v[20]=build.thigh
        v[21]=build.palm
        # Move arm roots and elbows along the build's shoulder axis.
        dx, dz=v[56]-v[36], v[58]-v[38]
        w=hypot(dx,dz)
        w=max(.001,w)
        reach=build.shoulder-10.4
        for i,sign in [(24,-1),(44,1)]:
            v[i+12]+=sign*reach*dx/w
            v[i+14]+=sign*reach*dz/w
            v[i+16]+=sign*.81*reach*dx/w
            v[i+18]+=sign*.65*reach*dz/w
            v[i]+=sign*1.05*(1-v[1])
            v[i+1]+=1.95*(1-v[65])
            v[i+5]+=.73*(1-v[65])
    return v



def distance(t):
    """How far the pushing foot is made for. A ride of any other length moves it by the difference."""
    def ramp(t,d):
        h=max(0,min(1,t/d))
        return d*h**3*(1-.5*h)+max(0,t-d)
    return 72*ramp(t-.66,.62)+21*ramp(t-2.13,.48)

def board(t,head,scale,offset,side=1):
    """A push, a second one, then a long glide standing sideways. side is 1 with his toes toward us, -1 with his back."""
    v=pose(t,1,head,scale,offset=offset)
    def e(a,b):return ease((t-a)/(b-a))
    real=t
    second=e(1.74,2.23)-e(2.51,3.02)
    dip=e(1.71,2.08)-e(2.33,2.81)
    look=e(3.03,3.50)-e(3.98,4.44)
    bump=exp(-((t-3.17)/.146)**2)+.87*exp(-((t-4.48)/.145)**2)
    back=e(1.69,2.08)-e(2.51,2.96)
    t-=min(1.08,max(0,t-2.3))
    load=e(.12,.67)-e(.83,1.43)
    kick=e(.67,1.24)-e(1.39,1.96)
    glide=e(1.30,1.93)
    lift=e(1.31,1.54)-e(1.55,1.9)
    load+=.57*dip
    kick+=.85*second
    # He turns to face ahead for a push, and sideways again to ride.
    down=max(1-e(1.44,1.94),back)
    across=glide*(1-.75*back)
    lean=2+7*load+4.2*kick+.97*glide-4*look
    hip=27.9+9.2*glide-4.6*load-2*kick+glide*.85*sin(5*real)-3.8*bump-3.5*second
    dx=5.5-5*across+3.2*load
    sy=hip+19.6-2.5*load+sin(3*t)*.6
    cx=dx+lean*1.46
    v[4:6]=[cx,sy+25-1.7*load]
    v[8:12]=[.4+.07*kick+(.17 if side<0 else 0)*across,.05-.21*load,-.11*(1-glide)+.04*glide, ease(min(abs(t-1.57),abs(t-5.1))/.08)]
    v[8]-=.85*look
    v[9]+=.14*look
    v[10]+=.11*look
    v[12:15]=[dx,hip,down*(2 if side>0 else -11)]
    v[16:19]=[dx+lean,sy,0]
    v[66:69]=[1,1,distance(real)]
    # The pushing foot has a fixed place on the ground until its toe leaves it.
    start=-2.6
    x=mix(start-distance(min(t,1.31)),start-24,e(1.31,1.53))
    r=-1.08*(e(1.08,1.49)-e(1.54,1.88))
    x+=7.9*(1-cos(r))*(1-e(1.31,1.50))
    # Near us it lands beside the board. On the far side it shows under the deck, between the wheels.
    ground=(4.4,20.) if side>0 else (5.4,-28.)
    y=ground[0]+lift*4
    if 1.64<real<2.98:
        contact=-3.5-(distance(min(real,2.46))-distance(2.08))
        x=mix(x,contact,back)
        r-=.92*(e(2.31-(real-t),2.61-(real-t))-e(2.62-(real-t),2.93-(real-t)))
        x+=7.9*(1-cos(r))
    y+=hypot(8.98*sin(r),4.95*cos(r))-4.95+.05*(cos(r)-1)-3.65*sin(r)
    rest,way=stance.planted(stance.BACK,1.42*(1-down),side)
    lifted=9*down*(1-down)*4
    feet=((mix(rest[0],x,down),mix(rest[1],y,down)+lifted,mix(rest[2],ground[1],down)),way),stance.planted(stance.FRONT,.34+.92*across,side)
    for j,s in enumerate((1,-1)):
        aside=down*(2 if side>0 else -11)
        root=(dx-s*mix(3.4,4.6,across),hip,s*mix(5,1.5,across)*side+aside)
        foot,way=feet[j]
        stance.point(v,j,way)
        fx,fy,fz=foot
        kx=(root[0]+fx)*.5+(4.2+3.4*glide-3.7*kick if not j else 8+4.6*load)*(1-across)-s*3.4*across
        ky=(hip+fy)*.5+(-3.9*kick*(side>0) if not j else 5+2*load)
        knee=(kx,ky,mix(fz,(root[2]+fz)*.5+6*side,across))
        sh=(dx+lean-s*mix(4,8,across),sy-1,s*mix(8,3.4,across)*side)
        spread=glide*.88+load*.74+.78*kick
        spread=min(1,spread)
        elbow=(sh[0]-s*(6+8*spread),sh[1]-12+7*spread,s*mix(11,6,across)*side)
        hand=(elbow[0]-s*(3+9*spread),elbow[1]-11+(8-5*s)*spread+2*sin(4*real+s)*glide,s*mix(13,7,across)*side)
        setlimb(v,j,root,knee,foot,r if not j else 0,sh,elbow,hand)
    v[77]=e(.66,1.28)
    return v


def bag(t):
    # Ballistic flight between instep contacts. Last return falls wide.
    if t<.82:
        h=ease((t-.51)/.31)
        return 28.8+5.2*h,9.6+15.6*h
    for a,b,x0,x1,y0,y1 in [(.82,1.86,34,34,25.2,27.2),(1.86,2.84,34,40,27.2,24.2),(2.84,4.02,40,48,24.2,9.6),(4.02,4.29,48,50,9.6,9.6),(4.29,4.415,50,51.25,9.6,9.6)]:
        if t<=b:
            u=(t-a)/(b-a)
            return mix(x0,x1,u),mix(y0,y1,u)+200*(t-a)*(b-t)
    return 51.25+1.7*(1-exp(-5*(t-4.415))),9.6

def sack(t,head,scale,offset):
    v=pose(t,1,head,scale,offset=offset)
    def e(a,b):return ease((t-a)/(b-a))
    def pulse(c,w):return 1-ease(abs(t-c)/w)
    x,y=bag(t)
    v[67:72]=[2,x,y,9.6,6.1*min(max(0,t-.54),3.91)]
    touches=(.82,1.86,2.84,3.92)
    power=sum(pulse(c+.056,.34) for c in touches)
    prep=sum(pulse(c-.23,.31) for c in touches)
    miss=e(3.51,3.96)-e(4.16,4.64)
    focus=e(.05,.54)-e(4.22,4.93)
    slump=e(4.06,4.57)-.7*e(5.23,5.74)
    hip=27.4-3.3*prep+1.1*power-2.2*slump
    dx=-2.8*focus+3*miss
    lean=2.1+3.6*pulse(2.84,.37)+4*prep+5*miss+2.9*slump
    sy=hip+19.5-1.3*slump+.65*cos(5*t)
    cx=dx+lean*1.46
    v[4:6]=[cx,sy+25.1-1.4*slump]
    gaze=(y-49)/192
    v[8:12]=[.43+.075*miss-.28*pulse(4.98,.61),1.36*gaze-.09*slump+.18*pulse(4.98,.48),gaze, ease(min(abs(t-4.14),abs(t-5.5))/.079)*(1-.34*slump)]
    v[12:15]=[dx,hip,0]
    v[16:19]=[dx+lean,sy,0]
    for j,s in enumerate((1,-1)):
        # Shift weight onto the opposite leg before each tap.
        root=(dx-4*s,hip,s*5)
        ankle=(-10.5 if j else 6.2,5,s*6)
        knee=(ankle[0]+4+4*prep,16.3,s*6)
        r=0
        for k,c in enumerate(touches):
            if k%2!=j:continue
            h=e(c-.36,c-.03)-e(c+.145,c+.49)
            if k==0:
                h=e(.49,.8)-e(c+.145,c+.49)
            tx=[27.6,27.6,33.6,27.1][k]
            ty=[10.2,12.2,9.2,12.6][k]
            rise=e(c-.185,c)-e(c+.13,c+.36)
            follow=e(c,c+.116)-e(c+.116,c+.36)
            if k==0:
                rise=e(.51,.82)-e(c+.13,c+.36)
            ankle=mix(ankle,(tx+2*follow,5+(ty-5)*rise+5.8*follow,7+s*3),h)
            knee=mix(knee,(13+4*miss+4*follow+5*pulse(2.84,.35),23+5*rise+2.6*follow,6+s*3),h)
            r=(.22*rise+.31*follow)*h
        sh=(dx+lean-4*s,sy-1,s*8)
        spread=min(1,.20+.45*focus+.27*power+.34*miss)
        elbow=(sh[0]-s*(3+(10 if not j else 5)*spread),sh[1]-13+9*spread,s*11)
        hand=(elbow[0]-s*(1+(10.8 if not j else 4.7)*spread),elbow[1]-12+6*spread+2*s*power-3*miss+4*pulse(4.98,.42),s*13)
        setlimb(v,j,root,knee,ankle,r,sh,elbow,hand)
    v[72]=e(4.59,4.85)-e(5.17,5.42)
    return v
