import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const rows = value => Array.isArray(value) ? value : value?.results || [];
const localDateTime = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0,16);
const labels = { scheduled:"Scheduled", completed:"Completed", pending_approval:"Pending manager approval", approved:"Approved", rejected:"Rejected" };

export default function SiteVisitWorkspace({ options, user, onError }) {
  const [visits,setVisits] = useState([]);
  const [show,setShow] = useState(false);
  const [busy,setBusy] = useState(false);
  const [form,setForm] = useState({division:"",customer:"",enquiry:"",visit_reference:"",scheduled_at:localDateTime(),site_address:""});
  const [details,setDetails] = useState({});
  const [files,setFiles] = useState({});
  const [decisionNotes,setDecisionNotes] = useState({});
  const can = code => user?.is_founder || (user?.permissions || []).includes(code);

  const load = useCallback(async()=> {
    try { setVisits(rows(await api.get("/interior/site-visits/"))); }
    catch(e) { onError(e.message); }
  },[onError]);
  useEffect(()=>{load();},[load]);

  async function create(event) {
    event.preventDefault(); setBusy(true); onError("");
    try {
      await api.post("/interior/site-visits/",{...form,enquiry:form.enquiry||null,scheduled_at:new Date(form.scheduled_at).toISOString()});
      setShow(false); setForm({division:"",customer:"",enquiry:"",visit_reference:"",scheduled_at:localDateTime(),site_address:""});
      await load();
    } catch(e) { onError(e.message); }
    finally { setBusy(false); }
  }

  async function complete(visit) {
    setBusy(true); onError("");
    try {
      const value=details[visit.id]||{};
      let measurements;
      try { measurements=JSON.parse(value.measurements||"{}"); } catch { throw new Error("Measurements must be valid JSON."); }
      if (!measurements || typeof measurements!=="object" || Array.isArray(measurements) || !Object.keys(measurements).length) throw new Error("Enter at least one measurement as a JSON object.");
      const evidence_file_ids=[];
      if(files[visit.id]) {
        const body=new FormData(); body.append("file",files[visit.id]); body.append("context_type","site_visit"); body.append("context_id",visit.id);
        const uploaded=await api.upload("/files/upload/",body); evidence_file_ids.push(uploaded.id);
      }
      await api.post(`/interior/site-visits/${visit.id}/complete/`,{
        visited_at:new Date(value.visited_at||localDateTime()).toISOString(),
        measurements,visit_report:value.visit_report||"",
        wall_space_condition:value.wall_space_condition||"",
        lighting_conditions:value.lighting_conditions||"",
        viewing_angle:value.viewing_angle||"",
        design_notes:value.design_notes||"",
        evidence_file_ids
      });
      await load();
    } catch(e) { onError(e.message); }
    finally { setBusy(false); }
  }

  async function action(visit,kind) {
    setBusy(true); onError("");
    try {
      if(kind==="submit") await api.post(`/interior/site-visits/${visit.id}/submit-for-approval/`,{});
      else await api.post(`/interior/site-visits/${visit.id}/decide/`,{approve:kind==="approve",note:decisionNotes[visit.id]||""});
      await load();
    } catch(e) { onError(e.message); }
    finally { setBusy(false); }
  }

  return <div className="operations-workspace">
    <div className="toolbar"><span className="muted">Interior workflow · Site survey and Manager approval</span><span className="spacer"/><button className="primary" onClick={()=>setShow(v=>!v)}>{show?"Close":"＋ Schedule site visit"}</button><button className="secondary" onClick={load}>↻ Refresh</button></div>
    {show&&<form className="panel create-form" onSubmit={create}>
      <div className="panel-head"><div><h3>Schedule site visit</h3><p className="muted">A site visit must be completed and approved before it can be used on a quotation.</p></div></div>
      <div className="form-grid">
        <label>Visit reference<input required value={form.visit_reference} onChange={e=>setForm({...form,visit_reference:e.target.value})}/></label>
        <label>Division<select required value={form.division} onChange={e=>setForm({...form,division:e.target.value,customer:"",enquiry:""})}><option value="">Select division</option>{options.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <label>Customer<select required value={form.customer} onChange={e=>setForm({...form,customer:e.target.value,enquiry:""})}><option value="">Select customer</option>{options.customers.map(x=><option key={x.id} value={x.id}>{x.customer_code} — {x.name}</option>)}</select></label>
        <label>Related enquiry (optional)<select value={form.enquiry} onChange={e=>setForm({...form,enquiry:e.target.value})}><option value="">No linked enquiry</option>{options.enquiries.filter(x=>x.division_id===form.division && (!form.customer || String(x.customer_id)===String(form.customer))).map(x=><option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
        <label>Scheduled date & time<input type="datetime-local" required value={form.scheduled_at} onChange={e=>setForm({...form,scheduled_at:e.target.value})}/></label>
      </div>
      <label>Site address<textarea required value={form.site_address} onChange={e=>setForm({...form,site_address:e.target.value})}/></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShow(false)}>Cancel</button><button className="primary" disabled={busy}>{busy?"Saving…":"Schedule visit"}</button></div>
    </form>}
    <div className="panel table-panel"><div className="panel-head"><div><h3>Site visit register</h3><p className="muted">{visits.length} visits in your permitted divisions</p></div></div>
      {visits.map(visit=><article className="revision-row" key={visit.id}>
        <div className="stage-summary">
          <strong>{visit.visit_reference} · {visit.customer_name||visit.customer}</strong>
          <span className={`status status-${visit.status}`}>{labels[visit.status]||visit.status}</span>
          <small className="muted block">{visit.division_name||visit.division} · {new Date(visit.scheduled_at).toLocaleString()}</small>
          <small className="muted block">{visit.site_address}</small>
          {visit.visit_report&&<small className="muted block">Report: {visit.visit_report}</small>}
          {visit.measurements&&Object.keys(visit.measurements).length>0&&<details><summary>View measurements</summary><pre>{JSON.stringify(visit.measurements,null,2)}</pre></details>}
          {visit.approval_note&&<small className="muted block">Manager note: {visit.approval_note}</small>}
          {visit.status==="scheduled"&&can("interior.sitevisit.record")&&<div className="create-form">
            <label>Actual visit date & time<input type="datetime-local" value={details[visit.id]?.visited_at||localDateTime()} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],visited_at:e.target.value}}))}/></label>
            <label>Measurements (JSON)<textarea rows="4" placeholder={'{"Living room wall":{"width_mm":3200,"height_mm":2400},"Window":{"width_mm":1200,"height_mm":1500}}'} value={details[visit.id]?.measurements||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],measurements:e.target.value}}))}/></label>
            <div className="form-grid">
              <label>Wall / space condition<input value={details[visit.id]?.wall_space_condition||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],wall_space_condition:e.target.value}}))}/></label>
              <label>Lighting conditions<input value={details[visit.id]?.lighting_conditions||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],lighting_conditions:e.target.value}}))}/></label>
              <label>Viewing angle<input value={details[visit.id]?.viewing_angle||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],viewing_angle:e.target.value}}))}/></label>
              <label>Design notes<input value={details[visit.id]?.design_notes||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],design_notes:e.target.value}}))}/></label>
            </div>
            <label>Site visit report<textarea required value={details[visit.id]?.visit_report||""} onChange={e=>setDetails(v=>({...v,[visit.id]:{...v[visit.id],visit_report:e.target.value}}))}/></label>
            <label>Photo / document evidence<input type="file" accept="image/*,.pdf" onChange={e=>setFiles(v=>({...v,[visit.id]:e.target.files?.[0]||null}))}/></label>
            <button className="primary" disabled={busy||!details[visit.id]?.measurements||!details[visit.id]?.visit_report?.trim()} onClick={()=>complete(visit)}>Save visit measurements</button>
          </div>}
          {visit.status==="completed"&&can("interior.sitevisit.record")&&<button className="primary" disabled={busy} onClick={()=>action(visit,"submit")}>Submit for Manager approval</button>}
          {visit.status==="pending_approval"&&can("interior.sitevisit.approve")&&<div className="create-form">
            <label>Manager decision note<textarea value={decisionNotes[visit.id]||""} onChange={e=>setDecisionNotes(v=>({...v,[visit.id]:e.target.value}))}/></label>
            <div className="form-actions"><button className="secondary" disabled={busy||!decisionNotes[visit.id]?.trim()} onClick={()=>action(visit,"reject")}>Reject</button><button className="primary" disabled={busy} onClick={()=>action(visit,"approve")}>Approve site visit</button></div>
          </div>}
        </div>
      </article>)}
      {!visits.length&&<div className="empty">No site visits found.</div>}
    </div>
  </div>;
}
