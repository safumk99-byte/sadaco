import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const money = (value) => new Intl.NumberFormat(undefined, { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(Number(value || 0));
const date = (value) => value ? new Date(value).toLocaleDateString() : "—";
const quoteLabels = { draft: "Draft", pending_approval: "Pending approval", sent: "Sent", accepted: "Accepted", rejected: "Rejected", expired: "Expired" };
const orderLabels = { advance_pending: "Advance pending", design: "Design", customer_approval: "Customer approval", material_allocation: "Material allocation", production: "Production", finishing: "Finishing", qc: "Quality check", packing: "Packing", delivery: "Delivery", final_payment: "Final payment", closed: "Closed", on_hold: "On hold", cancelled: "Cancelled" };

export default function CommercialWorkspace({ page, options, can, onError }) {
  const [rows, setRows] = useState([]);
  const [quotes, setQuotes] = useState([]);
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionRow, setActionRow] = useState(null);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [form, setForm] = useState({ quotation_number: "", customer: "", division: "", enquiry: "", issue_date: new Date().toISOString().slice(0,10), valid_until: "", description: "", dimensions: "", quantity: "1", unit: "Nos", unit_price: "", discount_amount: "0", terms: "", notes: "" });
  const [orderForm, setOrderForm] = useState({ order_number: "", quotation: "", order_date: new Date().toISOString().slice(0,10), delivery_due_date: "", installation_required: false, installation_address: "" });
  const [filter, setFilter] = useState("");
  const endpoint = page === "quotations" ? "/quotations/" : "/sales-orders/";
  const load = useCallback(async () => {
    try {
      const [main, q] = await Promise.all([api.get(endpoint), page === "sales-orders" ? api.get("/quotations/") : Promise.resolve([])]);
      setRows(Array.isArray(main) ? main : main.results || []);
      setQuotes(Array.isArray(q) ? q : q.results || []);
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
      const quantity = Number(form.quantity), unitPrice = Number(form.unit_price), discount = Number(form.discount_amount || 0);
      const subtotal = Math.round(quantity * unitPrice * 100) / 100;
      const total = Math.round((subtotal - discount) * 100) / 100;
      if (!Number.isFinite(quantity) || quantity <= 0 || !Number.isFinite(unitPrice) || unitPrice < 0 || discount < 0 || discount > subtotal) throw new Error("Check quantity, unit price and discount values.");
      await api.post("/quotations/", {
        quotation_number: form.quotation_number, customer: form.customer, division: form.division,
        enquiry: form.enquiry || null, issue_date: form.issue_date, valid_until: form.valid_until || null,
        subtotal, discount_amount: discount, total_amount: total, terms: form.terms, notes: form.notes,
        items: [{ line_number: 1, description: form.description, dimensions: form.dimensions, quantity, unit: form.unit, unit_price: unitPrice, line_total: subtotal }]
      });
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
  async function transition(id, status) {
    setBusy(true); onError("");
    try { await api.post(`/quotations/${id}/transition/`, { status }); await load(); }
    catch (e) { onError(e.message); }
    finally { setBusy(false); }
  }
  async function orderAction(action) {
    if (!actionRow) return;
    setBusy(true); onError("");
    try {
      const body = action === "approve-credit" ? { reason } : action === "transition" ? { status: reason } : { amount };
      await api.post(`/sales-orders/${actionRow.id}/${action}/`, body);
      setActionRow(null); setAmount(""); setReason(""); await load();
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
        <label>Issue date<Field type="date" required value={form.issue_date} onChange={v=>setForm({...form,issue_date:v})}/></label>
        <label>Valid until<Field type="date" value={form.valid_until} onChange={v=>setForm({...form,valid_until:v})}/></label>
      </div>
      <h4>Quotation item</h4><div className="form-grid">
        <label>Description<Field required value={form.description} onChange={v=>setForm({...form,description:v})}/></label>
        <label>Dimensions<Field value={form.dimensions} onChange={v=>setForm({...form,dimensions:v})}/></label>
        <label>Quantity<Field type="number" required value={form.quantity} onChange={v=>setForm({...form,quantity:v})}/></label>
        <label>Unit<Field value={form.unit} onChange={v=>setForm({...form,unit:v})}/></label>
        <label>Unit price<Field type="number" required value={form.unit_price} onChange={v=>setForm({...form,unit_price:v})}/></label>
        <label>Discount amount<Field type="number" value={form.discount_amount} onChange={v=>setForm({...form,discount_amount:v})}/></label>
      </div>
      <label>Terms<textarea value={form.terms} onChange={e=>setForm({...form,terms:e.target.value})}/></label><label>Notes<textarea value={form.notes} onChange={e=>setForm({...form,notes:e.target.value})}/></label>
      <p className="muted">Subtotal: {money(Number(form.quantity||0)*Number(form.unit_price||0))} · Total after discount: {money(Number(form.quantity||0)*Number(form.unit_price||0)-Number(form.discount_amount||0))}. Tax is not added unless explicitly configured in the quotation data.</p>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShow(false)}>Cancel</button><button className="primary" disabled={busy}>{busy?"Saving…":"Save draft quotation"}</button></div>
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
    {actionRow && <div className="panel create-form"><div className="panel-head"><div><h3>Order action · {actionRow.order_number}</h3><p className="muted">The server validates each lifecycle and payment rule.</p></div><button className="icon-button" onClick={()=>setActionRow(null)}>×</button></div>
      {actionRow.action === "transition" ? <label>Next status<select value={reason} onChange={e=>setReason(e.target.value)}><option value="">Select next status</option>{(actionRow.status==="design"?[["customer_approval","Customer approval"]]:actionRow.status==="customer_approval"?[["material_allocation","Material allocation"]]:actionRow.status==="material_allocation"?[["production","Production"]]:actionRow.status==="production"?[["finishing","Finishing"]]:actionRow.status==="finishing"?[["qc","Quality check"]]:actionRow.status==="qc"?[["packing","Packing"]]:actionRow.status==="packing"?[["delivery","Delivery"]]:actionRow.status==="delivery"?[["final_payment","Final payment"]]:actionRow.status==="final_payment"?[["closed","Closed"]]:[]).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label> : actionRow.action==="approve-credit" ? <label>Reason<textarea required value={reason} onChange={e=>setReason(e.target.value)}/></label> : <label>Amount<input type="number" min="0.01" step="0.01" required value={amount} onChange={e=>setAmount(e.target.value)}/></label>}
      <div className="form-actions"><button className="secondary" onClick={()=>setActionRow(null)}>Cancel</button><button className="primary" disabled={busy || (actionRow.action==="transition" && !reason) || (actionRow.action==="approve-credit" && !reason.trim())} onClick={()=>orderAction(actionRow.action)}>Confirm</button></div>
    </div>}
    <div className="panel table-panel"><div className="panel-head"><div><h3>{title}</h3><p className="muted">{visible.length} records in your permitted scope</p></div><span className="refresh-label">Live API data</span></div>
      {!visible.length ? <div className="empty"><span>▤</span><strong>No records to display</strong><p>{page==="sales-orders" && !acceptedQuotes.length ? "Sales orders can be created from accepted quotations." : "Records will appear here when available to your account."}</p></div> :
      <div className="table-scroll"><table><thead><tr>{(page==="quotations"?["Quotation","Customer","Division","Issue date","Valid until","Total","Status","Actions"]:["Order","Customer","Quotation","Order date","Delivery due","Total","Advance received","Balance due","Status","Actions"]).map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{visible.map(row=><tr key={row.id}>{page==="quotations"?<><td>{row.quotation_number}</td><td>{row.customer_name || customerLabel(row.customer)}</td><td>{row.division_name || divisionLabel(row.division)}</td><td>{date(row.issue_date)}</td><td>{date(row.valid_until)}</td><td>{money(row.total_amount)}</td><td><span className={`status status-${row.status}`}>{statusText(row.status)}</span></td><td><div className="row-actions"><button className="secondary" onClick={()=>api.download(`/quotations/${row.id}/pdf/`,`quotation-${row.quotation_number}.pdf`).catch(e=>onError(e.message))}>PDF</button>{row.status==="draft" && can("quotation.manage") && <button className="secondary" disabled={busy} onClick={()=>transition(row.id,"pending_approval")}>Submit</button>}{row.status==="pending_approval" && userIsFounder(can) && <><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"sent")}>Approve & send</button><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"rejected")}>Reject</button></>}{row.status==="sent" && can("quotation.manage") && <><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"accepted")}>Mark accepted</button><button className="secondary" disabled={busy} onClick={()=>transition(row.id,"rejected")}>Reject</button></>}</div></td></>:<><td>{row.order_number}</td><td>{row.customer_name || row.customer}</td><td>{row.quotation_number || quotes.find(q=>String(q.id)===String(row.quotation))?.quotation_number || row.quotation}</td><td>{date(row.order_date)}</td><td>{date(row.delivery_due_date)}</td><td>{money(row.grand_total)}</td><td>{money(row.advance_received)}</td><td>{money(row.balance_due)}</td><td><span className={`status status-${row.status}`}>{statusText(row.status)}</span></td><td><div className="row-actions">{can("sales_order.manage") && row.status==="advance_pending" && <button className="secondary" onClick={()=>{setActionRow({...row,action:"record-advance"});setAmount("");}}>Record advance</button>}{can("sales_order.manage") && !["closed","cancelled"].includes(row.status) && Number(row.balance_due)>0 && <button className="secondary" onClick={()=>{setActionRow({...row,action:"record-payment"});setAmount("");}}>Payment</button>}{can("sales_order.transition") && !["closed","cancelled","advance_pending"].includes(row.status) && <button className="secondary" onClick={()=>{setActionRow({...row,action:"transition"});setReason("");}}>Next stage</button>}{can("sales_order.manage") && userIsFounder(can) && !row.approved_credit && <button className="secondary" onClick={()=>{setActionRow({...row,action:"approve-credit"});setReason("");}}>Credit exception</button>}</div></td></>}</tr>)}</tbody></table></div>}
    </div>
  </div>;
}
function Field({ value, onChange, type="text", required=false }) { return <input type={type} value={value} onChange={e=>onChange(e.target.value)} required={required}/>; }
function userIsFounder(can) { return can("founder.all"); }
