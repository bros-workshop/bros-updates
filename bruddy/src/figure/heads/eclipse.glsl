void eclipse(vec2 q){
 float roll=pulseAt(sat(.5-.39*q.y));
 float phase=tau*headTime*.25;
 vec2 p=q+vec2(.74+.16*walking+.67*gust(),.005+.083*sin(phase)+.12*gust());
 float size=1.60+.07*roll+.09*flash();
 p.y+=1.50*sleepMix;
 float d=max(length(p)-size, -q.y-3.+2.46*sleepMix);
 vec3 heat=mix(vec3(1.,.16,.64),vec3(1.,.54,.24),smoothstep(-.89,.51,p.y));
 heat=mix(heat,vec3(1.,.95,.55),smoothstep(.14,1.5,p.y));
 float y=p.y+.24*roll+.045*sin(phase);
 float stripe=mod(.36-y,.261);
 float gap=step(y,.36)*(.055+.093*sat(.23-.6*y))*(1.-flash());
 float cut=gap>0.?fillEdge(abs(stripe-.13)-gap*.5):0.;
 shine(vec3(1.,.19,.56),.5*exp(-abs(d)*5.5)*(1.-white));
 over(mix(vec3(.24,.04,.40),vec3(.68,.06,.43),white),fillEdge(d-.045));
 over(heat*(1.-.12*white),fillEdge(d)*(1.-cut));
 over(vec3(1.,.91,.55),fillEdge(abs(d)-.019)*(1.-cut)*.78);
}
