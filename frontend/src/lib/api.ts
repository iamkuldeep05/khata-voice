import { clearAuthToken, getAuthToken } from "@/lib/auth";
import { API_BASE_URL } from "@/lib/config";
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

const DEFAULT_STORE_ID = "store_sharma_kirana";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
    cache: "no-store",
  });
  if (response.status === 401 && typeof window !== "undefined") {
    clearAuthToken();
    window.dispatchEvent(new Event("khata-auth-expired"));
  }
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function formatPaise(paise: number): string {
  const rupees = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: rupees % 1 === 0 ? 0 : 2,
  }).format(rupees);
}

export const dashboardApi = {
  getOverview(storeId = DEFAULT_STORE_ID): Promise<DashboardOverview> {
    return apiFetch(`/api/v1/dashboard/overview?store_id=${encodeURIComponent(storeId)}`);
  },

  listCustomers(
    q = "",
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: CustomerDoc[]; total: number }> {
    const query = q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "";
    return apiFetch(`/api/v1/customers?store_id=${encodeURIComponent(storeId)}${query}`);
  },

  getCustomerLedger(
    customerId: string,
    storeId = DEFAULT_STORE_ID
  ): Promise<CustomerLedgerResponse> {
    return apiFetch(
      `/api/v1/customers/${encodeURIComponent(customerId)}/ledger?store_id=${encodeURIComponent(storeId)}`
    );
  },

  listInventory(
    q = "",
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: InventoryItemDoc[]; total: number }> {
    const query = q.trim() ? `&q=${encodeURIComponent(q.trim())}` : "";
    return apiFetch(`/api/v1/inventory?store_id=${encodeURIComponent(storeId)}${query}`);
  },

  listAlerts(
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: ReorderAlertDoc[]; total: number }> {
    return apiFetch(`/api/v1/alerts?store_id=${encodeURIComponent(storeId)}`);
  },

  acknowledgeAlert(
    alertId: string,
    storeId = DEFAULT_STORE_ID
  ): Promise<ReorderAlertDoc> {
    return apiFetch(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/acknowledge?store_id=${encodeURIComponent(storeId)}`,
      { method: "POST" }
    );
  },

  listTransactions(
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: TransactionDoc[]; total: number }> {
    return apiFetch(`/api/v1/transactions?store_id=${encodeURIComponent(storeId)}&limit=50`);
  },

  listActionLogs(
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: ActionLogDoc[]; total: number }> {
    return apiFetch(`/api/v1/action-logs?store_id=${encodeURIComponent(storeId)}&limit=50`);
  },

  seedDemoStore(storeId = DEFAULT_STORE_ID): Promise<{ seeded: boolean }> {
    return apiFetch(`/api/v1/dev/seed?store_id=${encodeURIComponent(storeId)}`, {
      method: "POST",
    });
  },

  listApprovals(
    storeId = DEFAULT_STORE_ID
  ): Promise<{ items: ApprovalDoc[]; total: number }> {
    return apiFetch(`/api/v1/approvals?store_id=${encodeURIComponent(storeId)}`);
  },

  approveRequest(
    approvalId: string,
    note = "Approved by owner",
    storeId = DEFAULT_STORE_ID
  ): Promise<{ ok: boolean }> {
    return apiFetch(
      `/api/v1/approvals/${encodeURIComponent(approvalId)}/approve?store_id=${encodeURIComponent(storeId)}`,
      {
        method: "POST",
        body: JSON.stringify({ decided_by: "user_owner_1", note }),
      }
    );
  },

  rejectRequest(
    approvalId: string,
    note = "Rejected by owner",
    storeId = DEFAULT_STORE_ID
  ): Promise<{ ok: boolean }> {
    return apiFetch(
      `/api/v1/approvals/${encodeURIComponent(approvalId)}/reject?store_id=${encodeURIComponent(storeId)}`,
      {
        method: "POST",
        body: JSON.stringify({ decided_by: "user_owner_1", note }),
      }
    );
  },

  undoTransaction(
    txId: string,
    reason = "Reversed from owner dashboard",
    storeId = DEFAULT_STORE_ID
  ): Promise<{ ok: boolean }> {
    return apiFetch(
      `/api/v1/transactions/${encodeURIComponent(txId)}/undo?store_id=${encodeURIComponent(storeId)}`,
      {
        method: "POST",
        body: JSON.stringify({ reason }),
      }
    );
  },

  listMetrics(
    storeId = DEFAULT_STORE_ID
  ): Promise<{
    items: MetricDoc[];
    p50_latency_ms: number | null;
    p95_latency_ms: number | null;
    total: number;
  }> {
    return apiFetch(`/api/v1/metrics?store_id=${encodeURIComponent(storeId)}&limit=50`);
  },
};
