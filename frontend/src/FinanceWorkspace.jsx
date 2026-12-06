import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const rows=value=>Array.isArray(value)?value:value?.results||[];
const money=value=>new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2}).format(Number(value||0));
const today=()=>new Date().toISOString().slice(0,10);

export default function FinanceWorkspace({options,can,onError}){
  const [cashbook,setCashbook]=useState(null);
  const [report,setReport]=useState(null);
  const [expenses,setExpenses]=useState([]);
  const [suppliers,setSuppliers]=useState([]);
  const [orders,setOrders]=useState([]);
  const [loading,setLoading]=useState(false);
  const [saving,setSaving]=useState(false);
  const [approvalTarget,setApprovalTarget]=useState("");
  const [approvalReason,setApprovalReason]=useState("");
  const [showForm,setShowForm]=useState(false);
  const [filters,setFilters]=useState({division:"",date_from:"",date_to:""});
  const [form,setForm]=useState({division:"",expense_date:today(),category:"",description:"",amount:"",payment_method:"",reference:"",supplier:"",sales_order:"",notes:""});

  const query=Object.entries(filters).filter(([,v])=>v).map(([k,v])=>encodeURIComponent(k)+"="+encodeURIComponent(v)).join("&");
  const load=useCallback(async()=>{
    setLoading(true);
    try{
      const [book,reportData,expenseData,supplierData,orderData]=await Promise.all([
        api.get("/finance/cashbook/"+(query?"?"+query:"")),
        api.get("/finance/reports/"+(query?"?"+query:"")),
        api.get("/finance/expenses/"+(query?"?"+query:"")),
        api.get("/purchasing/suppliers/").catch(()=>[]),api.get("/sales-orders/").catch(()=>[])
      ]);
      setCashbook(book);setReport(reportData);setExpenses(rows(expenseData));setSuppliers(rows(supplierData));setOrders(rows(orderData));
    }catch(error){onError(error.message);}
    finally{setLoading(false);}
  },[query,onError]);
  useEffect(()=>{load();},[load]);

  async function decideExpense(decision){
    if(!approvalTarget||!approvalReason.trim())return;
    setSaving(true);onError("");
    try{
      await api.post("/finance/expenses/"+approvalTarget+"/approval/",{decision,reason:approvalReason.trim()});
      setApprovalTarget("");setApprovalReason("");await load();
    }catch(error){onError(error.message);}
    finally{setSaving(false);}
  }

  async function submit(event){
    event.preventDefault();setSaving(true);onError("");
    try{
      await api.post("/finance/expenses/",{
        ...form,amount:Number(form.amount),supplier:form.supplier||null,sales_order:form.sales_order||null
      });
      setForm({division:"",expense_date:today(),category:"",description:"",amount:"",payment_method:"",reference:"",supplier:"",sales_order:"",notes:""});
      setShowForm(false);await load();
    }catch(error){onError(error.message);}
    finally{setSaving(false);}
  }

  return <div className="operations-workspace">
    <div className="toolbar">
      <span className="muted">{loading?"Loading finance records…":"Division-scoped cashbook and expense register"}</span>
      <span className="spacer"/>
      {can("finance.expense.record")&&<button className="primary" onClick={()=>setShowForm(v=>!v)}>{showForm?"Close":"＋ Record expense"}</button>}
      <button className="secondary" onClick={load} disabled={loading}>↻ Refresh</button>
    </div>
    <div className="form-grid panel">
      <label>Division<select value={filters.division} onChange={e=>setFilters(v=>({...v,division:e.target.value}))}><option value="">All permitted divisions</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <label>From date<input type="date" value={filters.date_from} onChange={e=>setFilters(v=>({...v,date_from:e.target.value}))}/></label>
      <label>To date<input type="date" value={filters.date_to} onChange={e=>setFilters(v=>({...v,date_to:e.target.value}))}/></label>
    </div>
    {showForm&&<form className="panel create-form" onSubmit={submit}>
      <div className="panel-head"><div><h3>Record operating expense</h3><p className="muted">Expense records are append-only. Use a new correcting entry if an earlier record is wrong.</p></div></div>
      <div className="form-grid">
        <label>Division<select required value={form.division} onChange={e=>setForm(v=>({...v,division:e.target.value}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Expense date<input type="date" required value={form.expense_date} onChange={e=>setForm(v=>({...v,expense_date:e.target.value}))}/></label>
        <label>Category<input required maxLength="120" value={form.category} onChange={e=>setForm(v=>({...v,category:e.target.value}))} placeholder="e.g. Utilities, transport"/></label>
        <label>Amount (INR)<input type="number" min="0.01" step="0.01" required value={form.amount} onChange={e=>setForm(v=>({...v,amount:e.target.value}))}/></label>
        <label>Payment method<select required value={form.payment_method} onChange={e=>setForm(v=>({...v,payment_method:e.target.value}))}><option value="">Select method</option><option value="cash">Cash</option><option value="bank">Bank</option><option value="upi">UPI</option><option value="other">Other</option></select></label>
        <label>Reference<input value={form.reference} onChange={e=>setForm(v=>({...v,reference:e.target.value}))}/></label>
        <label>Supplier (optional)<select value={form.supplier} onChange={e=>setForm(v=>({...v,supplier:e.target.value}))}><option value="">None</option>{suppliers.filter(s=>!form.division||s.division===form.division).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>Sales order (optional)<select value={form.sales_order} onChange={e=>setForm(v=>({...v,sales_order:e.target.value}))}><option value="">None</option>{orders.filter(s=>!form.division||s.division===form.division).map(s=><option key={s.id} value={s.id}>{s.order_number}</option>)}</select></label>
      </div>
      <label>Description<textarea required value={form.description} onChange={e=>setForm(v=>({...v,description:e.target.value}))}/></label>
      <label>Notes<textarea value={form.notes} onChange={e=>setForm(v=>({...v,notes:e.target.value}))}/></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Save expense"}</button></div>
    </form>}
    {cashbook&&report&&<>
      <div className="grid-cards">
        <div className="panel metric-card"><span>Sales total</span><strong>{money(report.sales_total)}</strong><small>Order value in selected period</small></div>
        <div className="panel metric-card"><span>Customer receivables</span><strong>{money(report.customer_receivables)}</strong><small>Outstanding customer balances</small></div>
        <div className="panel metric-card"><span>Supplier payables</span><strong>{money(report.supplier_payables)}</strong><small>Outstanding supplier invoices</small></div>{report.gross_profit!==null&&<div className="panel metric-card"><span>Gross profit</span><strong>{money(report.gross_profit)}</strong><small>Sales less complete job costs</small></div>}
      </div>
      <div className="panel"><div className="panel-head"><div><h3>Profit reporting status</h3><p className="muted">{report.profit_note}</p></div></div><span className={report.gross_profit!==null?"status status-success":"status status-pending"}>{report.gross_profit!==null?"Gross profit calculated · Net profit pending":"Gross profit pending complete job costs"}</span>{report.job_cost_coverage&&<p className="muted">{report.job_cost_coverage.orders_with_job_cards} of {report.job_cost_coverage.orders} orders linked to job cards · {report.job_cost_coverage.jobs_with_complete_costs} of {report.job_cost_coverage.job_cards} jobs fully costed</p>}</div>
      <div className="grid-cards">
        <div className="panel metric-card"><span>Customer receipts</span><strong>{money(cashbook.receipts_total)}</strong><small>{cashbook.receipt_count} records</small></div>
        <div className="panel metric-card"><span>Operating expenses</span><strong>{money(cashbook.expenses_total)}</strong><small>{cashbook.expense_count} records</small></div>
        <div className="panel metric-card"><span>Supplier payments</span><strong>{money(cashbook.supplier_payments_total)}</strong><small>{cashbook.supplier_payment_count} records</small></div>
        <div className="panel metric-card"><span>Net cash movement</span><strong>{money(cashbook.net_cash_movement)}</strong><small>Receipts less supplier payments and expenses</small></div>
      </div>
      <div className="panel table-panel">
        <div className="panel-head"><div><h3>Cashbook</h3><p className="muted">Customer receipts, supplier payments and operating expenses. This is not a complete double-entry general ledger.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Type</th><th>Description</th><th>Reference</th><th>Method</th><th>Recorded by</th><th>Amount</th></tr></thead><tbody>
          {cashbook.entries.map(item=><tr key={item.entry_type+"-"+item.id}><td>{new Date(item.date).toLocaleDateString()}</td><td>{item.division_name}</td><td>{item.entry_type}</td><td>{item.description}</td><td>{item.reference||"—"}</td><td>{item.payment_method.replaceAll("_"," ")}</td><td>{item.recorded_by}</td><td>{item.entry_type==="receipt"?"+ ":"− "}{money(item.amount)}</td></tr>)}
        </tbody></table>{!cashbook.entries.length&&<div className="empty">No cashbook entries for the selected filters.</div>}</div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Division finance summary</h3><p className="muted">Sales, receivables and recorded cash outflows by division.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Division</th><th>Sales</th><th>Receivables</th><th>Expenses</th><th>Supplier payments</th></tr></thead><tbody>{report.division_summary.map(item=><tr key={item.division_id}><td>{item.division_name}</td><td>{money(item.sales_total)}</td><td>{money(item.customer_receivables)}</td><td>{money(item.expenses)}</td><td>{money(item.supplier_payments)}</td></tr>)}</tbody></table></div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Expense register</h3><p className="muted">Immutable division-scoped expense history.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Category</th><th>Description</th><th>Supplier</th><th>Payment method</th><th>Amount</th><th>Approval</th></tr></thead><tbody>{expenses.map(item=><tr key={item.id}><td>{item.expense_date}</td><td>{item.division_name}</td><td>{item.category}</td><td>{item.description}</td><td>{item.supplier_name||"—"}</td><td>{item.payment_method}</td><td>{money(item.amount)}</td><td>{item.approval_status==="pending"?(can("finance.expense.approve")?<button className="secondary" onClick={()=>{setApprovalTarget(item.id);setApprovalReason("");}}>Review</button>:<span className="status status-pending">Pending Founder</span>):<span className="status">{item.approval_status}</span>}</td></tr>)}</tbody></table>{!expenses.length&&<div className="empty">No expenses recorded.</div>}</div>
        {approvalTarget&&<div className="panel"><h4>Founder expense decision</h4><label>Decision reason<textarea required value={approvalReason} onChange={e=>setApprovalReason(e.target.value)} placeholder="Explain the approval or rejection decision"/></label><div className="form-actions"><button className="secondary" onClick={()=>setApprovalTarget("")}>Cancel</button><button className="secondary" disabled={saving||!approvalReason.trim()} onClick={()=>decideExpense("rejected")}>Reject</button><button className="primary" disabled={saving||!approvalReason.trim()} onClick={()=>decideExpense("approved")}>Approve</button></div></div>}
      </div>
    </>}
  </div>;
}
