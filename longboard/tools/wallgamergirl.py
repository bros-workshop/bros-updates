"""Original Gamer Girl art, rendered with LongBoard's procedural canvas."""
import argparse
import math
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from wallgen import Canvas, L, finish, tonemap


def cherry(cv, dawn=False):
    """A cherry tree spilling over a pond, with separate dawn and moonlight palettes."""
    rng = np.random.default_rng(907)
    w, h = cv.w, cv.h
    x, y = cv.x / cv.aspect, cv.y
    sx, sy = (.39, .50) if dawn else (.31, .32)

    def px(points):
        return [(round(u*w), round(v*h)) for u, v in points]

    def curve(points):
        p = np.asarray(points, dtype=np.float32)
        p = np.concatenate((p[:1], p, p[-1:]))
        t = np.linspace(0, 1, 18, endpoint=False)[:, None]
        sections = [.5*(2*b+(-a+c)*t+(2*a-5*b+4*c-e)*t*t+(-a+3*b-3*c+e)*t*t*t)
                    for a,b,c,e in zip(p,p[1:],p[2:],p[3:])]
        return np.concatenate((*sections,p[-2:-1]))

    def blend(a, b, amount):
        return tuple(round(u+(v-u)*amount) for u,v in zip(a,b))

    sky = cv.zeros()
    sky[:] = L("#462538" if dawn else "#160C22")
    glow = np.exp(-((x-sx)/(.32 if dawn else .16))**2-((y-sy)/(.31 if dawn else .22))**2)
    haze = np.exp(-((y-.62)/(.15 if dawn else .10))**2)*(.40+.60*cv.noise(5,22,octaves=3))
    sky += glow[...,None]*L("#FFB6BD" if dawn else "#BE8EBD")*(.64 if dawn else .25)
    sky += haze[...,None]*L("#FFA8AA" if dawn else "#976296")*(.43 if dawn else .18)
    halo=np.exp(-((x-sx)/(.098 if dawn else .086))**2-((y-sy)/(.128 if dawn else .115))**2)
    sky += halo[...,None]*L("#FFB5B1" if dawn else "#D6A2C4")*(.29 if dawn else .091)
    if not dawn:
        reflected_glow=np.exp(-((x-.80)/.36)**2-((y-.21)/.40)**2)
        sky += reflected_glow[...,None]*L("#825178")*.115
    stratus = cv.noise(3,69,octaves=4)
    sky += (np.maximum(0,stratus-.51)*np.exp(-((y-.44)/.30)**2))[...,None]*L("#EFADBE")*.22
    image = finish(cv,tonemap(sky),grain=.005,vignette=.13).convert("RGBA")
    distant = Image.new("RGBA", image.size)
    d = ImageDraw.Draw(distant)
    r = h*(.046 if dawn else .034)
    mx,my = sx*w,sy*h
    d.ellipse((mx-r,my-r,mx+r,my+r), fill="#FFC9C4C4" if dawn else "#FFE6F1")
    if not dawn:
        for u,v,r in ((.087,.24,.0012),(.115,.16,.0007),(.228,.102,.0009),(.375,.16,.001),
                      (.419,.26,.0008),(.358,.39,.0007),(.152,.38,.001)):
            d.ellipse((u*w-r*h,v*h-r*h,u*w+r*h,v*h+r*h),fill="#C28AA786")
    image = Image.alpha_composite(image,distant)

    # Distant ridges, woodland and small torii share the horizon behind the pond.
    d = ImageDraw.Draw(image)
    for coords, color in (
        ([(0,.63),(.10,.606),(.17,.56),(.21,.537),(.25,.560),(.283,.581),(.36,.605),(.49,.62),(.72,.60),(1,.65)],
         "#AD7688" if dawn else "#4B334E"),
        ([(0,.656),(.10,.647),(.21,.664),(.31,.639),(.36,.622),(.48,.648),(.58,.642),(.70,.608),(.86,.604),(1,.621)],
         "#87556E" if dawn else "#3D2942"),
        ([(0,.688),(.105,.672),(.24,.691),(.36,.665),(.53,.674),(.66,.646),(.80,.624),(.88,.638),(1,.651)],
         "#69425A" if dawn else "#35253E"),
    ):
        ridge=curve(coords)
        d.polygon(px([*ridge,(1,1),(0,1)]),fill=color)
    horizon = curve([(0,.710),(.15,.691),(.31,.707),(.471,.700),(.573,.705),(.664,.693),(.76,.684),(1,.680)])
    d.polygon(px([*horizon,(1,1),(0,1)]),fill="#603950" if dawn else "#332038")
    # Ragged tree lines along the far shore, and the opening around the torii.
    for i in range(2):
        thicket=[]
        uv=np.linspace(0,1,890)
        for u in uv:
            xx=np.interp(u,horizon[:,0],horizon[:,1])
            clumps=.45+.19*math.sin(87*u+i)+.22*math.cos(41*u-i)+.13*math.sin(147*u+i)
            tips=.023*max(.05,clumps)*rng.uniform(.56,1.17)
            if .410<u<.550:
                tips*=.31
            thicket.append((u,xx-(.005 if i==0 else -.0002)-tips))
        d.polygon(px([*thicket,(1,1),(0,1)]),
                  fill=(("#82526A","#69415A") if dawn else ("#54304D","#39253E"))[i])
    gate = Image.new("RGBA",image.size)
    g = ImageDraw.Draw(gate)
    gx,gy=.48,.702
    def gate_shape(points,fill):
        g.polygon(px([(gx+a,gy+b) for a,b in points]),fill=fill)
    stone="#8E3558" if dawn else "#81415E"
    gate_shape([(-.036,-.068),(-.020,-.063),(.022,-.063),(.038,-.071),(.034,-.060),
                (.023,-.055),(-.030,-.056)],stone)
    gate_shape([(-.025,-.047),(.029,-.048),(.028,-.043),(-.026,-.042)],stone)
    gate_shape([(-.021,-.06),(-.015,-.06),(-.020,.002),(-.026,.002)],stone)
    gate_shape([(.016,-.059),(.021,-.060),(.026,.002),(.021,.002)],stone)
    g.line(px([(.445,.633),(.460,.638),(.500,.638),(.516,.632)]),
           fill="#B36177" if dawn else "#A56280",width=max(1,round(h*.0009)))
    # Small, far pavilion. The lighter face and muted roof keep it behind the torii.
    for points,color in (
        ([(.622,.690),(.661,.690),(.659,.684),(.625,.685)],"#735064" if dawn else "#50384E"),
        ([(.629,.682),(.654,.682),(.653,.655),(.631,.656)],"#946476" if dawn else "#66455E"),
        ([(.620,.657),(.631,.652),(.638,.646),(.643,.638),(.648,.647),(.658,.653),(.669,.656),
          (.657,.662),(.632,.661)],"#72475C" if dawn else "#51354D"),
        ([(.637,.681),(.642,.681),(.642,.666),(.638,.666)],"#6A4258" if dawn else "#452C46"),
    ):
        g.polygon(px(points),fill=color)
    image=Image.alpha_composite(image,gate)

    crown = Image.new("RGBA",image.size)
    silhouette = Image.new("L",image.size)
    wood = ImageDraw.Draw(silhouette)
    paths = [
        ([(.822,.807),(.839,.723),(.821,.634),(.775,.537),(.755,.445),(.784,.372),(.856,.306),(.892,.170),(.954,.077)],.083,.006),
        ([(.818,.648),(.776,.559),(.687,.491),(.640,.412),(.565,.357),(.529,.323),(.496,.295)],.046,.002),
        ([(.666,.466),(.628,.452),(.579,.442),(.541,.398),(.500,.361)],.020,.001),
        ([(.560,.355),(.537,.313),(.501,.289),(.471,.286)],.012,.0009),
        ([(.656,.219),(.611,.168),(.577,.134),(.535,.122)],.010,.0008),
        ([(.763,.469),(.713,.406),(.698,.309),(.661,.222),(.627,.132),(.644,-.053)],.030,.003),
        ([(.701,.323),(.739,.247),(.770,.206),(.794,.111),(.789,-.03)],.022,.002),
        ([(.789,.586),(.855,.532),(.941,.485),(1.016,.393),(1.105,.358)],.037,.003),
        ([(.907,.509),(.938,.415),(.967,.349),(.993,.271),(1.045,.204)],.020,.002),
        ([(.868,.288),(.903,.24),(.963,.239),(1.033,.176)],.022,.001),
        ([(.817,.762),(.793,.781),(.782,.801),(.750,.812),(.736,.815)],.036,.0018),
        ([(.839,.760),(.854,.778),(.867,.790),(.881,.798),(.891,.807)],.030,.00035),
        ([(.830,.787),(.824,.810),(.814,.830),(.804,.843),(.798,.849)],.025,.00035),
    ]

    # A continuous silhouette avoids visible seams at the branch crotches.
    for nodes,start,end in paths:
        p=curve(nodes)*np.array([w,h])
        direction=np.gradient(p,axis=0)[:,::-1]*(-1,1)
        direction/=np.maximum(1e-6,np.linalg.norm(direction,axis=1,keepdims=True))
        t=np.linspace(0,1,len(p))
        width=(end+(start-end)*(1-t)**1.07)*(1+.067*np.sin(t*17)+.039*np.sin(t*42))*h
        if nodes[0] == (.822,.807):
            width*=1-.19*np.maximum(0,1-t/.17)**1.4
        edge=direction*width[:,None]
        swell=1+.021*np.sin(t*47)+.029*np.sin(t*21)
        wood.polygon([tuple(q) for q in np.concatenate((p+edge*swell[:,None],(p-edge)[::-1]))],fill=255)
    box=silhouette.getbbox()
    crop=silhouette.crop(box)
    wood_color=np.empty((crop.height,crop.width,3),np.uint8)
    texture=np.asarray(Image.fromarray(np.uint8(cv.noise(38,97,octaves=5)*255)).crop(box))
    shade_rng=np.random.default_rng(131)
    lantern_x, lantern_y = .743,.735
    mask=np.asarray(crop)
    for j,row in enumerate(mask):
        runs=np.flatnonzero(np.diff(np.pad(row>0,(1,1))))
        for a,b in runs.reshape((-1,2)):
            u=np.linspace(0,1,b-a,dtype=np.float32)
            light=np.exp(-((u-.14)/.27)**2)*(.69 if dawn else .53)
            base,gain=((53,24,44),(101,52,51)) if dawn else ((41,22,44),(66,40,65))
            world_x=(np.arange(a,b)+box[0])/w
            world_y=(j+box[1])/h
            warm=np.exp(-((world_x-lantern_x)/.104)**2-((world_y-lantern_y)/.096)**2)
            warm*=(1-u)*(.05 if dawn else .92)
            at_base=np.clip((world_y-.745)*3.25,0,.34)
            # Light tracks the raised ridge of each root as it narrows into the soil.
            root_ridges=(np.exp(-((world_x-(.807-1.45*(world_y-.777)))/.013)**2),
                         np.exp(-((world_x-(.851+1.39*(world_y-.784)))/.007)**2),
                         np.exp(-((world_x-(.826-.52*(world_y-.795)))/.007)**2))
            at_roots=np.clip((world_y-.757)*34,0,1)*np.clip((.855-world_y)*28,0,1)
            light+=at_roots*np.maximum.reduce(root_ridges)*(.39 if dawn else .27)
            bands=np.sin(j*.018 + u*7.0 + .25*np.cos(u*13 + j*.041))
            light += (bands*.025 + .016)*np.exp(-((u-.24)/.37)**2)
            for k in range(3):
                wood_color[j,a:b,k]=np.clip((base[k]+gain[k]*light)*(1-at_base)+warm*(122,49,47)[k]
                                             +(texture[j,a:b].astype(float)-128)*.135,0,255)
        wood_color[j,row==0]=0
    # Blend across joins without spreading the tree into the background.
    radius=h*.012
    blurred_mask=np.maximum(1,np.asarray(crop.filter(ImageFilter.GaussianBlur(radius)),dtype=np.float32))
    channels=[]
    for i in range(3):
        blurred=np.asarray(Image.fromarray(wood_color[:,:,i]).filter(ImageFilter.GaussianBlur(radius)),dtype=np.float32)
        value=blurred*255/blurred_mask
        fine=texture.astype(np.float32)/255-.5
        channels.append(Image.fromarray(np.uint8(np.clip(value+10*fine,0,255))))
    crown.alpha_composite(Image.merge("RGBA",[*channels,crop]),box[:2])
    bark = Image.new("RGBA",image.size)
    bd = ImageDraw.Draw(bark)
    # Split grooves follow the twist, with short cross-grain marks on the lit faces.
    grooves = [
        [(.791,.780),(.817,.729),(.808,.671),(.792,.630),(.776,.601),(.751,.542),(.758,.481)],
        [(.832,.794),(.856,.734),(.835,.704),(.824,.660),(.792,.607),(.790,.563),(.809,.511),(.854,.408)],
        [(.858,.791),(.865,.753),(.848,.718),(.845,.673),(.821,.631),(.810,.579),(.836,.553),
         (.872,.511),(.927,.495),(.960,.452)],
        [(.781,.556),(.741,.517),(.707,.505),(.683,.473),(.639,.433),(.588,.392),(.528,.340)],
        [(.765,.533),(.738,.515),(.689,.463),(.675,.451),(.647,.410),(.589,.375)],
        [(.762,.454),(.736,.411),(.718,.363),(.706,.330),(.679,.281),(.671,.244)],
        [(.790,.449),(.814,.417),(.858,.379),(.877,.326),(.895,.264),(.910,.203)],
        [(.814,.751),(.804,.775),(.788,.783),(.754,.810),(.734,.820)],
    ]

    for i,nodes in enumerate(grooves):
        points=curve(nodes)
        cursor=int(shade_rng.integers(0,11))
        while cursor<len(points)-10:
            length=int(shade_rng.integers(12,31))
            crack=points[cursor:cursor+length].copy()
            u=np.linspace(0,1,len(crack))
            envelope=np.sin(u*math.pi)**.8
            crack[:,0]+=(.0041*np.sin(u*7.7+i)+.0018*np.sin(u*17+cursor))*envelope
            thickness=shade_rng.uniform(.0010,.0031)*(1.0 if i<3 else .68)
            for j in range(len(crack)-1):
                dark=max(1,round(h*thickness*envelope[j]))
                bd.line(px(crack[j:j+2]),fill="#210C2281",width=dark)
                if i in (0,1,3,5,7) and j%8 not in (0,1,2):
                    lip=[(a-.0008,b-.0004) for a,b in crack[j:j+2]]
                    bd.line(px(lip),fill="#E9A3A253" if dawn else "#BFA4C646",width=max(1,dark//2))
            cursor+=length+int(shade_rng.integers(6,20))

    for _ in range(470):
        a,b=shade_rng.uniform(.49,1),shade_rng.uniform(.24,.84)
        if not silhouette.getpixel((min(w-1,round(a*w)),round(b*h))):
            continue
        width=shade_rng.uniform(.001,.005)*(1.05 if b<.58 else 1.34)
        slope=shade_rng.uniform(-.41,.26)
        tip=shade_rng.uniform(.32,.64)
        bd.polygon(px([(a-width,b+slope*width),(a-tip*width,b+.00085),
                       (a+width,b-slope*width),(a+tip*width,b-.0012)]),fill="#24142456")
    bark.putalpha(Image.fromarray(np.minimum(np.asarray(bark.getchannel("A")),np.asarray(silhouette))))
    crown=Image.alpha_composite(crown,bark)
    flowers=Image.new("RGBA",image.size)
    d=ImageDraw.Draw(flowers)

    bloom_paints = ((123,37,76),(176,55,105),(218,88,136),(240,129,167),(255,167,191),(255,204,213),(255,233,230)) if dawn else (
                    (72,24,52),(104,33,69),(144,47,94),(184,71,122),(219,105,151),(246,155,191),(255,220,236))

    def blossom(u,v,r,tilt,phase,ink,detail=False):
        cx,cy=u*w,v*h
        pink=blend(ink,(255,222,233),.26 if dawn else .15)
        wine=blend(ink,(114,25,69),.40)
        for k in range(5):
            angle=phase+k*math.tau/5
            ca,sa=math.cos(angle),math.sin(angle)
            petal=[]
            for j in range(15):
                t=j*math.tau/15
                forward=.44+.60*math.cos(t)-.06*max(0,math.cos(t))**12
                side=.368*math.sin(t)*(.82+.18*math.cos(t))
                petal.append((cx+r*(ca*forward-sa*side),cy+r*tilt*(sa*forward+ca*side)))
            light_angle=2.57 if dawn else -2.70
            d.polygon(petal,fill=pink if math.cos(angle-light_angle)>.41 else ink)
            if detail:
                d.line((cx,cy,cx+ca*r*.42,cy+sa*r*.42*tilt),fill=wine,width=max(1,int(r*.045)))
        rd=r*(.12 if detail else .088)
        d.ellipse((cx-rd,cy-rd*tilt,cx+rd,cy+rd*tilt),fill=wine)
        if detail:
            for k in range(7):
                angle=phase+k*math.tau/7
                a,b=cx+r*.29*math.cos(angle),cy+r*.29*tilt*math.sin(angle)
                dot=r*.039
                d.ellipse((a-dot,b-dot,a+dot,b+dot),fill="#FFE1D7")

    # Attached clusters are asymmetrical: the underside is rose and the light
    # lands on separate growing tips, with air between the long low limbs.
    banks=[
        (.640,.088,.155,.079,475,.90),(.795,.023,.151,.132,600,.83),(.958,.098,.162,.128,640,.74),
        (.806,.221,.108,.096,403,.99),(1.002,.295,.093,.102,380,1.13),
        (.579,.329,.137,.083,595,1.01),(.942,.410,.137,.075,480,1.09),
    ]
    pockets=[(.711,.274,.034,.037),(.869,.341,.045,.044),(.923,.213,.027,.044)]
    shadow_pockets = [(.709,.118,.043,.049),(.858,.080,.062,.061),(.962,.156,.047,.036)]
    for i,(u,v,rx,ry,n,scale) in enumerate(banks):
        items=[]
        # Each major bank has lobes, some in light and others under the overlap.
        lobes=[(-.53,-.19,.41),(-.15,-.40,.51),(.39,-.12,.56),(.28,.37,.45),(-.27,.44,.42)]
        for j in range(n):
            ax,ay,size=lobes[j%len(lobes)]
            t=rng.uniform(0,math.tau)
            rr=math.sqrt(rng.random())*(1+.13*math.sin(t*3-i)+.07*math.cos(t*5+i))
            xx,yy=u+rx*(ax+rr*size*math.cos(t)),v+ry*(ay+rr*size*math.sin(t))
            if xx<.441 or xx>1.06 or yy>.53:
                continue
            if any(((xx-a)/b)**2+((yy-c)/d0)**2<1 for a,c,b,d0 in pockets):
                continue
            edge=rr**2
            r=rng.uniform(.006,.0157)*h*scale*(.96-.22*edge)
            items.append((xx,yy,r,edge,ax,ay))
        for xx,yy,r,edge,_,_ in items[::3]:
            if edge<.91:
                blossom(xx,yy,r*1.58,.75,xx/ry,bloom_paints[0 if yy>v+ry*.10 else 1])
        for xx,yy,r,edge,ax,ay in sorted(items,key=lambda q:q[1]):
            if dawn:
                lit=.64*(u-xx)/rx+.17*(yy-v)/ry+.56*math.cos((xx-u)*36-(yy-v)*86+i*.41)
                white=.64
            else:
                lit=.97*(u-xx)/rx-.74*(yy-v)/ry+.24*math.cos((xx-u)*41+i)
                white=min(.43,(.83-xx)*1.52)
            shadow=max(math.exp(-((xx-a)/b)**2-((yy-c)/d0)**2) for a,c,b,d0 in shadow_pockets)
            lit+=.63*max(0,.68-edge) -.80*max(0,(yy-v)/ry+.18) + ax*.15-ay*.12 - 1.12*shadow
            k=max(0,min(6,int(2.92+lit*2.25+white+rng.normal(0,.48))))
            if not dawn and xx>.78:
                k=min(5 if yy<v-.040 else 4,k)
            tilt=rng.uniform(.35 if k<3 else .57,1.02)
            blossom(xx,yy,r,tilt,rng.uniform(0,math.tau),bloom_paints[k])
    # Larger flowers overlap in the low skirts above the two main side limbs.
    fronts=[
        (.515,.352,.015),(.536,.365,.022),(.551,.367,.018),(.568,.380,.027),(.585,.384,.021),
        (.599,.396,.025),(.615,.388,.018),(.635,.389,.020),(.647,.380,.014),
        (.880,.429,.018),(.901,.438,.023),(.914,.456,.024),(.930,.464,.020),(.949,.459,.030),
        (.966,.469,.020),(.977,.446,.019),(.989,.457,.024),(.998,.441,.021),
    ]
    # Connected, tapering sprays below the low blossom banks.
    spray_rng=np.random.default_rng(339)
    for u,v,lean,reach in ((.508,.326,.013,.110),(.585,.367,.027,.114),(.917,.412,-.016,.086)):
        stem=curve([(u+.004,v-.008),(u,v+reach*.19),(u+lean*.32,v+reach*.61),(u+lean,v+reach)])
        d.line(px(stem),fill="#794253" if dawn else "#803651",width=max(1,round(h*.0018)))
        buds=[]
        for step in range(13):
            t=.12+.066*step
            i=int(t*(len(stem)-1))
            xx,yy=stem[i]
            rib=(.012*(1-t*.67))*(-1 if step%2 else 1)
            tip=(xx+rib,yy+.0067)
            d.line(px([(xx,yy),(xx+rib*.71,yy+.001),tip]),
                   fill="#8E5368" if dawn else "#773957",width=max(1,round(h*.00105)))
            buds.extend([(tip[0],tip[1],t),(tip[0]+rib*.27,tip[1]-.003,.82*t)])
        for i,(u1,v1,t) in enumerate(reversed(buds)):
            k=(3 if dawn else 2)+int(i%3!=0)+int(i%4==0)
            r=h*(.0137-.0064*t)*spray_rng.uniform(.67,1.03)
            blossom(u1,v1,r,spray_rng.uniform(.56,.89),spray_rng.uniform(0,math.tau),bloom_paints[k])
    for j,(u,v,r) in enumerate(fronts):
        k=4+int(u<.57)+int(j%3==0) if dawn else 2+int(u<.62)+int(j%4==0)
        if u>.94 and dawn:
            k=min(k,5)
        blossom(u,v,r*h,rng.uniform(.67,1.0),rng.uniform(0,math.tau),bloom_paints[k],True)

    # Mirror the far shore and sky at the waterline. The near canopy is
    # compressed in perspective into the bottom of the picture.
    shore_row=round(.711*h)
    water_rows=h-shore_row
    behind=image.crop((0,shore_row-water_rows,w,shore_row)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    reflection=Image.new("RGBA",behind.size)
    # The near tree uses the same horizontal coordinates as in the scene.
    # Its mirrored shape is shortened by the viewing angle, then softened on
    # the water surface after compositing so its edges keep their color.
    tree_bounds=(0,round(.09*h),w,round(.804*h))
    mirrored_wood=crown.crop(tree_bounds)
    # Broad wood loses contrast on the water sooner than the pink blossoms.
    # This retains the branch linking the reflected clusters without a dark streak.
    wooden_alpha=np.array(mirrored_wood.getchannel("A"),dtype=np.float32)
    reflected_height=mirrored_wood.height
    wood_fade=np.linspace(.14,.40,reflected_height)[:,None]
    mirrored_wood.putalpha(Image.fromarray(np.uint8(wooden_alpha*wood_fade)))
    reflected_tree=Image.alpha_composite(mirrored_wood,flowers.crop(tree_bounds))
    reflected_tree=reflected_tree.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    reflected_tree=reflected_tree.resize((w,round(h*.249)),Image.Resampling.LANCZOS)
    glass=np.array(reflected_tree)
    attenuation=np.linspace(.59,.47,reflected_tree.height)[:,None]
    glass[:,:,3]=np.uint8(glass[:,:,3]*attenuation)
    reflection.paste(Image.fromarray(glass),(0,round(h*.040)))
    crown=Image.alpha_composite(crown,flowers)
    behind=behind.filter(ImageFilter.GaussianBlur(h*.00084))
    merged=Image.alpha_composite(behind,reflection)
    distant_fade=np.clip((np.arange(water_rows)/h-.062)/.055,0,1)
    merge_depth=Image.fromarray(np.tile(np.uint8(distant_fade*255)[:,None],(1,w)))
    soft_water=merged.filter(ImageFilter.GaussianBlur(h*.0012))
    data=np.array(Image.composite(soft_water,merged,merge_depth))
    ripples=[(.758,.53),(.823,.42),(.876,1.03),(.914,.72),(.966,1.19)]
    swash=np.linspace(.37,1,w)
    grid=np.arange(w)
    tint=np.array((106,63,88) if dawn else (67,30,60))
    soften=np.exp(-.5*((grid/w-.62)/.14)**2)
    for j,row in enumerate(data):
        t=j/water_rows
        v=(j+shore_row)/h
        moves=sum(amp*math.exp(-((v-at)/.0028)**2) for at,amp in ripples)
        shifts=np.rint(moves*swash*.0025*w).astype(int)
        moved=row[np.clip(grid-shifts,0,w-1),:3]
        depth=.13+t*.28+.056*min(1,moves)*soften
        if dawn:
            depth+=.16*np.exp(-((grid/w-.24)/.33)**2)*max(0,(t-.36)/.64)**1.7
        depth=depth[:,None]
        data[j,:,:3]=moved*(1-depth)+tint*depth
    image.paste(Image.fromarray(data),(0,shore_row))
    # Soft-ended, broken bands of light only in the path under the disc.
    glint=Image.new("RGBA",image.size)
    g=ImageDraw.Draw(glint)
    path_rng=np.random.default_rng(762 if dawn else 481)
    streaks=17 if dawn else 22
    for i in range(streaks):
        v=.77+i*.22/(streaks-1)+path_rng.uniform(-.010,.008)
        u=sx+path_rng.normal(0,.010)*(.47+(v-.75)*1.36)
        radius=path_rng.uniform(.0058,.022)*(.65+(v-.77)*1.18)
        thickness=path_rng.uniform(.00045,.0019)*(.54+(v-.77)*3)
        shade="#FFD7D2" if dawn else "#ECACD6"
        opacity=path_rng.integers(55,156) if dawn else path_rng.integers(47,156)
        g.polygon(px([(u-radius,v),(u-radius*.36,v-thickness*.51),(u+radius*.27,v-thickness*.46),
                      (u+radius,v),(u+radius*.49,v+thickness*.48),(u-radius*.17,v+thickness*.37)]),
                  fill=shade+f"{opacity:02X}")
    if dawn:
        # Light catches the two swell crests. Each is broken into two short glints.
        for u,v,r in ((.132,.887,.035),(.191,.8873,.028),(.261,.952,.038),(.314,.9521,.020)):
            crest=curve([(u-r,v+.0003),(u-r*.56,v-.00036),(u-r*.22,v-.00115),
                         (u+r*.21,v-.00119),(u+r*.59,v-.00053),(u+r,v+.00016)])
            underside=curve([(u-r,v+.0003),(u-r*.61,v+.00083),(u-r*.16,v+.00112),
                             (u+r*.24,v+.00111),(u+r*.62,v+.00067),(u+r,v+.00016)])
            g.polygon(px([*crest,*underside[::-1]]),fill="#F5CFDC82")
            shine=curve([(u-r*.67,v+.00010),(u-r*.27,v-.00048),(u+r*.14,v-.00043),
                         (u+r*.58,v+.00015)])
            g.line(px(shine),fill="#FFE6E887",width=max(1,round(h*.00065)))
    # Keep these faint ripple crests along the reflected blossoms only.
    for u,v,wave,falloff in ((.535,.833,.034,.0014),(.595,.905,.037,.0018),(.563,.931,.035,.0011)):
        g.polygon(px([(u-wave,v),(u-.38*wave,v-falloff*.52),(u+.17*wave,v-falloff*.36),
                      (u+wave,v),(u+.30*wave,v+falloff*.41),(u-.46*wave,v+falloff*.25)]),
                  fill="#F3B9C64D" if dawn else "#C979A34D")
    image=Image.alpha_composite(image,glint.filter(ImageFilter.GaussianBlur(h*.0007)))

    foreground = Image.new("RGBA",image.size)
    f = ImageDraw.Draw(foreground)
    bank = [(1,.745),(.953,.731),(.901,.736),(.851,.751),(.808,.764),(.767,.777),(.739,.787),
            (.717,.815),(.730,.848),(.720,.882),(.693,.923),(.641,.952),(.586,.975),(.565,1.025)]
    edge=curve(bank)
    # A short shadow hugs the bank and a fine wet edge traces the same curve.
    shore_shadow=Image.new("RGBA",image.size)
    sh=ImageDraw.Draw(shore_shadow)
    sh.polygon(px([*((u-.0055,v+.0033) for u,v in edge),(1.02,1.03),(1.02,.736)]),
               fill="#673952BA" if dawn else "#3D1B39C9")
    image=Image.alpha_composite(image,shore_shadow)
    f.polygon(px([*edge,(1.02,1.03),(1.02,.745)]),fill="#765065" if dawn else "#54314C")
    bankmask=foreground.getchannel("A")
    top_land=curve([(.577,1.027),(.652,.960),(.709,.910),(.746,.860),(.766,.808),
                    (.826,.779),(.906,.754),(1.013,.754)])
    f.polygon(px([*top_land,(1.03,1.03),(.577,1.03)]),fill="#684457" if dawn else "#472B45")
    edge_color="#AC7588" if dawn else "#895471"
    wet_rim=[(u+.0008,v+.0007) for u,v in edge if .786<v<.987]
    f.line(px(wet_rim),fill=edge_color,width=max(1,round(h*.0010)))
    # Slightly darker broad ground planes beneath the roots and at the far edge.
    terrace=curve([(.751,.871),(.777,.829),(.832,.822),(.866,.798),(.930,.761),(1.02,.775)])
    f.polygon(px([*terrace,(1.02,.842),(.961,.835),(.889,.852),(.806,.882),(.750,.874)]),
              fill="#70485B" if dawn else "#4D2B45")
    footing=curve([(.741,.813),(.768,.807),(.810,.791),(.849,.785),(.882,.801),(.891,.808),
                   (.886,.811),(.867,.808),(.833,.820),(.819,.833),(.805,.846),
                   (.797,.850),(.800,.842),(.804,.832),(.787,.824),(.761,.821),
                   (.741,.818),(.741,.813)])
    f.polygon(px(footing),fill="#583348" if dawn else "#39203A")
    contact=curve([(.823,.824),(.813,.835),(.804,.844),(.797,.851),(.805,.848),(.815,.841),(.823,.830)])
    f.polygon(px(contact),fill="#4F2B3D" if dawn else "#342036")

    # The elliptical bed and its combed rings share one center and stay evenly spaced.
    gravel=Image.new("L",image.size)
    gm=ImageDraw.Draw(gravel)
    gx,gy=.941,.933
    gw,gh=.125,.127
    bank_gravel=[(gx+gw*math.cos(t),gy+gh*math.sin(t)) for t in np.linspace(0,math.tau,181)]
    gm.polygon(px(bank_gravel),fill=255)
    within_bank=np.minimum(np.asarray(bankmask),np.asarray(gravel))
    gravel=Image.fromarray(within_bank)
    sandtex=Image.new("RGBA",image.size,"#906274" if dawn else "#5D3954")
    sandtex.putalpha(gravel.filter(ImageFilter.GaussianBlur(h*.00065)))
    foreground=Image.alpha_composite(foreground,sandtex)
    rings=Image.new("RGBA",image.size)
    gd=ImageDraw.Draw(rings)
    t=np.linspace(0,math.tau,192)
    for ring in range(3,15):
        radius=ring/15
        outer=[(gx+(gw*radius*math.cos(a)),gy+gh*radius*math.sin(a)) for a in t]
        gd.line(px(outer),fill="#38223A86" if dawn else "#2110259A",width=max(1,round(h*.00134)))
        gd.line(px([(u,v-.0011) for u,v in outer]),fill="#D9A2AD8E" if dawn else "#B58BA57B",
                width=max(1,round(h*.00085)))
    rings.putalpha(Image.fromarray(np.minimum(np.asarray(gravel),np.asarray(rings.getchannel("A")))))
    foreground=Image.alpha_composite(foreground,rings)
    f=ImageDraw.Draw(foreground)

    ground_rng=np.random.default_rng(721)

    def stone_shape(cx,cy,rx,ry,angle,seed,relief=.58):
        jitter=np.random.default_rng(seed)
        rel=jitter.uniform(-.15,.15,7)
        def profile(t):
            cu,si=math.cos(t),math.sin(t)
            factor=1+rel[0]*math.sin(t*3)+rel[1]*math.cos(t*5)
            return cx+rx*factor*(cu+si*angle),cy+ry*factor*si
        angles=np.linspace(0,math.tau,92)
        outer=[profile(t) for t in angles]
        near=math.exp(-((cx-.742)/.064)**2-((cy-.816)/.071)**2)
        if dawn:
            shade,top,lip=(103,66,87),(166,115,131),(204,151,165)
        else:
            shade=blend((61,42,63),(91,51,65),near)
            top=blend((127,99,126),(194,115,131),near)
            lip=blend((158,118,150),(227,142,157),near)
        shadow="#533149" if dawn else "#2D192F"
        f.polygon(px([(a+ry*.22,b+ry*.28) for a,b in outer]),fill=shadow)
        f.polygon(px(outer),fill=shade)
        for i in range(7):
            t=i/6
            dx=-rx*(.03+t*.29)
            dy=-ry*(.08+t*.41)
            face=[(cx+(a-cx)*(1-t*.63)*.94+dx,cy+(b-cy)*(1-t*.71)*.86+dy) for a,b in outer]
            f.polygon(px(face),fill=blend(shade,top,relief*(.51+t*.49)))
        f.line(px([profile(t) for t in np.linspace(3.43,4.52,18)]),fill=blend(top,lip,relief),
               width=max(1,round(h*.00095)))
        for i in range(36):
            t=jitter.uniform(0,math.tau)
            r=math.sqrt(jitter.uniform(.0,.72))
            a=cx+rx*.90*math.cos(t)*r
            b=cy+ry*.88*math.sin(t)*r
            f.point((round(a*w),round(b*h)),fill=blend(shade,lip,jitter.uniform(.24,.79)))

    # Only a few shoreline rocks are partly submerged. An inland path has a
    # clear turn from the pond to the light, with wider stones toward the viewer.
    for i,(u,v,rx,ry,ang) in enumerate(((.642,.957,.012,.008,-.2),(.685,.934,.015,.010,.13),
                                      (.712,.872,.009,.006,.07),(.735,.819,.011,.007,-.18))):
        stone_shape(u,v,rx,ry,ang,i,.52)
    for i,(u,v,rx,ry,ang) in enumerate(((.703,.963,.026,.014,-.26),(.756,.922,.028,.017,.27),
                                      (.769,.884,.019,.012,-.10),(.763,.852,.015,.010,.23),
                                      (.783,.829,.013,.008,-.19))):
        stone_shape(u,v,rx,ry,ang,14+i,.92)

    # A clipped, broad hedge behind the trunk. Flat planes stay clear of the path.
    hedge=curve([(.890,.759),(.901,.751),(.915,.749),(.934,.750),(.950,.744),
                 (.972,.745),(.985,.739),(1.010,.742),(1.02,.801),
                 (.974,.807),(.947,.801),(.916,.788),(.895,.785),(.890,.759)])
    f.polygon(px(hedge),fill="#664456" if dawn else "#492742")
    hedge_top=curve([(.896,.760),(.909,.753),(.930,.754),(.950,.747),(.971,.749),(.988,.743),
                     (1.014,.748),(1.015,.776),(.983,.780),(.956,.773),(.929,.771),(.905,.773),(.896,.760)])
    f.polygon(px(hedge_top),fill="#805468" if dawn else "#5C3451")
    grass_ink="#855A6D" if dawn else "#603950"
    for u,v,r in ((.707,.931,.009),(.721,.903,.006),(.741,.869,.007),(.770,.830,.005),(.874,.793,.010)):
        tufts=curve([(u-r,v+.001),(u-r*.48,v-r*.37),(u+.16*r,v-r*.34),
                     (u+.77*r,v-r*.08),(u+r,v+.003),(u-r,v+.001)])
        f.polygon(px(tufts),fill=grass_ink)

    # A few irregular stones circle the outer rim. Keep the rings inside them.
    for i,t in enumerate(np.linspace(2.12,4.69,15)):
        u,v=gx+gw*math.cos(t),gy+gh*math.sin(t)
        if v>.80:
            stone_shape(u,v,.0078+(i%4)*.0017,.0038+(i%3)*.0014,.26*math.cos(t),67+i,.58)

    # Reeds are solid, curved blades with two muted planes. Fallen petals stay at the roots.
    for u,v in ((.655,.951),(.707,.910),(.724,.866)):
        for k in range(10):
            a=u+ground_rng.uniform(-.009,.008)
            b=ground_rng.uniform(.014,.048)
            drift=ground_rng.uniform(-.010,.013)
            q=curve([(a,v),(a+drift*.21,v-b*.36),(a+drift*.65,v-b*.72),(a+drift,v-b)])
            spine=[(a0+.00145*math.sin(i*math.pi/(len(q)-1)),b0) for i,(a0,b0) in enumerate(q)]
            f.polygon(px([*q,*spine[::-1]]),fill=ground_rng.choice(("#684157","#8A5870","#AF7E8C") if dawn else
                      ("#4B3047","#714C66","#8A6580")))
    for i in range(15):
        a=ground_rng.uniform(.743,.884)
        b=ground_rng.uniform(.838,.884)
        if not bankmask.getpixel((round(a*w),round(b*h))):
            continue
        r=ground_rng.uniform(.0009,.0037)
        f.polygon(px([(a-r,b+.0004),(a-.58*r,b-r*.42),(a+.58*r,b-r*.30),
                      (a+r,b),(a+.41*r,b+r*.36)]),fill=ground_rng.choice(("#BB708D","#B96282","#D492A6") if dawn else
                        ("#98637C","#8B576F","#AE6B87")))

    # The stones get progressively smaller and turn independently on points
    # of contact. Dark undersides stay visible between the lit faces.
    stack=[
        (.938,.934,.046,.033,-.18,(-.99,.11,-.26),(.99,.10,.34)),
        (.932,.899,.034,.029,.29,(-.96,-.15,.17),(1.02,.25,.23)),
        (.946,.864,.025,.029,-.21,(-.92,.16,-.15),(.98,-.22,.16)),
        (.942,.831,.0145,.026,.20,(-.95,-.16,-.24),(.92,.06,.16)),
    ]
    # The contact is narrower than the base; the outer rake rings stay visible.
    f.ellipse(((.941-.039)*w,(.954-.0052)*h,(.941+.039)*w,(.954+.0052)*h),
              fill="#523044" if dawn else "#321C34")
    for i,(u,v,rx,ry,angle,left,right) in enumerate(stack):
        la,lb,lt=left
        ra,rb,rt=right
        profile=[(la,lb),(la*.82,-.41+lt),(-.33,-.78),(.18,-.73),
                 (ra*.64,-.43+rt*.43),(ra,rb),(ra*.79,.50),(.24,.65),
                 (-.39,.57),(la*.76,.42),(la,lb)]
        outline=curve(profile)
        def at(points):
            return [(u+rx*(a+angle*b),v+ry*b) for a,b in points]

        shade,mid,lit=(
            (("#6A4058","#93617A","#BF8DA4"),("#75465B","#9F6581","#C997A7"),
             ("#693C54","#94617C","#C48EA6"),("#81516D","#A77791","#D5A8B6"))
            if dawn else
            (("#41253E","#62435E","#986581"),("#54314E","#754C69","#A6728F"),
             ("#512C47","#6A4563","#995E80"),("#64415F","#825475","#B17E99"))
        )[i]
        shadow=curve([(-.60,.38),(-.22,.48),(.46,.42),(.67,.27),(.70,.62),
                      (.29,.78),(-.35,.73),(-.63,.54),(-.60,.38)])
        f.polygon(px(at(shadow)),fill="#533044" if dawn else "#361D34")
        f.polygon(px(at(outline)),fill=shade)
        face=curve([(la*.86,lb*.80-.05),(la*.68,-.45+lt*.59),(-.28,-.70),(.18,-.67),
                    (ra*.59,-.37+rt*.31),(ra*.88,rb*.68-.05),(.52,.24),(-.24,.32),
                    (la*.69,.17),(la*.86,lb*.80-.05)])
        f.polygon(px(at(face)),fill=mid)
        light_plane=curve([(la*.74,lb-.15),(la*.59,-.45+lt*.35),(-.31,-.64),(.11,-.59),
                           (ra*.45,-.36+rt*.28),(.57,-.17),(.14,.14),(-.41,.13),
                           (la*.74,lb-.15)])
        f.polygon(px(at(light_plane)),fill=lit)
    image=Image.alpha_composite(image,foreground)
    image=Image.alpha_composite(image,crown)

    lantern=Image.new("RGBA",image.size)
    f=ImageDraw.Draw(lantern)
    lx,ly,l=.743*w,.820*h,h*.0215
    if not dawn:
        for u,v,a,b,power in ((.751,.825,.056,.024,145),(.744,.752,.025,.032,132),
                              (.719,.845,.018,.048,90)):
            f.ellipse(((u-a)*w,(v-b)*h,(u+a)*w,(v+b)*h),fill=f"#F098AD{power:02X}")
        image=Image.alpha_composite(image,lantern.filter(ImageFilter.GaussianBlur(l*.82)))
        lantern=Image.new("RGBA",image.size)
        f=ImageDraw.Draw(lantern)
        for i in range(7):
            v=.851+.007*i
            u=.719+.0012*math.sin(i*3)
            r=.006-.00059*i
            f.polygon(px([(u-r,v),(u,v-.0008),(u+r,v),(u,v+.00052)]),fill="#F4A6B46E")
    f.polygon([(lx-1.36*l,ly+.17*l),(lx+1.36*l,ly+.19*l),(lx+1.45*l,ly+.25*l),
               (lx+1.21*l,ly+.32*l),(lx-1.12*l,ly+.31*l),(lx-1.36*l,ly+.25*l)],
              fill="#4E3142" if dawn else "#331B32")
    def masonry(outline,ink):
        f.polygon([(lx+a*l,ly+b*l) for a,b in outline],fill=ink)
    masonry([(-1.3,.08),(1.40,.09),(1.0,-.44),(-1,-.44)],"#64465D")
    masonry([(-1.3,.08),(1.40,.09),(1.39,.23),(-1.3,.23)],"#472B43")
    masonry([(-.55,-.42),(.55,-.42),(.43,-2.55),(-.43,-2.55)],"#89677D")
    masonry([(-1.14,-3.02),(1.2,-3.02),(.86,-2.52),(-.87,-2.52)],"#AA7C90")
    masonry([(-.81,-4.80),(.82,-4.80),(.89,-3.05),(-.87,-3.05)],"#755268")
    masonry([(-.48,-4.56),(.43,-4.56),(.45,-3.43),(-.45,-3.43)],"#FFDAE2" if not dawn else "#AE7186")
    masonry([(-.68,-4.74),(-.47,-4.74),(-.48,-3.17),(-.68,-3.18)],"#9C6C84")
    masonry([(.47,-4.73),(.68,-4.74),(.68,-3.18),(.48,-3.17)],"#94657D")
    masonry([(-.46,-3.49),(.47,-3.49),(.53,-3.27),(-.52,-3.27)],"#AC8093")
    masonry([(-1.69,-4.88),(-1.96,-5.20),(-1.28,-5.19),(-.44,-5.63),(0,-5.99),(.45,-5.64),
             (1.28,-5.17),(1.95,-5.24),(1.61,-4.86)],"#AA798E")
    masonry([(-1.69,-4.88),(-1.32,-4.98),(1.26,-4.98),(1.61,-4.86)],"#513449")
    masonry([(-.23,-5.91),(0,-6.42),(.23,-5.91)],"#966E84")
    # Grain, a side plane, and weathered joints distinguish the carved stone.
    masonry([(.28,-.48),(.55,-.42),(.43,-2.55),(.25,-2.55)],"#6E495F")
    masonry([(.10,-.93),(.47,-.91),(.47,-.83),(.10,-.87)],"#79556A")
    masonry([(-.37,-2.56),(.68,-2.56),(.81,-2.48),(-.47,-2.48)],"#A17B8B")
    masonry([(-.93,-5.20),(-.18,-5.71),(.16,-5.69),(-.33,-5.35)],"#BF8FA1")
    for i in range(390):
        a=ground_rng.uniform(-1.95,1.95)
        b=ground_rng.uniform(-6.00,.15)
        if abs(a)<.49 and -4.56<b<-3.40:
            continue
        xx,yy=round(lx+a*l),round(ly+b*l)
        r,g,b0,alpha=lantern.getpixel((xx,yy))
        if alpha>235:
            f.point((xx,yy),fill=blend((r,g,b0),(47,25,43) if i%3 else (239,204,214),.22))
    image=Image.alpha_composite(image,lantern).convert("RGB")
    # Keep the very top of the crown comfortable behind the bar.
    strip=round(h*.094)
    top=np.asarray(image.crop((0,0,w,strip)),dtype=np.float32)
    veil=(1-np.arange(strip)/strip)**1.6
    tint=np.array((45,19,41) if dawn else (28,11,29))
    amount=(veil*.36)[:,None,None]
    image.paste(Image.fromarray(np.uint8(top*(1-amount)+tint*amount)),(0,0))
    return image


def desk(cv, keyboard=False):
    x, y = cv.x / cv.aspect, cv.y
    base = cv.zeros()
    base[:] = L("#180A16") * .72
    base += np.exp(-((x-.68)/.42)**2-((y-.50)/.43)**2)[..., None] * L("#62203E") * .23
    art = cv.zeros()
    mask = Image.new("L", (cv.w,cv.h))
    d = ImageDraw.Draw(mask)
    w, h = cv.w, cv.h
    cx, cy = round(.69*w), round(.46*h)
    unit = .23*h
    line = max(2, round(h*.006))

    def path(points, width=line, level=255):
        d.line([(round(cx+u*unit), round(cy+v*unit)) for u,v in points], fill=level, width=width, joint="curve")

    if not keyboard:
        # Construct one half of the headset, then mirror each ear and cup around the band center.
        def ring(u, v, rx, ry, width=line, level=255):
            box = (cx + (u - rx) * unit, cy + (v - ry) * unit,
                   cx + (u + rx) * unit, cy + (v + ry) * unit)
            d.ellipse(box, outline=level, width=width)

        def rounded_tube(points, width=line, level=255):
            path(points, width, level)
            for u, v in (points[0], points[-1]):
                x0, y0 = cx + u * unit, cy + v * unit
                r = width / 2
                d.ellipse((x0 - r, y0 - r, x0 + r, y0 + r), fill=level)

        rounded_tube([(math.cos(a), -math.sin(a)) for a in np.linspace(0, math.pi, 145)])
        yoke = [(1 + (.253 + .037 * math.sin(a)) * math.cos(a), .498 - .353 * math.sin(a))
                for a in np.linspace(.095, math.pi - .095, 65)]
        ear_tip = [(.949 * (1-t)**2 + 2 * .994 * t * (1-t) + .855 * t*t,
                    -1.228 * (1-t)**2 - 2 * 1.374 * t * (1-t) - 1.298 * t*t)
                   for t in np.linspace(0, 1, 16)]
        ear = [(.79, -.70), *ear_tip, (.34, -.98)]
        for sign in (-1, 1):
            for shape in (ear, [(1, .050), (1, .142)], yoke):
                rounded_tube([(u * sign, v) for u, v in shape])
            rounded_tube([(u * sign, v) for u, v in [(.74, -.77), (.86, -1.16), (.52, -.93)]],
                         max(1, line // 2), level=153)
            for hinge in (.747, 1.253):
                ring(hinge * sign, .498, .034, .034)
            ring(sign, .498, .234, .238)
            ring(sign, .498, .183, .187, max(1, line // 2), 152)

        # A short tab carries the pivot from the cup rim without crossing the cushion.
        rounded_tube([(.848, .678), (.793, .723)], line, 210)
        ring(.747, .750, .061, .061)
        boom = [(.343 + .375 * math.cos(a), .791 + .260 * math.sin(a))
                for a in np.linspace(.03, math.pi / 2, 45)]
        rounded_tube(boom)
        x0, y0 = round(cx + .105 * unit), round(cy + .970 * unit)
        x1, y1 = round(cx + .353 * unit), round(cy + 1.131 * unit)
        d.rounded_rectangle((x0, y0, x1, y1), radius=max(1, (y1 - y0) // 2), outline=255, width=line)
        path([(.194, 1.022), (.194, 1.079)], width=max(1, line // 3), level=168)
    else:
        cx, cy = .72*w, .475*h
        unit = .257*h
        faces = Image.new("L", mask.size)
        face_draw = ImageDraw.Draw(faces)
        sides = Image.new("L", mask.size)
        side_draw = ImageDraw.Draw(sides)
        legends = Image.new("L", mask.size)
        legend_draw = ImageDraw.Draw(legends)

        def project(u, v):
            return -1.33 + 2.49*u - .40*v, -.61 + 1.20*v

        def pixel(u, v):
            x, y = project(u, v)
            return round(cx + x*unit), round(cy + y*unit)

        def board(points, width, level):
            path([project(u, v) for u, v in points], width, level)

        perimeter = [(0,0),(1,0),(1,1),(0,1),(0,0)]
        board(perimeter, max(2,line//2), 109)
        lx, ly = pixel(0, 1)
        rx, ry = pixel(1, 1)
        lip = round(.074 * unit)
        d.line([(lx,ly),(lx,ly+lip),(rx,ry+lip),(rx,ry)],
               width=max(1,line//3), fill=82, joint="curve")
        rows = [
            [*[(k,1) for k in "1234567890-="], ("Backspace",3)],
            [("Tab",1.5), *[(k,1) for k in "QWERTYUIOP[]"], ("Backslash",1.5)],
            [("Caps",1.75), *[(k,1) for k in "ASDFGHJKL;'"], ("Enter",2.25)],
            [("Shift",2.25), *[(k,1) for k in "ZXCVBNM,./"], ("Shift",2.75)],
            [("Ctrl",1.25),("Meta",1.25),("Alt",1.25),("Space",6.25),
             ("Alt",1.25),("Fn",1.25),("Menu",1.25),("Ctrl",1.25)],
        ]
        mark = {
            "W": [(.06,.07),(.22,.92),(.47,.34),(.72,.92),(.93,.07)],
            "A": [(.03,.96),(.48,.04),(.93,.96)],
            "S": [(.93,.06),(.20,.06),(.08,.31),(.30,.47),(.77,.47),(.93,.72),(.77,.94),(.05,.94)],
            "D": [(.12,.05),(.12,.95),(.55,.95),(.91,.71),(.91,.30),(.55,.05),(.12,.05)],
        }
        for row, keys in enumerate(rows):
            v = .065 + .174*row
            pos = 0
            for name, width in keys:
                x0 = .040 + (pos+.055)*.92/15
                x1 = .040 + (pos+width-.055)*.92/15
                y0, y1 = v, v+.132
                hot = name in mark
                cap = [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]
                corners = [pixel(a, b) for a, b in cap]
                depth = max(2, round(.010 * unit))
                left, right = corners[3], corners[2]
                side_draw.polygon([left, right, (right[0], right[1] + depth),
                                   (left[0], left[1] + depth)], fill=185 if hot else 138)
                face_draw.polygon(corners, fill=224 if hot else 92)
                board([*cap, cap[0]], max(1, line // 4), 173 if hot else 86)
                board(cap[:2], max(1, line // 3), 221 if hot else 130)
                if hot:
                    strokes = [mark[name]]
                    if name == "A":
                        strokes.append([(.23,.62),(.73,.62)])
                    mx,my = pixel((x0+x1)/2,(y0+y1)/2)
                    cap_width=(x1-x0)*2.49*unit
                    cap_height=(y1-y0)*1.20*unit
                    for stroke in strokes:
                        legend_draw.line([(round(mx + (a - .5) * cap_width * .52),
                                           round(my + (b - .5) * cap_height * .65))
                                          for a, b in stroke], fill=255,
                                         width=max(2, round(line * .54)), joint="curve")
                pos += width
    rail = Image.new("L", mask.size)
    rd = ImageDraw.Draw(rail)
    if keyboard:
        route = ((.10,.89),(.38,.89),(.48,.807),(1.02,.807))
        for i in range(3):
            rd.line([(int(u*w),int((v+i*.026)*h)) for u,v in route],
                    fill=190-i*38, width=max(1,line//3), joint="curve")
    else:
        # The bevel catches the pink from the tube above the desk's right side.
        edge = [(round(u*w), round(v*h)) for u, v in ((.12, .889), (.601, .889), (.69, .816), (1.01, .816))]
        bevel = [(x0, y0 + round(.013*h)) for x0, y0 in edge]
        rd.polygon(edge + bevel[::-1], fill=23)
        rd.line(bevel, fill=76, width=max(1, line // 5), joint="curve")
        rd.line(edge, fill=185, width=max(1, line // 3), joint="curve")
    core = np.asarray(mask, dtype=np.float32)/255
    if keyboard:
        flat_faces = np.asarray(faces, dtype=np.float32)/255
        cap_sides = np.asarray(sides, dtype=np.float32)/255
        lettering = np.asarray(legends, dtype=np.float32)/255
        art += flat_faces[...,None]*L("#A54070")*.81
        art += cap_sides[...,None]*L("#632B4D")*.72
        art += lettering[...,None]*L("#FFF2F8")*2.1
        art += cv.blur(lettering,.009)[...,None]*L("#FF468F")*.66
    rails = np.asarray(rail, dtype=np.float32)/255
    art += core[...,None]*L("#FFB5D7")*1.55 + rails[...,None]*L("#FF579F")
    emission = np.maximum(core,rails)
    art += cv.blur(emission,.014 if keyboard else .011)[...,None]*L("#FF2181")*(1.43 if keyboard else 1.68)
    art += cv.blur(emission,.042 if keyboard else .032)[...,None]*L("#C53288")*(1.18 if keyboard else 1.0)
    return finish(cv,tonemap(base+art),grain=.004,vignette=.23)


SCENES = {"wallpaper": cherry, "wallpaper-2": lambda cv: cherry(cv, dawn=True),
          "neon-headset": desk, "neon-keycaps": lambda cv: desk(cv, keyboard=True)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--size", default="3840x2160")
    args = parser.parse_args()
    width, height = map(int, args.size.split("x"))
    args.output.mkdir(parents=True, exist_ok=True)
    for name, draw in SCENES.items():
        # Keep the output directory useful if rendering is interrupted.
        with tempfile.NamedTemporaryFile(dir=args.output, suffix=".jpg") as temp:
            draw(Canvas(width, height, 73)).save(temp, format="JPEG", quality=91, optimize=True, progressive=True)
            temp.flush()
            (args.output / (name + ".jpg")).write_bytes(Path(temp.name).read_bytes())


if __name__ == "__main__":
    main()
