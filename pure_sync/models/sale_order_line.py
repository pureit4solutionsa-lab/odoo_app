from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pure_sync_source_database = fields.Char(
        copy=False,
        index=True,
        readonly=True,
    )
    pure_sync_source_line_id = fields.Integer(
        copy=False,
        index=True,
        readonly=True,
    )
