import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const blankDivision = { code:"", name:"", legal_name:"", address:"", phone:"", email:"", website:"", gst_number:"", advance_percentage:"", manager_discount_limit_percentage:"", manager_purchase_limit:"", manager_expense_limit:"", is_active:true };
const blankDepartment = { division_id:"", name:"", description:"", is_active:true };
const blankRole = { code:"", name:"", description:"" };

export default function FounderConfiguration({ onError }) {
  const [data, setData] = useState({ divisions:[], departments:[], roles:[], permissions:[], staff:[] });
  const [tab, setTab] = useState("divisions");
  const [busy, setBusy] = useState(false);
  const [division, setDivision] = useState(blankDivision);
  const [department, setDepartment] = useState(blankDepartment);
  const [role, setRole] = useState(blankRole);
  const [editingDivision, setEditingDivision] = useState("");
  const [editingDepartment, setEditingDepartment] = useState("");
  const [editingRole, setEditingRole] = useState("");
  const [permissionRole, setPermissionRole] = useState("");
  const [permissionIds, setPermissionIds] = useState([]);
  const [assignment, setAssignment] = useState({ staff_id:"", role_id:"", division_id:"", department_id:"" });
  const [membership, setMembership] = useState({ staff_id:"", division_id:"", department_id:"" });
  const [logoFile, setLogoFile] = useState(null);

  const load = useCallback(async () => {
    try {
      const result = await api.get("/founder-configuration/");
      setData(result);
      if (!permissionRole && result.roles.length) {
        setPermissionRole(result.roles[0].id);
        setPermissionIds(result.roles[0].permission_ids || []);
      }
    } catch (e) { onError(e.message); }
  }, [onError, permissionRole]);
  useEffect(() => { load(); }, [load]);

  function selectRole(id) {
    setPermissionRole(id);
    setPermissionIds(data.roles.find(x=>x.id===id)?.permission_ids || []);
  }
  async function saveAction(payload) {
    setBusy(true); onError("");
    try { await api.post("/founder-configuration/", payload); await load(); return true; }
    catch (e) { onError(e.message); return false; }
    finally { setBusy(false); }
  }
  async function saveDivision(event) {
    event.preventDefault();
    setBusy(true); onError("");
    try {
      const result = await api.post("/founder-configuration/", { action:"save_division", ...division, ...(editingDivision ? {id:editingDivision} : {}) });
      const saved = await api.get("/founder-configuration/");
      const target = saved.divisions.find(x=>x.code===division.code);
      if (logoFile && target) {
        const fd = new FormData(); fd.append("file", logoFile); fd.append("context_type","division_logo"); fd.append("context_id",target.id);
        await api.upload("/files/upload/",fd);
      }
      setData(saved); setDivision(blankDivision); setEditingDivision(""); setLogoFile(null);
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  function editDivision(item) {
    setEditingDivision(item.id);
    setDivision({code:item.code,name:item.name,legal_name:item.legal_name||"",address:item.address||"",phone:item.phone||"",email:item.email||"",website:item.website||"",gst_number:item.gst_number||"",advance_percentage:item.advance_percentage??"",manager_discount_limit_percentage:item.manager_discount_limit_percentage??"",manager_purchase_limit:item.manager_purchase_limit??"",manager_expense_limit:item.manager_expense_limit??"",is_active:item.is_active});
    setLogoFile(null);
  }
  async function saveDepartment(event) {
    event.preventDefault();
    if (await saveAction({action:"save_department",...department,...(editingDepartment?{id:editingDepartment}:{})})) { setDepartment(blankDepartment); setEditingDepartment(""); }
  }
  async function saveRole(event) {
    event.preventDefault();
    if (await saveAction({action:"save_role",...role,...(editingRole?{id:editingRole}:{})})) { setRole(blankRole); setEditingRole(""); }
  }
  async function savePermissions() {
    await saveAction({action:"set_role_permissions",role_id:permissionRole,permission_ids:permissionIds});
  }
  async function assignRole(event) {
    event.preventDefault();
    if (await saveAction({action:"assign_role",...assignment})) setAssignment({staff_id:"",role_id:"",division_id:"",department_id:""});
  }
  const tabs = [["divisions","Divisions"],["departments","Departments"],["roles","Roles & permissions"],["staff","Staff access"]];
  return <div className="workspace">
    <div className="panel"><div className="panel-head"><div><h3>Founder configuration</h3><p className="muted">Manage organizational structure, roles, permissions and staff access.</p></div><button className="secondary" onClick={load} disabled={busy}>↻ Refresh</button></div>
      <div className="toolbar">{tabs.map(([id,label])=><button key={id} className={tab===id?"primary":"secondary"} onClick={()=>setTab(id)}>{label}</button>)}</div>
    </div>
    {tab==="divisions" && <>
      <form className="panel create-form" onSubmit={saveDivision}><div className="panel-head"><div><h3>{editingDivision?"Edit division":"Add division"}</h3><p className="muted">Business identity and quotation header details.</p></div></div>
        <div className="form-grid">
          <label>Division code<input required value={division.code} onChange={e=>setDivision({...division,code:e.target.value})}/></label>
          <label>Division name<input required value={division.name} onChange={e=>setDivision({...division,name:e.target.value})}/></label>
          <label>Legal name<input value={division.legal_name} onChange={e=>setDivision({...division,legal_name:e.target.value})}/></label>
          <label>Phone<input value={division.phone} onChange={e=>setDivision({...division,phone:e.target.value})}/></label>
          <label>Email<input type="email" value={division.email} onChange={e=>setDivision({...division,email:e.target.value})}/></label>
          <label>Website<input type="url" value={division.website} onChange={e=>setDivision({...division,website:e.target.value})}/></label>
          <label>GST number<input value={division.gst_number} onChange={e=>setDivision({...division,gst_number:e.target.value})}/></label>
          <label>Advance percentage (%)<input type="number" min="0" max="100" step="0.01" value={division.advance_percentage} onChange={e=>setDivision({...division,advance_percentage:e.target.value})} placeholder="Required before creating orders"/></label>
          <label>Manager discount limit (%)<input type="number" min="0" max="100" step="0.01" value={division.manager_discount_limit_percentage} onChange={e=>setDivision({...division,manager_discount_limit_percentage:e.target.value})} placeholder="Leave blank to require Founder approval for any discount"/></label>
          <label>Manager purchase limit (INR)<input type="number" min="0" step="0.01" value={division.manager_purchase_limit} onChange={e=>setDivision({...division,manager_purchase_limit:e.target.value})} placeholder="Leave blank to require Founder approval"/></label>
          <label>Manager expense limit (INR)<input type="number" min="0" step="0.01" value={division.manager_expense_limit} onChange={e=>setDivision({...division,manager_expense_limit:e.target.value})} placeholder="Leave blank to require Founder approval"/></label>\n          <label>Company logo<input type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/tiff,image/bmp" onChange={e=>setLogoFile(e.target.files?.[0]||null)}/></label>
        </div>
        <label>Business address<textarea value={division.address} onChange={e=>setDivision({...division,address:e.target.value})}/></label>
        <label className="inline-check"><input type="checkbox" checked={division.is_active} onChange={e=>setDivision({...division,is_active:e.target.checked})}/> Active</label>
        <div className="form-actions"><button type="button" className="secondary" onClick={()=>{setDivision(blankDivision);setEditingDivision("");setLogoFile(null);}}>Clear</button><button className="primary" disabled={busy}>{busy?"Saving…":"Save division"}</button></div>
      </form>
      <div className="panel table-panel"><div className="panel-head"><h3>Divisions ({data.divisions.length})</h3></div><div className="table-scroll"><table><thead><tr><th>Code</th><th>Division</th><th>Legal name</th><th>Logo</th><th>Status</th><th></th></tr></thead><tbody>{data.divisions.map(x=><tr key={x.id}><td>{x.code}</td><td>{x.name}</td><td>{x.legal_name||"—"}</td><td>{x.logo_file_id?"Uploaded":x.logo_url?"Legacy URL":"Not set"}</td><td>{x.is_active?"Active":"Inactive"}</td><td><button className="secondary" onClick={()=>editDivision(x)}>Edit</button></td></tr>)}</tbody></table></div></div>
    </>}
    {tab==="departments" && <>
      <form className="panel create-form" onSubmit={saveDepartment}><div className="panel-head"><div><h3>{editingDepartment?"Edit department":"Add department"}</h3></div></div>
        <div className="form-grid"><label>Division<select required value={department.division_id} onChange={e=>setDepartment({...department,division_id:e.target.value})}><option value="">Select division</option>{data.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label><label>Department name<input required value={department.name} onChange={e=>setDepartment({...department,name:e.target.value})}/></label></div>
        <label>Description<textarea value={department.description} onChange={e=>setDepartment({...department,description:e.target.value})}/></label>
        <label className="inline-check"><input type="checkbox" checked={department.is_active} onChange={e=>setDepartment({...department,is_active:e.target.checked})}/> Active</label>
        <div className="form-actions"><button type="button" className="secondary" onClick={()=>{setDepartment(blankDepartment);setEditingDepartment("");}}>Clear</button><button className="primary" disabled={busy}>Save department</button></div>
      </form>
      <div className="panel table-panel"><div className="panel-head"><h3>Departments ({data.departments.length})</h3></div><div className="table-scroll"><table><thead><tr><th>Division</th><th>Department</th><th>Description</th><th>Status</th><th></th></tr></thead><tbody>{data.departments.map(x=><tr key={x.id}><td>{x.division__name}</td><td>{x.name}</td><td>{x.description||"—"}</td><td>{x.is_active?"Active":"Inactive"}</td><td><button className="secondary" onClick={()=>{setEditingDepartment(x.id);setDepartment({division_id:x.division_id,name:x.name,description:x.description||"",is_active:x.is_active});}}>Edit</button></td></tr>)}</tbody></table></div></div>
    </>}
    {tab==="roles" && <>
      <form className="panel create-form" onSubmit={saveRole}><div className="panel-head"><h3>{editingRole?"Edit role":"Create role"}</h3></div><div className="form-grid"><label>Role code<input required value={role.code} onChange={e=>setRole({...role,code:e.target.value})}/></label><label>Role name<input required value={role.name} onChange={e=>setRole({...role,name:e.target.value})}/></label></div><label>Description<textarea value={role.description} onChange={e=>setRole({...role,description:e.target.value})}/></label><div className="form-actions"><button type="button" className="secondary" onClick={()=>{setRole(blankRole);setEditingRole("");}}>Clear</button><button className="primary" disabled={busy}>Save role</button></div></form>
      <div className="panel"><div className="panel-head"><h3>Role permissions</h3></div><label>Role<select value={permissionRole} onChange={e=>selectRole(e.target.value)}><option value="">Select role</option>{data.roles.map(x=><option key={x.id} value={x.id}>{x.name} ({x.code})</option>)}</select></label><div className="form-grid">{data.permissions.map(p=><label className="inline-check" key={p.id}><input type="checkbox" checked={permissionIds.includes(p.id)} onChange={e=>setPermissionIds(old=>e.target.checked?[...old,p.id]:old.filter(x=>x!==p.id))}/><span><strong>{p.code}</strong><small className="muted block">{p.description}</small></span></label>)}</div><div className="form-actions"><button className="primary" disabled={!permissionRole||busy} onClick={savePermissions}>Save permissions</button></div></div>
      <div className="panel table-panel"><div className="panel-head"><h3>Roles ({data.roles.length})</h3></div><div className="table-scroll"><table><thead><tr><th>Code</th><th>Role</th><th>Permissions</th><th></th></tr></thead><tbody>{data.roles.map(x=><tr key={x.id}><td>{x.code}</td><td>{x.name}</td><td>{x.permissions.length}</td><td><button className="secondary" onClick={()=>{setEditingRole(x.id);setRole({code:x.code,name:x.name,description:x.description||""});selectRole(x.id);}}>Edit</button></td></tr>)}</tbody></table></div></div>
    </>}
    {tab==="staff" && <>
      <form className="panel create-form" onSubmit={assignRole}><div className="panel-head"><div><h3>Assign role</h3><p className="muted">Grant a role globally, to a division, or to a department.</p></div></div>
        <div className="form-grid">
          <label>Staff member<select required value={assignment.staff_id} onChange={e=>setAssignment({...assignment,staff_id:e.target.value})}><option value="">Select staff</option>{data.staff.filter(x=>x.employment_status==="active").map(x=><option key={x.id} value={x.id}>{x.display_name} · {x.username}</option>)}</select></label>
          <label>Role<select required value={assignment.role_id} onChange={e=>setAssignment({...assignment,role_id:e.target.value})}><option value="">Select role</option>{data.roles.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label>Division scope<select value={assignment.division_id} onChange={e=>setAssignment({...assignment,division_id:e.target.value,department_id:""})}><option value="">Global scope</option>{data.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label>Department scope<select value={assignment.department_id} onChange={e=>setAssignment({...assignment,department_id:e.target.value})}><option value="">No department scope</option>{data.departments.filter(x=>!assignment.division_id||x.division_id===assignment.division_id).map(x=><option key={x.id} value={x.id}>{x.division__name} / {x.name}</option>)}</select></label>
        </div><div className="form-actions"><button className="primary" disabled={busy}>Assign role</button></div>
      </form>
      <div className="panel create-form"><div className="panel-head"><div><h3>Assign organizational access</h3><p className="muted">Add a staff member to a division and, where applicable, a department.</p></div></div>
        <div className="form-grid">
          <label>Staff member<select value={membership.staff_id} onChange={e=>setMembership({...membership,staff_id:e.target.value})}><option value="">Select staff</option>{data.staff.filter(x=>x.employment_status==="active").map(x=><option key={x.id} value={x.id}>{x.display_name}</option>)}</select></label>
          <label>Division<select value={membership.division_id} onChange={e=>setMembership({...membership,division_id:e.target.value,department_id:""})}><option value="">Select division</option>{data.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
          <label>Department<select value={membership.department_id} onChange={e=>setMembership({...membership,department_id:e.target.value})}><option value="">Select department</option>{data.departments.filter(x=>x.division_id===membership.division_id).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        </div>
        <div className="form-actions"><button className="secondary" disabled={busy||!membership.staff_id||!membership.division_id} onClick={()=>saveAction({action:"assign_division",staff_id:membership.staff_id,division_id:membership.division_id})}>Assign division</button><button className="primary" disabled={busy||!membership.staff_id||!membership.department_id} onClick={()=>saveAction({action:"assign_department",staff_id:membership.staff_id,department_id:membership.department_id})}>Assign department</button></div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><h3>Staff and access ({data.staff.length})</h3></div><div className="table-scroll"><table><thead><tr><th>Staff</th><th>Username</th><th>Divisions</th><th>Departments</th><th>Role assignments</th><th>Status</th></tr></thead><tbody>{data.staff.map(x=><tr key={x.id}><td>{x.display_name}</td><td>{x.username}</td><td>{x.division_ids.map(id=>data.divisions.find(d=>d.id===id)?.name).filter(Boolean).join(", ")||"—"}</td><td>{x.department_ids.map(id=>data.departments.find(d=>d.id===id)?.name).filter(Boolean).join(", ")||"—"}</td><td>{x.roles.map(a=><div key={a.id}>{a.role_name} · {a.department_id?(data.departments.find(d=>d.id===a.department_id)?.name||"Department"):a.division_id?(data.divisions.find(d=>d.id===a.division_id)?.name||"Division"):"Global"}{!a.valid_until&&<button className="text-button" onClick={()=>saveAction({action:"revoke_role",assignment_id:a.id})}>Revoke</button>}</div>)}</td><td><span>{x.employment_status}</span> <button className="text-button" disabled={busy} onClick={()=>saveAction({action:"set_staff_status",staff_id:x.id,employment_status:x.employment_status==="active"?"inactive":"active"})}>{x.employment_status==="active"?"Deactivate":"Activate"}</button></td></tr>)}</tbody></table></div></div>
    </>}
  </div>;
}
