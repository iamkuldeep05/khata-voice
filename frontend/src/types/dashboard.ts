export interface DashboardOverview {
  store_id: string;
  store_name: string | null;
  seeded: boolean;
  total_customers: number;
  total_outstanding_credit_paise: number;
  today_tx_count: number;
  today_credit_volume_paise: number;
  total_inventory_items: number;
  open_low_stock_alerts: number;
  pending_approvals_count: number;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
}

export interface CustomerDoc {
  customer_id: string;
  store_id: string;
  name: string;
  phone: string;
  locality: string;
  balance_paise: number;
  credit_limit_paise: number;
  updated_at: string | null;
}

export interface InventoryItemDoc {
  product_id: string;
  store_id: string;
  sku: string;
  name: string;
  unit: string;
  unit_price_paise: number;
  stock_qty: number;
  reorder_threshold: number;
  updated_at: string | null;
}

export interface ReorderAlertDoc {
  alert_id: string;
  store_id: string;
  product_id: string;
  product_name: string;
  stock_qty: number;
  reorder_threshold: number;
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED";
  updated_at: string | null;
}

export interface TransactionItem {
  product_id: string;
  product_name: string;
  qty_delta: number;
  stock_after: number;
}

export interface TransactionDoc {
  tx_id: string;
  store_id: string;
  type: "SALE_CREDIT" | "PAYMENT" | "STOCK_ADJUSTMENT" | "REVERSAL";
  customer_id: string | null;
  customer_name: string | null;
  credit_delta_paise: number;
  balance_after_paise: number | null;
  items: TransactionItem[];
  status: "COMMITTED" | "REVERSED";
  reverses_tx_id: string | null;
  reversed_by_tx_id: string | null;
  approved_by: string | null;
  created_at: string | null;
}

export interface ActionLogDoc {
  log_id: string;
  store_id: string;
  session_id: string | null;
  event_type: string;
  actor: string;
  summary: string;
  created_at: string | null;
}

export interface CustomerLedgerResponse {
  customer: CustomerDoc;
  transactions: TransactionDoc[];
}

export interface ApprovalDoc {
  approval_id: string;
  store_id: string;
  pending_id: string;
  pending_version: number;
  customer_id: string;
  customer_name: string;
  current_balance_paise: number;
  credit_limit_paise: number;
  requested_credit_paise: number;
  reason: string;
  status: "PENDING" | "APPROVED" | "REJECTED" | "FAILED_REVALIDATION";
  channel: string;
  decided_by: string | null;
  decision_note: string | null;
  created_at: string | null;
  decided_at: string | null;
}

export interface MetricDoc {
  metric_id: string;
  store_id: string;
  session_id: string;
  turn_index: number;
  first_audio_latency_ms: number;
  tool_latency_ms: number | null;
  interrupted: boolean;
  created_at: string | null;
}

