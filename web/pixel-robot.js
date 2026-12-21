// 픽셀 로봇: <canvas id="pxbot"></canvas> 를 두고 이 파일을 불러오면 됩니다.
// 상태 바꾸기: PX.setState('idle'|'listen'|'think'|'talk'), 손 흔들기: PX.greet()
(()=>{
// ---- pixel robot: drawn on a 36x44 grid, animated in steps like a game sprite ----
const K=document.body, cvs=document.getElementById('pxbot'), g=cvs.getContext('2d');
const GW=36, GH=48; cvs.width=GW; cvs.height=GH;
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
const PAL={k:'#1b2340',w:'#f6f8fd',l:'#cdd8ea',s:'#9aaac4',b:'#2f6fe0',B:'#1a4aa8',d:'#121a2e',D:'#2a3a5c',c:'#6ff3ff',C:'#2bb8d6',r:'#ff5a36',R:'#ffb199',p:'#ff8fb0',y:'#ffd34d'};
let buf;
const clear=()=>{buf=Array.from({length:GH},()=>Array(GW).fill(null));};
const px=(x,y,c)=>{y+=2;if(x>=0&&y>=0&&x<GW&&y<GH)buf[y][x]=c;};
const rect=(x,y,w,h,c)=>{for(let j=0;j<h;j++)for(let i=0;i<w;i++)px(x+i,y+j,c);};
// rounded rect with a 1px outline; r = corner cut in pixels
function rr(x,y,w,h,r,fill,line){
 const inside=(i,j)=>{if(i<0||j<0||i>=w||j>=h)return false;const dx=i<r?r-i-.5:(i>=w-r?i-(w-r)+.5:0), dy=j<r?r-j-.5:(j>=h-r?j-(h-r)+.5:0);return dx*dx+dy*dy<=r*r;};
 for(let j=0;j<h;j++)for(let i=0;i<w;i++)if(inside(i,j)){
  const edge=line&&(!inside(i-1,j)||!inside(i+1,j)||!inside(i,j-1)||!inside(i,j+1)||i===0||j===0||i===w-1||j===h-1);
  px(x+i,y+j,edge?line:fill);}
}
function draw(f){
 clear();
 const Y=f.y;
 // antenna
 rect(17,4+Y,2,3,'s');px(16,4+Y,'k');px(19,4+Y,'k');px(16,5+Y,'k');px(19,5+Y,'k');px(16,6+Y,'k');px(19,6+Y,'k');
 const ball=['.kkkk.','kwrrrk','krrrrk','.kkkk.'];ball.forEach((row,j)=>[...row].forEach((c,i)=>{if(c!=='.')px(15+i,j+Y,c==='r'&&!f.ant?'R':(c==='w'&&!f.ant?'w':c));}));
 // ears
 rr(1,11+Y,5,8,1,'b','k');px(2,13+Y,'c');px(2,14+Y,'c');
 rr(30,11+Y,5,8,1,'b','k');px(33,13+Y,'c');px(33,14+Y,'c');
 // head
 rr(4,6+Y,28,18,5,'w','k');
 for(let i=7;i<29;i++)px(i,22+Y,'l');for(let j=10;j<21;j++)px(30,j+Y,'l');
 px(7,9+Y,'w');
 // screen
 rr(7,9+Y,22,12,3,'d',null);
 rect(10,10+Y,4,1,'D');px(9,11+Y,'D');
 // eyes
 const ex=f.ex, ey=f.ey;
 for(const cx of [11,21]){
  const x=cx+ex, y=12+Y+ey;
  if(f.eye==='open'){const hh=f.big?6:5;rect(x,y,4,hh,'c');px(x,y,'d');px(x+3,y,'d');px(x,y+hh-1,'d');px(x+3,y+hh-1,'d');px(x+1,y+1,'w');rect(x+1,y+hh-2,3,1,'C');}
  else if(f.eye==='blink'){rect(x,y+3,4,1,'c');}
  else if(f.eye==='happy'){px(x-1,y+4,'c');px(x,y+3,'c');px(x+1,y+2,'c');px(x+2,y+2,'c');px(x+3,y+3,'c');px(x+4,y+4,'c');}
  else if(f.eye==='half'){rect(x,y+2,4,3,'c');px(x,y+4,'d');px(x+3,y+4,'d');}
 }
 // cheeks
 rect(8,18+Y,2,1,'p');rect(26,18+Y,2,1,'p');
 // mouth
 const m=f.mouth, my=17+Y;
 if(m===0){px(16,my,'c');px(17,my+1,'c');px(18,my+1,'c');px(19,my,'c');}
 if(m===1){rect(16,my,4,1,'c');}
 if(m===2){rect(16,my,4,2,'c');rect(17,my+1,2,1,'C');}
 if(m===3){rect(17,my-1,2,1,'c');rect(16,my,4,2,'c');rect(17,my+2,2,1,'c');rect(17,my,2,2,'C');}
 // neck
 rect(15,24+Y,6,2,'s');px(14,24+Y,'k');px(21,24+Y,'k');px(14,25+Y,'k');px(21,25+Y,'k');
 // arms (behind body edges)
 const arm=(side,pose)=>{const x=side<0?5:27;
  if(pose==='down'){rr(x,28+Y,4,9,2,'w','k');rect(x+1,34+Y,2,2,'b');}
  else if(pose==='lift'){rr(x+side,27+Y,4,9,2,'w','k');rect(x+1+side,33+Y,2,2,'b');}
  else if(pose==='up'||pose==='up2'){const o=pose==='up'?0:1;rr(x+side*(1+o),17+Y,4,10,2,'w','k');rect(x+1+side*(1+o),18+Y,2,2,'b');}
  else if(pose==='half'){rr(x+side,22+Y,4,9,2,'w','k');rect(x+1+side,23+Y,2,2,'b');}
 };
 arm(-1,f.armL);arm(1,f.armR);
 // body
 rr(9,26+Y,18,14,5,'w','k');
 for(let i=12;i<24;i++)px(i,38+Y,'l');for(let j=30;j<37;j++)px(25,j+Y,'l');
 rr(13,29+Y,10,6,1,'b','B');rect(15,31+Y,2,2,f.led?'c':'C');rect(18,31+Y,3,1,'y');rect(18,33+Y,2,1,'R');
 // thought dots above the head while thinking
 if(f.dots){for(let i=0;i<f.dots;i++){rect(24+i*3,1+Y-i,2,2,'y');}}
 // jet flame
 if(f.jet){rect(16,40+Y,4,1,'c');rect(17,41+Y,2,1+(f.jet>1?1:0),'C');}
 // paint
 g.clearRect(0,0,GW,GH);
 for(let y=0;y<GH;y++)for(let x=0;x<GW;x++){const c=buf[y][x];if(c){g.fillStyle=PAL[c];g.fillRect(x,y,1,1);}}
 // shadow on the floor (shrinks when the robot floats up)
 g.fillStyle='rgba(11,47,107,.25)';const sw=f.y<0?10:12;g.fillRect(18-sw/2,46,sw,1);g.fillRect(18-sw/2+2,47,sw-4,1);
}

// ---- state machine, ticking at 10 frames per second ----
let st='idle', waveT=-99, blinkAt=2, glanceAt=3, glance=[0,0];
function setState(s){st=s;K.dataset.st=s;}
function greet(){waveT=performance.now()/1000;}
let lastTick=0, mouthSeq=[0,2,3,2,1,2,3,1,0,2,1,3,2,0];
function tick(){
 const t=performance.now()/1000;
 const f={y:0,ex:0,ey:0,eye:'open',big:false,mouth:0,armL:'down',armR:'down',ant:Math.floor(t*1.5)%2===0,led:Math.floor(t*2)%2===0,jet:1+Math.floor(t*8)%2};
 if(!reduce)f.y=(Math.floor(t*2)%2)?-1:0;
 if(t>glanceAt){glance=st==='idle'&&Math.random()<.7?[Math.random()<.5?-1:1,Math.random()<.3?-1:0]:[0,0];glanceAt=t+1.5+Math.random()*3;}
 if(st==='idle'){f.ex=glance[0];f.ey=glance[1];}
 if(st==='listen'){f.big=true;f.armL='lift';f.armR='lift';f.ant=Math.floor(t*6)%2===0;f.ex=1;}
 if(st==='think'){f.eye='half';f.ex=Math.floor(t*.8)%2?1:-1;f.ey=-1;f.mouth=1;f.armR='half';f.ant=Math.floor(t*4)%2===0;f.dots=1+Math.floor(t*3)%3;}
 if(st==='talk'){const ph=(t%2.1)<1.85;f.mouth=ph?mouthSeq[Math.floor(t*10)%mouthSeq.length]:0;
  f.armL=Math.floor(t*2.5)%2?'lift':'down';f.armR=Math.floor(t*2.5+1)%2?'lift':'down';f.led=Math.floor(t*6)%2===0;
  if(Math.sin(t*.6)>.8)f.eye='happy';}
 const w=t-waveT;
 if(w<2.2){f.eye='happy';f.armR=Math.floor(w*5)%2?'up':'up2';if(w<.4&&!reduce)f.y=-2;}
 const bt=t-blinkAt; if(bt>0&&bt<.12&&f.eye==='open')f.eye='blink'; if(bt>=.12)blinkAt=t+(Math.random()<.2?.3:2.2+Math.random()*3);
 draw(f);
}
function loop(ms){if(ms-lastTick>=100){lastTick=ms;tick();}requestAnimationFrame(loop);}
requestAnimationFrame(loop);

window.PX={setState,greet};
})();
