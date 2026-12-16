import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const money = (value) => new Intl.NumberFormat(undefined, { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(value || 0));
const date = (value) => value ? new Date(value).toLocaleDateString() : "—";
const quoteLabels = { draft: "Draft", pending_approval: "Pending approval", sent: "Sent", accepted: "Accepted", rejected: "Rejected", expired: "Expired" };
const orderLabels = { advance_pending: "Advance pending", design: "Design", customer_approval: "Customer approval", material_allocation: "Material allocation", production: "Production", finishing: "Finishing", qc: "Quality check", packing: "Packing", delivery: "Delivery", final_payment: "Final payment", closed: "Closed", on_hold: "On hold", cancelled: "Cancelled" };
const orderTransitions = row => {
  if (row.status === "on_hold") {
    return row.resume_status
      ? [[row.resume_status, `Resume · ${orderLabels[row.resume_status] || row.resume_status}`]]
      : [];
  }
  const next = {
    design: [["customer_approval", "Customer approval"]],
    customer_approval: [["material_allocation", "Material allocation"]],
    material_allocation: [["production", "Production"]],
    production: [["finishing", "Finishing"]],
    finishing: [["qc", "Quality check"]],
    qc: [["packing", "Packing"]],
    packing: [["delivery", "Delivery"]],
    delivery: [["final_payment", "Final payment"]],
    final_payment: [["closed", "Closed"]],
  };
  return [...(next[row.status] || []), ["on_hold", "Put on hold"]];
};

export default function CommercialWorkspace({ page, options, can, onError }) {
  const [rows, setRows] = useState([]);
  const [quotes, setQuotes] = useState([]);
  const [siteVisits, setSiteVisits] = useState([]);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionRow, setActionRow] = useState(null);
  const [specialApprovalRow, setSpecialApprovalRow] = useState(null);
  const [assignmentOrder, setAssignmentOrder] = useState(null);\n  const [allocationOrder, setAllocationOrder] = useState(null);\n  const [allocationLines, setAllocationLines] = useState([]);\n  const [allocationReason, setAllocationReason] = useState("");
  const [assignmentForm, setAssignmentForm] = useState({ staff: "", assignment_type: "" });
  const [amount, setAmount] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("");
  const [paymentNotes, setPaymentNotes] = useState("");
  const [reason, setReason] = useState("");
  const [form, setForm] = useState({ quotation_number: "", customer: "", division: "", enquiry: "", issue_date: new Date().toISOString().slice(0,10), valid_until: "", site_visit: "", tax_rate: "", discount_amount: "0", terms: "", notes: "" });
  const [items, setItems] = useState([{line_number:1,description:"",dimensions:"",quantity:"1",unit:"Nos",unit_price:"",material_cost:"",labour_cost:"",machine_cost:"",finishing_cost:"",packing_cost:"",delivery_installation_cost:"",image:null}]);
  const [orderForm, setOrderForm] = useState({ order_number: "", quotation: "", order_date: new Date().toISOString().slice(0,10), delivery_due_date: "", installation_required: false, installation_address: "" });
  const [filter, setFilter] = useState("");
  const endpoint = page === "quotations" ? "/quotations/" : "/sales-orders/";
  const load = useCallback(async () => {
    try {
      const [main, q, visits] = await Promise.all([api.get(endpoint), page === "sales-orders" ? api.get("/quotations/") : Promise.resolve([]), page === "quotations" ? api.get("/interior/site-visits/") : Promise.resolve([])]);
      setRows(Array.isArray(main) ? main : main.results || []);
      setQuotes(Array.isArray(q) ? q : q.results || []);
      setSiteVisits(Array.isArray(visits) ? visits : visits.results || []);
    } catch (e) { onError(e.message); setRows([]); }
  }, [endpoint, page, onError]);
  useEffect(() => { load(); }, [load]);
  const acceptedQuotes = useMemo(() => quotes.filter(q => q.status === "accepted"), [quotes]);
  const customerLabel = id => options.customers.find(x => String(x.id) === String(id))?.name || id || "—";
  const divisionLabel = id => options.divisions.find(x => String(x.id) === String(id))?.name || id || "—";
  const visible = rows.filter(row => !filter || [row.quotation_number, row.order_number, row.customer_name, row.status].some(v => String(v || "").toLowerCase().includes(filter.toLowerCase())));
  async function submitQuotation(event) {
    event.preventDefault(); setBusy(true); onError("");
    try {
      const discount = Number(form.discount_amount || 0);
      const payloadItems = items.map((item,index) => ({
        line_number:index+1, description:item.description, dimensions:item.dimensions || null, quantity:Number(item.quantity), unit:item.unit, unit_price:Number(item.unit_price),
        material_cost:item.material_cost===""?null:Number(item.material_cost),
        labour_cost:item.labour_cost===""?null:Number(item.labour_cost),
        machine_cost:item.machine_cost===""?null:Number(item.machine_cost),
        finishing_cost:item.finishing_cost===""?null:Number(item.finishing_cost),
        packing_cost:item.packing_cost===""?null:Number(item.packing_cost),
        delivery_installation_cost:item.delivery_installation_cost===""?null:Number(item.delivery_installation_cost)
      }));
      if (!payloadItems.length || payloadItems.some(item=>!item.description.trim() || !Number.isFinite(item.quantity) || item.quantity<=0 || !Number.isFinite(item.unit_price) || item.unit_price<0)) throw new Error("Each quotation item needs a description, positive quantity and valid unit price.");
      if (!Number.isFinite(discount) || discount<0) throw new Error("Discount must be zero or a positive amount.");
      const taxRate = form.tax_rate===""?null:Number(form.tax_rate);
      if (taxRate!==null && (!Number.isFinite(taxRate)||taxRate<0)) throw new Error("Tax rate must be zero or a positive number.");
      const created = await api.post("/quotations/", {
        quotation_number: form.quotation_number, customer: form.customer, division: form.division,
        enquiry: form.enquiry || null, site_visit: form.site_visit || null, issue_date: form.issue_date, valid_until: form.valid_until || null,
        discount_amount: discount, tax_rate: taxRate, terms: form.terms, notes: form.notes,
        items: payloadItems.map((item,index)=>({...item,
          material_cost:items[index].material_cost===""?null:Number(items[index].material_cost),
          labour_cost:items[index].labour_cost===""?null:Number(items[index].labour_cost),
          machine_cost:items[index].machine_cost===""?null:Number(items[index].machine_cost),
          finishing_cost:items[index].finishing_cost===""?null:Number(items[index].finishing_cost),
          packing_cost:items[index].packing_cost===""?null:Number(items[index].packing_cost),
          delivery_installation_cost:items[index].delivery_installation_cost===""?null:Number(items[index].delivery_installation_cost)
        }))
      });
      for (let index=0; index<items.length; index++) {
        if (!items[index].image || !created.items?.[index]?.id) continue;
        const fd = new FormData(); fd.append("file",items[index].image);
        fd.append("context_type","quotation_item_image"); fd.append("context_id",created.items[index].id);
        await api.upload("/files/upload/",fd);
      }
      setShow(false); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function submitOrder(event) {
    event.preventDefault(); setBusy(true); onError("");
    try {
      await api.post("/sales-orders/", { ...orderForm, quotation: orderForm.quotation, delivery_due_date: orderForm.delivery_due_date || null });
      setShow(false); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function transition(id, status, row = null) {
    if (status === "pending_approval" && row?.requires_special_discount_approval) {
      setSpecialApprovalRow(row); setReason(""); return;
    }
    setBusy(true); onError("");
    try { await api.post(`/quotations/${id}/transition/`, { status }); await load(); }
    catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function submitSpecialApprovalRequest(event) {
    event.preventDefault();
    if (!specialApprovalRow || !reason.trim()) return;
    setBusy(true); onError("");
    try {
      await api.post(`/quotations/${specialApprovalRow.id}/transition/`, {
        status: "pending_approval", reason: reason.trim()
      });
      setSpecialApprovalRow(null); setReason(""); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  function openRevenueAllocation(order) {
    const current = order.department_revenue_allocations?.lines || [];
    const existing = new Map(current.map(line => [String(line.department), String(line.amount)]));
    const departments = (options.departments || []).filter(item => String(item.division_id) === String(order.division));
    setAllocationOrder(order);
    setAllocationLines(departments.map(item => ({department:item.id, name:item.name, amount:existing.get(String(item.id)) || ""})));
    setAllocationReason("");
  }
  async function saveRevenueAllocation(event) {
    event.preventDefault();
    if (!allocationOrder) return;
    setBusy(true); onError("");
    try {
      await api.post(`/sales-orders/${allocationOrder.id}/department-revenue-allocation/`, {
        allocations: allocationLines.filter(line => line.amount !== "").map(line => ({department:line.department, amount:line.amount})),
        reason: allocationReason.trim()
      });
      setAllocationOrder(null); setAllocationLines([]); setAllocationReason(""); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function submitStaffAssignment(event) {
    event.preventDefault();
    if (!assignmentOrder) return;
    setBusy(true); onError("");
    try {
      await api.post(`/sales-orders/${assignmentOrder.id}/assign-staff/`, assignmentForm);
      setAssignmentOrder(null); setAssignmentForm({ staff: "", assignment_type: "" }); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function unassignStaff(order, assignment) {
    setBusy(true); onError("");
    try {
      await api.post(`/sales-orders/${order.id}/assignments/${assignment.id}/unassign/`, {});
      await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function orderAction(action) {
    if (!actionRow) return;
    setBusy(true); onError("");
    try {
      const body = action === "approve-credit" ? { reason } : action === "transition" ? { status: reason } : { amount, payment_method: paymentMethod, notes: paymentNotes };
      await api.post(`/sales-orders/${actionRow.id}/${action}/`, body);
      setActionRow(null); setAmount(""); setReason(""); setPaymentMethod(""); setPaymentNotes(""); await load();
    } catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  const title = page === "quotations" ? "Quotations" : "Sales orders";
  const mayCreate = page === "quotations" ? can("quotation.manage") : can("sales_order.manage");
  const statusText = value => (page === "quotations" ? quoteLabels : orderLabels)[value] || value || "—";
  return <div>
    <div className="toolbar">
      <div className="search-wrap"><span>⌕</span><input placeholder={`Search ${title.toLowerCase()}`} value={filter} onChange={e=>setFilter(e.target.value)} /></div>
      {mayCreate && <button className="primary" onClick={()=>setShow(v=>!v)}>＋ {page === "quotations" ? "Create quotation" : "Create sales order"}</button>}
      <button className="secondary" onClick={load}>↻ Refresh</button>
    </div>
    {show && page === "quotations" && <form className="panel create-form" onSubmit={submitQuotation}>
      <div className="panel-head"><div><h3>New quotation</h3><p className="muted">Create a draft quotation with one initial line item.</p></div><button type="button" className="icon-button" onClick={()=>setShow(false)}>×</button></div>
      <div className="form-grid">
        <label>Quotation number<Field value={form.quotation_number} required onChange={v=>setForm({...form,quotation_number:v})}/></label>
        <label>Customer<select required value={form.customer} onChange={e=>setForm({...form,customer:e.target.value})}><option value="">Select customer</option>{options.customers.map(c=><option key={c.id} value={c.id}>{c.customer_code} — {c.name}</option>)}</select></label>
        <label>Division<select required value={form.division} onChange={e=>setForm({...form,division:e.target.value})}><option value="">Select division</option>{options.divisions.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Related enquiry<select value={form.enquiry} onChange={e=>setForm({...form,enquiry:e.target.value})}><option value="">No linked enquiry</option>{options.enquiries.filter(x=>!form.division || x.division_id===form.division).map(x=><option key={x.id} value={x.id}>{x.label}</option>)}</select></label>
        <label>Approved site visit<select value={form.site_visit} onChange={e=>setForm({...form,site_visit:e.target.value})}><option value="">No linked site visit</option>{siteVisits.filter(v=>v.status==="approved" && (!form.division || String(v.division)===String(form.division)) && (!form.customer || String(v.customer)===String(form.customer))).map(v=><option key={v.id} value={v.id}>{v.visit_reference} · {v.site_address}</option>)}</select></label>
        <label>Issue date<Field type="date" required value={form.issue_date} onChange={v=>setForm({...form,issue_date:v})}/></label>
        <label>Valid until<Field type="date" value={form.valid_until} onChange={v=>setForm({...form,valid_until:v})}/></label>
      </div>
      <div className="panel-head"><h4>Quotation items</h4><button type="button" className="secondary" onClick={()=>setItems(current=>[...current,{line_number:current.length+1,description:"",dimensions:"",quantity:"1",unit:"Nos",unit_price:"",material_cost:"",labour_cost:"",machine_cost:"",finishing_cost:"",packing_cost:"",delivery_installation_cost:"",image:null}])}>＋ Add item</button></div>
      {items.map((item,index)=><div className="panel create-form" key={index}>
        <div className="panel-head"><h4>Item {index+1}</h4>{items.length>1&&<button type="button" className="secondary" onClick={()=>setItems(current=>current.filter((_,i)=>i!==index))}>Remove</button>}</div>
        <div className="form-grid">
          <label>Description<Field required value={item.description} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,description:v}:x))}/></label>
          <label>Dimensions<Field value={item.dimensions} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,dimensions:v}:x))}/></label>
          <label>Quantity<Field type="number" required value={item.quantity} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,quantity:v}:x))}/></label>
          <label>Unit<Field value={item.unit} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,unit:v}:x))}/></label>
          <label>Unit price<Field type="number" required value={item.unit_price} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,unit_price:v}:x))}/></label>
          <label>Product image<input type="file" accept="image/png,image/jpeg,image/webp,image/gif,image/tiff,image/bmp" onChange={e=>setItems(current=>current.map((x,i)=>i===index?{...x,image:e.target.files?.[0]||null}:x))}/></label>
          <label>Material cost<Field type="number" value={item.material_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,material_cost:v}:x))}/></label>
          <label>Labour cost<Field type="number" value={item.labour_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,labour_cost:v}:x))}/></label>
          <label>Machine cost<Field type="number" value={item.machine_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,machine_cost:v}:x))}/></label>
          <label>Finishing cost<Field type="number" value={item.finishing_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,finishing_cost:v}:x))}/></label>
          <label>Packing cost<Field type="number" value={item.packing_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,packing_cost:v}:x))}/></label>
          <label>Delivery / installation cost<Field type="number" value={item.delivery_installation_cost} onChange={v=>setItems(current=>current.map((x,i)=>i===index?{...x,delivery_installation_cost:v}:x))}/></label>
        </div>
      </div>)}
      <div className="form-grid">
        <label>Discount amount<Field type="number" value={form.discount_amount} onChange={v=>setForm({...form,discount_amount:v})}/></label>
        <label>Tax rate (%)<Field type="number" value={form.tax_rate} onChange={v=>setForm({...form,tax_rate:v})}/></label>
      </div>
      <label>Terms<textarea value={form.terms} onChange={e=>setForm({...form,terms:e.target.value})}/></label><label>Notes<textarea value={form.notes} onChange={e=>setForm({...form,notes:e.target.value})}/></label>
      <p className="muted">Quotation totals are calculated and validated by the server from the saved line items, discount and tax rate.</p>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShow(false)}>Cancel</button><button className="primary" disabled={busy}>{busy?"Saving…":"Save draft quotation"}</button></div>
    </form>}
    {specialApprovalRow && <form className="panel create-form" onSubmit={submitSpecialApprovalRequest}>
      <div className="panel-head"><div><h3>Submit special discount for Founder approval</h3><p className="muted">{specialApprovalRow.quotation_number} · A reason is required for a discount above the configured Manager limit.</p></div><button type="button" className="icon-button" onClick={()=>{setSpecialApprovalRow(null);setReason("");}}>×</button></div>
      <label>Reason<textarea required value={reason} onChange={e=>setReason(e.target.value)} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>{setSpecialApprovalRow(null);setReason("");}}>Cancel</button><button className="primary" disabled={busy || !reason.trim()}>{busy?"Submitting…":"Submit for approval"}</button></div>
    </form>}
    {show && page === "sales-orders" && <form className="panel create-form" onSubmit={submitOrder}>
      <div className="panel-head"><div><h3>New sales order</h3><p className="muted">Convert an accepted quotation into an order.</p></div><button type="button" className="icon-button" onClick={()=>setShow(false)}>×</button></div>
      <div className="form-grid"><label>Order number<Field required value={orderForm.order_number} onChange={v=>setOrderForm({...orderForm,order_number:v})}/></label>
        <label>Accepted quotation<select required value={orderForm.quotation} onChange={e=>setOrderForm({...orderForm,quotation:e.target.value})}><option value="">Select accepted quotation</option>{acceptedQuotes.map(q=><option key={q.id} value={q.id}>{q.quotation_number} — {q.customer_name || customerLabel(q.customer)} — {money(q.total_amount)}</option>)}</select></label>
        <label>Order date<Field type="date" required value={orderForm.order_date} onChange={v=>setOrderForm({...orderForm,order_date:v})}/></label>
        <label>Delivery due date<Field type="date" value={orderForm.delivery_due_date} onChange={v=>setOrderForm({...orderForm,delivery_due_date:v})}/></label>
      </div>
      <label className="checkbox-label"><input type="checkbox" checked={orderForm.installation_required} onChange={e=>setOrderForm({...orderForm,installation_required:e.target.checked})}/> Installation required</label>
      {orderForm.installation_required && <label>Installation address<textarea value={orderForm.installation_address} onChange={e=>setOrderForm({...orderForm,installation_address:e.target.value})}/></label>}
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShow(false)}>Cancel</button><button className="primary" disabled={busy || !acceptedQuotes.length}>{busy?"Saving…":"Create sales order"}</button></div>
    </form>}
    {allocationOrder && <form className="panel create-form" onSubmit={saveRevenueAllocation}>
      <div className="panel-head"><div><h3>Department revenue allocation · {allocationOrder.order_number}</h3><p className="muted">Founder-only. Allocate the complete order value across active departments. Saving a correction creates a new audited revision.</p></div><button type="button" className="icon-button" onClick={()=>setAllocationOrder(null)}>×</button></div>
      <p><strong>Order total: {money(allocationOrder.grand_total)}</strong></p>
      {allocationLines.map((line,index)=><div className="form-grid" key={line.department}>
        <label>{line.name}<input type="number" min="0.01" step="0.01" value={line.amount} onChange={e=>setAllocationLines(current=>current.map((item,i)=>i===index?{...item,amount:e.target.value}:item))}/></label>
      </div>)}
      {!allocationLines.length && <p className="muted">No active departments are available for this order's division.</p>}
      <label>Reason for allocation / revision<textarea value={allocationReason} onChange={e=>setAllocationReason(e.target.value)} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setAllocationOrder(null)}>Cancel</button><button className="primary" disabled={busy || !allocationLines.some(line=>line.amount!== "")}>{busy?"Saving…":"Save allocation"}</button></div>
    </form>}
    {assignmentOrder && <form className="panel create-form" onSubmit={submitStaffAssignment}>
      <div className="panel-head"><div><h3>Assign staff · {assignmentOrder.order_number}</h3><p className="muted">Only active staff in this order's division can be assigned.</p></div><button type="button" className="icon-button" onClick={()=>setAssignmentOrder(null)}>×</button></div>
      <div className="form-grid">
        <label>Staff member<select required value={assignmentForm.staff} onChange={e=>setAssignmentForm({...assignmentForm,staff:e.target.value})}><option value="">Select staff</option>{options.staff.filter(x=>x.division_ids.includes(assignmentOrder.division)).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
        <label>Assignment type<Field required value={assignmentForm.assignment_type} onChange={v=>setAssignmentForm({...assignmentForm,assignment_type:v})}/></label>
      </div>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setAssignmentOrder(null)}>Cancel</button><button className="primary" disabled={busy}>{busy?"Saving…":"Assign staff"}</button></div>
    </form>}
    {actionRow && <div className="panel create-form"><div className="panel-head"><div><h3>Order action · {actionRow.order_number}</h3><p className="muted">The server validates each lifecycle and payment rule.</p></div><button className="icon-button" onClick={()=>setActionRow(null)}>×</button></div>
      {actionRow.action === "transition" ? <label>Next status<select value={reason} onChange={e=>setReason(e.target.value)}><option value="">Select next status</option>{orderTransitions(actionRow).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label> : actionRow.action==="approve-credit" ? <label>Reason<textarea required value={reason} onChange={e=>setReason(e.target.value)}/></label> : <><label>Amount<input type="number" min="0.01" step="0.01" required value={amount} onChange={e=>setAmount(e.target.value)}/></label><label>Payment method<select required value={paymentMethod} onChange={e=>setPaymentMethod(e.target.value)}><option value="">Select method</option><option value="cash">Cash</option><option value="bank">Bank</option><option value="upi">UPI</option><option value="other">Other</option></select></label><label>Receipt notes / reference<input value={paymentNotes} onChange={e=>setPaymentNotes(e.target.value)} placeholder="Optional transaction reference"/></label></>}
      <div className="form-actions"><button className="secondary" onClick={()=>setActionRow(null)}>Cancel</button><button className="primary" disabled={busy || (actionRow.action==="transition" && !reason) || (actionRow.action==="approve-credit" && !reason.trim()) || (["record-advance","record-payment"].includes(actionRow.action) && !paymentMethod)} onClick={()=>orderAction(actionRow.action)}>Confirm</button></div>
    </div>}
    <div className="panel table-panel"><div className="panel-head"><div><h3>{title}</h3><p className="muted">{visible.length} records in your permitted scope</p></div><span className="refresh-label">Live API data</span></div>
      {!visible.length ? <div className="empty"><span>▤</span><strong>No records to display</strong><p>{page==="sales-orders" && !acceptedQuotes.length ? "Sales orders can be created from accepted quotations." : "Records will appear here when available to your account."}</p></div> :
      <div className="table-scroll"><table><thead><tr>{(page==="quotations"?["Quotation","Customer","Division","Issue date","Valid until","Total","Status","Actions"]:["Order","Customer","Quotation","Order date","Delivery due","Total","Advance received","Balance due","Assigned staff","Status","Actions"]).map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{visible.map(row=><tr key={row.id}>{page==="quotations"?<><td>{row.quotation_number}</td><td>{row.customer_name || customerLabel(row.customer)}</td><td>{row.division_name || divisionLabel(row.division)}</td><td>{date(row.issue_date)}</td><td>{date(row.valid_until)}</td><td>{money(row.total_amount)}</td><td><span className={`status status-${row.status}`}>{statusText(row.status)}</span></td><td><div className="row-actions"><button className="secondary" onClick={()=>api.download(`/quotations/${row.id}/pdf/`,`quotation-${row.quotation_number}.pdf`).catch(e=>onError(e.message))}>PDF</button>{row.status==="draft" && can("quotation.manage") && <button className="secondary" disabled={busy} onClick={()=>transition(row.id,"pending_approval",row)}>Submit</button>}{row.status==="pending_approval" && (row.requires_special_discount_approval ? userIsFounder(can) : can("quotation.manage")) && <><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"sent")}>{row.requires_special_discount_approval?"Approve & send":"Send quotation"}</button><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"rejected")}>Reject</button></>}{row.status==="sent" && can("quotation.manage") && <><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"accepted")}>Mark accepted</button><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"rejected")}>Reject</button></>}</div></td></>:<><td>{row.order_number}</td><td>{row.customer_name || row.customer}</td><td>{row.quotation_number || quotes.find(q=>String(q.id)===String(row.quotation))?.quotation_number || row.quotation}</td><td>{date(row.order_date)}</td><td>{date(row.delivery_due_date)}</td><td>{money(row.grand_total)}</td><td>{money(row.advance_received)}</td><td>{money(row.balance_due)}</td><td><div className="stacked-list">{(row.assignments||[]).map(a=><div key={a.id}><strong>{a.staff_name}</strong> · {a.assignment_type} {a.unassigned_at ? <span className="muted">(unassigned)</span> : <button className="secondary" disabled={busy||!can("sales_order.manage")} onClick={()=>unassignStaff(row,a)}>Unassign</button>}</div>)}</div>{can("sales_order.manage") && <button className="secondary" onClick={()=>{setAssignmentOrder(row);setAssignmentForm({staff:"",assignment_type:""});}}>Assign staff</button>}</td><td><span className={`status status-${row.status}`}>{statusText(row.status)}</span></td><td><div className="row-actions">{can("sales_order.manage") && row.status==="advance_pending" && <button className="secondary" onClick={()=>{setActionRow({...row,action:"record-advance"});setAmount("");setPaymentMethod("");setPaymentNotes("");}}>Record advance</button>}{can("sales_order.manage") && !["closed","cancelled"].includes(row.status) && Number(row.balance_due)>0 && <button className="secondary" onClick={()=>{setActionRow({...row,action:"record-payment"});setAmount("");setPaymentMethod("");setPaymentNotes("");}}>Payment</button>}{can("sales_order.transition") && !["closed","cancelled","advance_pending"].includes(row.status) && <button className="secondary" onClick={()=>{setActionRow({...row,action:"transition"});setReason("");}}>Next stage</button>}{can("sales_order.manage") && userIsFounder(can) && !row.approved_credit && <button className="secondary" onClick={()=>{setActionRow({...row,action:"approve-credit"});setReason("");}}>Credit exception</button>}{userIsFounder(can) && <button className="secondary" onClick={()=>openRevenueAllocation(row)}>Allocate revenue</button>}</div></td></>}</tr>)}</tbody></table></div>}
    </div>
  </div>;
}
function Field({ value, onChange, type="text", required=false }) { return <input type={type} value={value} onChange={e=>onChange(e.target.value)} required={required}/>; }
function userIsFounder(can) { return can("founder.all"); }
