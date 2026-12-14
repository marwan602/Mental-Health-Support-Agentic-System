const storageKey = 'haven-workflow-v1';

export const scenarios = {
  provisional:{label:'Provisional assessment', title:'Depression-related symptoms', description:'The fictional case describes low mood and difficulty keeping up with everyday routines. The provisional impression is available for professional review.', status:'ready'},
  insufficient:{label:'Insufficient information', title:'More information is needed', description:'The sample does not establish how long the concern has lasted or how much it affects everyday life.', status:'needs-information'},
  multiple:{label:'Multiple possibilities', title:'Several possibilities remain open', description:'The fictional case describes changes in mood and periods of heightened worry. A professional can review the possibilities together.', status:'ready'},
  'none-supported':{label:'No supported condition identified', title:'No supported condition identified in this assessment', description:'This fictional case does not support a condition within the assessed scope. The assessment covered only the concerns discussed here.', status:'review-only'},
  'out-of-scope':{label:'Concern outside assessment scope', title:'This concern needs a different assessment', description:'The concern in this fictional case falls outside this assessment’s scope. A qualified professional can help identify an appropriate assessment.', status:'review-only'},
  contradictory:{label:'Contradictory replies', title:'A detail needs clarification', description:'In this scenario the fictional case reports both usual sleep and disrupted sleep. The sleep history remains unresolved pending clarification.', status:'needs-information'},
  paused:{label:'Pause before finishing', title:'Assessment paused', description:'The current conversation step and fictional replies are saved. The patient can return to finish later.', status:'incomplete'},
  'more-information':{label:'Clinical reasoning needs more information', title:'One more detail would help', description:'The sample reasoning flags a missing timeline. A targeted follow-up is needed before an outcome can be reviewed.', status:'needs-information'},
  unreliable:{label:'Unreliable assessment output', title:'A reliable assessment summary is unavailable', description:'The demo output did not pass validation. The case is available for professional review while the outcome remains unavailable.', status:'review-only'},
  unanswered:{label:'Unanswered or off-topic reply', title:'An assessment question remains open', description:'In this example the reply introduces another concern without answering the original question. The original question remains open.', status:'needs-information'}
};
const phaseLabels = {
  'in-progress':'Assessment in progress',
  incomplete:'Assessment paused',
  'needs-information':'More information needed',
  ready:'Assessment ready for review',
  'review-only':'Professional review needed',
  'awaiting-patient':'Clarification requested',
  'reassessment-ready':'Updated assessment ready for review',
  reviewed:'Assessment reviewed'
};
export const assessmentStatus = record => phaseLabels[record?.assessment?.status] ?? 'Assessment not started';

export function createWorkflow(transport) {
  const memories = new Map();
  function read(id) {
    if (!id) return null;
    if(!transport) return localRecords()[id]??null;
    return memories.get(id) ?? null;
  }
  function list() {
    return transport ? [...memories.values()] : Object.values(localRecords());
  }
  async function refresh() {
    if(!transport)return list();
    const records=await transport.listCases();
    memories.clear();
    for(const record of records)memories.set(record.id,record);
    return list();
  }
  async function dispatch(id,command,payload={}) {
    if (!id) throw new Error('Sign in to a demo account before opening a shared case.');
    if(transport){
      const record=await transport.apply(id,{command,payload});
      if(record)memories.set(id,record);
      else memories.delete(id);
      return record;
    }
    const records=localRecords();
    const previous=records[id]??{id,name:'Demo patient',assessment:null,plan:null,events:[]};
    const next=reduce(previous,command,payload);
    if(next)records[id]=next;
    else delete records[id];
    localStorage.setItem(storageKey,JSON.stringify(records));
    return next;
  }
  return {read,list,refresh,dispatch};
}

function localRecords(){
  try {
    const records=JSON.parse(localStorage.getItem(storageKey));
    return records && typeof records==='object'&&!Array.isArray(records)?records:{};
  } catch { return {}; }
}
function now(){return new Date().toISOString();}
function event(record,type,data){
  record.events.push({id:crypto.randomUUID(),type,at:now(),...data});
}
function reduce(previous,command,data){
  const next=structuredClone(previous);
  const assessment=next.assessment;
  switch(command){
    case 'start': {
      if(assessment)return next;
      next.name=data.name;
      next.assessment={status:'in-progress',scenario:data.scenario,startedAt:now(),replies:[],versions:[],request:null,review:null};
      break;
    }
    case 'save-reply':
      if(!assessment||!['in-progress','incomplete'].includes(assessment.status))return next;
      assessment.replies.push({question:data.question,text:data.text,at:now()});
      assessment.status='in-progress';
      break;
    case 'pause':
      if(assessment?.status==='in-progress')assessment.status='incomplete';
      break;
    case 'submit-assessment': {
      if(!assessment||!['in-progress','incomplete'].includes(assessment.status))return next;
      const scenario=scenarios[assessment.scenario]??scenarios.provisional;
      assessment.status=scenario.status==='incomplete'?'incomplete':scenario.status;
      if(assessment.status!=='incomplete'){
        assessment.versions.push({version:1,title:scenario.title,summary:scenario.description,at:now()});
        event(next,'Assessment submitted',{detail:scenario.title});
        if(scenario.status==='ready')next.plan={status:'pending',draft:defaultPlan(),active:null};
      }
      break;
    }
    case 'request-information':
      if(!assessment?.versions.length)throw new Error('An assessment must be submitted before requesting clarification.');
      assessment.request={question:data.question,at:now(),answeredAt:null};
      assessment.status='awaiting-patient';
      event(next,'Clarification requested',{detail:data.question});
      break;
    case 'reply-to-request': {
      if(assessment?.status!=='awaiting-patient'||!assessment.request)throw new Error('This case has no open clarification request.');
      const request=assessment.request;
      request.answeredAt=now();
      assessment.replies.push({question:request.question,text:data.answer,at:now()});
      assessment.versions.push({version:assessment.versions.length+1,title:'Updated assessment ready for professional review',
        summary:'The patient provided clarification. Review the new reply alongside the previous assessment.',at:now()});
      assessment.status='reassessment-ready';
      event(next,'Clarification answered',{detail:'An updated assessment version is available.'});
      break;
    }
    case 'review-assessment':
      if(!assessment?.versions.length||assessment.status==='awaiting-patient')throw new Error('Resolve the open clarification before recording a review.');
      assessment.review={decision:data.decision,rationale:data.rationale,at:now()};
      assessment.status='reviewed';
      if(!next.plan&&data.decision==='Proceed with a plan')next.plan={status:'pending',draft:defaultPlan(),active:null};
      event(next,'Assessment reviewed',{detail:data.decision});
      break;
    case 'review-plan': {
      if(!next.plan?.draft)throw new Error('This case has no plan ready for review.');
      const plan=next.plan;
      if(data.decision==='approve' && assessment.status!=='reviewed')
        throw new Error('Record the assessment review before approving this plan.');
      if(data.decision==='approve' && !plan.active && assessment.review?.decision!=='Proceed with a plan')
        throw new Error('Record a review decision to proceed with a plan before approving.');
      const draft={...plan.draft,goal:data.goal,activities:data.activities};
      plan.draft=draft;
      plan.status=data.decision==='approve'?'approved':'revision';
      if(data.decision==='approve')plan.active={...draft,version:(plan.active?.version??0)+1,approvedAt:now()};
      plan.rationale=data.rationale;
      event(next,data.decision==='approve'?'Treatment plan approved':'Treatment plan returned for revision',{detail:data.rationale});
      break;
    }
    case 'revise-plan':
      if(!next.plan?.active)throw new Error('This case has no approved plan to revise.');
      next.plan={...next.plan,status:'pending',draft:{goal:next.plan.active.goal,activities:next.plan.active.activities}};
      event(next,'Plan revision opened',{detail:'The existing approved plan remains active.'});
      break;
    case 'session-booked':case 'session-cancelled':case 'session-completed':case 'feedback':case 'checkin':case 'change-report':case 'review-progress':
      event(next,data.title,{detail:data.detail,score:data.score,session:data.session});
      break;
    case 'reset': return null;
    default: throw new Error('This workflow action is unavailable.');
  }
  return next;
}
function defaultPlan(){
  return {goal:'Choose one manageable daily activity and review what makes it easier to follow through.',
    activities:'Build a steadier routine, practice coping skills, and prepare for setbacks.'};
}

// The backend authenticates the user, authorizes role-specific commands and returns an updated case.
export function createHttpWorkflowTransport(base='/api/workflow', fetcher=fetch) {
  async function request(path, options={}) {
    const response=await fetcher(base+path,{...options,credentials:'same-origin',headers:{Accept:'application/json',...options.headers}});
    if(response.status===204)return null;
    if(!response.ok) {
      const error=await response.json().catch(()=>null);
      throw new Error(error?.message ?? 'The workflow service could not save this step.');
    }
    return response.json();
  }
  return {
    listCases:()=>request('/cases'),
    apply:(id,command)=>request('/cases/'+encodeURIComponent(id)+'/commands',{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(command)
    })
  };
}
