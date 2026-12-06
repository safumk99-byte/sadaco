import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const statusLabel = (value) => ({
  pending:"Pending", assigned:"Assigned", in_progress:"In Progress", submitted:"Submitted",
  under_review:"Under Review", customer_approval_pending:"Customer Approval Pending",
  revision_required:"Revision Required", approved:"Approved", completed:"Completed",
  on_hold:"On Hold", rework_required:"Rework Required"
}[value] || value || "—");
const dateLabel = (value) => value ? new Date(value).toLocaleString() : "—";
const list = (value) => Array.isArray(value) ? value : value?.results || [];

export default function OperationsWorkspace({ page, user, options, onError }) {
  const [records,setRecords] = useState([]);
  const [orders,setOrders] = useState([]);
  const [revisions,setRevisions] = useState([]);
  const [loading,setLoading] = useState(false);
  const [saving,setSaving] = useState(false);
  const [showForm,setShowForm] = useState(false);
  const [selected,setSelected] = useState(null);
  const [form,setForm] = useState({sales_order:"",title:"",instructions:"",assigned_to:""});
  const [taskForm,setTaskForm] = useState({task_number:"",division:"",sales_order:"",assigned_to:"",title:"",description:"",priority:"normal",deadline:""});
  const [revisionForm,setRevisionForm] = useState({dimensions:"",change_summary:""});
  const [reportForm,setReportForm] = useState({update_type:"progress",note:"",evidence_file:""});
  const [reportFile,setReportFile] = useState(null);
  const [taskScope,setTaskScope] = useState("all");
  const [taskDetails,setTaskDetails] = useState(null);
  const [approvalForm,setApprovalForm] = useState({reviewer_type:"customer",decision:"approved",comments:""});
  const [filter,setFilter] = useState("");

  const load = useCallback(async () => {
    setLoading(true); onError("");
    try {
      const canManageDesigns = user.is_founder || (user.permissions || []).includes("design.manage");
      const canManageTasks = user.is_founder || (user.permissions || []).includes("task.manage");
      const requests = [api.get(page==="designs"?"/design-records/":"/staff-tasks/")];
      if (page==="designs" && canManageDesigns) requests.push(api.get("/sales-orders/"));
      if (page==="designs") requests.push(api.get("/design-revisions/"));
      const results = await Promise.all(requests);
      setRecords(list(results[0]));
      let index = 1;
      setOrders(page==="designs" && canManageDesigns ? list(results[index++]) : []);
      setRevisions(page==="designs" ? list(results[index]) : []);
    } catch(e) { onError(e.message); setRecords([]); }
    finally { setLoading(false); }
  },[page,onError,user]);
  useEffect(()=>{load();},[load]);

  const visible = useMemo(()=>records.filter(row=>{
    const q=filter.trim().toLowerCase();
    if(!q)return true;
    return [row.title,row.task_number,row.title,row.assigned_to_name,row.status,row.order_number].some(v=>String(v||"").toLowerCase().includes(q));
  }),[records,filter]);
  const staffForDivision = (division) => (options.staff||[]).filter(s=>(s.division_ids||[]).includes(division));
  const taskMetrics = page === "tasks" ? {
    assigned: records.filter(t=>t.assigned_to===user.staff_profile_id || t.assigned_to_name===user.display_name).length,
    overdue: records.filter(t=>t.deadline && new Date(t.deadline)<new Date() && t.status!=="completed").length,
    issues: records.reduce((n,t)=>n+(t.updates||[]).filter(u=>u.update_type==="issue"||u.update_type==="material_need").length,0),
    completed: records.filter(t=>t.status==="completed").length
  } : null;
  const taskRows = page === "tasks" && taskScope === "mine"
    ? visible.filter(t=>t.assigned_to===user.staff_profile_id || t.assigned_to_name===user.display_name)
    : visible;

  async function createDesign(e) {
    e.preventDefault(); setSaving(true); onError("");
    try {
      await api.post("/design-records/",{...form,sales_order:form.sales_order,assigned_to:form.assigned_to||null});
      setForm({sales_order:"",title:"",instructions:"",assigned_to:""});setShowForm(false);await load();
    } catch(err){onError(err.message);} finally{setSaving(false);}
  }
  async function setDesignStatus(record,status) {
    try { await api.post(`/design-records/${record.id}/status/`,{status});await load(); }
    catch(e){onError(e.message);}
  }
  async function refreshSelectedRevisions(recordId) {
    const latest = list(await api.get("/design-revisions/"));
    setRevisions(latest);
    setSelected(current => current && current.id === recordId
      ? {...current, revisions: latest.filter(item => item.design_record === recordId)}
      : current);
  }
  async function createRevision(e) {
    e.preventDefault(); if(!selected)return;setSaving(true);
    try {
      let dimensions=null;
      if (revisionForm.dimensions.trim()) { try { dimensions=JSON.parse(revisionForm.dimensions); } catch { throw new Error("Dimensions must be valid JSON."); } }
      await api.post("/design-revisions/",{design_record:selected.id,dimensions,change_summary:revisionForm.change_summary});
      setRevisionForm({dimensions:"",change_summary:""});
      await load();
      await refreshSelectedRevisions(selected.id);
    } catch(e){onError(e.message);} finally{setSaving(false);}
  }
  async function submitRevision(revision) {
    try {
      await api.post(`/design-revisions/${revision.id}/submit/`,{});
      await load();
      await refreshSelectedRevisions(revision.design_record);
    } catch(e){onError(e.message);}
  }
  async function approveRevision(revision) {
    try {
      await api.post(`/design-revisions/${revision.id}/approval/`,approvalForm);
      await load();
      await refreshSelectedRevisions(revision.design_record);
    } catch(e){onError(e.message);}
  }
  async function createTask(e) {
    e.preventDefault();setSaving(true);
    try {
      const payload={...taskForm, sales_order:taskForm.sales_order||null,deadline:taskForm.deadline?new Date(taskForm.deadline).toISOString():null};
      await api.post("/staff-tasks/",payload);setTaskForm({task_number:"",division:"",sales_order:"",assigned_to:"",title:"",description:"",priority:"normal",deadline:""});
      setShowForm(false);await load();
    } catch(e){onError(e.message);} finally{setSaving(false);}
  }
  async function reportTask(task) {
    try {
      let evidenceId = reportForm.evidence_file || null;
      if (reportFile) {
        const body = new FormData(); body.append("file", reportFile);
        body.append("context_type", "task"); body.append("context_id", task.id);
        const uploaded = await api.upload("/files/upload/", body); evidenceId = uploaded.id;
      }
      await api.post(`/staff-tasks/${task.id}/updates/`,{...reportForm,evidence_file:evidenceId});
      setReportForm({update_type:"progress",note:"",evidence_file:""});setReportFile(null);await load();
    } catch(e){onError(e.message);}
  }
  async function uploadDesignFile(revision, file) {
    if (!file || !selected) return;
    try {
      const body = new FormData(); body.append("file", file);
      body.append("context_type", "design_revision"); body.append("context_id", revision.id);
      await api.upload("/files/upload/", body); await load();
      const refreshed = rows(await api.get("/design-revisions/"));
      setSelected(current=>current?{...current,revisions:refreshed.filter(x=>x.design_record===current.id)}:current);
    } catch(e){onError(e.message);}
  }
  async function downloadPrivateFile(fileId, filename) {
    try { await api.download(`/files/${fileId}/`, filename || "attachment"); }
    catch(e){onError(e.message);}
  }

  return <div className="operations-workspace">
    <div className="toolbar">
      <div className="search-wrap"><span>⌕</span><input placeholder={page==="designs"?"Search designs, orders or designers":"Search tasks, assignees or status"} value={filter} onChange={e=>setFilter(e.target.value)}/></div>
      {((page==="designs" && (user.is_founder||(user.permissions||[]).includes("design.manage"))) || (page==="tasks" && (user.is_founder||(user.permissions||[]).includes("task.manage")))) &&
        <button className="primary" onClick={()=>{setShowForm(v=>!v);onError("");}}>＋ {page==="designs"?"Create design":"Assign task"}</button>}
      <button className="secondary" onClick={load}>↻ Refresh</button>
    </div>
    {showForm && page==="designs" && <form className="panel create-form" onSubmit={createDesign}>
      <div className="panel-head"><div><h3>New design brief</h3><p className="muted">Link the design to a confirmed sales order.</p></div></div>
      <div className="form-grid">
        <label>Sales order<select required value={form.sales_order} onChange={e=>{const o=orders.find(x=>x.id===e.target.value);setForm({...form,sales_order:e.target.value,assigned_to:""});}}><option value="">Select order</option>{orders.map(o=><option key={o.id} value={o.id}>{o.order_number} — {o.customer_name||o.customer}</option>)}</select></label>
        <label>Designer<select value={form.assigned_to} onChange={e=>setForm({...form,assigned_to:e.target.value})}><option value="">Unassigned</option>{staffForDivision(orders.find(o=>o.id===form.sales_order)?.division).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>Design title<input required value={form.title} onChange={e=>setForm({...form,title:e.target.value})}/></label>
      </div>
      <label>Instructions<textarea value={form.instructions} onChange={e=>setForm({...form,instructions:e.target.value})}/></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Create design"}</button></div>
    </form>}
    {showForm && page==="tasks" && <form className="panel create-form" onSubmit={createTask}>
      <div className="panel-head"><div><h3>Assign staff task</h3><p className="muted">Assign work with its order context and deadline.</p></div></div>
      <div className="form-grid">
        <label>Task ID<input required value={taskForm.task_number} onChange={e=>setTaskForm({...taskForm,task_number:e.target.value})}/></label>
        <label>Division<select required value={taskForm.division} onChange={e=>setTaskForm({...taskForm,division:e.target.value,assigned_to:"",sales_order:""})}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Assigned employee<select required value={taskForm.assigned_to} onChange={e=>setTaskForm({...taskForm,assigned_to:e.target.value})}><option value="">Select employee</option>{staffForDivision(taskForm.division).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>Related order<select value={taskForm.sales_order} onChange={e=>setTaskForm({...taskForm,sales_order:e.target.value})}><option value="">No linked order</option>{orders.filter(o=>o.division===taskForm.division).map(o=><option key={o.id} value={o.id}>{o.order_number}</option>)}</select></label>
        <label>Priority<select value={taskForm.priority} onChange={e=>setTaskForm({...taskForm,priority:e.target.value})}><option value="normal">Normal</option><option value="low">Low</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
        <label>Deadline<input type="datetime-local" value={taskForm.deadline} onChange={e=>setTaskForm({...taskForm,deadline:e.target.value})}/></label>
        <label>Task title<input required value={taskForm.title} onChange={e=>setTaskForm({...taskForm,title:e.target.value})}/></label>
      </div>
      <label>Instructions<textarea value={taskForm.description} onChange={e=>setTaskForm({...taskForm,description:e.target.value})}/></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Assign task"}</button></div>
    </form>}
    <div className="panel table-panel">
      <div className="panel-head"><div><h3>{page==="designs"?"Design records":"Staff tasks"}</h3><p className="muted">{(page==="tasks"?taskRows:visible).length} records in your permitted scope</p></div><span className="refresh-label">{loading?"Loading…":"Live API data"}</span></div>
      {loading?<div className="empty">Loading records…</div>:(page==="tasks"?taskRows.length===0:visible.length===0)?<div className="empty"><span>▤</span><strong>No records to display</strong><p>Records will appear here when available to your account.</p></div>:
      page==="designs"?<div className="table-scroll"><table><thead><tr><th>Order</th><th>Design</th><th>Designer</th><th>Status</th><th>Revisions</th><th>Actions</th></tr></thead><tbody>{visible.map(r=><tr key={r.id}><td>{orders.find(o=>o.id===r.sales_order)?.order_number||r.sales_order}</td><td>{r.title}<small className="muted block">{r.instructions}</small></td><td>{r.assigned_to_name||"Unassigned"}</td><td><span className={`status status-${r.status}`}>{statusLabel(r.status)}</span></td><td>{revisions.filter(x=>x.design_record===r.id).length}</td><td><div className="inline-actions"><button className="secondary" onClick={()=>setSelected({...r,revisions:revisions.filter(x=>x.design_record===r.id)})}>Revisions</button>{r.status!=="completed"&&<button className="secondary" onClick={()=>setDesignStatus(r,"in_progress")}>In progress</button>}<button className="secondary" onClick={()=>setDesignStatus(r,"submitted")}>Submit</button></div></td></tr>)}</tbody></table></div>:
      <div className="table-scroll"><table><thead><tr><th>Task ID</th><th>Task</th><th>Assigned to</th><th>Order</th><th>Deadline</th><th>Priority</th><th>Status</th><th>Latest update</th><th>Report</th></tr></thead><tbody>{taskRows.map(t=><tr key={t.id}><td><button className="text-button" onClick={()=>setTaskDetails(t)}>{t.task_number}</button></td><td>{t.title}<small className="muted block">{t.description}</small></td><td>{t.assigned_to_name}</td><td>{orders.find(o=>o.id===t.sales_order)?.order_number||"—"}</td><td>{dateLabel(t.deadline)}</td><td>{t.priority}</td><td><span className={`status status-${t.status}`}>{statusLabel(t.status)}</span></td><td>{(t.updates||[]).length?`${t.updates[0].update_type}: ${t.updates[0].note||"No note"}`:"—"}</td><td>{t.status!=="completed"&&<div className="inline-actions"><select value={reportForm.update_type} onChange={e=>setReportForm({...reportForm,update_type:e.target.value})}><option value="progress">Progress</option><option value="delay">Delay</option><option value="issue">Issue</option><option value="material_need">Material need</option><option value="completion">Completion</option></select><input placeholder="Note" value={reportForm.note} onChange={e=>setReportForm({...reportForm,note:e.target.value})}/><input type="file" aria-label="Attach task evidence" onChange={e=>setReportFile(e.target.files?.[0]||null)}/><button className="secondary" onClick={()=>reportTask(t)}>Send</button></div>}</td></tr>)}</tbody></table></div>}
    </div>
    {taskDetails && page==="tasks" && <div className="panel create-form"><div className="panel-head"><div><h3>{taskDetails.task_number} — Task history</h3><p className="muted">{taskDetails.title} · {taskDetails.assigned_to_name||"Unassigned"}</p></div><button className="icon-button" onClick={()=>setTaskDetails(null)}>×</button></div><p>{taskDetails.description||"No additional instructions."}</p><div className="stage-list">{(taskDetails.updates||[]).map(u=><div className="revision-row" key={u.id}><div><strong>{statusLabel(u.update_type)}</strong><small className="muted block">{u.reported_by_name} · {dateLabel(u.recorded_at)}</small><p>{u.note||"No note provided"}</p></div><span>{u.evidence_file?<button className="text-button" onClick={()=>downloadPrivateFile(u.evidence_file,`task-evidence-${u.id}`)}>Download evidence</button>:"No evidence attached"}</span></div>)}</div></div>}\n    {selected && page==="designs" && <div className="panel create-form">
      <div className="panel-head"><div><h3>{selected.title} — Revisions</h3><p className="muted">Approved revisions are locked by the server workflow.</p></div><button className="icon-button" onClick={()=>setSelected(null)}>×</button></div>
      <form onSubmit={createRevision}><div className="form-grid"><label>Dimensions (JSON)<input value={revisionForm.dimensions} placeholder='{"width":0,"height":0}' onChange={e=>setRevisionForm({...revisionForm,dimensions:e.target.value})}/></label><label>Change summary<input value={revisionForm.change_summary} onChange={e=>setRevisionForm({...revisionForm,change_summary:e.target.value})}/></label></div><button className="primary" disabled={saving}>Create revision</button></form>
      {(selected.revisions||[]).map(rev=><div className="revision-row" key={rev.id}><div><strong>Revision {rev.revision_number}</strong><span className={`status status-${rev.status}`}>{statusLabel(rev.status)}</span><small className="muted block">{rev.change_summary||"No change summary"}</small>{(rev.files||[]).map(file=><button key={file.id} className="text-button" onClick={()=>downloadPrivateFile(file.id,file.original_name)}>Download {file.original_name}</button>)}</div><div className="inline-actions">{rev.status!=="submitted"&&rev.status!=="approved"&&<button className="secondary" onClick={()=>submitRevision(rev)}>Submit</button>}{!rev.locked_at&&(user.is_founder||(user.permissions||[]).includes("design.manage"))&&<><label>Attach file<input type="file" onChange={e=>uploadDesignFile(rev,e.target.files?.[0])}/></label><select aria-label="Reviewer type" value={approvalForm.reviewer_type} onChange={e=>setApprovalForm({...approvalForm,reviewer_type:e.target.value})}><option value="customer">Customer</option><option value="manager">Manager</option></select><select aria-label="Approval decision" value={approvalForm.decision} onChange={e=>setApprovalForm({...approvalForm,decision:e.target.value})}><option value="approved">Approved</option><option value="revision_required">Revision required</option></select><input placeholder="Approval comments" value={approvalForm.comments} onChange={e=>setApprovalForm({...approvalForm,comments:e.target.value})}/><button className="secondary" onClick={()=>approveRevision(rev)}>Record decision</button></>}</div></div>)}
    </div>}
  </div>;
}
