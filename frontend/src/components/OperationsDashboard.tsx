"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardList,
  Database,
  IndianRupee,
  Package,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Users,
  XCircle,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { dashboardApi, formatPaise } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  ActionLogDoc,
  ApprovalDoc,
  CustomerDoc,
  CustomerLedgerResponse,
  DashboardOverview,
  InventoryItemDoc,
  MetricDoc,
  ReorderAlertDoc,
  TransactionDoc,
} from "@/types/dashboard";

type DashboardTab =
  | "customers"
  | "inventory"
  | "transactions"
  | "approvals"
  | "timeline"
  | "metrics";

interface OperationsDashboardProps {
  refreshTrigger?: number;
  userRole?: "OWNER" | "OPERATOR";
}

function formatShortDate(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function OperationsDashboard({
  refreshTrigger = 0,
  userRole = "OPERATOR",
}: OperationsDashboardProps) {
  const [activeTab, setActiveTab] = useState<DashboardTab>("customers");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [seeding, setSeeding] = useState<boolean>(false);

  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [customers, setCustomers] = useState<CustomerDoc[]>([]);
  const [customerQuery, setCustomerQuery] = useState<string>("");
  const [selectedLedger, setSelectedLedger] =
    useState<CustomerLedgerResponse | null>(null);

  const [inventory, setInventory] = useState<InventoryItemDoc[]>([]);
  const [inventoryQuery, setInventoryQuery] = useState<string>("");
  const [alerts, setAlerts] = useState<ReorderAlertDoc[]>([]);
  const [transactions, setTransactions] = useState<TransactionDoc[]>([]);
  const [approvals, setApprovals] = useState<ApprovalDoc[]>([]);
  const [actionLogs, setActionLogs] = useState<ActionLogDoc[]>([]);
  const [metrics, setMetrics] = useState<MetricDoc[]>([]);
  const [p50Ms, setP50Ms] = useState<number | null>(null);
  const [p95Ms, setP95Ms] = useState<number | null>(null);
  const [busyActionId, setBusyActionId] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setError(null);
    try {
      const [ov, custRes, invRes, alertRes, txRes, apprRes, logRes, metRes] =
        await Promise.all([
          dashboardApi.getOverview(),
          dashboardApi.listCustomers(customerQuery),
          dashboardApi.listInventory(inventoryQuery),
          dashboardApi.listAlerts(),
          dashboardApi.listTransactions(),
          dashboardApi.listApprovals(),
          dashboardApi.listActionLogs(),
          dashboardApi.listMetrics(),
        ]);
      setOverview(ov);
      setCustomers(custRes.items);
      setInventory(invRes.items);
      setAlerts(alertRes.items);
      setTransactions(txRes.items);
      setApprovals(apprRes.items);
      setActionLogs(logRes.items);
      setMetrics(metRes.items);
      setP50Ms(metRes.p50_latency_ms);
      setP95Ms(metRes.p95_latency_ms);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load dashboard data."
      );
    } finally {
      setLoading(false);
    }
  }, [customerQuery, inventoryQuery]);

  useEffect(() => {
    void loadAll();
  }, [loadAll, refreshTrigger]);

  const handleSeed = async () => {
    setSeeding(true);
    setError(null);
    try {
      await dashboardApi.seedDemoStore();
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to seed store.");
    } finally {
      setSeeding(false);
    }
  };

  const handleSelectCustomer = async (customerId: string) => {
    try {
      const ledger = await dashboardApi.getCustomerLedger(customerId);
      setSelectedLedger(ledger);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load customer ledger."
      );
    }
  };

  const handleAcknowledgeAlert = async (alertId: string) => {
    try {
      await dashboardApi.acknowledgeAlert(alertId);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to acknowledge alert."
      );
    }
  };

  const handleApprove = async (approvalId: string) => {
    setBusyActionId(approvalId);
    setError(null);
    try {
      await dashboardApi.approveRequest(approvalId);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to approve request."
      );
    } finally {
      setBusyActionId(null);
    }
  };

  const handleReject = async (approvalId: string) => {
    setBusyActionId(approvalId);
    setError(null);
    try {
      await dashboardApi.rejectRequest(approvalId);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to reject request."
      );
    } finally {
      setBusyActionId(null);
    }
  };

  const handleUndoTx = async (txId: string) => {
    setBusyActionId(txId);
    setError(null);
    try {
      await dashboardApi.undoTransaction(txId);
      await loadAll();
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to undo transaction."
      );
    } finally {
      setBusyActionId(null);
    }
  };

  const pendingApprovalCount = approvals.filter(
    (a) => a.status === "PENDING"
  ).length;

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">
            {overview?.store_name || "Store Operations Dashboard"}
          </h2>
          <p className="text-xs text-muted-foreground">
            Live data from Cloud Firestore ({overview?.store_id || "store_sharma_kirana"})
          </p>
        </div>

        <div className="flex items-center gap-2">
          {overview && !overview.seeded && userRole === "OWNER" && (
            <Button
              size="sm"
              onClick={() => void handleSeed()}
              disabled={seeding}
            >
              <Database className="h-3.5 w-3.5" />
              {seeding ? "Seeding..." : "Load Demo Store Data"}
            </Button>
          )}
          <Button
            size="sm"
            variant="outline"
            onClick={() => void loadAll()}
            disabled={loading}
          >
            <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
            Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-900"
        >
          {error}
        </div>
      )}

      {/* Business Overview KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <CardContent className="p-4">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Outstanding Udhaar</span>
              <IndianRupee className="h-4 w-4 text-emerald-700" />
            </div>
            <p className="mt-2 text-2xl font-semibold">
              {overview
                ? formatPaise(overview.total_outstanding_credit_paise)
                : "—"}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              Across {overview ? overview.total_customers : "—"} customers
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Today&apos;s Activity</span>
              <ClipboardList className="h-4 w-4 text-slate-600" />
            </div>
            <p className="mt-2 text-2xl font-semibold">
              {overview ? overview.today_tx_count : "—"} txns
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              {overview
                ? `${formatPaise(overview.today_credit_volume_paise)} credit`
                : "—"}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Low-Stock Alerts</span>
              <AlertTriangle className="h-4 w-4 text-amber-600" />
            </div>
            <p className="mt-2 text-2xl font-semibold">
              {overview ? overview.open_low_stock_alerts : "—"}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              {overview ? overview.total_inventory_items : "—"} SKUs tracked
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardContent className="p-4">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Pending Approvals</span>
              <Users className="h-4 w-4 text-slate-600" />
            </div>
            <p className="mt-2 text-2xl font-semibold">
              {overview ? overview.pending_approvals_count : "—"}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              P50 latency:{" "}
              {overview?.p50_latency_ms !== null &&
              overview?.p50_latency_ms !== undefined
                ? `${overview.p50_latency_ms} ms`
                : "—"}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-border pb-3">
        {(
          [
            { id: "customers", label: `Customers (${customers.length})` },
            {
              id: "inventory",
              label: `Inventory & Alerts (${inventory.length})`,
            },
            {
              id: "transactions",
              label: `Transactions (${transactions.length})`,
            },
            {
              id: "approvals",
              label: `Approvals (${pendingApprovalCount})`,
            },
            { id: "timeline", label: `Agent Timeline (${actionLogs.length})` },
            { id: "metrics", label: `Latency (${metrics.length})` },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={cn(
              "rounded-lg px-3.5 py-2 text-sm font-medium transition-colors",
              activeTab === tab.id
                ? "bg-primary text-primary-foreground"
                : "border border-border bg-card text-foreground hover:bg-slate-50"
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      {activeTab === "customers" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <Card className="lg:col-span-7">
            <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
              <CardTitle>Customer Credit Accounts</CardTitle>
              <div className="relative w-56">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  type="text"
                  value={customerQuery}
                  onChange={(e) => setCustomerQuery(e.target.value)}
                  placeholder="Search customer..."
                  className="h-8 w-full rounded-md border border-border bg-background pl-8 pr-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-slate-900"
                />
              </div>
            </CardHeader>
            <CardContent className="p-0">
              {customers.length === 0 ? (
                <p className="p-6 text-center text-sm text-muted-foreground">
                  No customers found.
                </p>
              ) : (
                <div className="divide-y divide-border">
                  {customers.map((c) => {
                    const nearLimit =
                      c.credit_limit_paise > 0 &&
                      c.balance_paise >= c.credit_limit_paise * 0.85;
                    return (
                      <button
                        key={c.customer_id}
                        type="button"
                        onClick={() => void handleSelectCustomer(c.customer_id)}
                        className={cn(
                          "flex w-full items-center justify-between px-5 py-3.5 text-left transition-colors hover:bg-slate-50",
                          selectedLedger?.customer.customer_id === c.customer_id &&
                            "bg-emerald-50/60"
                        )}
                      >
                        <div>
                          <p className="text-sm font-medium">{c.name}</p>
                          <p className="text-xs text-muted-foreground">
                            {c.locality} · {c.phone}
                          </p>
                        </div>
                        <div className="text-right">
                          <p className="text-sm font-semibold">
                            {formatPaise(c.balance_paise)}
                          </p>
                          <p className="text-xs text-muted-foreground">
                            Limit {formatPaise(c.credit_limit_paise)}
                            {nearLimit && (
                              <span className="ml-1.5 font-medium text-amber-700">
                                · Near Limit
                              </span>
                            )}
                          </p>
                        </div>
                      </button>
                    );
                  })}
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="lg:col-span-5">
            <CardHeader>
              <CardTitle>Customer Ledger</CardTitle>
            </CardHeader>
            <CardContent>
              {!selectedLedger ? (
                <p className="py-8 text-center text-sm text-muted-foreground">
                  Select a customer to view their credit ledger.
                </p>
              ) : (
                <div className="space-y-4">
                  <div className="rounded-lg border border-border bg-slate-50 p-3.5">
                    <p className="text-sm font-semibold">
                      {selectedLedger.customer.name}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      Balance: {formatPaise(selectedLedger.customer.balance_paise)}{" "}
                      / Limit:{" "}
                      {formatPaise(selectedLedger.customer.credit_limit_paise)}
                    </p>
                  </div>

                  {selectedLedger.transactions.length === 0 ? (
                    <p className="text-sm text-muted-foreground">
                      No transactions recorded yet.
                    </p>
                  ) : (
                    <div className="space-y-2.5">
                      {selectedLedger.transactions.map((tx) => (
                        <div
                          key={tx.tx_id}
                          className="flex items-center justify-between rounded-lg border border-border px-3 py-2.5 text-xs"
                        >
                          <div>
                            <p className="font-medium">{tx.type}</p>
                            <p className="text-muted-foreground">
                              {formatShortDate(tx.created_at)}
                            </p>
                          </div>
                          <div className="text-right">
                            <p className="font-semibold">
                              {formatPaise(tx.credit_delta_paise)}
                            </p>
                            <Badge
                              variant={
                                tx.status === "COMMITTED"
                                  ? "success"
                                  : "warning"
                              }
                            >
                              {tx.status}
                            </Badge>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {activeTab === "inventory" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <Card className="lg:col-span-8">
            <CardHeader className="flex-row items-center justify-between gap-3 space-y-0">
              <CardTitle className="flex items-center gap-2">
                <Package className="h-4 w-4 text-emerald-700" />
                Inventory Stock
              </CardTitle>
              <div className="relative w-56">
                <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-muted-foreground" />
                <input
                  type="text"
                  value={inventoryQuery}
                  onChange={(e) => setInventoryQuery(e.target.value)}
                  placeholder="Search SKU or item..."
                  className="h-8 w-full rounded-md border border-border bg-background pl-8 pr-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-slate-900"
                />
              </div>
            </CardHeader>
            <CardContent className="overflow-x-auto p-0">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-slate-50 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Product</th>
                    <th className="px-4 py-2.5 font-medium">Price</th>
                    <th className="px-4 py-2.5 font-medium">Stock</th>
                    <th className="px-4 py-2.5 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {inventory.map((item) => {
                    const isLow = item.stock_qty <= item.reorder_threshold;
                    return (
                      <tr key={item.product_id}>
                        <td className="px-4 py-3">
                          <p className="font-medium">{item.name}</p>
                          <p className="text-xs text-muted-foreground">
                            {item.sku} · {item.unit}
                          </p>
                        </td>
                        <td className="px-4 py-3">
                          {formatPaise(item.unit_price_paise)}
                        </td>
                        <td className="px-4 py-3 font-semibold">
                          {item.stock_qty} {item.unit}
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant={isLow ? "warning" : "success"}>
                            {isLow ? "Low Stock" : "Healthy"}
                          </Badge>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </CardContent>
          </Card>

          <Card className="lg:col-span-4">
            <CardHeader>
              <CardTitle>Reorder Alerts</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {alerts.length === 0 ? (
                <p className="py-6 text-center text-sm text-muted-foreground">
                  No reorder alerts.
                </p>
              ) : (
                alerts.map((alert) => (
                  <div
                    key={alert.alert_id}
                    className="rounded-lg border border-border p-3 text-sm"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <p className="font-medium">{alert.product_name}</p>
                        <p className="text-xs text-muted-foreground">
                          Stock: {alert.stock_qty} (Threshold:{" "}
                          {alert.reorder_threshold})
                        </p>
                      </div>
                      <Badge
                        variant={
                          alert.status === "OPEN" ? "warning" : "neutral"
                        }
                      >
                        {alert.status}
                      </Badge>
                    </div>
                    {alert.status === "OPEN" && (
                      <Button
                        size="sm"
                        variant="outline"
                        className="mt-2.5 w-full"
                        onClick={() => void handleAcknowledgeAlert(alert.alert_id)}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Acknowledge Alert
                      </Button>
                    )}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {activeTab === "transactions" && (
        <Card>
          <CardHeader>
            <CardTitle>Transaction Ledger</CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto p-0">
            {transactions.length === 0 ? (
              <p className="p-6 text-center text-sm text-muted-foreground">
                No transactions recorded yet.
              </p>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-slate-50 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Time</th>
                    <th className="px-4 py-2.5 font-medium">Type</th>
                    <th className="px-4 py-2.5 font-medium">Customer</th>
                    <th className="px-4 py-2.5 font-medium">Credit</th>
                    <th className="px-4 py-2.5 font-medium">Items</th>
                    <th className="px-4 py-2.5 font-medium">Status</th>
                    <th className="px-4 py-2.5 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {transactions.map((tx) => (
                    <tr key={tx.tx_id}>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {formatShortDate(tx.created_at)}
                      </td>
                      <td className="px-4 py-3 font-medium">{tx.type}</td>
                      <td className="px-4 py-3">
                        {tx.customer_name || "Inventory Only"}
                      </td>
                      <td className="px-4 py-3 font-semibold">
                        {formatPaise(tx.credit_delta_paise)}
                      </td>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {tx.items.length === 0
                          ? "—"
                          : tx.items
                              .map((it) => `${it.product_name} (${it.qty_delta})`)
                              .join(", ")}
                      </td>
                      <td className="px-4 py-3">
                        <Badge
                          variant={
                            tx.status === "COMMITTED" ? "success" : "warning"
                          }
                        >
                          {tx.status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 text-right">
                        {tx.status === "COMMITTED" && tx.type !== "REVERSAL" ? (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={busyActionId === tx.tx_id}
                            onClick={() => void handleUndoTx(tx.tx_id)}
                          >
                            <RotateCcw className="h-3.5 w-3.5" />
                            Undo
                          </Button>
                        ) : (
                          <span className="text-xs text-muted-foreground">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      )}

      {activeTab === "approvals" && (
        <Card>
          <CardHeader>
            <CardTitle>Owner Human-in-the-Loop Approval Queue</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {approvals.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No approval requests yet. Credit-limit breaches will appear here.
              </p>
            ) : (
              approvals.map((appr) => (
                <div
                  key={appr.approval_id}
                  className="flex flex-col justify-between gap-4 rounded-xl border border-border p-4 sm:flex-row sm:items-center"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold">{appr.customer_name}</span>
                      <Badge
                        variant={
                          appr.status === "PENDING"
                            ? "warning"
                            : appr.status === "APPROVED"
                            ? "success"
                            : "danger"
                        }
                      >
                        {appr.status}
                      </Badge>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      Requested: {formatPaise(appr.requested_credit_paise)} · Current:{" "}
                      {formatPaise(appr.current_balance_paise)} · Limit:{" "}
                      {formatPaise(appr.credit_limit_paise)}
                    </p>
                    <p className="text-xs text-slate-700">{appr.reason}</p>
                  </div>

                  {appr.status === "PENDING" && (
                    userRole === "OWNER" ? (
                      <div className="flex shrink-0 items-center gap-2">
                        <Button
                          size="sm"
                          disabled={busyActionId === appr.approval_id}
                          onClick={() => void handleApprove(appr.approval_id)}
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          Approve &amp; Execute
                        </Button>
                        <Button
                          size="sm"
                          variant="destructive"
                          disabled={busyActionId === appr.approval_id}
                          onClick={() => void handleReject(appr.approval_id)}
                        >
                          <XCircle className="h-3.5 w-3.5" />
                          Reject
                        </Button>
                      </div>
                    ) : (
                      <Badge variant="neutral">Owner sign-in required</Badge>
                    )
                  )}
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}

      {activeTab === "timeline" && (
        <Card>
          <CardHeader>
            <CardTitle>Audit & Agent Action Timeline</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {actionLogs.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">
                No audit events logged yet.
              </p>
            ) : (
              actionLogs.map((log) => (
                <div
                  key={log.log_id}
                  className="flex items-start justify-between gap-4 rounded-lg border border-border px-4 py-3 text-sm"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <Badge variant="neutral">{log.event_type}</Badge>
                      <span className="text-xs text-muted-foreground">
                        by {log.actor}
                      </span>
                    </div>
                    <p className="mt-1 text-foreground">{log.summary}</p>
                  </div>
                  <span className="shrink-0 text-xs text-muted-foreground">
                    {formatShortDate(log.created_at)}
                  </span>
                </div>
              ))
            )}
          </CardContent>
        </Card>
      )}
      {activeTab === "metrics" && (
        <Card>
          <CardHeader className="flex-row items-center justify-between space-y-0">
            <CardTitle>Measured Voice Latency</CardTitle>
            <div className="flex gap-2 text-xs">
              <Badge variant="neutral">
                P50: {p50Ms !== null ? `${p50Ms} ms` : "—"}
              </Badge>
              <Badge variant="neutral">
                P95: {p95Ms !== null ? `${p95Ms} ms` : "—"}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="overflow-x-auto p-0">
            {metrics.length === 0 ? (
              <p className="p-6 text-center text-sm text-muted-foreground">
                No completed voice turns measured yet.
              </p>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="border-b border-border bg-slate-50 text-xs text-muted-foreground">
                  <tr>
                    <th className="px-4 py-2.5 font-medium">Time</th>
                    <th className="px-4 py-2.5 font-medium">Turn</th>
                    <th className="px-4 py-2.5 font-medium">First Audio</th>
                    <th className="px-4 py-2.5 font-medium">Tool Latency</th>
                    <th className="px-4 py-2.5 font-medium">Interrupted</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {metrics.map((m) => (
                    <tr key={m.metric_id}>
                      <td className="px-4 py-3 text-xs text-muted-foreground">
                        {formatShortDate(m.created_at)}
                      </td>
                      <td className="px-4 py-3 font-mono text-xs">
                        #{m.turn_index}
                      </td>
                      <td className="px-4 py-3 font-semibold">
                        {m.first_audio_latency_ms} ms
                      </td>
                      <td className="px-4 py-3 text-xs">
                        {m.tool_latency_ms !== null
                          ? `${m.tool_latency_ms} ms`
                          : "—"}
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={m.interrupted ? "warning" : "neutral"}>
                          {m.interrupted ? "Yes" : "No"}
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </CardContent>
        </Card>
      )}
    </section>
  );
}
