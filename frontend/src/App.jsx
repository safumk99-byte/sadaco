import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const NAV = [
  ["overview", "Overview", "◫"],
  ["audit-history", "Audit history", "⌁"],
  ["configuration", "Founder configuration", "⚙"],
  ["customers", "Customers", "◎"],
  ["enquiries", "Enquiries", "▤"],
  ["follow-ups", "Follow-ups", "◷"],
  ["communications", "Communication history", "↗"],
  ["site-visits", "Interior site visits", "⌂"],
  ["quotations", "Quotations", "▧"],
  ["sales-orders", "Sales orders", "▣"],
  ["designs", "Design management", "✎"],
  ["tasks", "Staff tasks", "☷"],
  ["production", "Production management", "⚙"],
  ["quality-control", "Quality control", "✓"],
  ["deliveries", "Delivery & installation", "⇢"],
  ["inventory", "Inventory management", "▦"],
  ["purchasing", "Purchasing", "🧾"],
  ["finance", "Accounts & finance", "₹"]
];
const STATUS_LABELS = {
  new: "New", contacted: "Contacted", quotation_sent: "Quotation sent",
  follow_up: "Follow-up", confirmed: "Confirmed", lost: "Lost",
  open: "Open", completed: "Completed", cancelled: "Cancelled"
};
const dateText = (value) => value ? new Date(value).toLocaleDateString() : "—";
import CommercialWorkspace from "./CommercialWorkspace.jsx";
import OperationsWorkspace from "./OperationsWorkspace.jsx";
import ProductionWorkspace from "./ProductionWorkspace.jsx";
import QCWorkspace from "./QCWorkspace.jsx";
import DeliveryWorkspace from "./DeliveryWorkspace.jsx";
import FinanceWorkspace from "./FinanceWorkspace.jsx";
import FounderDashboard from "./FounderDashboard.jsx";
import FounderConfiguration from "./FounderConfiguration.jsx";
import InventoryWorkspace from "./InventoryWorkspace.jsx";
import PurchasingWorkspace from "./PurchasingWorkspace.jsx";
import SiteVisitWorkspace from "./SiteVisitWorkspace.jsx";

function Login({ onLogin }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event) {
    event.preventDefault(); setBusy(true); setError("");
    try { await api.login(username, password); await onLogin(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <main className="login-shell"><form className="login-card" onSubmit={submit}>
    <div className="brand-mark">S</div><p className="eyebrow">SADACO GROUP OF COMPANIES</p>
    <h1>Welcome back</h1><p className="muted">Sign in to your business workspace.</p>
    <label>Username<input autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)} required /></label>
    <label>Password<input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} required /></label>
    {error && <p className="error">{error}</p>}
    <button className="primary full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
    <p className="hint">Use your configured SADACO staff account.</p>
  </form></main>;
}

function App() {
  const [user, setUser] = useState(null);
  const [page, setPage] = useState("overview");
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [dueFilter, setDueFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const emptyCustomer = { customer_code: "", display_name: "", mobile: "", whatsapp_mobile: "", email: "", location: "", customer_type: "", address: "" };
  const [form, setForm] = useState(emptyCustomer);
  const [saving, setSaving] = useState(false);
  const [options, setOptions] = useState({ divisions: [], customers: [], staff: [], enquiries: [], sources: [] });
  const [enquiryForm, setEnquiryForm] = useState({ enquiry_number: "", customer: "", division: "", source: "direct_visit", requested_product_service: "", assigned_to: "", follow_up_at: "", notes: "" });
  const [followUpForm, setFollowUpForm] = useState({ enquiry: "", assigned_to: "", due_at: "", note: "" });
  const [communicationForm, setCommunicationForm] = useState({ customer: "", enquiry: "", division: "", channel: "whatsapp", direction: "outbound", occurred_at: new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0,16), summary: "", external_reference: "" });

  const refreshUser = useCallback(async () => {
    try { const result = await api.get("/auth/me/"); setUser(result); }
    catch { setUser(null); }
  }, []);
  useEffect(() => { api.csrf().finally(refreshUser); }, [refreshUser]);
  useEffect(() => { if (!user) return; api.get("/crm-form-options/").then(setOptions).catch(e => setError(e.message)); }, [user]);

  const load = useCallback(async () => {
    if (!user) return;
    setLoading(true); setError("");
    try {
      const endpoints = {
        customers: "/customers/",
        enquiries: "/enquiries/",
        "follow-ups": "/follow-ups/",
        communications: "/customer-communications/"
      };
      if (endpoints[page]) {
        const params = new URLSearchParams();
        if ((page === "customers" || page === "enquiries") && search.trim()) params.set("search", search.trim());
        if (statusFilter && (page === "enquiries" || page === "follow-ups")) params.set("status", statusFilter);
        if (dueFilter && page === "follow-ups") params.set(dueFilter, "true");
        const suffix = params.toString() ? `?${params.toString()}` : "";
        const result = await api.get(endpoints[page] + suffix);
        setData(Array.isArray(result) ? result : result.results || []);
      } else setData([]);
    } catch (e) { setError(e.message); setData([]); }
    finally { setLoading(false); }
  }, [user, page, search, statusFilter, dueFilter]);
  useEffect(() => { load(); }, [load]);

  const counts = useMemo(() => ({
    customers: data.length,
    open: data.filter(x => x.status === "open" || x.status === "new" || x.status === "contacted" || x.status === "follow_up").length,
    overdue: data.filter(x => x.is_overdue).length
  }), [data]);

  async function createCustomer(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      await api.post("/customers/", form);
      setForm(emptyCustomer);
      setShowCreate(false); await load();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  async function createEnquiry(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      const payload = { ...enquiryForm, assigned_to: enquiryForm.assigned_to || null, follow_up_at: enquiryForm.follow_up_at ? new Date(enquiryForm.follow_up_at).toISOString() : null };
      await api.post("/enquiries/", payload);
      setEnquiryForm({ enquiry_number: "", customer: "", division: "", source: "direct_visit", requested_product_service: "", assigned_to: "", follow_up_at: "", notes: "" });
      setShowCreate(false); await load();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  async function createCommunication(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      const payload = { ...communicationForm, enquiry: communicationForm.enquiry || null, occurred_at: new Date(communicationForm.occurred_at).toISOString() };
      await api.post("/customer-communications/", payload);
      setShowCreate(false); await load();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  async function createFollowUp(event) {
    event.preventDefault(); setSaving(true); setError("");
    try {
      const payload = { ...followUpForm, assigned_to: followUpForm.assigned_to || null, due_at: new Date(followUpForm.due_at).toISOString() };
      await api.post("/follow-ups/", payload);
      setFollowUpForm({ enquiry: "", assigned_to: "", due_at: "", note: "" });
      setShowCreate(false); await load();
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }
  async function logout() { try { await api.logout(); } finally { setUser(null); } }

  if (user === null) return <Login onLogin={refreshUser} />;
  const permissions = new Set(user.permissions || []);
  const can = (code) => user.is_founder || permissions.has(code);
  const pagePermission = { quotations: "quotation.view", "sales-orders": "sales_order.view", designs: "design.manage", tasks: "task.manage", production: "production.jobcard.view", "quality-control": "production.qc.inspect", deliveries: "production.delivery.manage", finance: "finance.cashbook.view", inventory: "inventory.material.view", purchasing: "purchasing.request.view", customers: "crm.customer.view", enquiries: "crm.enquiry.view", "follow-ups": "crm.followup.view", communications: "crm.communication.view", "site-visits": "interior.sitevisit.view" };
  const roles = new Set(user.roles || []);
  const visibleNav = NAV.filter(([id]) =>
    id === "overview" ||
    (id === "audit-history" || id === "configuration" ? user.is_founder : false) ||
    (id === "tasks") ||
    (id === "designs" ? can("design.manage") || roles.has("designer") : false) ||
    (id === "quality-control" ? can("production.qc.inspect") : id === "deliveries" ? can("production.delivery.manage") : id === "production" ? ["production.jobcard.view","production.stage.view","production.stage.assign","production.stage.manage","production.jobcard.create","production.machine.record","production.qc.inspect"].some(can) || roles.has("production_staff") : id === "inventory" ? ["inventory.material.view","inventory.material.manage","inventory.stock.view","inventory.stock.post","inventory.rate.view","inventory.rate.manage","inventory.offcut.manage"].some(can) : id === "finance" ? ["finance.cashbook.view","finance.expense.record"].some(can) : id === "purchasing" ? ["purchasing.supplier.view","purchasing.supplier.manage","purchasing.request.view","purchasing.request.create","purchasing.request.approve","purchasing.order.view","purchasing.invoice.create","purchasing.finance.view","purchasing.receipt.view","purchasing.receipt.create","purchasing.payment.record"].some(can) : can(pagePermission[id]))
  );
  const canCreate = { customers: can("crm.customer.create"), enquiries: can("crm.enquiry.create"), "follow-ups": can("crm.followup.create"), communications: can("crm.communication.create") };
  const heading = NAV.find(item=>item[0]===page)?.[1] || "Overview";
  const columns = page === "customers"
    ? ["display_name","mobile","customer_type","location","is_active","order_history"]
    : page === "enquiries"
    ? ["enquiry_number","customer_name","source","requested_product_service","status","enquiry_date"]
    : page === "follow-ups"
    ? ["enquiry_number","customer_name","assigned_to_name","due_at","status","is_overdue","is_due_today"]
    : ["customer_name","channel","direction","occurred_at","summary","recorded_by_name"];
  const labels = { display_name:"Customer", mobile:"Mobile", customer_type:"Type", location:"Location", is_active:"Active", enquiry_number:"Enquiry ID", customer_name:"Customer", source:"Source", requested_product_service:"Requirement", status:"Status", enquiry_date:"Date", enquiry:"Enquiry", assigned_to_name:"Assigned to", due_at:"Due", is_overdue:"Overdue", is_due_today:"Due today", order_history:"Orders / payment history", channel:"Channel", direction:"Direction", occurred_at:"Date", summary:"Summary", recorded_by_name:"Recorded by" };

  return <div className="app-shell">
    <aside className="sidebar"><div className="brand"><span className="brand-mark small">S</span><div><strong>SADACO</strong><small>BUSINESS MANAGEMENT</small></div></div>
      <div className="nav-caption">WORKSPACE</div>{visibleNav.map(([id,label,icon])=><button key={id} className={page===id?"nav-item active":"nav-item"} onClick={()=>{setPage(id);setSearch("");setStatusFilter("");setDueFilter("");setShowCreate(false);}}><span>{icon}</span>{label}</button>)}
      <div className="sidebar-bottom"><div className="avatar">{(user.display_name || user.username || "U").slice(0,1).toUpperCase()}</div><div className="user-meta"><strong>{user.display_name || user.username}</strong><small>{Array.isArray(user.roles) && user.roles.length ? user.roles.join(", ") : "Staff"}</small></div><button className="icon-button" title="Sign out" onClick={logout}>↪</button></div>
    </aside>
    <main className="main-area"><header className="topbar"><div><p className="eyebrow">SADACO ERP / CRM</p><h1>{heading}</h1></div><div className="top-actions"><span className="live-dot">● Connected</span><button className="avatar">{(user.display_name || user.username || "U").slice(0,1).toUpperCase()}</button></div></header>
      <section className="content">
        {page==="audit-history" && user.is_founder ? <FounderAuditHistory onError={setError}/> : page==="configuration" && user.is_founder ? <FounderConfiguration onError={setError}/> : page==="overview" && user.is_founder ? <FounderDashboard divisions={options.divisions} onError={setError}/> : page==="overview" ? <><div className="welcome-panel"><div><p className="eyebrow light">OPERATIONS OVERVIEW</p><h2>Good to have you here.</h2><p>Manage customer relationships and keep every enquiry moving.</p></div><div className="welcome-symbol">S</div></div><div className="metric-grid"><Metric label="Customers" value="—" note="Across permitted divisions" /><Metric label="Open enquiries" value="—" note="Awaiting next action" /><Metric label="Follow-ups due" value="—" note="Scheduled reminders" /><Metric label="Overdue follow-ups" value="—" note="Requires attention" /></div><div className="panel"><div className="panel-head"><div><h3>CRM workspace</h3><p className="muted">Choose a section to view its records.</p></div></div><div className="quick-links">{visibleNav.filter(([id])=>id!=="overview").map(([id,label,icon])=><button key={id} onClick={()=>setPage(id)}><span>{icon}</span><strong>{label}</strong><span>→</span></button>)}</div></div></> : ["quotations","sales-orders"].includes(page) ? <CommercialWorkspace page={page} user={user} options={options} can={can} onError={setError} /> : ["designs","tasks"].includes(page) ? <OperationsWorkspace page={page} user={user} options={options} onError={setError} /> : page==="production" ? <ProductionWorkspace user={user} options={options} onError={setError} /> : page==="quality-control" ? <QCWorkspace user={user} options={options} onError={setError} /> : page==="deliveries" ? <DeliveryWorkspace options={options} onError={setError} /> : page==="finance" ? <FinanceWorkspace options={options} can={can} onError={setError} /> : page==="inventory" ? <InventoryWorkspace user={user} options={options} onError={setError} /> : page==="purchasing" ? <PurchasingWorkspace user={user} options={options} onError={setError} /> : page==="site-visits" ? <SiteVisitWorkspace user={user} options={options} onError={setError} /> :
        <><div className="toolbar"><div className="search-wrap"><span>⌕</span><input placeholder={page==="customers"?"Search name, mobile or customer ID":page==="enquiries"?"Search enquiry, customer or requirement":"Search is available for customer and enquiry records"} value={search} onChange={e=>setSearch(e.target.value)} disabled={!["customers","enquiries"].includes(page)} /></div>{["enquiries","follow-ups"].includes(page) && <select className="filter-select" value={statusFilter} onChange={e=>setStatusFilter(e.target.value)}><option value="">All statuses</option>{(page==="enquiries"?[["new","New"],["contacted","Contacted"],["quotation_sent","Quotation sent"],["follow_up","Follow-up"],["confirmed","Confirmed"],["lost","Lost"]]:[["open","Open"],["completed","Completed"],["cancelled","Cancelled"]]).map(([value,label])=><option key={value} value={value}>{label}</option>)}</select>}{page==="follow-ups" && <select className="filter-select" value={dueFilter} onChange={e=>setDueFilter(e.target.value)}><option value="">All due dates</option><option value="due_today">Due today</option><option value="overdue">Overdue</option></select>}{["customers","enquiries","follow-ups","communications"].includes(page) && canCreate[page] && <button className="primary" onClick={()=>{setShowCreate(v=>!v);setError("");}}>＋ {page==="customers"?"Add customer":page==="enquiries"?"Create enquiry":page==="follow-ups"?"Create follow-up":"Record communication"}</button>}<button className="secondary" onClick={load}>↻ Refresh</button></div>
          {showCreate && page==="customers" && <form className="panel create-form" onSubmit={createCustomer}><div className="panel-head"><div><h3>New customer</h3><p className="muted">Enter the customer's contact details.</p></div><button type="button" className="icon-button" onClick={()=>setShowCreate(false)}>×</button></div><div className="form-grid"><Field label="Customer ID" required value={form.customer_code} onChange={v=>setForm({...form,customer_code:v})}/><Field label="Customer name" required value={form.display_name} onChange={v=>setForm({...form,display_name:v})}/><Field label="Mobile" value={form.mobile} onChange={v=>setForm({...form,mobile:v})}/><Field label="WhatsApp" value={form.whatsapp_mobile} onChange={v=>setForm({...form,whatsapp_mobile:v})}/><Field label="Email" type="email" value={form.email} onChange={v=>setForm({...form,email:v})}/><Field label="Location" value={form.location} onChange={v=>setForm({...form,location:v})}/><Field label="Customer type" value={form.customer_type} onChange={v=>setForm({...form,customer_type:v})}/></div><label>Address<textarea value={form.address} onChange={e=>setForm({...form,address:e.target.value})}/></label><div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowCreate(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Save customer"}</button></div></form>}
          {showCreate && page==="enquiries" && <form className="panel create-form" onSubmit={createEnquiry}>
            <div className="panel-head"><div><h3>New enquiry</h3><p className="muted">Register a customer requirement and assign the next action.</p></div><button type="button" className="icon-button" onClick={()=>setShowCreate(false)}>×</button></div>
            <div className="form-grid">
              <Field label="Enquiry ID" required value={enquiryForm.enquiry_number} onChange={v=>setEnquiryForm({...enquiryForm,enquiry_number:v})}/>
              <label>Customer<select required value={enquiryForm.customer} onChange={e=>setEnquiryForm({...enquiryForm,customer:e.target.value})}><option value="">Select customer</option>{options.customers.map(x=><option key={x.id} value={x.id}>{x.customer_code} — {x.name}</option>)}</select></label>
              <label>Division<select required value={enquiryForm.division} onChange={e=>setEnquiryForm({...enquiryForm,division:e.target.value,assigned_to:""})}><option value="">Select division</option>{options.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
              <label>Source<select required value={enquiryForm.source} onChange={e=>setEnquiryForm({...enquiryForm,source:e.target.value})}>{options.sources.map(x=><option key={x.value} value={x.value}>{x.label}</option>)}</select></label>
              <label>Assigned staff<select value={enquiryForm.assigned_to} onChange={e=>setEnquiryForm({...enquiryForm,assigned_to:e.target.value})}><option value="">Unassigned</option>{options.staff.filter(x=>x.division_ids.includes(enquiryForm.division)).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
              <Field label="Next follow-up date & time" type="datetime-local" value={enquiryForm.follow_up_at} onChange={v=>setEnquiryForm({...enquiryForm,follow_up_at:v})}/>
            </div>
            <label>Requested product / service<input required value={enquiryForm.requested_product_service} onChange={e=>setEnquiryForm({...enquiryForm,requested_product_service:e.target.value})}/></label>
            <label>Notes<textarea value={enquiryForm.notes} onChange={e=>setEnquiryForm({...enquiryForm,notes:e.target.value})}/></label>
            <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowCreate(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Save enquiry"}</button></div>
          </form>}
          {showCreate && page==="communications" && <form className="panel create-form" onSubmit={createCommunication}>
            <div className="panel-head"><div><h3>Record customer communication</h3><p className="muted">Log a call, message or customer interaction.</p></div><button type="button" className="icon-button" onClick={()=>setShowCreate(false)}>×</button></div>
            <div className="form-grid">
              <label>Customer<select required value={communicationForm.customer} onChange={e=>setCommunicationForm({...communicationForm,customer:e.target.value,enquiry:""})}><option value="">Select customer</option>{options.customers.map(x=><option key={x.id} value={x.id}>{x.customer_code} — {x.name}</option>)}</select></label>
              <label>Division<select required value={communicationForm.division} onChange={e=>setCommunicationForm({...communicationForm,division:e.target.value,enquiry:""})}><option value="">Select division</option>{options.divisions.map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
              <label>Related enquiry<select value={communicationForm.enquiry} onChange={e=>setCommunicationForm({...communicationForm,enquiry:e.target.value})}><option value="">No linked enquiry</option>{options.enquiries.filter(x=>x.division_id===communicationForm.division).map(x=><option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
              <label>Channel<select value={communicationForm.channel} onChange={e=>setCommunicationForm({...communicationForm,channel:e.target.value})}>{[["whatsapp","WhatsApp"],["instagram","Instagram"],["facebook","Facebook"],["phone","Phone"],["email","Email"],["in_person","In Person"],["other","Other"]].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
              <label>Direction<select value={communicationForm.direction} onChange={e=>setCommunicationForm({...communicationForm,direction:e.target.value})}><option value="outbound">Outbound</option><option value="inbound">Inbound</option></select></label>
              <Field label="Date & time" type="datetime-local" required value={communicationForm.occurred_at} onChange={v=>setCommunicationForm({...communicationForm,occurred_at:v})}/>
              <Field label="External reference (optional)" value={communicationForm.external_reference} onChange={v=>setCommunicationForm({...communicationForm,external_reference:v})}/>
            </div>
            <label>Summary<input required value={communicationForm.summary} onChange={e=>setCommunicationForm({...communicationForm,summary:e.target.value})}/></label>
            <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowCreate(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Save communication"}</button></div>
          </form>}
          {showCreate && page==="follow-ups" && <form className="panel create-form" onSubmit={createFollowUp}>
            <div className="panel-head"><div><h3>New follow-up</h3><p className="muted">Schedule the next customer contact.</p></div><button type="button" className="icon-button" onClick={()=>setShowCreate(false)}>×</button></div>
            <div className="form-grid">
              <label>Enquiry<select required value={followUpForm.enquiry} onChange={e=>setFollowUpForm({...followUpForm,enquiry:e.target.value,assigned_to:""})}><option value="">Select enquiry</option>{options.enquiries.map(x=><option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
              <label>Assigned staff<select value={followUpForm.assigned_to} onChange={e=>setFollowUpForm({...followUpForm,assigned_to:e.target.value})}><option value="">Unassigned</option>{options.staff.filter(x=>x.division_ids.includes(options.enquiries.find(y=>y.id===followUpForm.enquiry)?.division_id)).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
              <Field label="Due date & time" type="datetime-local" required value={followUpForm.due_at} onChange={v=>setFollowUpForm({...followUpForm,due_at:v})}/>
            </div>
            <label>Notes<textarea value={followUpForm.note} onChange={e=>setFollowUpForm({...followUpForm,note:e.target.value})}/></label>
            <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowCreate(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Save follow-up"}</button></div>
          </form>}
          {error && <div className="alert">{error}</div>}
          <div className="panel table-panel"><div className="panel-head"><div><h3>{heading}</h3><p className="muted">{data.length} records in your permitted scope</p></div><span className="refresh-label">{loading?"Loading…":"Live API data"}</span></div>{loading ? <div className="empty">Loading records…</div> : data.length===0 ? <div className="empty"><span>▤</span><strong>No records to display</strong><p>Records will appear here when available to your account.</p></div> : <div className="table-scroll"><table><thead><tr>{columns.map(c=><th key={c}>{labels[c]||c}</th>)}</tr></thead><tbody>{data.map((row,i)=><tr key={row.id||i}>{columns.map(c=><td key={c}>{c==="order_history"?<details><summary>{(row.order_history||[]).length} orders</summary>{(row.order_history||[]).map(order=><div className="revision-row" key={order.id}><div><strong>{order.order_number}</strong><small className="muted block">{order.division_name} · {order.order_date} · {STATUS_LABELS[order.status]||order.status}</small><small className="muted block">Total: {order.grand_total} · Advance: {order.advance_received} · Balance: {order.balance_due}</small>{(order.payment_history||[]).map(payment=><small className="muted block" key={payment.id}>{payment.payment_type}: {payment.amount} · {dateText(payment.recorded_at)} · {payment.recorded_by_name}</small>)}</div></div>)}</details>:c==="status"?<span className={`status status-${row[c]}`}>{STATUS_LABELS[row[c]]||row[c]}</span>:c==="is_active"?<span className={row[c]?"status status-completed":"status status-cancelled"}>{row[c]?"Active":"Inactive"}</span>:c==="is_overdue"||c==="is_due_today"?row[c]?(c==="is_overdue"?"Overdue":"Due today"):"—":c.endsWith("_at")||c==="enquiry_date"?dateText(row[c]):String(row[c]??"—")}</td>)}</tr>)}</tbody></table></div>}</div>
        </>}
      </section>
    </main>
  </div>;
}

function Metric({label,value,note}) { return <div className="metric-card"><span>{label}</span><strong>{value}</strong><small>{note}</small></div>; }
function Field({label,value,onChange,type="text",required=false}) { return <label>{label}<input type={type} value={value} onChange={e=>onChange(e.target.value)} required={required}/></label>; }

export default App;

function FounderAuditHistory({ onError }) {
  const [rows, setRows] = useState([]);
  const [filters, setFilters] = useState({ entity_type: "", action: "" });
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    setBusy(true); onError("");
    try {
      const params = new URLSearchParams();
      Object.entries(filters).forEach(([key,value]) => { if(value) params.set(key,value); });
      const result = await api.get("/audit-events/" + (params.size ? "?" + params.toString() : ""));
      setRows(Array.isArray(result) ? result : result.results || []);
    } catch (e) { onError(e.message); setRows([]); }
    finally { setBusy(false); }
  }, [filters, onError]);
  useEffect(() => { load(); }, [load]);
  return <div className="workspace">
    <div className="toolbar">
      <label>Entity type<input value={filters.entity_type} onChange={e=>setFilters({...filters,entity_type:e.target.value})} placeholder="e.g. SalesOrder"/></label>
      <label>Action<input value={filters.action} onChange={e=>setFilters({...filters,action:e.target.value})} placeholder="e.g. created"/></label>
      <button className="secondary" onClick={load} disabled={busy}>Refresh</button>
    </div>
    <div className="panel table-panel"><div className="panel-head"><div><h3>Immutable audit history</h3><p className="muted">Founder-only record of business changes and actions.</p></div><span className="refresh-label">{rows.length} events</span></div>
      {!rows.length ? <div className="empty"><strong>No audit events found</strong></div> : <div className="table-scroll"><table><thead><tr><th>Date</th><th>Actor</th><th>Entity</th><th>Action</th><th>Reason</th><th>Before / After</th></tr></thead><tbody>{rows.map(item=><tr key={item.id}><td>{new Date(item.occurred_at).toLocaleString()}</td><td>{item.actor_name}</td><td>{item.entity_type}<small className="muted block">{item.entity_id}</small></td><td>{item.action}</td><td>{item.reason||"—"}</td><td><details><summary>View data</summary><pre>{JSON.stringify({before:item.before_data,after:item.after_data},null,2)}</pre></details></td></tr>)}</tbody></table></div>}
    </div>
  </div>;
}
