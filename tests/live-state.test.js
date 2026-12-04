import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {deadlineState} from '../src/deadline.js';
import {batchPhase} from '../src/round-flow.js';
import * as game from '../src/game-view.js';
import {CLASS_NAMES,CLASS_KEYS} from '../src/arena-view.js';

// Execute the actual controller with a small DOM and controllable network. These
// tests exercise response ordering and user edits without relying on wall clocks.
const controller=readFileSync(new URL('../live.js',import.meta.url),'utf8')
  .replace(/^import .*;\s*$/gm,'');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const response=(data,status=200)=>({ok:status<400,status,json:async()=>data});
function deferred(){let resolve,reject;const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});return {promise,resolve,reject};}

async function setup(){
  const ids=new Map();const timers=new Map();let doc;
  class Node {
    constructor(tag='div'){
      this.tagName=tag;this.children=[];this.dataset={};this.value='';this.textContent='';
      this.disabled=false;this.hidden=false;this.attributes={};this.listeners=new Map();this.style={};
      this.textNode={nodeType:3,textContent:''};const classes=new Set();
      this.classList={add:(...xs)=>xs.forEach(x=>classes.add(x)),remove:(...xs)=>xs.forEach(x=>classes.delete(x)),
        contains:x=>classes.has(x),toggle:(x,force)=>{const on=force??!classes.has(x);if(on)classes.add(x);else classes.delete(x);return on;}};
    }
    get firstChild(){return this.children[0]||this.textNode;}
    append(...children){this.children.push(...children);}
    replaceChildren(...children){if(this.contains(doc.activeElement))doc.activeElement=doc.body;this.children=[...children];}
    contains(node){return node===this||this.children.some(child=>child.contains?.(node));}
    setAttribute(key,value){this.attributes[key]=String(value);}
    removeAttribute(key){delete this.attributes[key];}
    getAttribute(key){return this.attributes[key]??null;}
    addEventListener(type,fn){const list=this.listeners.get(type)||[];list.push(fn);this.listeners.set(type,list);}
    fire(type){return Promise.all((this.listeners.get(type)||[]).map(fn=>fn({preventDefault(){}})));}
    focus(){doc.activeElement=this;}
    scrollIntoView(){}
    remove(){}
    querySelector(selector){
      const all=this.children.flatMap(child=>[child,...(child.descendants?.()||[])]);
      if(selector==='button:not(:disabled)')return all.find(child=>child.tagName==='button'&&!child.disabled)||null;
      if(selector==='button'){
        let button=all.find(child=>child.tagName==='button');
        if(!button){button=new Node('button');this.append(button);}return button;
      }
      return null;
    }
    descendants(){return this.children.flatMap(child=>[child,...(child.descendants?.()||[])]);}
  }
  const $=id=>{if(!ids.has(id))ids.set(id,new Node(id.includes('save')?'button':'div'));return ids.get(id);};
  doc={body:new Node('body'),visibilityState:'visible',activeElement:null,
    getElementById:$,createElement:tag=>new Node(tag),createTextNode:text=>({nodeType:3,textContent:text}),
    querySelectorAll:()=>[],querySelector(selector){
      const match=/^\[data-(pick|remove)-id="(\d+)"\]$/.exec(selector);
      if(!match)return null;
      const key=match[1]==='pick'?'pickId':'removeId';
      return [...ids.values()].flatMap(node=>node.descendants()).find(node=>node.dataset?.[key]===match[2])||null;
    }};
  doc.activeElement=doc.body;
  const state={round:'r1',picks:{r1:[101]},notes:{r1:'saved note'},forecasts:{r1:60},requests:[],hooks:[],
    samples:[{id:101,label:3,votes:0},{id:102,label:5,votes:0}]};
  const currentInfo=(round=state.round)=>({mode:'LIVE',server_time:Date.now()/1000,
    round:{id:round,status:'OPEN',targets:[3,5],closes_at:Date.now()/1000+3600},
    metrics:{public:{overall_loss:0.8,accuracy:0.6}},vote_summary:{voter_count:1,vote_count:1,forecast_count:1}});
  const fetch=async(url,opts={})=>{
    const method=opts.method||'GET';state.requests.push({url,method,body:opts.body});
    const ix=state.hooks.findIndex(h=>h.url===url&&h.method===method);
    if(ix>=0){const [hook]=state.hooks.splice(ix,1);return hook.promise;}
    if(url==='/v1/rounds/current')return response(currentInfo());
    if(url==='/v1/game/me')return response({total_points:0,items:[]});
    if(url==='/v1/rounds/history')return response({items:[]});
    if(url.startsWith('/v1/samples?'))return response({items:state.samples,total:state.samples.length});
    const m=/^\/v1\/rounds\/([^/]+)\/(.*)$/.exec(url);const round=m?.[1],part=m?.[2];
    if(part==='picks/me')return response({ids:[...(state.picks[round]||[])],note:state.notes[round]||''});
    if(part==='forecast/me'&&method==='GET')return response({probability_pct:state.forecasts[round]??null});
    if(part==='forecast/me'&&method==='PUT'){state.forecasts[round]=JSON.parse(opts.body).probability_pct;return response({status:'saved'});}
    if(part==='note'&&method==='PUT'){state.notes[round]=JSON.parse(opts.body).text;return response({status:'saved'});}
    if(part?.startsWith('picks/')&&method==='PUT'){state.picks[round]=[...new Set([...(state.picks[round]||[]),Number(part.split('/')[1])])];return response({status:'created'});}
    if(part?.startsWith('picks/')&&method==='DELETE'){state.picks[round]=(state.picks[round]||[]).filter(id=>id!==Number(part.split('/')[1]));return response({deleted:true});}
    throw Error('Unexpected request: '+method+' '+url);
  };
  const context=vm.createContext({document:doc,window:{innerWidth:1440,matchMedia:()=>({matches:true}),addEventListener(){}},
    fetch,URLSearchParams,Date,setTimeout,clearTimeout,setInterval:(fn,ms)=>timers.set(ms,fn),
    CLASS_NAMES,CLASS_KEYS,$,deadlineState,batchPhase,...game,
    updateQuest(){},setMetric(){},setSystemMessage(){},setupMobileVoteLink(){},renderResults(){},
    renderPicks(list,{disabled,onRemove}){
      const nodes=list.map(id=>{const button=new Node('button');button.dataset.removeId=String(id);button.disabled=disabled;button.addEventListener('click',()=>onRemove(id));return button;});
      $('my-picks').replaceChildren(...nodes);$('my-count').textContent=`${list.length} / 10`;
    },
    createSampleCard({id,selected,disabled,onToggle}){
      const card=new Node('article'),button=new Node('button');button.dataset.pickId=String(id);button.disabled=disabled;
      button.addEventListener('click',()=>onToggle(id,!selected));card.append(button);return card;
    }});
  vm.runInContext(controller,context);await tick();await tick();
  const run=code=>vm.runInContext(code,context);
  const hold=(url,method='GET')=>{const d=deferred();state.hooks.push({url,method,promise:d.promise});return d;};
  const input=async(id,value)=>{$(id).value=String(value);await $(id).fire('input');};
  return {$,state,doc,run,hold,input,currentInfo,timers};
}

test('a delayed current-round response cannot roll back a newer round',async()=>{
  const h=await setup();const old=h.hold('/v1/rounds/current');const first=h.run('refreshAll()');
  h.state.round='r2';h.state.picks.r2=[102];await h.run('refreshAll()');
  old.resolve(response(h.currentInfo('r1')));await first;
  assert.equal(h.run('current.id'),'r2');assert.equal(h.$('my-count').textContent,'1 / 10');
  assert.deepEqual(Array.from(h.run('picks')),[102]);
});

test('old-round picks and notes cannot overwrite the next round',async()=>{
  const h=await setup();const old=h.hold('/v1/rounds/r1/picks/me');const first=h.run('refreshPicks()');
  h.state.round='r2';h.state.picks.r2=[102];h.state.notes.r2='new round note';await h.run('refreshAll()');
  old.resolve(response({ids:[101,103],note:'old round note'}));await first;
  assert.deepEqual(Array.from(h.run('picks')),[102]);assert.equal(h.$('reason-live').value,'new round note');
});

test('an unsaved note is archived and is never carried into a new-round save',async()=>{
  const h=await setup();await h.input('reason-live','unfinished r1 reasoning');
  h.state.round='r2';await h.run('refreshAll()');
  assert.equal(h.$('previous-note-draft').hidden,false);
  assert.equal(h.$('previous-note-text').value,'unfinished r1 reasoning');
  assert.match(h.$('previous-note-round').textContent,/r1/);
  assert.equal(h.$('reason-live').value,'');
  await h.$('save-reason').fire('click');
  const saved=h.state.requests.find(r=>r.method==='PUT'&&r.url==='/v1/rounds/r2/note');
  assert.deepEqual(JSON.parse(saved.body),{text:''});
});

test('editing a note during its save preserves the newer unsaved text',async()=>{
  const h=await setup();await h.input('reason-live','submitted note');
  const save=h.hold('/v1/rounds/r1/note','PUT');const pending=h.$('save-reason').fire('click');
  await h.input('reason-live','newer draft while saving');
  h.state.notes.r1='submitted note';save.resolve(response({status:'saved'}));await pending;
  await h.run('refreshAll()');
  assert.equal(h.$('reason-live').value,'newer draft while saving');assert.equal(h.run('noteDirty'),true);
  assert.match(h.$('note-state').textContent,/未保存/);
});

test('a note read begun before a successful save cannot restore the previous text',async()=>{
  const h=await setup();const old=h.hold('/v1/rounds/r1/picks/me');const pending=h.run('refreshPicks()');
  await h.input('reason-live','new saved note');await h.$('save-reason').fire('click');
  old.resolve(response({ids:[101],note:'saved note'}));await pending;
  assert.equal(h.$('reason-live').value,'new saved note');assert.equal(h.run('noteDirty'),false);
});

test('editing a forecast during its save keeps the displayed value unsaved',async()=>{
  const h=await setup();await h.input('forecast-range',65);
  const save=h.hold('/v1/rounds/r1/forecast/me','PUT');const pending=h.$('forecast-form').fire('submit');
  await h.input('forecast-range',80);h.state.forecasts.r1=65;
  save.resolve(response({status:'saved'}));await pending;await h.run('refreshForecast()');
  assert.equal(h.$('forecast-range').value,'80');assert.equal(h.run('forecastPct'),65);
  assert.equal(h.run('forecastDirty'),true);assert.match(h.$('forecast-status').textContent,/80%.*未保存/);
});

test('forecast reads started before a save cannot replace the confirmed saved forecast',async()=>{
  const h=await setup();const old=h.hold('/v1/rounds/r1/forecast/me');const pending=h.run('refreshForecast()');
  await h.input('forecast-range',75);await h.$('forecast-form').fire('submit');
  old.resolve(response({probability_pct:60}));await pending;
  assert.equal(h.run('forecastPct'),75);assert.equal(h.$('forecast-range').value,'75');
});

test('an old-round save completion does not mark the new round forecast as saved',async()=>{
  const h=await setup();await h.input('forecast-range',75);
  const save=h.hold('/v1/rounds/r1/forecast/me','PUT');const pending=h.$('forecast-form').fire('submit');
  h.state.round='r2';await h.run('refreshAll()');save.resolve(response({status:'saved'}));await pending;
  assert.equal(h.run('forecastPct'),null);assert.equal(h.$('forecast-range').value,'60');
  assert.match(h.$('forecast-status').textContent,/まだ予測/);
});

test('a score fetch failure does not misreport a successful forecast save',async()=>{
  const h=await setup();await h.input('forecast-range',70);
  const score=h.hold('/v1/game/me');score.resolve(response({error:'temporarily unavailable'},503));
  await h.$('forecast-form').fire('submit');
  assert.equal(h.run('forecastPct'),70);assert.match(h.$('forecast-status').textContent,/予測は保存済み/);
  assert.doesNotMatch(h.$('forecast-status').textContent,/予測を保存できません/);
});

test('background refresh keeps unchanged cards and keyboard focus',async()=>{
  const h=await setup();const button=h.doc.querySelector('[data-pick-id="101"]');button.focus();
  await h.run('refreshAll({background:true})');
  assert.equal(h.doc.querySelector('[data-pick-id="101"]'),button);assert.equal(h.doc.activeElement,button);
  const remove=h.doc.querySelector('[data-remove-id="101"]');remove.focus();
  await h.run('refreshAll({background:true})');
  assert.equal(h.doc.activeElement.dataset.removeId,'101');
});

test('a completed vote does not steal focus from a note edited while it was saving',async()=>{
  const h=await setup();h.doc.querySelector('[data-pick-id="102"]').focus();
  const save=h.hold('/v1/rounds/r1/picks/102','PUT');const pending=h.run('vote(102,true)');
  h.$('reason-live').focus();await h.input('reason-live','typing elsewhere');h.state.picks.r1=[101,102];
  save.resolve(response({status:'created'}));await pending;
  assert.equal(h.doc.activeElement,h.$('reason-live'));assert.equal(h.$('reason-live').value,'typing elsewhere');
});

test('delayed picks read cannot remove a newly confirmed vote',async()=>{
  const h=await setup();const old=h.hold('/v1/rounds/r1/picks/me');const pending=h.run('refreshPicks()');
  await h.run('vote(102,true)');old.resolve(response({ids:[101],note:'saved note'}));await pending;
  assert.deepEqual(Array.from(h.run('picks')),[101,102]);
});
