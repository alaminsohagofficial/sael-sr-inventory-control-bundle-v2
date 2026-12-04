# Modular Sourcing, Purchase Order, Receiving & Inventory Control System

## Core Security & Control Rules
1. **Owner Approval for Payment Clearance:** A payment reference code alone does not mark a payment as `PAYMENT_VERIFIED`. Explicit owner approval (`owner_approved=True`) is mandatory.
2. **Discrepancy Hold Blocks Stock In:** Any quantity, document, or rate discrepancy automatically flags `DISCREPANCY_HOLD` and blocks items from entering sellable stock (`stock_ledger`).
3. **Immutable Audit Log:** Every state change, approval, discrepancy flag, and stock movement is written to `audit_log`.

## Structure
- `control_system.py`: Core state transition guards, receiving check, Stock In guard, and SQLite Audit Log writer.
- `templates/`: CSV templates for Purchase Orders, Payment Clearances, Vehicle Counting, Discrepancy Holds, Stock Ledger, and Audit Log.
- `data/inventory_control.db`: Initialized SQLite database with sample reference record.
