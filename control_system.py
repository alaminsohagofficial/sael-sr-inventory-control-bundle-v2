"""
Modular Sourcing, Purchase Order, Receiving & Inventory Control System
Core state guards & SQLite audit logging engine.
"""

import json
import sqlite3
from datetime import datetime, timezone


VALID_PO_STATES = {
    "DRAFT",
    "PENDING_OWNER_APPROVAL",
    "APPROVED",
    "PARTIALLY_RECEIVED",
    "CLOSED",
    "CANCELLED",
}

VALID_PAYMENT_STATES = {
    "PAYMENT_RECORDED_UNVERIFIED",
    "PAYMENT_VERIFIED",
    "PAYMENT_HOLD_MISMATCH",
}

VALID_RECEIVING_STATES = {
    "PENDING_COUNT_AND_DOC",
    "DISCREPANCY_HOLD",
    "READY_FOR_STOCK_IN",
    "STOCKED_IN",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat()


class ControlSystemError(Exception):
    """Raised when a strict security or state transition rule is violated."""


class InventoryControlEngine:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS purchase_orders (
                    po_id TEXT PRIMARY KEY,
                    po_date TEXT NOT NULL,
                    entity_name TEXT NOT NULL,
                    supplier_name TEXT NOT NULL,
                    sku_code TEXT NOT NULL,
                    item_name TEXT NOT NULL,
                    ordered_qty INTEGER NOT NULL,
                    unit_rate REAL NOT NULL,
                    line_total REAL NOT NULL,
                    po_state TEXT NOT NULL,
                    owner_approved INTEGER NOT NULL DEFAULT 0,
                    approved_by TEXT,
                    approved_at TEXT,
                    remarks TEXT
                );

                CREATE TABLE IF NOT EXISTS payment_clearances (
                    payment_id TEXT PRIMARY KEY,
                    po_id TEXT NOT NULL,
                    payment_date TEXT NOT NULL,
                    payment_method TEXT NOT NULL,
                    reference_code TEXT NOT NULL,
                    paid_amount REAL NOT NULL,
                    allocated_amount REAL NOT NULL,
                    credit_balance REAL NOT NULL,
                    clearance_state TEXT NOT NULL,
                    owner_approved INTEGER NOT NULL DEFAULT 0,
                    verified_by TEXT,
                    verified_at TEXT,
                    remarks TEXT
                );

                CREATE TABLE IF NOT EXISTS receiving_batches (
                    receiving_id TEXT PRIMARY KEY,
                    po_id TEXT NOT NULL,
                    challan_no TEXT NOT NULL,
                    vehicle_ref TEXT NOT NULL,
                    received_date TEXT NOT NULL,
                    sku_code TEXT NOT NULL,
                    counted_qty INTEGER NOT NULL,
                    challan_qty INTEGER NOT NULL,
                    variance_qty INTEGER NOT NULL,
                    receiving_state TEXT NOT NULL,
                    counted_by TEXT,
                    remarks TEXT
                );

                CREATE TABLE IF NOT EXISTS discrepancy_holds (
                    hold_id TEXT PRIMARY KEY,
                    receiving_id TEXT NOT NULL,
                    po_id TEXT NOT NULL,
                    sku_code TEXT NOT NULL,
                    discrepancy_type TEXT NOT NULL,
                    held_qty INTEGER NOT NULL,
                    held_amount REAL NOT NULL,
                    hold_status TEXT NOT NULL,
                    resolution_note TEXT,
                    owner_approved INTEGER NOT NULL DEFAULT 0,
                    resolved_by TEXT,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS stock_ledger (
                    ledger_id TEXT PRIMARY KEY,
                    txn_date TEXT NOT NULL,
                    sku_code TEXT NOT NULL,
                    source_type TEXT NOT NULL,
                    source_ref_id TEXT NOT NULL,
                    qty_in INTEGER NOT NULL DEFAULT 0,
                    qty_out INTEGER NOT NULL DEFAULT 0,
                    balance_qty INTEGER NOT NULL,
                    unit_cost REAL NOT NULL,
                    stock_value REAL NOT NULL,
                    owner_approved INTEGER NOT NULL DEFAULT 0,
                    remarks TEXT
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_timestamp TEXT NOT NULL,
                    module_name TEXT NOT NULL,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    reference_code TEXT,
                    action_type TEXT NOT NULL,
                    previous_state TEXT,
                    new_state TEXT NOT NULL,
                    previous_values_json TEXT,
                    new_values_json TEXT,
                    actor_role TEXT NOT NULL,
                    actor_name TEXT,
                    owner_approved INTEGER NOT NULL DEFAULT 0,
                    remarks TEXT
                );
            """)

    def _write_audit(
        self,
        conn: sqlite3.Connection,
        module_name: str,
        entity_type: str,
        entity_id: str,
        reference_code: str,
        action_type: str,
        previous_state: str,
        new_state: str,
        previous_values: dict,
        new_values: dict,
        actor_role: str,
        actor_name: str,
        owner_approved: bool,
        remarks: str = "",
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_log (
                event_timestamp, module_name, entity_type, entity_id, reference_code,
                action_type, previous_state, new_state, previous_values_json, new_values_json,
                actor_role, actor_name, owner_approved, remarks
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                now_iso(),
                module_name,
                entity_type,
                entity_id,
                reference_code,
                action_type,
                previous_state,
                new_state,
                json.dumps(previous_values, default=str),
                json.dumps(new_values, default=str),
                actor_role,
                actor_name,
                1 if owner_approved else 0,
                remarks,
            ),
        )

    def create_po(
        self,
        po_id: str,
        po_date: str,
        entity_name: str,
        supplier_name: str,
        sku_code: str,
        item_name: str,
        ordered_qty: int,
        unit_rate: float,
        actor_name: str = "System",
        remarks: str = "",
    ) -> None:
        line_total = round(ordered_qty * unit_rate, 2)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO purchase_orders (
                    po_id, po_date, entity_name, supplier_name, sku_code, item_name,
                    ordered_qty, unit_rate, line_total, po_state, owner_approved, remarks
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING_OWNER_APPROVAL', 0, ?)
                """,
                (
                    po_id, po_date, entity_name, supplier_name, sku_code, item_name,
                    ordered_qty, unit_rate, line_total, remarks
                ),
            )
            self._write_audit(
                conn=conn,
                module_name="PO",
                entity_type="purchase_order",
                entity_id=po_id,
                reference_code=po_id,
                action_type="CREATE",
                previous_state=None,
                new_state="PENDING_OWNER_APPROVAL",
                previous_values={},
                new_values={"ordered_qty": ordered_qty, "unit_rate": unit_rate, "line_total": line_total},
                actor_role="OPERATOR",
                actor_name=actor_name,
                owner_approved=False,
                remarks=remarks,
            )

    def approve_po(self, po_id: str, owner_name: str, owner_approved: bool, remarks: str = "") -> None:
        if not owner_approved:
            raise ControlSystemError("Owner approval is mandatory to approve a Purchase Order.")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
            if not row:
                raise ControlSystemError(f"Purchase Order {po_id} not found.")
            prev_state = row["po_state"]
            ts = now_iso()
            conn.execute(
                """
                UPDATE purchase_orders
                SET po_state = 'APPROVED', owner_approved = 1, approved_by = ?, approved_at = ?, remarks = ?
                WHERE po_id = ?
                """,
                (owner_name, ts, remarks or row["remarks"], po_id),
            )
            self._write_audit(
                conn=conn,
                module_name="PO",
                entity_type="purchase_order",
                entity_id=po_id,
                reference_code=po_id,
                action_type="OWNER_APPROVE",
                previous_state=prev_state,
                new_state="APPROVED",
                previous_values={"po_state": prev_state, "owner_approved": row["owner_approved"]},
                new_values={"po_state": "APPROVED", "owner_approved": 1, "approved_by": owner_name},
                actor_role="OWNER",
                actor_name=owner_name,
                owner_approved=True,
                remarks=remarks,
            )

    def record_and_verify_payment(
        self,
        payment_id: str,
        po_id: str,
        payment_date: str,
        payment_method: str,
        reference_code: str,
        paid_amount: float,
        allocated_amount: float,
        owner_approved: bool,
        owner_name: str = "",
        remarks: str = "",
    ) -> str:
        """
        Payment can never become PAYMENT_VERIFIED from reference alone.
        Explicit owner_approved=True is strictly required.
        """
        if not reference_code or not reference_code.strip():
            raise ControlSystemError("Payment reference code is required.")

        credit_balance = round(paid_amount - allocated_amount, 2)
        if credit_balance < 0:
            state = "PAYMENT_HOLD_MISMATCH"
            approved_flag = 0
            verified_by = None
            verified_at = None
        elif owner_approved:
            if not owner_name or not owner_name.strip():
                raise ControlSystemError("Owner name is required when owner_approved is True.")
            state = "PAYMENT_VERIFIED"
            approved_flag = 1
            verified_by = owner_name
            verified_at = now_iso()
        else:
            # Even with a valid reference_code, payment remains unverified without owner approval
            state = "PAYMENT_RECORDED_UNVERIFIED"
            approved_flag = 0
            verified_by = None
            verified_at = None

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO payment_clearances (
                    payment_id, po_id, payment_date, payment_method, reference_code,
                    paid_amount, allocated_amount, credit_balance, clearance_state,
                    owner_approved, verified_by, verified_at, remarks
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payment_id, po_id, payment_date, payment_method, reference_code,
                    paid_amount, allocated_amount, credit_balance, state,
                    approved_flag, verified_by, verified_at, remarks
                ),
            )
            self._write_audit(
                conn=conn,
                module_name="PAYMENT_CLEARANCE",
                entity_type="payment",
                entity_id=payment_id,
                reference_code=reference_code,
                action_type="OWNER_APPROVE" if approved_flag else "RECORD_UNVERIFIED",
                previous_state=None,
                new_state=state,
                previous_values={},
                new_values={
                    "reference_code": reference_code,
                    "paid_amount": paid_amount,
                    "allocated_amount": allocated_amount,
                    "credit_balance": credit_balance,
                    "owner_approved": approved_flag,
                },
                actor_role="OWNER" if approved_flag else "SYSTEM",
                actor_name=verified_by or "System",
                owner_approved=bool(approved_flag),
                remarks=remarks,
            )
        return state

    def receive_vehicle_count(
        self,
        receiving_id: str,
        po_id: str,
        challan_no: str,
        vehicle_ref: str,
        received_date: str,
        sku_code: str,
        counted_qty: int,
        challan_qty: int,
        counted_by: str,
        remarks: str = "",
    ) -> str:
        """
        Compares vehicle counted SKU quantity against challan quantity.
        Any mismatch places the batch in DISCREPANCY_HOLD and blocks Stock In.
        """
        variance_qty = counted_qty - challan_qty
        has_discrepancy = variance_qty != 0 or not challan_no or not challan_no.strip()
        rec_state = "DISCREPANCY_HOLD" if has_discrepancy else "READY_FOR_STOCK_IN"

        with self._connect() as conn:
            po_row = conn.execute("SELECT unit_rate FROM purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
            unit_rate = float(po_row["unit_rate"]) if po_row else 0.0

            conn.execute(
                """
                INSERT INTO receiving_batches (
                    receiving_id, po_id, challan_no, vehicle_ref, received_date,
                    sku_code, counted_qty, challan_qty, variance_qty, receiving_state,
                    counted_by, remarks
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receiving_id, po_id, challan_no, vehicle_ref, received_date,
                    sku_code, counted_qty, challan_qty, variance_qty, rec_state,
                    counted_by, remarks
                ),
            )

            if has_discrepancy:
                hold_id = f"HOLD-{receiving_id}"
                held_qty = abs(variance_qty)
                held_amount = round(held_qty * unit_rate, 2)
                disc_type = "MISSING_DOC" if not challan_no else "COUNT_MISMATCH"
                conn.execute(
                    """
                    INSERT INTO discrepancy_holds (
                        hold_id, receiving_id, po_id, sku_code, discrepancy_type,
                        held_qty, held_amount, hold_status, resolution_note, owner_approved
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 'DISCREPANCY_HOLD', ?, 0)
                    """,
                    (
                        hold_id, receiving_id, po_id, sku_code, disc_type,
                        held_qty, held_amount, "Stock In blocked automatically due to discrepancy."
                    ),
                )
                self._write_audit(
                    conn=conn,
                    module_name="DISCREPANCY_HOLD",
                    entity_type="receiving_batch",
                    entity_id=receiving_id,
                    reference_code=challan_no,
                    action_type="FLAG_DISCREPANCY",
                    previous_state="PENDING_COUNT_AND_DOC",
                    new_state="DISCREPANCY_HOLD",
                    previous_values={"counted_qty": counted_qty, "challan_qty": challan_qty},
                    new_values={"variance_qty": variance_qty, "held_qty": held_qty, "held_amount": held_amount},
                    actor_role="SYSTEM",
                    actor_name=counted_by,
                    owner_approved=False,
                    remarks="Auto-held: Stock In blocked until owner resolves discrepancy.",
                )
            else:
                self._write_audit(
                    conn=conn,
                    module_name="RECEIVING",
                    entity_type="receiving_batch",
                    entity_id=receiving_id,
                    reference_code=challan_no,
                    action_type="COUNT_MATCHED",
                    previous_state="PENDING_COUNT_AND_DOC",
                    new_state="READY_FOR_STOCK_IN",
                    previous_values={"counted_qty": counted_qty, "challan_qty": challan_qty},
                    new_values={"variance_qty": 0, "receiving_state": "READY_FOR_STOCK_IN"},
                    actor_role="OPERATOR",
                    actor_name=counted_by,
                    owner_approved=False,
                    remarks=remarks,
                )
        return rec_state

    def stock_in_approved_batch(
        self,
        ledger_id: str,
        receiving_id: str,
        txn_date: str,
        owner_approved: bool,
        owner_name: str,
        remarks: str = "",
    ) -> None:
        """
        Blocks Stock In if receiving_state is DISCREPANCY_HOLD or if owner_approved is False.
        """
        if not owner_approved:
            raise ControlSystemError("Stock In requires explicit owner approval.")
        if not owner_name or not owner_name.strip():
            raise ControlSystemError("Owner name is required for Stock In approval.")

        with self._connect() as conn:
            rec = conn.execute("SELECT * FROM receiving_batches WHERE receiving_id = ?", (receiving_id,)).fetchone()
            if not rec:
                raise ControlSystemError(f"Receiving batch {receiving_id} not found.")
            if rec["receiving_state"] == "DISCREPANCY_HOLD" or rec["variance_qty"] != 0:
                raise ControlSystemError(
                    f"Blocked: Receiving batch {receiving_id} is in DISCREPANCY_HOLD or has non-zero variance."
                )
            if rec["receiving_state"] == "STOCKED_IN":
                raise ControlSystemError(f"Receiving batch {receiving_id} is already STOCKED_IN.")

            po = conn.execute("SELECT unit_rate FROM purchase_orders WHERE po_id = ?", (rec["po_id"],)).fetchone()
            unit_cost = float(po["unit_rate"]) if po else 0.0

            prev_bal_row = conn.execute(
                "SELECT balance_qty FROM stock_ledger WHERE sku_code = ? ORDER BY rowid DESC LIMIT 1",
                (rec["sku_code"],),
            ).fetchone()
            prev_bal = int(prev_bal_row["balance_qty"]) if prev_bal_row else 0

            qty_in = int(rec["counted_qty"])
            new_bal = prev_bal + qty_in
            stock_value = round(new_bal * unit_cost, 2)

            conn.execute(
                """
                INSERT INTO stock_ledger (
                    ledger_id, txn_date, sku_code, source_type, source_ref_id,
                    qty_in, qty_out, balance_qty, unit_cost, stock_value, owner_approved, remarks
                ) VALUES (?, ?, ?, 'STOCK_IN', ?, ?, 0, ?, ?, ?, 1, ?)
                """,
                (
                    ledger_id, txn_date, rec["sku_code"], receiving_id,
                    qty_in, new_bal, unit_cost, stock_value, remarks
                ),
            )
            conn.execute(
                "UPDATE receiving_batches SET receiving_state = 'STOCKED_IN' WHERE receiving_id = ?",
                (receiving_id,),
            )
            self._write_audit(
                conn=conn,
                module_name="STOCK_IN",
                entity_type="inventory_item",
                entity_id=rec["sku_code"],
                reference_code=receiving_id,
                action_type="STOCK_IN",
                previous_state=rec["receiving_state"],
                new_state="STOCKED_IN",
                previous_values={"balance_qty": prev_bal},
                new_values={"qty_in": qty_in, "balance_qty": new_bal, "stock_value": stock_value},
                actor_role="OWNER",
                actor_name=owner_name,
                owner_approved=True,
                remarks=remarks,
            )
