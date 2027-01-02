import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const rows=value=>Array.isArray(value)?value:value?.results||[];
const money=value=>new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:2}).format(Number(value||0));
const today=()=>new Date().toISOString().slice(0,10);

export default function FinanceWorkspace({options,can,onError}){
  async function exportProfitability(format) {
    try {
      const params = new URLSearchParams({export_format:format});
      if (filters.division) params.set("division", filters.division);
      if (filters.date_from) params.set("date_from", filters.date_from);
      if (filters.date_to) params.set("date_to", filters.date_to);
      await api.download(`/reports/exports/profitability/?${params.toString()}`, `sadaco-profitability.${format}`);
    } catch (error) { onError(error.message); }
  }
  const [cashbook,setCashbook]=useState(null);
  const [report,setReport]=useState(null);
  const [expenses,setExpenses]=useState([]);
  const [suppliers,setSuppliers]=useState([]);
  const [statementOptions,setStatementOptions]=useState({customers:[],suppliers:[]});
  const [customerStatement,setCustomerStatement]=useState(null);
  const [supplierStatement,setSupplierStatement]=useState(null);
  const [statementLoading,setStatementLoading]=useState(false);
  const [statementSelection,setStatementSelection]=useState({customer:"",supplier:""});
  const [orders,setOrders]=useState([]);
  const [accounts,setAccounts]=useState([]);
  const [accountEditId,setAccountEditId]=useState("");
  const [accountForm,setAccountForm]=useState({division:"",account_type:"cash",account_name:"",opening_balance:"",opening_date:today(),notes:""});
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
      const [book,reportData,expenseData,supplierData,orderData,accountData,statementOptionData]=await Promise.all([
        api.get("/finance/cashbook/"+(query?"?"+query:"")),
        api.get("/finance/reports/"+(query?"?"+query:"")),
        api.get("/finance/expenses/"+(query?"?"+query:"")),
        api.get("/purchasing/suppliers/").catch(()=>[]),api.get("/sales-orders/").catch(()=>[]),
        api.get("/finance/accounts/"+(filters.division?"?division="+encodeURIComponent(filters.division):"")).catch(()=>[]),api.get("/finance/account-statement-options/"+(filters.division?"?division="+encodeURIComponent(filters.division):"")).catch(()=>({customers:[],suppliers:[]}))
      ]);
      setCashbook(book);setReport(reportData);setExpenses(rows(expenseData));setSuppliers(rows(supplierData));setOrders(rows(orderData));setAccounts(rows(accountData));setStatementOptions(statementOptionData||{customers:[],suppliers:[]});
    }catch(error){onError(error.message);}
    finally{setLoading(false);}
  },[query,onError]);
  useEffect(()=>{load();},[load]);


  async function loadStatement(kind){
    const selected=statementSelection[kind];
    if(!selected)return;
    setStatementLoading(true);onError("");
    try{
      const params=new URLSearchParams({[kind]:selected});
      if(filters.division)params.set("division",filters.division);
      if(filters.date_from)params.set("date_from",filters.date_from);
      if(filters.date_to)params.set("date_to",filters.date_to);
      const result=await api.get("/finance/"+(kind==="customer"?"customer-statements":"supplier-statements")+"/?"+params.toString());
      if(kind==="customer")setCustomerStatement(result);else setSupplierStatement(result);
    }catch(error){onError(error.message);}
    finally{setStatementLoading(false);}
  }

  async function saveAccount(event){
    event.preventDefault();setSaving(true);onError("");
    try{
      const payload={...accountForm,opening_balance:accountForm.opening_balance};
      if(accountEditId)await api.patch("/finance/accounts/",{...payload,id:accountEditId});
      else await api.post("/finance/accounts/",payload);
      setAccountEditId("");setAccountForm({division:"",account_type:"cash",account_name:"",opening_balance:"",opening_date:today(),notes:""});await load();
    }catch(error){onError(error.message);}finally{setSaving(false);}
  }
  function editAccount(account){
    setAccountEditId(account.id);
    setAccountForm({division:account.division,account_type:account.account_type,account_name:account.account_name,opening_balance:account.opening_balance,opening_date:account.opening_date,notes:account.notes||""});
  }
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
      {can("finance.cashbook.view") && <><button className="secondary" onClick={() => exportProfitability("xlsx")}>Export report XLSX</button><button className="secondary" onClick={() => exportProfitability("pdf")}>Export report PDF</button></>}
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
    {can("finance.expense.approve")&&<div className="panel create-form">
      <div className="panel-head"><div><h3>Cash / Bank / UPI opening balances</h3><p className="muted">Configure the verified opening balance and date for each division. Current balances are calculated from recorded receipts, expenses and supplier payments.</p></div></div>
      <form className="form-grid" onSubmit={saveAccount}>
        <label>Division<select required value={accountForm.division} onChange={e=>setAccountForm(v=>({...v,division:e.target.value}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
        <label>Account type<select required disabled={!!accountEditId} value={accountForm.account_type} onChange={e=>setAccountForm(v=>({...v,account_type:e.target.value}))}><option value="cash">Cash</option><option value="bank">Bank</option><option value="upi">UPI</option></select></label>
        <label>Account name<input required value={accountForm.account_name} onChange={e=>setAccountForm(v=>({...v,account_name:e.target.value}))}/></label>
        <label>Opening balance (INR)<input required type="number" step="0.01" value={accountForm.opening_balance} onChange={e=>setAccountForm(v=>({...v,opening_balance:e.target.value}))}/></label>
        <label>Opening date<input required type="date" value={accountForm.opening_date} onChange={e=>setAccountForm(v=>({...v,opening_date:e.target.value}))}/></label>
        <label>Notes<input value={accountForm.notes} onChange={e=>setAccountForm(v=>({...v,notes:e.target.value}))}/></label>
        <button className="primary" disabled={saving}>{saving?"Saving…":accountEditId?"Update opening balance":"Add account opening"}</button>
        {accountEditId&&<button type="button" className="secondary" onClick={()=>{setAccountEditId("");setAccountForm({division:"",account_type:"cash",account_name:"",opening_balance:"",opening_date:today(),notes:""});}}>Cancel edit</button>}
      </form>
    </div>}
    {cashbook&&report&&<>
      <div className="grid-cards">
        <div className="panel metric-card"><span>Sales total</span><strong>{money(report.sales_total)}</strong><small>Order value in selected period</small></div>
        <div className="panel metric-card"><span>Customer receivables</span><strong>{money(report.customer_receivables)}</strong><small>Outstanding customer balances</small></div>
        <div className="panel metric-card"><span>Supplier payables</span><strong>{money(report.supplier_payables)}</strong><small>Outstanding supplier invoices</small></div>{report.gross_profit!==null&&<div className="panel metric-card"><span>Gross profit</span><strong>{money(report.gross_profit)}</strong><small>Sales less complete job costs</small></div>}
      </div>
      <div className="panel"><div className="panel-head"><div><h3>Profit reporting status</h3><p className="muted">{report.profit_note}</p></div></div><span className={report.gross_profit!==null?"status status-success":"status status-pending"}>{report.gross_profit!==null?"Gross profit calculated · Net profit pending":"Gross profit pending complete job costs"}</span>{report.job_cost_coverage&&<p className="muted">{report.job_cost_coverage.orders_with_job_cards} of {report.job_cost_coverage.orders} orders linked to job cards · {report.job_cost_coverage.jobs_with_complete_costs} of {report.job_cost_coverage.job_cards} jobs fully costed</p>}
        {report.net_profit_blockers?.length>0&&<div className="panel"><h4>Net profit configuration blockers</h4><p className="muted">Net profit is intentionally withheld until these accounting policies are approved and configured. No missing value is assumed to be zero.</p><ul>{report.net_profit_blockers.map(item=><li key={item.code}><strong>{item.code.replaceAll("_"," ")}</strong> — {item.detail} <span className="status status-pending">{item.status}</span></li>)}</ul></div>}</div>
      <div className="grid-cards">
        <div className="panel metric-card"><span>Customer receipts</span><strong>{money(cashbook.receipts_total)}</strong><small>{cashbook.receipt_count} records</small></div>
        <div className="panel metric-card"><span>Operating expenses</span><strong>{money(cashbook.expenses_total)}</strong><small>{cashbook.expense_count} records</small></div>
        <div className="panel metric-card"><span>Supplier payments</span><strong>{money(cashbook.supplier_payments_total)}</strong><small>{cashbook.supplier_payment_count} records</small></div>
        <div className="panel metric-card"><span>Net cash movement</span><strong>{money(cashbook.net_cash_movement)}</strong><small>Receipts less supplier payments and expenses</small></div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Cash / Bank / UPI balances</h3><p className="muted">Balances are opening balance plus recorded movements through the selected end date.</p></div></div>
        {cashbook.account_balances?.length?<div className="table-scroll"><table><thead><tr><th>Division</th><th>Account</th><th>Opening balance</th><th>Receipts</th><th>Expenses</th><th>Supplier payments</th><th>Current balance</th>{can("finance.expense.approve")&&<th></th>}</tr></thead><tbody>{cashbook.account_balances.map(a=><tr key={a.id}><td>{a.division_name}</td><td>{a.account_name} · {a.account_type.toUpperCase()}</td><td>{money(a.opening_balance)}</td><td>{money(a.receipts_since_opening)}</td><td>{money(a.expenses_since_opening)}</td><td>{money(a.supplier_payments_since_opening)}</td><td><strong>{money(a.balance)}</strong></td>{can("finance.expense.approve")&&<td><button className="secondary" onClick={()=>editAccount(accounts.find(x=>x.id===a.id)||a)}>Edit</button></td>}</tr>)}</tbody></table></div>:<p className="muted">Opening balances are not configured. Founder must enter verified Cash, Bank and UPI opening balances; balances are not assumed to be zero.</p>}
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Daily income & expense</h3><p className="muted">Daily sales, receipts and outflows for the selected date range.</p></div></div>
       <div className="table-scroll"><table><thead><tr><th>Date</th><th>Sales</th><th>Receipts</th><th>Expenses</th><th>Supplier payments</th><th>Net cash movement</th></tr></thead><tbody>{(report.daily_summary||[]).map(r=><tr key={r.period}><td>{r.period}</td><td>{money(r.sales)}</td><td>{money(r.receipts)}</td><td>{money(r.expenses)}</td><td>{money(r.supplier_payments)}</td><td>{money(r.net_cash_movement)}</td></tr>)}</tbody></table></div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Monthly income & expense</h3><p className="muted">Monthly sales, receipts and outflows for the selected date range.</p></div></div>
       <div className="table-scroll"><table><thead><tr><th>Month</th><th>Sales</th><th>Receipts</th><th>Expenses</th><th>Supplier payments</th><th>Net cash movement</th></tr></thead><tbody>{(report.monthly_summary||[]).map(r=><tr key={r.period}><td>{r.period}</td><td>{money(r.sales)}</td><td>{money(r.receipts)}</td><td>{money(r.expenses)}</td><td>{money(r.supplier_payments)}</td><td>{money(r.net_cash_movement)}</td></tr>)}</tbody></table></div>
      </div>
      <div className="panel table-panel">
        <div className="panel-head"><div><h3>Cashbook</h3><p className="muted">Customer receipts, supplier payments and operating expenses. This is not a complete double-entry general ledger.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Type</th><th>Description</th><th>Reference</th><th>Method</th><th>Recorded by</th><th>Amount</th></tr></thead><tbody>
          {cashbook.entries.map(item=><tr key={item.entry_type+"-"+item.id}><td>{new Date(item.date).toLocaleDateString()}</td><td>{item.division_name}</td><td>{item.entry_type}</td><td>{item.description}</td><td>{item.reference||"—"}</td><td>{item.payment_method.replaceAll("_"," ")}</td><td>{item.recorded_by}</td><td>{item.entry_type==="receipt"?"+ ":"− "}{money(item.amount)}</td></tr>)}
        </tbody></table>{!cashbook.entries.length&&<div className="empty">No cashbook entries for the selected filters.</div>}</div>
      </div>
      <div className="panel table-panel">
        <div className="panel-head"><div><h3>Department profitability</h3><p className="muted">Revenue uses the latest Founder-approved allocation per order. Gross profit appears only when all orders are allocated and the department's job costs are complete. Net profit remains pending.</p></div></div>
        {report.unallocated_orders>0 && <p className="status status-pending">{report.unallocated_orders} sales order(s) still need Founder revenue allocation.</p>}
        <div className="table-scroll"><table><thead><tr><th>Division</th><th>Department</th><th>Allocated revenue</th><th>Job cost</th><th>Gross profit</th><th>Status</th></tr></thead><tbody>
          {(report.department_profitability||[]).map(item=><tr key={item.department_id}><td>{item.division_name}</td><td>{item.department_name}</td><td>{money(item.allocated_revenue)}</td><td>{item.job_cost_total===null?"Pending":money(item.job_cost_total)}</td><td>{item.gross_profit===null?"Pending":money(item.gross_profit)}</td><td><span className={item.gross_profit===null?"status status-pending":"status status-success"}>{item.allocation_status!=="complete"?"Pending allocation":item.job_cost_status!=="complete"?"Pending job costing":"Gross profit ready"}</span></td></tr>)}
        </tbody></table>{!(report.department_profitability||[]).length&&<div className="empty">Department profitability will appear when departments have active production jobs or approved revenue allocations.</div>}</div>
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Division finance summary</h3><p className="muted">Sales, receivables and recorded cash outflows by division.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Division</th><th>Sales</th><th>Receivables</th><th>Expenses</th><th>Supplier payments</th></tr></thead><tbody>{report.division_summary.map(item=><tr key={item.division_id}><td>{item.division_name}</td><td>{money(item.sales_total)}</td><td>{money(item.customer_receivables)}</td><td>{money(item.expenses)}</td><td>{money(item.supplier_payments)}</td></tr>)}</tbody></table></div>
      </div>

      <div className="panel table-panel">
        <div className="panel-head"><div><h3>Customer account statement</h3><p className="muted">Sales orders are debits; recorded customer receipts are credits.</p></div></div>
        <div className="form-grid">
          <label>Customer<select value={statementSelection.customer} onChange={e=>{setStatementSelection(v=>({...v,customer:e.target.value}));setCustomerStatement(null);}}><option value="">Select customer</option>{statementOptions.customers.map(c=><option key={c.id} value={c.id}>{c.customer_code} — {c.display_name}</option>)}</select></label>
          <button className="primary" disabled={!statementSelection.customer||statementLoading} onClick={()=>loadStatement("customer")}>{statementLoading?"Loading…":"View customer statement"}</button>
        </div>
        {customerStatement&&<><p className="muted">{customerStatement.account.name} · Opening balance: Not configured · Brought forward is calculated from recorded earlier transactions.</p>
          <div className="grid-cards"><div className="metric-card"><span>Brought forward</span><strong>{money(customerStatement.brought_forward_balance)}</strong></div><div className="metric-card"><span>Period debits</span><strong>{money(customerStatement.period_debits)}</strong></div><div className="metric-card"><span>Period credits</span><strong>{money(customerStatement.period_credits)}</strong></div><div className="metric-card"><span>Closing balance</span><strong>{money(customerStatement.closing_balance)}</strong></div></div>
          <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Type</th><th>Reference</th><th>Description</th><th>Debit</th><th>Credit</th><th>Balance</th></tr></thead><tbody>{customerStatement.transactions.map((t,i)=><tr key={t.transaction_type+"-"+t.reference+"-"+i}><td>{t.date}</td><td>{t.division_name}</td><td>{t.transaction_type}</td><td>{t.reference}</td><td>{t.description}</td><td>{money(t.debit)}</td><td>{money(t.credit)}</td><td>{money(t.balance)}</td></tr>)}</tbody></table>{!customerStatement.transactions.length&&<div className="empty">No customer transactions in this date range.</div>}</div>
        </>}
      </div>
      <div className="panel table-panel">
        <div className="panel-head"><div><h3>Supplier account statement</h3><p className="muted">Supplier invoices are debits; recorded supplier payments are credits.</p></div></div>
        <div className="form-grid">
          <label>Supplier<select value={statementSelection.supplier} onChange={e=>{setStatementSelection(v=>({...v,supplier:e.target.value}));setSupplierStatement(null);}}><option value="">Select supplier</option>{statementOptions.suppliers.map(s=><option key={s.id} value={s.id}>{s.supplier_code} — {s.name}</option>)}</select></label>
          <button className="primary" disabled={!statementSelection.supplier||statementLoading} onClick={()=>loadStatement("supplier")}>{statementLoading?"Loading…":"View supplier statement"}</button>
        </div>
        {supplierStatement&&<><p className="muted">{supplierStatement.account.name} · Opening balance: Not configured · Brought forward is calculated from recorded earlier transactions.</p>
          <div className="grid-cards"><div className="metric-card"><span>Brought forward</span><strong>{money(supplierStatement.brought_forward_balance)}</strong></div><div className="metric-card"><span>Period debits</span><strong>{money(supplierStatement.period_debits)}</strong></div><div className="metric-card"><span>Period credits</span><strong>{money(supplierStatement.period_credits)}</strong></div><div className="metric-card"><span>Closing balance</span><strong>{money(supplierStatement.closing_balance)}</strong></div></div>
          <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Type</th><th>Reference</th><th>Description</th><th>Debit</th><th>Credit</th><th>Balance</th></tr></thead><tbody>{supplierStatement.transactions.map((t,i)=><tr key={t.transaction_type+"-"+t.reference+"-"+i}><td>{t.date}</td><td>{t.division_name}</td><td>{t.transaction_type}</td><td>{t.reference}</td><td>{t.description}</td><td>{money(t.debit)}</td><td>{money(t.credit)}</td><td>{money(t.balance)}</td></tr>)}</tbody></table>{!supplierStatement.transactions.length&&<div className="empty">No supplier transactions in this date range.</div>}</div>
        </>}
      </div>
      <div className="panel table-panel"><div className="panel-head"><div><h3>Expense register</h3><p className="muted">Immutable division-scoped expense history.</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Date</th><th>Division</th><th>Category</th><th>Description</th><th>Supplier</th><th>Payment method</th><th>Amount</th><th>Approval</th></tr></thead><tbody>{expenses.map(item=><tr key={item.id}><td>{item.expense_date}</td><td>{item.division_name}</td><td>{item.category}</td><td>{item.description}</td><td>{item.supplier_name||"—"}</td><td>{item.payment_method}</td><td>{money(item.amount)}</td><td>{item.approval_status==="pending"?(can("finance.expense.approve")?<button className="secondary" onClick={()=>{setApprovalTarget(item.id);setApprovalReason("");}}>Review</button>:<span className="status status-pending">Pending Founder</span>):<span className="status">{item.approval_status}</span>}</td></tr>)}</tbody></table>{!expenses.length&&<div className="empty">No expenses recorded.</div>}</div>
        {approvalTarget&&<div className="panel"><h4>Founder expense decision</h4><label>Decision reason<textarea required value={approvalReason} onChange={e=>setApprovalReason(e.target.value)} placeholder="Explain the approval or rejection decision"/></label><div className="form-actions"><button className="secondary" onClick={()=>setApprovalTarget("")}>Cancel</button><button className="secondary" disabled={saving||!approvalReason.trim()} onClick={()=>decideExpense("rejected")}>Reject</button><button className="primary" disabled={saving||!approvalReason.trim()} onClick={()=>decideExpense("approved")}>Approve</button></div></div>}
      </div>
    </>}
  </div>;
}
