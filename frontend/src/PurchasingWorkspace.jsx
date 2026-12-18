import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const rows = value => Array.isArray(value) ? value : value?.results || [];
const today = () => new Date().toISOString().slice(0, 10);
const money = value => value == null ? "—" : `₹${Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const qty = value => Number(value || 0).toLocaleString("en-IN", { maximumFractionDigits: 3 });

export default function PurchasingWorkspace({ user, options, onError }) {
  const can = code => user.is_founder || (user.permissions || []).includes(code);
  async function exportPurchases(format) {
    try { await api.download(`/reports/exports/purchases/?export_format=${format}`, `sadaco-purchases.${format}`); }
    catch (error) { onError(error.message); }
  }
  const [tab, setTab] = useState("requests");
  const [suppliers, setSuppliers] = useState([]);
  const [requests, setRequests] = useState([]);
  const [orders, setOrders] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [receipts, setReceipts] = useState([]);
  const [payments, setPayments] = useState([]);
  const [materials, setMaterials] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [supplierForm, setSupplierForm] = useState({ division: "", supplier_code: "", name: "", contact_person: "", phone: "", whatsapp: "", email: "", address: "", gst_number: "", notes: "" });
  const [requestForm, setRequestForm] = useState({ division: "", supplier: "", request_number: "", required_by: "", notes: "", lines: [{ material: "", quantity: "1", estimated_unit_rate: "", notes: "" }] });
  const [orderForm, setOrderForm] = useState({ purchase_order_number: "", order_date: today(), expected_date: "", notes: "", lines: [] });
  const [orderRequest, setOrderRequest] = useState(null);
  const [invoiceForm, setInvoiceForm] = useState({ purchase_order: "", invoice_number: "", invoice_date: today(), due_date: "", total_amount: "", variance_reason: "", reference: "", notes: "" });
  const [receiptForm, setReceiptForm] = useState({ purchase_order: "", supplier_invoice: "", grn_number: "", received_date: today(), notes: "", lines: [] });
  const [paymentForm, setPaymentForm] = useState({ supplier_invoice: "", payment_date: today(), amount: "", method: "bank", reference: "", notes: "" });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const paths = [
        "/purchasing/suppliers/", "/purchasing/requests/", "/purchasing/orders/",
        "/purchasing/invoices/", "/purchasing/goods-receipts/", "/purchasing/payments/",
        "/inventory/materials/"
      ];
      const result = await Promise.allSettled(paths.map(path => api.get(path)));
      const setters = [setSuppliers, setRequests, setOrders, setInvoices, setReceipts, setPayments, setMaterials];
      result.forEach((item, index) => setters[index](item.status === "fulfilled" ? rows(item.value) : []));
      const failed = result.find((item, index) => item.status === "rejected" && index === 0);
      if (failed) throw failed.reason;
    } catch (error) { onError(error.message); }
    finally { setLoading(false); }
  }, [onError]);

  useEffect(() => { load(); }, [load]);

  const activeMaterials = useMemo(() => materials.filter(x => x.is_active), [materials]);
  const availableSuppliers = suppliers.filter(x => x.is_active);
  const selectedOrder = orders.find(x => x.id === receiptForm.purchase_order);
  const selectedInvoice = invoices.find(x => x.id === paymentForm.supplier_invoice);

  function openForm() {
    setShowForm(true);
    if (tab === "suppliers") setSupplierForm(v => ({ ...v, division: options.divisions?.[0]?.id || "" }));
    if (tab === "requests") {
      const divisionId = options.divisions?.[0]?.id || "";
      setRequestForm(v => ({ ...v, division: divisionId,
        supplier: availableSuppliers.find(x => x.division === divisionId)?.id || "",
        lines: [{ material: activeMaterials.find(x => x.division === divisionId)?.id || "", quantity: "1", estimated_unit_rate: "", notes: "" }] }));
    }
    if (tab === "invoices") setInvoiceForm(v => ({ ...v, purchase_order: orders.find(x => x.status !== "cancelled")?.id || "" }));
    if (tab === "receipts") setReceiptForm(v => ({ ...v, purchase_order: orders.find(x => ["issued", "partially_received"].includes(x.status))?.id || "" }));
    if (tab === "payments") setPaymentForm(v => ({ ...v, supplier_invoice: invoices.find(x => Number(x.balance_due) > 0)?.id || "" }));
  }

  async function submitForm(event, path, payload, reset) {
    event.preventDefault(); setSaving(true); onError("");
    try { await api.post(path, payload); setShowForm(false); reset(); await load(); }
    catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  const blankSupplier = () => setSupplierForm({ division: "", supplier_code: "", name: "", contact_person: "", phone: "", whatsapp: "", email: "", address: "", gst_number: "", notes: "" });
  const blankRequest = () => setRequestForm({ division: "", supplier: "", request_number: "", required_by: "", notes: "", lines: [{ material: "", quantity: "1", estimated_unit_rate: "", notes: "" }] });

  function updateRequestLine(index, key, value) {
    setRequestForm(v => ({ ...v, lines: v.lines.map((line, i) => i === index ? { ...line, [key]: value } : line) }));
  }

  async function requestAction(item, action, payload = {}) {
    try { await api.post(`/purchasing/requests/${item.id}/${action}/`, payload); await load(); }
    catch (error) { onError(error.message); }
  }

  function beginConvert(item) {
    setOrderRequest(item);
    setOrderForm({ purchase_order_number: "", order_date: today(), expected_date: item.required_by || "", notes: "", lines: item.lines.map(line => ({ request_line_id: line.id, unit_rate: line.estimated_unit_rate || "" })) });
    setTab("orders"); setShowForm(true);
  }

  async function convertOrder(event) {
    event.preventDefault(); if (!orderRequest) return;
    setSaving(true); onError("");
    try {
      await api.post(`/purchasing/requests/${orderRequest.id}/convert-to-order/`, {
        ...orderForm, expected_date: orderForm.expected_date || null,
        lines: orderForm.lines.map(x => ({ ...x, unit_rate: x.unit_rate }))
      });
      setShowForm(false); setOrderRequest(null); await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function postReceipt(item) {
    try { await api.post(`/purchasing/goods-receipts/${item.id}/post/`, {}); await load(); }
    catch (error) { onError(error.message); }
  }

  function draftReorderRequest(material) {
    const divisionId = material.division;
    const supplierId = availableSuppliers.find(x => x.division === divisionId)?.id || "";
    const shortage = Math.max(0, Number(material.minimum_stock || 0) - Number(material.current_stock || 0));
    setRequestForm({ division: divisionId, supplier: supplierId, request_number: "", required_by: "", notes: "Created from the low-stock reorder list.", lines: [{ material: material.id, quantity: String(shortage), estimated_unit_rate: "", notes: "Exact shortage to configured minimum stock; no safety buffer added." }] });
    setTab("requests"); setShowForm(true);
  }
  const lowStockMaterials = activeMaterials.filter(x => x.minimum_stock != null && Number(x.current_stock || 0) <= Number(x.minimum_stock));

  const tabs = [
    ["reorder", "Low-stock reorder"], ["suppliers", "Suppliers"], ["requests", "Purchase requests"], ["orders", "Purchase orders"],
    ["invoices", "Supplier invoices"], ["receipts", "Goods receipts"], ["payments", "Payments"]
  ];
  const canCreate = tab === "suppliers" ? can("purchasing.supplier.manage")
    : tab === "requests" ? can("purchasing.request.create")
    : tab === "invoices" ? can("purchasing.invoice.create")
    : tab === "receipts" ? can("purchasing.receipt.create")
    : tab === "payments" ? can("purchasing.payment.record") : false;

  return <div className="operations-workspace">
    <div className="toolbar">
      <span className="muted">{loading ? "Loading purchasing records…" : "Division-scoped purchasing workflow"}</span>
      <span className="spacer" />
      {can("purchasing.order.view") && <><button className="secondary" onClick={() => exportPurchases("xlsx")}>Export XLSX</button><button className="secondary" onClick={() => exportPurchases("pdf")}>Export PDF</button></>}
      {canCreate && <button className="primary" onClick={() => showForm ? setShowForm(false) : openForm()}>{showForm ? "Close form" : tab === "suppliers" ? "＋ Add supplier" : tab === "requests" ? "＋ New request" : tab === "invoices" ? "＋ Record invoice" : tab === "receipts" ? "＋ Create GRN" : "＋ Record payment"}</button>}
      <button className="secondary" onClick={load} disabled={loading}>↻ Refresh</button>
    </div>
    <div className="workspace-tabs">{tabs.map(([id, label]) => <button key={id} className={tab === id ? "tab active" : "tab"} onClick={() => { setTab(id); setShowForm(false); setOrderRequest(null); }}>{label}</button>)}</div>

    {tab === "reorder" && <div className="panel table-panel">
      <div className="panel-head"><div><h3>Low-stock materials</h3><p className="muted">Suggested quantity is the exact shortage to minimum stock. No buffer or unconfigured rate is assumed.</p></div></div>
      <Table headers={["Material","Division","Current stock","Minimum stock","Suggested quantity","Action"]} data={lowStockMaterials} empty="No materials are at or below minimum stock."><>{lowStockMaterials.map(x => { const shortage = Math.max(0, Number(x.minimum_stock || 0) - Number(x.current_stock || 0)); return <tr key={x.id}><td><strong>{x.material_code}</strong><small className="muted block">{x.name}</small></td><td>{options.divisions?.find(d => d.id === x.division)?.name || "—"}</td><td>{qty(x.current_stock)} {x.unit}</td><td>{qty(x.minimum_stock)} {x.unit}</td><td>{qty(shortage)} {x.unit}</td><td>{can("purchasing.request.create") && shortage > 0 ? <button className="primary" onClick={() => draftReorderRequest(x)}>Create draft request</button> : "—"}</td></tr>; })}</></Table>
    </div>}

    {showForm && tab === "suppliers" && <form className="panel create-form" onSubmit={e => submitForm(e, "/purchasing/suppliers/", supplierForm, blankSupplier)}>
      <div className="panel-head"><div><h3>New supplier</h3><p className="muted">Supplier records are division-specific and retained for transaction history.</p></div></div>
      <div className="form-grid">
        <SelectField label="Division" required value={supplierForm.division} options={(options.divisions || []).map(x => [x.id, x.name])} onChange={v => setSupplierForm(x => ({ ...x, division: v }))}/>
        <Field label="Supplier code" required value={supplierForm.supplier_code} onChange={v => setSupplierForm(x => ({ ...x, supplier_code: v }))}/>
        <Field label="Supplier name" required value={supplierForm.name} onChange={v => setSupplierForm(x => ({ ...x, name: v }))}/>
        <Field label="Contact person" value={supplierForm.contact_person} onChange={v => setSupplierForm(x => ({ ...x, contact_person: v }))}/>
        <Field label="Phone" value={supplierForm.phone} onChange={v => setSupplierForm(x => ({ ...x, phone: v }))}/>
        <Field label="WhatsApp" value={supplierForm.whatsapp} onChange={v => setSupplierForm(x => ({ ...x, whatsapp: v }))}/>
        <Field label="Email" type="email" value={supplierForm.email} onChange={v => setSupplierForm(x => ({ ...x, email: v }))}/>
        <Field label="GST number" value={supplierForm.gst_number} onChange={v => setSupplierForm(x => ({ ...x, gst_number: v }))}/>
      </div>
      <label>Address<textarea value={supplierForm.address} onChange={e => setSupplierForm(x => ({ ...x, address: e.target.value }))}/></label>
      <label>Notes<textarea value={supplierForm.notes} onChange={e => setSupplierForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Save supplier"/>
    </form>}

    {showForm && tab === "requests" && <form className="panel create-form" onSubmit={e => submitForm(e, "/purchasing/requests/", {
      ...requestForm, required_by: requestForm.required_by || null,
      lines: requestForm.lines.map(x => ({ ...x, estimated_unit_rate: x.estimated_unit_rate === "" ? null : x.estimated_unit_rate }))
    }, blankRequest)}>
      <div className="panel-head"><div><h3>New purchase request</h3><p className="muted">Estimated rates are optional. A request without a complete estimate requires Founder approval.</p></div></div>
      <div className="form-grid">
        <SelectField label="Division" required value={requestForm.division} options={(options.divisions || []).map(x => [x.id, x.name])} onChange={v => setRequestForm(x => ({ ...x, division: v, supplier: "", lines: x.lines.map(line => ({ ...line, material: "" })) }))}/>
        <SelectField label="Supplier" required value={requestForm.supplier} options={availableSuppliers.filter(x => x.division === requestForm.division).map(x => [x.id, `${x.supplier_code} — ${x.name}`])} onChange={v => setRequestForm(x => ({ ...x, supplier: v }))}/>
        <Field label="Request number" required value={requestForm.request_number} onChange={v => setRequestForm(x => ({ ...x, request_number: v }))}/>
        <Field label="Required by" type="date" value={requestForm.required_by} onChange={v => setRequestForm(x => ({ ...x, required_by: v }))}/>
      </div>
      <h4>Requested materials</h4>
      {requestForm.lines.map((line, i) => <div className="form-grid" key={i}>
        <SelectField label="Material" required value={line.material} options={activeMaterials.filter(x => x.division === requestForm.division).map(x => [x.id, `${x.material_code} — ${x.name}`])} onChange={v => updateRequestLine(i, "material", v)}/>
        <Field label="Quantity" required type="number" value={line.quantity} onChange={v => updateRequestLine(i, "quantity", v)}/>
        <Field label="Estimated unit rate (optional)" type="number" value={line.estimated_unit_rate} onChange={v => updateRequestLine(i, "estimated_unit_rate", v)}/>
        <Field label="Line notes" value={line.notes} onChange={v => updateRequestLine(i, "notes", v)}/>
        {requestForm.lines.length > 1 && <button type="button" className="secondary" onClick={() => setRequestForm(x => ({ ...x, lines: x.lines.filter((_, j) => j !== i) }))}>Remove line</button>}
      </div>)}
      <button type="button" className="secondary" onClick={() => setRequestForm(x => ({ ...x, lines: [...x.lines, { material: "", quantity: "1", estimated_unit_rate: "", notes: "" }] }))}>＋ Add material line</button>
      <label>Notes<textarea value={requestForm.notes} onChange={e => setRequestForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Save draft request"/>
    </form>}

    {showForm && tab === "orders" && orderRequest && <form className="panel create-form" onSubmit={convertOrder}>
      <div className="panel-head"><div><h3>Convert approved request to purchase order</h3><p className="muted">Agreed rates are captured on the issued order and do not rewrite historical job costs.</p></div></div>
      <div className="form-grid">
        <Field label="Purchase order number" required value={orderForm.purchase_order_number} onChange={v => setOrderForm(x => ({ ...x, purchase_order_number: v }))}/>
        <Field label="Order date" type="date" required value={orderForm.order_date} onChange={v => setOrderForm(x => ({ ...x, order_date: v }))}/>
        <Field label="Expected date" type="date" value={orderForm.expected_date} onChange={v => setOrderForm(x => ({ ...x, expected_date: v }))}/>
      </div>
      {orderRequest.lines.map((line, i) => <div className="form-grid" key={line.id}>
        <label>Material<input readOnly value={`${line.material_code} — ${line.material_name} / ${qty(line.quantity)}`}/></label>
        <Field label="Agreed unit rate (INR)" type="number" required value={orderForm.lines[i]?.unit_rate || ""} onChange={v => setOrderForm(x => ({ ...x, lines: x.lines.map((row, j) => i === j ? { ...row, unit_rate: v } : row) }))}/>
      </div>)}
      <label>Notes<textarea value={orderForm.notes} onChange={e => setOrderForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Issue purchase order"/>
    </form>}

    {showForm && tab === "invoices" && <form className="panel create-form" onSubmit={e => submitForm(e, "/purchasing/invoices/", { ...invoiceForm, due_date: invoiceForm.due_date || null }, () => setInvoiceForm({ purchase_order: "", invoice_number: "", invoice_date: today(), due_date: "", total_amount: "", variance_reason: "", reference: "", notes: "" }))}>
      <div className="panel-head"><div><h3>Record supplier invoice</h3><p className="muted">Invoice total differences from the purchase order require a documented reason.</p></div></div>
      <div className="form-grid">
        <SelectField label="Purchase order" required value={invoiceForm.purchase_order} options={orders.filter(x => x.status !== "cancelled").map(x => [x.id, `${x.purchase_order_number} — ${x.supplier_name} — ${money(x.total_amount)}`])} onChange={v => setInvoiceForm(x => ({ ...x, purchase_order: v }))}/>
        <Field label="Invoice number" required value={invoiceForm.invoice_number} onChange={v => setInvoiceForm(x => ({ ...x, invoice_number: v }))}/>
        <Field label="Invoice date" type="date" required value={invoiceForm.invoice_date} onChange={v => setInvoiceForm(x => ({ ...x, invoice_date: v }))}/>
        <Field label="Due date" type="date" value={invoiceForm.due_date} onChange={v => setInvoiceForm(x => ({ ...x, due_date: v }))}/>
        <Field label="Invoice total (INR)" type="number" required value={invoiceForm.total_amount} onChange={v => setInvoiceForm(x => ({ ...x, total_amount: v }))}/>
        <Field label="Invoice reference" value={invoiceForm.reference} onChange={v => setInvoiceForm(x => ({ ...x, reference: v }))}/>
      </div>
      <label>Variance reason (required if invoice differs from PO)<textarea value={invoiceForm.variance_reason} onChange={e => setInvoiceForm(x => ({ ...x, variance_reason: e.target.value }))}/></label>
      <label>Notes<textarea value={invoiceForm.notes} onChange={e => setInvoiceForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Record invoice"/>
    </form>}

    {showForm && tab === "receipts" && <form className="panel create-form" onSubmit={e => submitForm(e, "/purchasing/goods-receipts/", {
      ...receiptForm, lines: receiptForm.lines.filter(x => x.purchase_order_line).map(x => ({ ...x, received_quantity: x.received_quantity, accepted_quantity: x.accepted_quantity, rejected_quantity: x.rejected_quantity || "0" }))
    }, () => setReceiptForm({ purchase_order: "", supplier_invoice: "", grn_number: "", received_date: today(), notes: "", lines: [] }))}>
      <div className="panel-head"><div><h3>Goods receipt note</h3><p className="muted">Only accepted quantity is posted into stock; rejected quantity remains documented against the PO.</p></div></div>
      <div className="form-grid">
        <SelectField label="Purchase order" required value={receiptForm.purchase_order} options={orders.filter(x => ["issued", "partially_received"].includes(x.status)).map(x => [x.id, `${x.purchase_order_number} — ${x.supplier_name}`])} onChange={v => {
          const order = orders.find(x => x.id === v);
          setReceiptForm(x => ({ ...x, purchase_order: v, supplier_invoice: "", lines: (order?.lines || []).map(line => ({ purchase_order_line: line.id, received_quantity: "", accepted_quantity: "", rejected_quantity: "0", discrepancy_reason: "" })) }));
        }}/>
        <SelectField label="Supplier invoice" required value={receiptForm.supplier_invoice} options={invoices.filter(x => x.purchase_order === receiptForm.purchase_order).map(x => [x.id, x.invoice_number])} onChange={v => setReceiptForm(x => ({ ...x, supplier_invoice: v }))}/>
        <Field label="GRN number" required value={receiptForm.grn_number} onChange={v => setReceiptForm(x => ({ ...x, grn_number: v }))}/>
        <Field label="Received date" type="date" required value={receiptForm.received_date} onChange={v => setReceiptForm(x => ({ ...x, received_date: v }))}/>
      </div>
      {receiptForm.lines.map((line, i) => {
        const poLine = selectedOrder?.lines.find(x => x.id === line.purchase_order_line);
        return <div className="form-grid" key={line.purchase_order_line}>
          <label>Material<input readOnly value={poLine ? `${poLine.material_code} — ordered ${qty(poLine.quantity)}` : ""}/></label>
          <Field label="Received quantity" type="number" required value={line.received_quantity} onChange={v => setReceiptForm(x => ({ ...x, lines: x.lines.map((row,j) => i===j ? { ...row, received_quantity:v } : row) }))}/>
          <Field label="Accepted quantity" type="number" required value={line.accepted_quantity} onChange={v => setReceiptForm(x => ({ ...x, lines: x.lines.map((row,j) => i===j ? { ...row, accepted_quantity:v } : row) }))}/>
          <Field label="Rejected quantity" type="number" value={line.rejected_quantity} onChange={v => setReceiptForm(x => ({ ...x, lines: x.lines.map((row,j) => i===j ? { ...row, rejected_quantity:v } : row) }))}/>
          <Field label="Discrepancy reason" value={line.discrepancy_reason} onChange={v => setReceiptForm(x => ({ ...x, lines: x.lines.map((row,j) => i===j ? { ...row, discrepancy_reason:v } : row) }))}/>
        </div>;
      })}
      <label>Notes<textarea value={receiptForm.notes} onChange={e => setReceiptForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Save draft GRN"/>
    </form>}

    {showForm && tab === "payments" && <form className="panel create-form" onSubmit={e => submitForm(e, "/purchasing/payments/", { ...paymentForm, payment_date: paymentForm.payment_date || null }, () => setPaymentForm({ supplier_invoice: "", payment_date: today(), amount: "", method: "bank", reference: "", notes: "" }))}>
      <div className="panel-head"><div><h3>Record supplier payment</h3><p className="muted">Payments are append-only and cannot exceed the outstanding invoice balance.</p></div></div>
      <div className="form-grid">
        <SelectField label="Supplier invoice" required value={paymentForm.supplier_invoice} options={invoices.filter(x => Number(x.balance_due) > 0).map(x => [x.id, `${x.invoice_number} — due ${money(x.balance_due)}`])} onChange={v => setPaymentForm(x => ({ ...x, supplier_invoice: v }))}/>
        <Field label="Payment date" type="date" required value={paymentForm.payment_date} onChange={v => setPaymentForm(x => ({ ...x, payment_date: v }))}/>
        <Field label="Amount (INR)" type="number" required value={paymentForm.amount} onChange={v => setPaymentForm(x => ({ ...x, amount: v }))}/>
        <SelectField label="Method" value={paymentForm.method} options={[["cash","Cash"],["bank","Bank"],["upi","UPI"],["other","Other"]]} onChange={v => setPaymentForm(x => ({ ...x, method: v }))}/>
        <Field label="Transaction reference" value={paymentForm.reference} onChange={v => setPaymentForm(x => ({ ...x, reference: v }))}/>
      </div>
      {selectedInvoice && <p className="muted">Outstanding balance: {money(selectedInvoice.balance_due)}</p>}
      <label>Notes<textarea value={paymentForm.notes} onChange={e => setPaymentForm(x => ({ ...x, notes: e.target.value }))}/></label>
      <Actions busy={saving} cancel={() => setShowForm(false)} submit="Record payment"/>
    </form>}

    <div className="panel table-panel">
      <div className="panel-head"><div><h3>{tabs.find(x => x[0] === tab)?.[1]}</h3><p className="muted">Live records from the purchasing API</p></div></div>
      {tab === "suppliers" && <Table headers={["Supplier","Division","Contact","GST","Status"]} data={suppliers} empty="No suppliers registered."><>{suppliers.map(x => <tr key={x.id}><td><strong>{x.supplier_code}</strong><small className="muted block">{x.name}</small></td><td>{options.divisions?.find(d => d.id === x.division)?.name || "—"}</td><td>{x.contact_person || "—"}<small className="muted block">{x.phone}</small></td><td>{x.gst_number || "—"}</td><td>{x.is_active ? "Active" : "Inactive"}</td></tr>)}</></Table>}
      {tab === "requests" && <Table headers={["Request","Supplier","Required by","Estimate","Status","Actions"]} data={requests} empty="No purchase requests."><>{requests.map(x => <tr key={x.id}><td><strong>{x.request_number}</strong><small className="muted block">{x.lines.length} material line(s)</small></td><td>{x.supplier_name}</td><td>{x.required_by || "—"}</td><td>{money(x.estimated_total)}</td><td>{x.status.replaceAll("_"," ")}</td><td className="action-cell">
        {x.status === "draft" && can("purchasing.request.submit") && <button className="secondary" onClick={() => requestAction(x,"submit")}>Submit</button>}
        {x.status === "pending_approval" && can("purchasing.request.approve") && <><button className="secondary" onClick={() => requestAction(x,"approve")}>Approve</button><button className="secondary" onClick={() => { const reason = window.prompt("Rejection reason"); if (reason?.trim()) requestAction(x,"reject",{reason}); }}>Reject</button></>}
        {x.status === "approved" && can("purchasing.order.create") && <button className="primary" onClick={() => beginConvert(x)}>Create PO</button>}
      </td></tr>)}</></Table>}
      {tab === "orders" && <Table headers={["PO","Supplier","Order date","Expected","Total","Status"]} data={orders} empty="No purchase orders."><>{orders.map(x => <tr key={x.id}><td><strong>{x.purchase_order_number}</strong><small className="muted block">{x.lines.length} line(s)</small></td><td>{x.supplier_name}</td><td>{x.order_date}</td><td>{x.expected_date || "—"}</td><td>{money(x.total_amount)}</td><td>{x.status.replaceAll("_"," ")}</td></tr>)}</></Table>}
      {tab === "invoices" && <Table headers={["Invoice","Supplier","PO","Date","Total","Paid","Balance","Status"]} data={invoices} empty="No supplier invoices."><>{invoices.map(x => <tr key={x.id}><td><strong>{x.invoice_number}</strong></td><td>{x.supplier_name}</td><td>{x.purchase_order_number}</td><td>{x.invoice_date}</td><td>{money(x.total_amount)}</td><td>{money(x.amount_paid)}</td><td>{money(x.balance_due)}</td><td>{x.payment_status.replaceAll("_"," ")}</td></tr>)}</></Table>}
      {tab === "receipts" && <Table headers={["GRN","PO","Invoice","Received date","Lines","Status","Action"]} data={receipts} empty="No goods receipts."><>{receipts.map(x => <tr key={x.id}><td><strong>{x.grn_number}</strong></td><td>{x.purchase_order_number}</td><td>{x.supplier_invoice_number}</td><td>{x.received_date}</td><td>{x.lines.length}</td><td>{x.status}</td><td>{x.status === "draft" && can("purchasing.receipt.post") && <button className="primary" onClick={() => postReceipt(x)}>Post to stock</button>}</td></tr>)}</></Table>}
      {tab === "payments" && <Table headers={["Date","Invoice","Amount","Method","Reference","Recorded by"]} data={payments} empty="No supplier payments."><>{payments.map(x => <tr key={x.id}><td>{x.payment_date}</td><td>{x.invoice_number}</td><td>{money(x.amount)}</td><td>{x.method.toUpperCase()}</td><td>{x.reference || "—"}</td><td>{x.recorded_by_name}</td></tr>)}</></Table>}
    </div>
  </div>;
}

function Field({ label, value, onChange, type = "text", required = false }) {
  return <label>{label}<input type={type} value={value} onChange={e => onChange(e.target.value)} required={required}/></label>;
}
function SelectField({ label, value, options, onChange, required = false }) {
  return <label>{label}<select value={value} required={required} onChange={e => onChange(e.target.value)}><option value="">Select {label.toLowerCase()}</option>{options.map(([id,name]) => <option key={id} value={id}>{name}</option>)}</select></label>;
}
function Actions({ busy, cancel, submit }) {
  return <div className="form-actions"><button type="button" className="secondary" onClick={cancel}>Cancel</button><button className="primary" disabled={busy}>{busy ? "Saving…" : submit}</button></div>;
}
function Table({ headers, children, empty, data }) {
  return <div className="table-scroll"><table><thead><tr>{headers.map(x => <th key={x}>{x}</th>)}</tr></thead><tbody>{children}</tbody></table>{!data.length && <div className="empty">{empty}</div>}</div>;
}
