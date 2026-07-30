import json

from odoo import api, fields, models


class PureSyncLog(models.Model):
    _name = "pure.sync.log"
    _description = "PureSync Synchronization Log"
    _order = "create_date desc, id desc"
    _rec_name = "reference"

    reference = fields.Char(required=True, index=True)
    direction = fields.Selection(
        [
            ("outgoing", "Outgoing"),
            ("incoming", "Incoming"),
        ],
        required=True,
        index=True,
    )
    status = fields.Selection(
        [
            ("success", "Success"),
            ("failed", "Failed"),
            ("skipped", "Skipped"),
        ],
        required=True,
        index=True,
    )
    operation = fields.Selection(
        [
            ("test", "Connection Test"),
            ("sale", "Sale Synchronization"),
            ("batch", "Batch Synchronization"),
        ],
        required=True,
        default="sale",
    )
    sale_order_id = fields.Many2one(
        "sale.order",
        ondelete="set null",
        index=True,
    )
    source_database = fields.Char(index=True)
    source_order_id = fields.Integer(index=True)
    message = fields.Text()
    request_payload = fields.Text(groups="base.group_system")
    response_payload = fields.Text(groups="base.group_system")
    duration_ms = fields.Integer()
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )

    @api.model
    def _json_text(self, value):
        if value in (None, False, ""):
            return False
        if isinstance(value, str):
            return value
        return json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            default=str,
        )

    @api.model
    def create_entry(
        self,
        *,
        reference,
        direction,
        status,
        operation="sale",
        sale_order=False,
        source_database=False,
        source_order_id=False,
        message=False,
        request_payload=False,
        response_payload=False,
        duration_ms=0,
    ):
        return self.sudo().create({
            "reference": reference or "Unknown",
            "direction": direction,
            "status": status,
            "operation": operation,
            "sale_order_id": sale_order.id if sale_order else False,
            "source_database": source_database or False,
            "source_order_id": source_order_id or False,
            "message": message or False,
            "request_payload": self._json_text(request_payload),
            "response_payload": self._json_text(response_payload),
            "duration_ms": duration_ms or 0,
            "company_id": (
                sale_order.company_id.id
                if sale_order
                else self.env.company.id
            ),
        })
