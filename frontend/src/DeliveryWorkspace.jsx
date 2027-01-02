import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const rows = value => Array.isArray(value) ? value : value?.results || [];
const when = value => value ? new Date(value).toLocaleString() : "—";

export default function DeliveryWorkspace({ options, onError }) {
  const [jobs,setJobs]=useState([]);
  const [deliveries,setDeliveries]=useState([]);
  const [loading,setLoading]=useState(false);
  const [saving,setSaving]=useState(false);
  const [showForm,setShowForm]=useState(false);
  const [form,setForm]=useState({job_card:"",delivery_address:"",contact_name:"",contact_phone:"",installation_required:false});
  const [schedules,setSchedules]=useState({});
  const [confirmations,setConfirmations]=useState({});
  const [evidenceFiles,setEvidenceFiles]=useState({});

  const load=useCallback(async()=>{
    setLoading(true);
    try{
      const [jobData,deliveryData]=await Promise.all([api.get("/job-cards/"),api.get("/production/deliveries/")]);
      setJobs(rows(jobData));setDeliveries(rows(deliveryData));
    }catch(error){onError(error.message);}
    finally{setLoading(false);}
  },[onError]);
  useEffect(()=>{load();},[load]);

  async function create(event){
    event.preventDefault();setSaving(true);onError("");
    try{
      await api.post("/production/deliveries/",form);
      setShowForm(false);setForm({job_card:"",delivery_address:"",contact_name:"",contact_phone:"",installation_required:false});
      await load();
    }catch(error){onError(error.message);}
    finally{setSaving(false);}
  }

  async function transition(item,status){
    setSaving(true);onError("");
    try{
      const data={status,notes:confirmations[item.id]||""};
      if(status==="scheduled"){
        data.scheduled_at=schedules[item.id]?.scheduled_at;
        data.assigned_staff=schedules[item.id]?.assigned_staff;
      }
      if(status==="delivered"||status==="installation_completed") {
        data.customer_confirmation=confirmations[item.id]||"";
        if(!evidenceFiles[item.id]) throw new Error("Upload delivery or installation photo/evidence before completing this handover.");
      }
      if(evidenceFiles[item.id]){
        const job=jobs.find(record=>record.id===item.job_card);
        const packingStage=job?.stages?.find(stage=>stage.stage_code==="packing-installation");
        if(!packingStage)throw new Error("This job has no Packing / Installation stage.");
        const body=new FormData();body.append("file",evidenceFiles[item.id]);body.append("context_type","production_stage");body.append("context_id",packingStage.id);
        const uploaded=await api.upload("/files/upload/",body);data.evidence_file=uploaded.id;
      }
      await api.post(`/production/deliveries/${item.id}/transition/`,data);
      setEvidenceFiles(current=>({...current,[item.id]:null}));
      await load();
    }catch(error){onError(error.message);}
    finally{setSaving(false);}
  }

  return <div className="operations-workspace">
    <div className="toolbar"><span className="muted">{loading?"Loading delivery records…":"QC-gated delivery and installation"}</span><span className="spacer"/><button className="primary" onClick={()=>setShowForm(v=>!v)}>{showForm?"Close":"＋ Create delivery"}</button><button className="secondary" onClick={load} disabled={loading}>↻ Refresh</button></div>
    {showForm&&<form className="panel create-form" onSubmit={create}>
      <div className="panel-head"><div><h3>Prepare delivery</h3><p className="muted">The system only accepts jobs with a passed latest QC inspection and completed packing stage.</p></div></div>
      <div className="form-grid">
        <label>Production job<select required value={form.job_card} onChange={e=>setForm(v=>({...v,job_card:e.target.value}))}><option value="">Select job card</option>{jobs.map(job=><option key={job.id} value={job.id}>{job.job_number}</option>)}</select></label>
        <label>Contact name<input required value={form.contact_name} onChange={e=>setForm(v=>({...v,contact_name:e.target.value}))}/></label>
        <label>Contact phone<input required value={form.contact_phone} onChange={e=>setForm(v=>({...v,contact_phone:e.target.value}))}/></label>
      </div>
      <label>Delivery address<textarea required value={form.delivery_address} onChange={e=>setForm(v=>({...v,delivery_address:e.target.value}))}/></label>
      <label className="checkbox-row"><input type="checkbox" checked={form.installation_required} onChange={e=>setForm(v=>({...v,installation_required:e.target.checked}))}/> Installation required</label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Create delivery record"}</button></div>
    </form>}
    <div className="panel table-panel">
      <div className="panel-head"><div><h3>Delivery and installation register</h3><p className="muted">Track scheduling, dispatch, customer confirmation and installation.</p></div></div>
      {deliveries.map(item=><div className="revision-row" key={item.id}>
        <div className="stage-summary">
          <strong>{item.job_number} · {item.order_number}</strong>
          <span className={"status status-"+item.status}>{item.status.replaceAll("_"," ")}</span>
          <small className="muted block">{item.contact_name} · {item.contact_phone}</small>
          <small className="muted block">{item.delivery_address}</small>
          <small className="muted block">Scheduled: {when(item.scheduled_at)} · Assigned: {item.assigned_staff_name||"Unassigned"}</small>
          {item.events.map(event=><small className="muted block" key={event.id}>{when(event.occurred_at)} · {event.actor_name}: {event.to_status.replaceAll("_"," ")} {event.notes}</small>)}
        </div>
        <div className="stage-controls">
          {item.status==="ready"&&<>
            <input aria-label="Delivery schedule" type="datetime-local" value={schedules[item.id]?.scheduled_at||""} onChange={e=>setSchedules(v=>({...v,[item.id]:{...v[item.id],scheduled_at:e.target.value}}))}/>
            <select aria-label="Delivery staff" value={schedules[item.id]?.assigned_staff||""} onChange={e=>setSchedules(v=>({...v,[item.id]:{...v[item.id],assigned_staff:e.target.value}}))}><option value="">Select staff</option>{(options.staff||[]).filter(person=>(person.division_ids||[]).includes(item.division)).map(person=><option key={person.id} value={person.id}>{person.name}</option>)}</select>
            <button className="secondary" disabled={saving||!schedules[item.id]?.scheduled_at||!schedules[item.id]?.assigned_staff} onClick={()=>transition(item,"scheduled")}>Schedule</button>
          </>}
          {item.status==="scheduled"&&<button className="primary" disabled={saving} onClick={()=>transition(item,"out_for_delivery")}>Dispatch</button>}
          {(item.status==="out_for_delivery"||item.status==="delivered"||item.status==="installation_pending")&&<label>Handover photo / evidence (required to complete)<input aria-label="Delivery or installation evidence" type="file" accept="image/*,.pdf" onChange={e=>setEvidenceFiles(v=>({...v,[item.id]:e.target.files?.[0]||null}))}/></label>}
          {item.status==="out_for_delivery"&&<>
            <input aria-label="Customer delivery confirmation" placeholder="Customer confirmation" value={confirmations[item.id]||""} onChange={e=>setConfirmations(v=>({...v,[item.id]:e.target.value}))}/>
            <button className="primary" disabled={saving||!(confirmations[item.id]||"").trim()||!evidenceFiles[item.id]} onClick={()=>transition(item,"delivered")}>Mark delivered</button>
          </>}
          {item.status==="delivered"&&item.installation_required&&<button className="secondary" disabled={saving} onClick={()=>transition(item,"installation_pending")}>Installation pending</button>}
          {item.status==="delivered"&&!item.installation_required&&<button className="primary" disabled={saving||!(confirmations[item.id]||"").trim()||!evidenceFiles[item.id]} onClick={()=>transition(item,"installation_completed")}>Complete handover</button>}
          {item.status==="installation_pending"&&<>
            <input aria-label="Installation confirmation" placeholder="Customer installation confirmation" value={confirmations[item.id]||""} onChange={e=>setConfirmations(v=>({...v,[item.id]:e.target.value}))}/>
            <button className="primary" disabled={saving||!(confirmations[item.id]||"").trim()||!evidenceFiles[item.id]} onClick={()=>transition(item,"installation_completed")}>Complete installation</button>
          </>}
        </div>
      </div>)}
      {!deliveries.length&&<div className="empty">No delivery records available.</div>}
    </div>
  </div>;
}
