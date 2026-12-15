import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const ITEMS = [
  ["design","Design conformity"],["measurements","Measurements"],["cutting","Cutting quality"],
  ["assembly","Assembly"],["sticking","Sticking / bonding"],["polishing","Polishing"],
  ["finishing","Finishing"],["colour","Colour consistency"],["electrical_led","Electrical / LED"],
  ["appearance","Overall appearance"],["packing","Packing readiness"]
];
const rows = value => Array.isArray(value) ? value : value?.results || [];
const blankResults = () => Object.fromEntries(ITEMS.map(([code]) => [code,{result:"",reason:""}]));

export default function QCWorkspace({ user, options, onError }) {
  const [jobs,setJobs] = useState([]);
  const [inspections,setInspections] = useState([]);
  const [jobCard,setJobCard] = useState("");
  const [reinspectionOf,setReinspectionOf] = useState("");
  const [results,setResults] = useState(blankResults());
  const [defects,setDefects] = useState([]);
  const [remarks,setRemarks] = useState("");
  const [evidence,setEvidence] = useState(null);
  const [loading,setLoading] = useState(false);
  const [saving,setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [jobData,qcData] = await Promise.all([
        api.get("/job-cards/"), api.get("/production/qc-inspections/")
      ]);
      setJobs(rows(jobData));
      setInspections(rows(qcData));
    } catch (error) { onError(error.message); }
    finally { setLoading(false); }
  },[onError]);

  useEffect(()=>{load();},[load]);

  const selectedJob = jobs.find(job=>job.id===jobCard);
  const staff = (options.staff||[]).filter(person=>(person.division_ids||[]).includes(selectedJob?.division));
  const jobInspections = inspections.filter(item=>item.job_card===jobCard).sort((a,b)=>b.inspection_number-a.inspection_number);
  const latestInspection = jobInspections[0] || null;
  const previous = latestInspection && latestInspection.status!=="passed" ? [latestInspection] : [];

  function updateResult(code,key,value) {
    setResults(current=>({...current,[code]:{...current[code],[key]:value}}));
  }
  function updateDefect(index,key,value) {
    setDefects(current=>current.map((item,i)=>i===index?{...item,[key]:value}:item));
  }
  function reset() {
    setJobCard("");setReinspectionOf("");setResults(blankResults());setDefects([]);
    setRemarks("");setEvidence(null);
  }

  async function submit(event) {
    event.preventDefault();setSaving(true);onError("");
    try {
      if(!evidence) throw new Error("Upload an inspection photo or evidence before saving the QC inspection.");
      let evidenceId=null;
      if(evidence) {
        const qcStage=selectedJob?.stages?.find(stage=>stage.stage_code==="final-assembly-qc");
        if(!qcStage) throw new Error("This job card has no Final Assembly / QC stage.");
        const body=new FormData();
        body.append("file",evidence);body.append("context_type","production_stage");body.append("context_id",qcStage.id);
        const uploaded=await api.upload("/files/upload/",body);
        evidenceId=uploaded.id;
      }
      await api.post("/production/qc-inspections/",{
        job_card:jobCard,checklist_results:results,defects,remarks,
        evidence_file:evidenceId,reinspection_of:reinspectionOf||null
      });
      reset();await load();
    } catch(error) { onError(error.message); }
    finally { setSaving(false); }
  }

  return <div className="operations-workspace">
    <div className="toolbar">
      <span className="muted">{loading?"Loading quality records…":"Division-scoped quality control"}</span>
      <span className="spacer"/>
      <button className="secondary" onClick={load} disabled={loading}>↻ Refresh</button>
    </div>
    <form className="panel create-form" onSubmit={submit}>
      <div className="panel-head"><div><h3>New QC inspection</h3><p className="muted">Complete every checklist item. Failed inspections return work to the selected production stage; re-inspections create a new immutable record.</p></div></div>
      <div className="form-grid">
        <label>Job card<select required value={jobCard} onChange={event=>{setJobCard(event.target.value);setReinspectionOf("");setDefects([]);}}><option value="">Select job card</option>{jobs.map(job=><option key={job.id} value={job.id}>{job.job_number}</option>)}</select></label>
        <label>Re-inspection of<select value={reinspectionOf} onChange={event=>setReinspectionOf(event.target.value)}><option value="">New inspection</option>{previous.map(item=><option key={item.id} value={item.id}>Inspection #{item.inspection_number} — {item.status.replaceAll("_"," ")}</option>)}</select></label>
      </div>
      <h4>Inspection checklist</h4>
      <div className="form-grid">
        {ITEMS.map(([code,title])=><div className="qc-check-row" key={code}>
          <label>{title}<select required value={results[code].result} onChange={event=>updateResult(code,"result",event.target.value)}><option value="">Select result</option><option value="passed">Passed</option><option value="failed">Failed</option><option value="not_applicable">Not applicable</option></select></label>
          {results[code].result==="not_applicable"&&<label>Reason<input required value={results[code].reason} onChange={event=>updateResult(code,"reason",event.target.value)}/></label>}
        </div>)}
      </div>
      <div className="panel-head"><div><h4>Defects and rework</h4><p className="muted">Assign each defect to the production stage responsible for correction.</p></div><button type="button" className="secondary" onClick={()=>setDefects(items=>[...items,{checklist_item:"",defect_type:"",severity:"minor",description:"",rework_stage:"",assigned_to:""}])}>＋ Add defect</button></div>
      {defects.map((defect,index)=><div className="form-grid" key={index}>
        <label>Checklist item<select required value={defect.checklist_item} onChange={event=>updateDefect(index,"checklist_item",event.target.value)}><option value="">Select item</option>{ITEMS.filter(([code])=>results[code].result==="failed").map(([code,title])=><option key={code} value={code}>{title}</option>)}</select></label>
        <label>Defect type<input required value={defect.defect_type} onChange={event=>updateDefect(index,"defect_type",event.target.value)}/></label>
        <label>Severity<select value={defect.severity} onChange={event=>updateDefect(index,"severity",event.target.value)}><option value="minor">Minor</option><option value="major">Major</option><option value="critical">Critical</option></select></label>
        <label>Rework stage<select required value={defect.rework_stage} onChange={event=>updateDefect(index,"rework_stage",event.target.value)}><option value="">Select stage</option>{(selectedJob?.stages||[]).map(stage=><option key={stage.id} value={stage.id}>{stage.stage_name}</option>)}</select></label>
        <label>Assign to<select value={defect.assigned_to} onChange={event=>updateDefect(index,"assigned_to",event.target.value)}><option value="">Unassigned</option>{staff.map(person=><option key={person.id} value={person.id}>{person.name}</option>)}</select></label>
        <label>Description<input required value={defect.description} onChange={event=>updateDefect(index,"description",event.target.value)}/></label>
        <button type="button" className="secondary" onClick={()=>setDefects(items=>items.filter((_,i)=>i!==index))}>Remove defect</button>
      </div>)}
      <label>Inspection remarks<textarea value={remarks} onChange={event=>setRemarks(event.target.value)}/></label>
      <label>Inspection photo / evidence (required)<input type="file" accept="image/*,.pdf" required onChange={event=>setEvidence(event.target.files?.[0]||null)}/></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={reset}>Reset</button><button className="primary" disabled={saving||!jobCard||!evidence}>{saving?"Saving…":"Save QC inspection"}</button></div>
    </form>
    <div className="panel table-panel">
      <div className="panel-head"><div><h3>QC inspection history</h3><p className="muted">Inspection records are immutable; corrections are recorded as re-inspections.</p></div></div>
      <div className="table-scroll"><table><thead><tr><th>Job</th><th>Inspection</th><th>Status</th><th>Inspector</th><th>Date</th><th>Defects</th><th>Re-inspection</th></tr></thead><tbody>
        {inspections.map(item=><tr key={item.id}><td>{item.job_number}</td><td>#{item.inspection_number}</td><td>{item.status.replaceAll("_"," ")}</td><td>{item.inspector_name}</td><td>{new Date(item.inspected_at).toLocaleString()}</td><td>{item.defects.length}</td><td>{item.reinspection_number ? "After #" + item.reinspection_number : "—"}</td></tr>)}
      </tbody></table>{!inspections.length&&<div className="empty">No QC inspections recorded.</div>}</div>
    </div>
  </div>;
}
