# PureSync for Odoo 19

PureSync transfers the complete sales workflow between two Odoo databases:

- customers and delivery addresses;
- products and sales order lines;
- source sales order number and order date;
- delivery carrier, stage and tracking reference;
- delivered quantities and delivery business dates;
- customer invoices using the original source invoice and due dates;
- optional automatic invoice posting;
- optional registration of fully paid source invoices;
- UAE-only source tax mapping;
- invoice notes from Studio Char, Text or Many2one fields;
- scheduled date-range batches with per-order commits and retryable failures;
- incoming and outgoing synchronization logs.

## Supported platform

- Odoo 19 Community or Enterprise with the required Sales, Inventory,
  Delivery and Invoicing applications.
- Odoo.sh or on-premise installations.
- Odoo Online does not allow third-party Python modules.

## Installation

Install the same `pure_sync` add-on on both databases.

1. Copy `pure_sync` into the custom add-ons directory.
2. Restart Odoo.
3. Update the Apps list.
4. Install **PureSync - Odoo Sales Migration**.
5. Grant **PureSync User** or **PureSync Manager** to authorized users.

## Target configuration

Open **Settings → PureSync** on the receiving database:

1. Set **Server Role** to `Target only` or `Source and target`.
2. Generate an inbound security token.
3. Configure delivered stage names, invoice posting, payment registration,
   tax behavior and the fallback payment journal.
4. Save.

## Source configuration

Open **Settings → PureSync** on the sending database:

1. Set **Server Role** to `Source only` or `Source and target`.
2. Enter the target URL, database, login and password/API key.
3. Paste the target inbound token into **Outbound Security Token**.
4. Keep SSL verification enabled for production.
5. Save and click **Test Connection**.

## Individual synchronization

Open a sales order and click **Send with PureSync**. Re-sending the same
record updates its stage, tracking reference and supported workflow data
without creating a duplicate order.

## Optional scheduled batches

PureSync deliberately does not install or activate a Scheduled Action.
An authorized administrator may create one later on `sale.order` with:

```python
model.cron_send_batch()
```

Configure the inclusive start/end dates and batch size in PureSync settings
before creating the action.

Only confirmed sales that have not succeeded, or whose last attempt failed,
are selected. Each order is committed independently so one failed order does
not roll back the completed batch.

## Important accounting behavior

- PureSync preserves business dates (`date_order`, `scheduled_date`,
  `date_done`, `invoice_date`, `invoice_date_due`, and `payment_date`).
- It deliberately does not rewrite Odoo audit fields such as `create_date`
  or chatter timestamps.
- Old invoice dates can be rejected by accounting lock dates.
- Configure accounts, taxes, currencies, journals and payment methods before
  production use.
- Always test first on copies of both databases.

## Support

Pure IT Solutions  
Saudi Arabia: +966 536 714 599  
United Arab Emirates: +971 55 297 5521  
Email: pureit4solutionsa@gmail.com
